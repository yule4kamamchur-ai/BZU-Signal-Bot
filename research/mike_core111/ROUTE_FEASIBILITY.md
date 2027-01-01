# CORE11.1 P1: Momentum Scalp and Sniper Entry raw detector feasibility

**HOLD behavior changes.** Exact detector counter differences between immutable pre-window state `4cf5d4c63b2a547a185edb973be2337633839505` (00:14:55 Kyiv 01.01) and end state `0de0fc8ac15da8fd9a605ed551b787b251520e86` (08:14:55). Both code revision `3eb89f2e...`; detector latest per symbol advanced, no change in unavailable count, 1680 checks each direction for each strategy. Counts below overlap and are not historical fill rates; archived counters contain totals and sole failures, not all exact multi-predicate joint combinations (UNKNOWN). Raw counters retained in `route_feasibility_evidence.json`.

## Sniper Entry -- no session window, not a silent detector

- All 3360 route-side checks failed `sniper`: LONG CV1321/PBV359; SHORT CV1145/PBV535.
- Of those, `sniper` was the *only* missing predicate in 127 (LONG CV2/PBV52, SHORT CV2/PBV71); not evidence of viable trade if removed.
- This frozen cohort begins 00:16:55 and ends 08:14:55 Kyiv. Native `triggers` checks hits only within current EU/US session levels. Winter Europe/London 08:00 = 10:00 Kyiv; America/New_York 09:00 = 16:00 Kyiv. The ASIA session does not authorize Sniper. Therefore the entire cohort precedes Sniper’s first eligible session; 0 is expected. User's 24/7 PAPER does not remove strategy-specific market context restrictions. Legacy mixed-version cumulative counters separately record 66 prior raw passes per direction, proving the detector was not permanently dormant. A complete independent trading-hours study is needed before proposing another session.

## Momentum Scalp -- tight conjunction, not an impossible conjunction

| Missing own predicate | LONG | SHORT | Total /3360 |
|---|---:|---:|---:|
| Waves cross | 1578 | 1575 | 3153 (93.84%) |
| Recent extreme | 1550 | 1562 | 3112 (92.62%) |
| Reverse zone | 1335 | 1474 | 2809 (83.60%) |
| Q | 969 | 711 | 1680 |
| Money | 930 | 750 | 1680 |
| Mars | 906 | 774 | 1680 |
| RSI | 885 | 795 | 1680 |
| Slope | 584 | 823 | 1407 |
| Pressure | 571 | 476 | 1047 |

Only three sole-failure observations (extreme: 2 LONG, 1 SHORT) in entire window. Every other refusal includes at least two missing predicates, so simply removing cross would recover **zero** raw route passes on these counts. Removing extreme could recover at most three raw candidates, before geometry/economics/risk; do not interpret as admissions or P&L. Mixed-version cumulative route counter reached 13,880 checks per side with zero raw Momentum passes; plausible calibration concern but no validated edge. A conjunction of favorable flow and reversal after a Wave extreme is not mathematically contradictory just because rare in this cohort.

`test_core111_route_feasibility.py` computes actual native `compute()` from deterministic coherent OHLCV paths (fixed seed 111, synthetic witness indices 260/2226); actual `pressure`, profile, value zones, `sessions`, `triggers` and `extra_routes`, no mock indicator votes or mock zones. Both directions achieve Sniper PBV at native M Boxer during eligible EU/US session and Momentum CV at native Swing VAH (LONG) / Swing VAL (SHORT) with actual Waves cross/extreme, Mars, RSI, Q, money and reaction all true. Higher-level trend/tilt and portfolio controls are fixed fixture inputs; this proves own-detector mathematical reachability, not market frequency, actual full scanner admission, calibration or edge. Only synthetic feasibility, no market calls, no thresholds changed. Test passes 1/1 with four directional/route subtests.
