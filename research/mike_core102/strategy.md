# CORE10.2 — independence of the ten native routes

**Candidate base:** Draft PR57 `a8da0ab290e26c1f0f56d768497b71b02e800835`, unactivated. Live revision remained `3eb89f2e0954e7eb163ae27aed4096df79e953e8`. Work isolated, no new exchange requests, no changes to PAPER, risk, exits, ticker universe or protected common gates.

## Fresh immutable native evidence (not repeated CORE10 cohort)

30/30 consecutive `zenalgo-state` commits after previous bound `72bc4b8cfb4101dcf8d1c3fbb23f23e8b3f8d764`, from `76f80b56549c4ccbbfeebc9b04250a48f81d4f2a` to `9d9f08f79df9925486af98fe2c8e485679216d35`, 31.12.2026 **22:36–23:34 Kyiv**. Each frozen `multi_scanner_state.json`, 0 missing, 210 symbol snapshots × two directions and 5,040 branch traces. The following counts are observation-level, not independent market events/trades. Each trace `missing=[]` iff exact native `(route,family,side)` in choices: **0/5,040 mismatches**. Geometry matched its own route/family/side candidate. Independent economic eligibility and common direction competence follow `zenalgo_v3.count_funnel`: current good data, own route geometry/economics without reject, own direction's allowed regime and no veto; add shared score >=50 and gap>=8 for common comparison. This is candidate-stage counterfactual only, not fully funded/admitted trade.

| Route | Branch checks L/S | Native detector passes L/S | Geometry L/S | Economic independent L/S | Common 50/8 L/S | Own final BBO reviews | Fills | Dominant route-specific missing predicates (overlap) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Five Elements |420/420|5/0|2/0|0/0|0/0|0|0|breakout 415, vector 388, div 371, reverse 341|
| Avenger Flow |210/210|0/19|0/12|0/7|0/7|10|0|trend 323, value 270, stack 210, pull 157|
| Sniper Entry |210/210|0/0|0/0|0/0|0/0|0|0|sniper 406, detector 363, bias 292, slope 180|
| Breakout Expansion |210/210|0/0|0/0|0/0|0/0|0|0|release 419, wave 239, slope 180, pressure 133|
| Starter |210/210|0/0|0/0|0/0|0/0|0|0|level 394, ADX 364, channel 210, pressure 133|
| Trend Rider |210/210|0/1|0/1|0/1|0/1|1|0|ADX 364, trend 323, Haze 287, value 270|
| Momentum Scalp |210/210|0/0|0/0|0/0|0/0|0|0|extreme 402, cross 383, reverse 341, money 210|
| Swing Map |420/420|2/1|2/1|0/1|0/1|1|0|swing 560, div 371, ADX 364, reverse 341|
| Orderflow |210/210|0/2|0/2|0/1|0/1|2|0|flow_zone 369, OI 293, heavy 231, ultimate 210|
| Market Regime |210/210|0/0|0/0|0/0|0/0|0|0|regime 360, trend 323, value 270, coin 210|
| **Total** |2520/2520|7/23|4/16|0/10|0/10|14|0| |

All **10/10** independent economic candidates also pass common 50/8; none lost to this gate. All nine actually reviewed among that cohort had exact route-specific owner denials: SIZE 7, ZONE_SIDE 1, DISTANCE 1; tenth was occupied LTC (already IN_TRADE). At `b95bf160a0515117e85e996c1615541a251b53f1`, LINK final row ZONE_SIDE does not erase earlier Avenger and Trend Rider own SIZE denials; Swing Map own review ZONE_SIDE. Shared risk, symbol occupancy, quote freshness, side and ranking intentionally apply after individual predicates. No proof of alternate profitable fills after removing any common gate. 7 LONG detector passes, 4 LONG geometries, 0 LONG economics; 23 SHORT passes, 16 SHORT geometries, 10 economics. No fresh route fills. No performance inference. Genuine route-specific tests are separate from portfolio rules, so independent algorithms do not imply independent positions/risks. Source correlation (relative and RSI families) remains separately disclosed, not proof of an edge. **HOLD all existing filters, ranking and strategy selection.**

## Reproduced cross-route robustness defect

`zenalgo_suite.extra_routes` originally computes Momentum's Waves cross/extreme and money using raw `metrics` irrespective of the module `available` status. An unavailable Waves module retaining finite stale fields can falsely confirm Momentum. Empty/malformed Waves metrics raise `TypeError`/`AttributeError` and abort the shared extra-route function rather than deny only affected Momentum predicates. Numeric huge int can overflow `isfinite`; malformed/absent Waves can also poison Momentum support analysis. This is a deterministic defensive bug, but **0/210 live Waves unavailable, 0/210 malformed cross/low/high/money fields** in the fresh cohort. Ordinary full native `compute()` asserts the complete indicator catalogue. No demonstrated live trading impact.

Proposed OFF flag `MOON_ROUTE_WAVES_AVAILABILITY=1`: only Momentum's own Waves three existing predicates require available `True`, proper finite numeric fields (explicitly reject bool and overflow), without changing side/extreme thresholds, route geometry, rankings on valid input or other nine routes. Absent/non-mapping/malformed Waves input also removes only its own invalid support vote; no synthetic substitute. Other routes' choices, traces and scores unchanged. No new blocker labels, API calls or owner/ledger behavior changes. Rollback unset/0.

## Verification

Original synthetic red: 6 failures and 14 errors in first regression suite (both LONG/SHORT). Expanded suite under final candidate: **35/35 targeted PASS** (5 new test methods), all ten legal synthetic route families present; invalid Waves affects only Momentum and all other route traces/choices/support unchanged. Tests include unavailable stale, missing/malformed/non-mapping module and metric fields, absent module, bool/nonfinite/string/overflow huge integer. Exact original module, candidate flag OFF and flag ON with ordinary valid inputs run over 2 complete fixture cycles ×7 assets: `rows`, `positions`, `closed`, `used`, `detectors`, `funnel_v3`, `stats`, `scenarios`, `scenario_log` all equal. No live execution result. Independent review and CI required before any separate owner-authorized activation.

Files `zenalgo_suite.py` SHA256 `351f0db4e44f4d0a11c319636bb665b829972d356873f1a4a63a42c4a9004593`, `test_core102_route_waves.py` SHA256 `ec8f00dbedba989ccaf8f619c9be4aae010e65977545b46c4936f83e10e6768e`.
