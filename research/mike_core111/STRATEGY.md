# CORE11.1 Strategy P0.3: proof before behavior change

**Status: GO Draft/OFF causal Order Block receipt only. HOLD further admission changes.** No trade, risk, threshold, source, funding, cash credit, or active state changes. No additional market API calls. `zenalgo_suite.py` new `MOON_CAUSAL_BLOCK_REACTION=1` is disabled by default and independently reversible without touching any other switch.

## Actual causal defect and fix

`impulse_blocks()` identifies an M5 block only when the impulse candle `b` closes beyond the earlier opposing candle `a`. The legacy zone carried `start` (a.t) and `end` (moving chart endpoint), **not** the first available time. `zones()` passed the block through and native `reaction()` allowed a last/penultimate M1 touch before that block was known. With the proposed flag, preserve all zone fields, price, boundaries, invalidation and chart extension and append immutable `known_at=b.t+300`. Native `reaction()` already consumes this field and excludes pre-formation candles, just as in the separately controlled causal FVG patch. A subsequent legitimate touch qualifies unchanged. No blanket requirement for the stricter Setup Memory sequence and no changed numerical threshold. Both sides, before/after, prefix availability, moving endpoint, invalidated block and the actual `triggers`→`extra_routes` Orderflow branch regression tested. This is preventive: two actual historic OB fills both had M1 reaction bars **after** formation and both remain valid under this receipt (SUI Starter +0.0405; NEAR Orderflow −2.136 USDT). No claim to repair the two losing Avenger trades or predict profitability.

## Why the two Avenger SHORTs passed

PR62 `research/core11/observations.json` exact entry snapshots were retrieved, not inferred from later closes:

| Asset | Entry snapshot | Native zone | Last two closed M1 | Native radius | Exact touch | Native reaction | Sequence |
|---|---|---|---|---:|---|---|---|
| LTC | `7590661c8386b0cc91d62fcabec04c2f2f1a1ed2` | M15 VAL 39.8125 | a 39.80–39.84; b 39.79–39.81, bearish close | 0.05067857 | a | yes | NO_TOUCH |
| ORDI | `1c88e0f77098fdb0043c791d834fe00488484f89` | W VWAP 2.1831712453 | a 2.184–2.187; b 2.184–2.186, bearish body | 0.003535714 | neither (low 2.184) | yes, tolerance only | NO_TOUCH |

Both native Avenger PBV traces have `missing=[]` for its independent trend, stack, value, pullback, pressure and shift predicates. The native tolerance is 0.55 * M5 ATR (not displayed H1 ATR). Both scenarios were created after these closed bars, so neither could legally have a post-creation M1 memory touch. This is why `NO_TOUCH` and native reaction can coexist; it is not in itself a bypass or a false label. The optional native sequence proof is attached only if complete; identical account owner final checks still use actual book, economic/risk/slot filters. The fast owner requires a ready confirmed sequence and fresh source proof; it cannot automatically admit these two records. Neither a generic sequence gate nor a blanket exact-touch mandate is supported by the following mixed-version associations. In particular ORDI is a tolerance-only case, not proof of a strategy-independent causal fault; research a frozen route-specific exact-touch variant on a holdout before changing it.

## Descriptive actual-ledger associations (not an A/B)

Read immutable ledger `51be3ea52fb267394ba4caac716cc67836ce0624` at 08:48:55 Kyiv, 38 terminal trades. Actual P&L −35.142913 USDT, WR 26.32%, PF 0.44336, n=38, 10 positive/28 negative; cash credit excluded by using actual closed trade net. Prior revisions differ: two current attributable losses `3eb89f2...` net −4.2330, MFE mean0.85955/MAE−2.12185, no new attributed PR61 closures at cutoff. `strategy.py` partitions *by exact entry revision* including UNKNOWN (2) in addition to a clearly descriptive all-version tally. No pooled estimate of a single strategy's efficacy.

| Hypothesis tag (true cases only) | n | W/L | Net USDT | PF | Existing winners / +net lost if deleted |
|---|---:|---:|---:|---:|---:|
| H1 SHORT vs BTC UP | 13 | 1/12 | −25.542 | .00209 | 1 / .054 |
| H2 SHORT in SQUEEZE | 10 | 1/9 | −19.450 | .00539 | 1 / .105 |
| H4 proxy basis (not strict Δ14+OI) | 22 | 4/18 | −28.189 | .3003 | 4 / 12.098 |
| H5 OI_MISSING or OI_UNCONFIRMED | 19 | 2/17 | −38.283 | .00637 | 2 / .245 |
| H6 NO_TOUCH memory | 21 | 5/16 | −23.201 | .3461 | 5 / 12.282 |
| H7 closed-bar→fill >=60s (descriptive bucket; 33 missing) | 1 | 0/1 | −2.139 | 0 | 0 |
| H8 EXHAUSTION label (not independent exhaustion adjudication) | 2 | 0/2 | −4.935 | 0 | 0 |

H3 native no-reaction: neither of the two tested losses lacks tolerance reaction; exact touch missing on ORDI. Full historical native reaction receipts unknown. H9 SHORT above support / H10 LONG below resistance lack verified structural/maturity proof; UNKNOWN. All hypothesis sets overlap. H1/H2 observed signs suggest a prospective study only. Five Avenger SHORT with explicit NO_TOUCH all lost (−10.418), but 3 older Avenger SHORT lacking known sequence tags include 2 winners (+3.224 gross positive), so do not count missing as absent. 26 recorded `ready=false` confirmations include five winners +12.282; 2 recorded `ready=true` confirmations both lost. Actual basis groups: NATIVE 30 (6W/24L, −41.815), NATIVE_SEQUENCE one loss −2.218, UNKNOWN 7 (4W/3L, +8.890); FAST OWNER no native production receipt. Do not use these observational strata as substitute for a frozen independently validated strategy. Skipping a trade changes slot availability, funding, future fills; counterfactual net/WR/PF/EV UNKNOWN.

## NEW NO_STRUCTURE after PR61

The latest recent execution audit included 8 distinct route observations at three exact scans, distinct from the old PR62 total 23. Frozen refs+raw full closed M15 display tails, which equal source count and end timestamp, are recorded in evidence:

- `700760360ad8e104ee02b79154824dfb4ea41187` NEAR LONG three routes.
- `25960cace4615ff295a83c4e553ed85f28e80daf` NEAR LONG three routes.
- `fdb57d2739fea0e9570dd329239e3389c2e943dc` ORDI LONG two routes.

All 8/8 reproduce `ZONE_OUTSIDE_IMPULSE` with actual wick pivots (`PIVOT=3`, closed M15 only). Re-evaluate every chronological X/A pair rather than nearest prior X; **0/8** contain the B zone. Even the broader historical anchor sensitivity cannot form native geometry on these records. No proven false rejection, no change to SL/TP/ATR/pivot threshold. This is a geometry proof only, not fill or P&L test. Prior PR62 23 unchanged aggregate (14 unique groups, forward executable quote unavailable). No fabricated counterfactual P&L.

## Reproduce and boundaries

`python -m research.mike_core111.strategy` emits exact partition metrics and per-event proof; `python -m unittest -v test_core111_causal_ob test_core111_strategy_replay test_core10_fvg_reaction test_core102_strategy_isolation`. Compact `strategy_evidence.json` is a frozen projection of linked immutable Git objects rather than raw market archive; compare those exact refs to audit extraction. M15 wick tails are full only where exact row metadata agrees. Entry OB M5 volume is not archived; stored native OB is source witness and timestamp-only replay, not full historical detector re-run. New flag remains OFF, runtime unchanged; independent held-out data needed before activation.
