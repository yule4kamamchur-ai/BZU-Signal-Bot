# RESEARCH 17 — exact immutable regressions (test-only, Draft)

This independent test branch changes no production Python/JS, runtime workflow,
admission, risk, exit, trade history, state or flags. No exchange API call.
The dedicated pull-request job has read-only repository access and fetches
only hard-coded immutable commit objects from this repository, then executes
the test from local Git objects. Source snapshots remain in Git; no raw
ledger, trade tape or private account data is copied to fixtures or logs.
Standard ZenAlgo verification remains unchanged.

## Pinned acceptance scope

- Base `3ba3992c30a78f50f454b471df32c8edd60d5a69`.
- PR83 candidate `64167111dd7e22b4749b68af6528ab1aec685f70`.
- PR88 candidate `739fd6dd7618dc5da382c1cf6d0183f3b50092f1`.
- Five exact historical LINK planned-reward drifts, widened to 23 actual
  drift witnesses across five symbols from seven immutable public+canonical
  cuts (10 SUI, 5 LINK, 4 APT, 2 ORDI, 2 NEAR). All 52 actual frozen closed
  trades must have invariant entry planned reward under the candidate
  projection, including a future quote perturbation; canonical net matches
  its formula and actual public history remains identical. Candidate OFF
  must reproduce base. Missing risk/reward input remains UNKNOWN (null);
  open projection remains unchanged.
- Four actual LOW_COUNT owner terminal vetoes (7/4/8/6 prints), two actual
  BTC terminal vetoes, original received/known/cutoff and minute-open versus
  minute-close identity, unique raw trade IDs, volume arithmetic and content
  digests, no proxy promotion. At exactly the original candidate IDs,
  candidate PR83 must report each terminal reason once; preserve owner
  authoritative counters, legitimate plan-check reasons and idempotency.
  Base replay must reproduce two wrongly labeled selected terminal vetoes
  plus four false nonselected terminal-gate labels.

## Explicit known gap, NOT acceptance

PR83's current pinned head still attaches `owner_evaluation_id` to some
nonterminal price/plan checks. A separate known-defect assertion detects
this issue and prints only its count. A green run therefore **does not**
mean this outstanding schema issue is fixed; it demonstrates the actual
terminal label improvement while isolating the unresolved ID semantics.
Do not use route-evaluation IDs as actual owner veto counts. Only a new
reviewed pinned candidate may revise this assertion.

This test executes only explicitly selected functions/constants from the
pinned source with an isolated namespace. The real `export`, `account`
and defensive `evaluate` entry points are exercised on immutable records;
no live/native trade owner, exchange requests, or config mutation.
Flags are set only within the offline test process, then restored.

To reproduce locally from this same repository, fetch the full SHA list
printed by `python3 -B research/core17/regression_nine.py --refs` using
read-only Git access, then run `python3 -B research/core17/regression_nine.py`.
The candidate code and immutable source are version pinned; do not silently
use moved heads, future state, or reconstructed source. No deployment or
merging is part of this test-only Draft.
