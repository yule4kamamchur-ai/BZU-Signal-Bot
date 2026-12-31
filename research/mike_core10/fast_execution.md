# CORE10 — fast observation, Setup Memory, bounded engineering

**Frozen evidence:** BZU-Signal-Bot main `3eb89f2e0954e7eb163ae27aed4096df79e953e8`; immutable public PAPER ledger `b65a748713ad1f699fe2968324abc3fdd6bfd043 .. c33ec2ee4a4ec26626b40ca486ae906c988564ec` inclusive. All 28 state revisions have this final source SHA. First state's watch covers the transition from the previous source revision, whose trading code is identical to the UI-only final revision. Data from the public Git ledger, no exchange calls, no production mutation. Timestamps Kyiv (UTC+02).

| Item | Evidence |
|---|---:|
| Native cycles 21:14:39–22:08:39 | 28, each cycle interval 120 s |
| Full scan p50 / p95 / max | 7.648 / 11.534 / 11.548 s |
| Direct worker gap maximum | 67.801 s, initial transition |
| Direct gap at 22:02 snapshot | 50.770 s |
| Legacy fresh-book coverage | 338 missing / 1,416 surveys (23.87%); book submitted ≠ worker ACK |
| Buffered vs direct maximum gap | buffered lower in 23/28 snapshots |
| Scenario observations / unique setup IDs | 681 / 150 |
| Armed scenarios / price-check observations | 0 / 0; no direct entry-cadence sample |
| Confirmation-complete scenarios | 2, both still blocked by ROUTE/PLAN/READINESS |

Per scenario-observation guards are not mutually exclusive: ROUTE 681, SEQUENCE 679, PLAN 669, OI 662, TAPE 638, READINESS 44. In the last snapshot the two confirmation-complete cases are SOL Momentum Scalp LONG and Orderflow LONG; neither was a native route+plan+readiness finalist. The actual LTC admission at 22:06:39 snapshot `7590661c` used the ordinary owner: queue 4503 ms, refresh 733.08 ms, decision-to-fill 5237 ms. No fast-entry proof.

## Proven technical defects and bounded fixes

1. `zenalgo_data.load_watch` preserved generic `lastVerified` only after missing observer file. `zenalgo_watch.cjs` direct/observed trackers could not bridge that interruption even when the last independent, same-position clocks existed in the last persisted snapshot, thus underreporting the gap. The optional fix retains **only** identity-bound direct and observed clocks (not quotes/events/trades), validates non-future times, never substitutes generic/buffered or funding-pending time for a direct check, and chooses the latest valid receipt. It adds separate direct worker ACK coverage requiring a fresh, distinct acknowledgement; existing legacy coverage continues reporting submitted BBOs. Terminal proposals, pending funding, and absence of a new ACK are not represented as completed direct protection.
2. The bounded scan bridge `zenalgo_bridge.cjs` captured BBO only from its separate socket even when the already-running `.book` collector possessed a fresh BBO. Candidate reuses that **existing** atomic file during the scan: original exchange+arrival timestamps, exact symbol/known WS source, 500-ms freshness, valid positive bid/ask, one shared monotonic dedup gate and the existing Python capture/revalidation. No new socket, subscription, GET, order or independent ledger writer, no change of risk. A malformed/stale cache cannot block the direct WS. Full-screen live effect remains UNKNOWN until prospective measurements after separate owner approval.

### Flags (both default OFF or absent)
- `MOON_FAST_CONTINUITY_ENABLED=1` only enables truthful diagnostic aggregation and durable clocks.
- `MOON_BRIDGE_HOT_BOOK_ENABLED=1` only enables existing hot-BBO reuse by the read-only bridge. It can change which valid protection witnesses are observed; therefore it is independently reversible and must remain OFF until audit/owner GO.
- Rollback: set either to 0 / remove it. The current hosted workflow does not export these candidate variables; any future hosted activation needs separate reviewed env wiring. No workflow or live flags are modified in this patch.

## Acceptance and limitations

Regular scan admission, ledger, positions, risk, geometry and all existing controls unchanged. Watcher stays read-only; no actual intercycle entry claim. Fast preview currently checks frozen confirmed native route, current BBO, economics and exact setup, then emits a **proposal only**. Simply converting the proposal to a fill would bypass the single-owner transaction, settlement/rollover and causal updated account constraints. Do not enable it to write the ledger. A separately reviewed architecture must run a single owner synchronously with fresh candidate receipts and atomic persistence before claiming actual 2–3 s execution. A currently absent armed cohort cannot establish or refute the efficacy of Setup Memory; the existing guard reasons are preserved. No new hard filter or bypass is supported by this cohort.

Pre-change regression failed for lost/sanitized independent clocks; after fix Python continuity + restart + bridge tests PASS and full offline Python suite 243/243 PASS; Node `test_watch.cjs` including added direct gap/ACK/cache guards PASS. Live 2–3 s criterion remains FAIL/INSUFFICIENT; no profitability claim.
