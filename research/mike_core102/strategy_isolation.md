# CORE10.2 №2 — independent strategy isolation acceptance (synthetic contracts)

Exact test base PR57 commit a8da0ab290e26c1f0f56d768497b71b02e800835, tree
7dbb1bc65301b749f7ef03ef7233722e9df91907. Test-only; no production file
changed, no market calls, no live orders, no state/history/flag activation.
The test forbids Market.get. Owner fixture replaces only network BBO
retrieval and clocks; actual route checks, reaction, flow_review, final_plan,
size and _admit run unchanged.

## Scope and exact checks

Minimal synthetic feature packets are *assumed upstream market evidence*;
these tests prove the native gate contract and separately the owner
transaction contract. They do **not** prove historical pattern emergence,
venue execution latency, predictive quality or profitability. A route
witness is selected from the actual native routes()/extra_routes() output;
its exact route/family and zone are used in a separate certified owner
fixture. No arbitrary production route is created.

| Strategy | Positive witnesses, LONG+SHORT | One-gate negative mutations |
|---|---:|---:|
| Five Elements TV / CV | 4 | 16 |
| Avenger Flow PBV | 2 | 12 |
| Sniper Entry PBV / CV | 4 | 20 |
| Breakout Expansion TV / CV | 4 | 16 |
| Starter PBV (channel OR trend) | 4 | 20 |
| Trend Rider PBV | 2 | 14 |
| Momentum Scalp CV | 2 | 18 |
| Swing Map PBV / CV | 4 | 28 |
| Orderflow PBV / CV | 4 | 28 |
| Market Regime PBV | 2 | 16 |
| **Total** | **32** | **188** |

The 16 branch/family/mode cases cover 12 static check() predicates groups,
3 dynamic family choices and Starter's two OR arms. Each mutation causes
exactly the named native missing predicate in the trace and removes the
target branch. Added boundary checks: ADX strong/rising and opposite DI;
Momentum exact ±53 extreme and epsilon inside, directional cross,
money zero, unavailable/opposite RSI/Mars/Q; Swing CV DI alignment does not
require ADX strength/rising. Fixed FVG known_at formation witness supplies
a zone only after a genuine later closed-bar reaction for the Momentum
gate; pre-formation candle cannot serve as retest.

### Legitimate co-trigger and isolation

Swing Map CV requires reversal, pressure, divergence, quiet slope, plus
swing zone, DI and counter-trend. The first four also exactly satisfy
Five Elements CV, hence **Swing CV's minimal witness legitimately produces
two route tuples** for both sides. Removing only swing/DI/counter preserves
Five CV; removing shared reversal/pressure/divergence/slope removes both.
This is a proven predicate subset, not evidence of two independent market
paths. The same-symbol owner accepts one valid plan and leaves the other
scenario unexecuted; repeated owner invocation preserves the one position.

Other 30 positive branch/side witnesses return only the intended route; no
unrelated route synthesized by any of the negative gate mutations besides
the declared co-trigger survivor. All 35 module identities × 2 sides × 10
systems route-support dependencies checked, including unavailable module
removal. No undeclared indicator vote affects any route support score.
This does not make correlated indicators independent predictors; prior
family grouping remains diagnostic.

### Shared safeguards and native owner

- **32/32 family-correct owner witness** transactions at exact common score
  threshold 50 and gap 8 admit a correctly sized synthetic PAPER position;
  **64/64** rejects with FLOW_READINESS at score 49/gap8 or score50/gap7.
  Distinguishes the legitimate final global gate from route recognition:
  upstream detector choice is not blindly executable.
- 20 distinct strategy/side fixtures each reject stale BBO, future-received
  BBO and zero free margin (60 explicit final_plan refusal checks).
- A mixed three-symbol competition (Trend Rider95, Swing Map80,
  Starter60) opens first two, low rank SLOTS; two-slot and portfolio cap
  preserved. A distinct high-risk Avenger holding blocks an otherwise
  valid opposite-side Trend Rider proposal under RISK_CAP, both directions.
  No cancellation, reallocation, netting of risk or forced third position.
- Native Sniper Entry PBV cumulative FLOW_DETECTOR conflict rejects only
  Sniper while an already-generated valid Starter PBV alternative enters
  with its own certified sequence, both directions. No other route is
  synthesized or given transferred proof. Single owner retained.

### Known availability boundary

Base Momentum reads Waves numeric metrics directly instead of the
module availability flag. An unavailable Waves module with stale numeric
values can still pass at the feature-stage gate, and malformed metrics
can cause a TypeError while checking extra routes. This is an edge
fixture concern, not evidence of a live trade defect: valid native suite
normally constructs Waves metrics together. Not entrenched as an expected
positive assertion in this acceptance suite. Flagged to the strategy
owner, who separately prepared an opt-in availability guard. This task
does not edit production code or activate that flag.

## Verification

    PYTHONDONTWRITEBYTECODE=1 python -m unittest test_core102_strategy_isolation -v

10/10 targeted tests PASS at exact base. No new market GET. No claims about
the quality of synthetic fills. The full integrated suite and independent
auditor must validate the final combined tree.

**GO for test-only Draft acceptance evidence. No GO for activating new
trade logic, removing common protections, or claiming ten profitable
strategies from these fixtures.**
