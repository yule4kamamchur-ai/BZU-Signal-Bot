# CORE10 — one owner / fast execution transaction contract

**Status: OFFLINE PROTOTYPE ONLY, not a runtime feature, not a new execution engine.** Exact base `3eb89f2e`. This module is not imported by production code and intentionally has no production-path parameter; its only writable ledger is a disposable temporary JSON fixture. No exchange request, new socket, live order, Git or PAPER write.

## Acceptance proof

Run from repository root:

```sh
python3 -m unittest research.mike_core10.fast_owner_test -v
python3 -m research.mike_core10.fast_owner_prototype
```

The second command provides three synthetic owner observations at 2-second spacing: expired quote, genuine fresh quote, then exact retry. Result `BBO_UNAVAILABLE → OPENED_FIXTURE → OPENED_FIXTURE (same receipt, no second commit)`, one fixture position two commits (one rejection, one success), zero requests. All 7 tests including 18 refusal subcases, LONG and SHORT, monotonic quote time, actual owner withdrawal after successful preview, lost commit acknowledgement, pre-replace failure, exclusive lock, fresh account certificate, and bounded same-symbol/slots/risk/sequence/rollover guards passed. This is a deterministic fixture, **not actual 2–3-second fills**.

## Concrete interface

`make_intent(state,symbol,setup_id)` binds the exact current scan parent, source revision, setup and digest of authoritative native row+scenario. An intent is not a fill authorization. `OfflineOwner.offer(intent,tick,at)`:
1. Acquires the single owner lock and reads the current complete fixture envelope. Commits state and event receipt in one atomic replace. Duplicate exact receipt returns the already committed result without another write.
2. Rejects handoff, stale/mismatched snapshot or setup, invalid/stale/future BBO, older/nonmonotonic BBO even after a prior rejection, funding-hour transition, expired signal or sequence, occupied symbol, just-closed symbol, exhausted slots, and stale account witness. For non-empty accounts the default refuses until the *trusted owner* has completed mark/exit/funding reconciliation. A synthetic callback exists only for fixtures; it is not evidence that a real portfolio was reconciled.
3. Copies the state, recomputes account free margin from actual `zenalgo.stats`, calls native `inspect_plan` and `preview`; both must agree on the exact setup. Then invokes actual `zenalgo._admit` (and thereby `final_plan` and `size`) under the injected fixture clock and fresh direct BBO. The explicitly permitted retry states are only those already accepted by native preview; no new filter bypass.
4. Refuses if the real owner withdraws the plan, chooses another sequence, or differs from the preview economics/owner scope. Asserts original history, unrelated positions and financial caps unchanged. Only a successful owner result is copied into a new fixture state.
5. Commits the complete fixture state and receipt atomically with file+directory fsync. The test injects a failure before replacement and a lost acknowledgement after successful replacement. Retry reads the persisted outcome, never a second writer. A concurrent lock holder returns OWNER_BUSY.

## Minimum production refactor (future separate reviewed Draft)

| Existing entry point | Required change and invariant |
|---|---|
| `zenalgo.py:cycle/_admit/run` | Extract a single-owner admission routine with explicit trusted clock and supplied *current* BBO/decision, retaining native final_plan economics and ranked multi-symbol evaluation. On each tick first settle funding and run all current position management, including current quotes and closed M1 data, before recalculating live free margin/risk. Re-evaluate same snapshot/sequence and source revision, cooldown/used/just-closed status. Keep all financial thresholds. |
| `zenalgo_fast.py:observe/inspect_plan/preview` | Remains read-only: emits exact setup/decision receipt and raw BBO with original exchange+received clocks. Never promotes a cached proposal or writes a ledger. After a new entry, authoritative owner must immediately take it into management; worker cannot infer ownership from a stale parent. |
| `zenalgo_watch.cjs / zenalgo_bridge.py/.cjs / zenalgo_tape.cjs` | Keep one bounded direct feed and current receipt freshness, never repeat cached timestamp as a new observation. Transport to the owner (not independent writer) with monotonic per-symbol clocks, bounded queue/backpressure, source/revision/generation validation, distinguish funding-pending/replay from direct. No new exchange GET. |
| `persist.sh / paper.yml` | Replace the current observer sleep + isolated 120s owner invocation with a single long-lived authoritative owner loop and scheduler. Persist same-cycle closed/used ledger identities, state generation and idempotent event IDs alongside ledger. Keep current Git CAS/parent checks; serialize actual ledger updates against publication. Durable event acknowledgement must survive hosted-runner loss; never treat local preview/partial state as committed. Remote publication can be slower than check cadence and must be measured separately. Handoff drain old revision without admissions, preserve exact ledger and resume next owner. |

A single intent is tested here. Production must rank *all* fresh eligible intents contending for a slot via original deterministic owner ranking, not let socket arrival order decide. Account witness is an explicit fixture precondition because the real `advance` settlement/closed-bar and position-exit path cannot be replaced by stale unrealized marks. The fixture's local atomic file/lock demonstrates semantics only; it is not a distributed CAS, crash-resilient runner service, remote commit, order acknowledgement or restart implementation. Need separate engineering and independent audit for these before enabling a hosted flag.

## Why current hosted watcher cannot turn ON

- Existing `paper.yml` executes the sole ledger owner every ~120s; `zenalgo_observe.sh` / fast worker only observe in the gaps. An ordinary preview lacks the contemporaneous owner account and just-closed state, and can expire before the next actual owner.
- `persist.sh` publishes the whole snapshot with one parent CAS. A watcher opening into this state concurrently creates race/duplicate/rollback risk; a second owner is categorically forbidden.
- Frozen 28 actual snapshots had **0 armed plans / 0 price checks**, so no native intercycle execution sample. Direct position-observation gaps reached 67.801s across transition; code improvement or synthetic admission does not prove cadence or trading profitability.

**Live acceptance:** prospective owner/decision/commit receipts with exact SHA, immutable pre/post ledger, distinct fresh BBO timestamps, p50/p95/max actual owner check and decision-to-fill plus publication latency; independently test restart/rollover/handoff/429/race/closure, same active positions and old history, no duplicate event or risk violation. Begin only under separate owner GO. No flag or runtime integration is supplied by this research patch.
