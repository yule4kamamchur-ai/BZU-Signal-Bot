# CORE10.1 — Setup Memory, strategy journal and dormant-family invalidation

**Base:** exact Draft PR56 head `198f1d863521f8be855269e6cdfd3ca7fd69f36a` (not activated). Native runtime checked independently at active main `3eb89f2e0954e7eb163ae27aed4096df79e953e8`. No main/runtime/ledger writes, new exchange calls or financial parameter changes. Research-only results plus opt-in candidate fix.

## Fresh native evidence

13/13 immutable `zenalgo-state` snapshots, 22:10–22:34 Kyiv (31.12.2026), from `7988c7df0d01b001dff6c8ba765e35d94b625cbe` through `72bc4b8cfb4101dcf8d1c3fbb23f23e8b3f8d764`, consecutive branch commits after CORE10 bound `c33ec2ee4a4ec26626b40ca486ae906c988564ec`. Source: each frozen `zenalgo_state.json` (native rows/scenarios, not public projected status). 0 missing. All active revision `3eb89f2e`. 36 historical closes, LTC active at last anchor. Scenario counts are repeated observations, not independent trades.

| Scope | Scenario observations | Unique setup IDs | Native route witness | Economic plan | Sequence-confirmed | Armed |
|---|---:|---:|---:|---:|---:|---:|
| All |338|90|10|6|0|0|
| Five Elements |29|10|1|0|0|0|
| Momentum Scalp |22|4|0|0|0|0|
| Others |287|76|9|6|0|0|

Overlapping review blocks: SEQUENCE 338, ROUTE 338, PLAN 332, OI 320, TAPE 303, READINESS 105. Marks: touch 120, reaction 75, flow 13, OI 6; none all four. Current strict directional M1 and current aligned OI jointly only 5/338 (all no reaction, no chosen native branch or plan). One NEAR SHORT Swing CV lacked reverse/swing/div. Four SOL LONG CV observations at commit `ed5316dd5882ebedbffe582fd73341d09bcf653b` (22:16 Kyiv) had strict directional flow + aligned OI but old native pressure absent and readiness 35 vs 43; none showed route confirmation. No causal evidence that bypassing pressure or 50/8 would improve realized results. No relaxation of Five Elements/Momentum native predicates; HOLD remains.

Dormant scenario measured five observations of exactly one identity: `LTC_USDT/Orderflow/PBV/-1/1798746883.0043836/39.9147` (22:16, 22:18, 22:20, 22:22, 22:24). Current detector reported CV only. Old `last_bar` stayed 1798747980, 0 marks, and watch disabled. All current quotes quality OK, price 39.76–39.83 vs unchanged SHORT invalidation 39.9614375; **0/5 breaches**. Thus dormant state occurs in native operation but no live old-proof misadmission proved in this window. No claim that fix will increase frequency or profitability.

## Reproducible causal defect and patch

`zenalgo_v3.observe` visits only emitted branch families. Dynamic detectors emit either PBV or CV (and Breakout TV/CV), so the dormant sibling misses `advance_setup` invalidation at an observed structure breach. If family returns before TTL while price recovers, old touch/reaction/flow/oi chain can be certified by `final_plan` despite a fresh observed breach during dormancy. OFF fixture: old valid PBV sequence, CV-only current quote crosses invalidation, PBV returns with price restored and no new touch. Existing `sequence` and `final_plan` falsely attach original setup ID. Both LONG/SHORT.

`MOON_DORMANT_SETUP_INVALIDATION=1` opt-in: after current context/data quality valid, derive current emitted identities and retire only unvisited siblings whose observed current `d.price` crosses or equals the existing invalidation threshold. Exact same observed-price predicate as active `advance_setup`; no candle/gap inference, no stale quote retirement, no change to valid dormant TTL/setup ID, active family advancement, current native route, economics, venue calls, rank or admission. On return valid current native candidate can still pass all old native checks, but old invalidated sequence is absent; no premature fast setup certification. Rollback flag unset/0.

## Verification

Original red: 2 mirrored failure cases, both expected stale identity retirement absent. Candidate targeted suite **46/46 PASS**, including four new tests: observe → sequence → actual final_plan both directions; no stale/in-range quote invalidation; exact-edge `<=0` both directions; unset/0 and ON fixture checks. Separate true baseline module vs patched OFF replay, 2 complete cycles ×7 symbols: exact equality of `rows`, `positions`, `closed`, `used`, `detectors`, `funnel_v3`, `stats`, `scenarios`, `scenario_log`; ON 7/7 fixture cycle. No production activation or prospective outcome. Independent final audit and CI required before integration.

Files `zenalgo_v3.py` and `test_core101_dormant_setup.py` only. SHA256 source `77f4b0fa67dacc0d94dec6d747286c3ea74b7a72c3359b67fb601a52457b9bc3`; tests `efd6ebea03482ec302500c2a29b764edf306987d39bb74d0e97c6196c9042b98`.
