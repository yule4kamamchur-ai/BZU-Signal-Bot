# CORE 11.1 P0.2 — Delta-count calibration (research only)

Base PR62 `507ba7cfd9587cb4d175f30fb9e623ce6ae9df4a`. No changes to native data, flags, votes, admission, active PAPER or exchange request load. New independent calculation `delta_calibration.py` is not imported by trading code.

## Why the count threshold is not a measurement error bar

Given a single-source set of distinct observed aggressor prints with nonnegative amounts, exact matching of total traded volume to the closed candle and no source dispute, Delta = sum(buy) − sum(sell). A minute with one large buyer can have an exact Delta even though the sample says little about breadth, signal stability or prediction. The minimum ten prints **remains** the native participation/entry gate. The new module separates:

- Exact strict minute: current native validated status, exact volume and causal clocks.
- Exact thin minute: native LOW_COUNT with 1–9 prints, exact-volume single-source match, no conflict, observed by decision. This is positive evidence of thin recorded participation, not a claim every exchange ID was independently recovered.
- Exact balanced minute: native AMBIGUOUS, ≥10 prints and exact-volume receipt with zero/near-zero net directional evidence. A balanced measured minute need not destroy an exact cumulative *research* total; it is not a strict direction vote.
- Missing, unverified, partial, disputed, duplicate, stale/unclocked and inconsistent receipts remain separate; an empty print count is never interpreted as zero observed flow.
- 14 contiguous causal minute receipts give a measured aggregate without rescaling, overlap pooling, or extrapolation. Native strict chain, measured aggregate, and same-window pure candle-body proxy are reported separately. The direction bound covers numerical residual plus reconciliation tolerance. Confidence *components* include number of prints, strict/thin minutes, volume share of thin minutes, concentration in largest minute, normalized Delta and normalized volume error bound; these are not a probability of trade success. If any minute cannot be verified, aggregate is UNKNOWN, rather than 0 or a proxy masquerading as real Delta.

## New calculation on existing immutable raw-state witnesses

14 consecutive prior ordinary PAPER scans 31.12.2026 22:08:39–22:34:39 Kyiv, first `c33ec2ee`, last `72bc4b8c`, seven assets, 98 symbol×scan observations, all source revision `3eb89f2e`. Every raw native state blob rechecked against `research/mike_core101/market_manifest.txt`; use existing captures (no market API). This adds a new same-cutoff aggregate-versus-strict/proxy comparison; it does NOT recalculate or generalize to PR62's broader 240-scan count. Windows overlap and are not independent market opportunities.

| Asset | exact strict / thin M1 | native strict Δ14+nominal OI | measured Δ14 | pure OHLCV proxy sign agreement | median abs proxy error / volume |
|---|---:|---:|---:|---:|---:|
| SOL | 14 / 0 | 14/14 | 14/14 | 5/14 | 57.08% |
| LINK | 1 / 13 | 0/14 | 14/14 | 12/14 | 19.24% |
| LTC | 0 / 14 | 0/14 | 14/14 | 9/14 | 23.96% |
| APT | 0 / 14 | 0/14 | 14/14 | 7/14 | 66.43% |
| ORDI | 0 / 14 | 0/14 | 14/14 | 2/14 | 49.16% |
| SUI | 2 / 12 | 0/14 | 14/14 | 14/14 | 16.50% |
| NEAR | 9 / 5 | 0/14 | 14/14 | 10/14 | 31.88% |
| Total | 26 / 72 | **14/98** | **98/98** | **59/98** | — |

All 98 measured aggregates have signed volume outside the residual bound, all have ≥10 total observed prints across 14 minutes, and 84/98 add aggregate-only coverage. Strict exact as-of window agrees with native strict count (14/98); no trade eligibility change. Current M1 LOW_COUNT rows 72/98 are all exactly volume-matched; no verified missing read, partial REST, duplicate conflict or inconsistent clock observed in these *particular decision-time receipts*. This cannot establish raw trade ID completeness, distinguish server-side merged prints from separate executions, or prove the absence of all WS delivery gaps. Native nominal OI exists 98/98, but actual quote-to-quote raw IDs and timestamps cannot be reproduced here; independently verified exact aligned Delta+OI **0/98**, not 98. Existing PR57 alignment diagnostic is separate and untouched. No new evidence about profitability, strategy-quality improvement or future fills.

The candle proxy is a pure same-14-closed-bar body/range reconstruction, not the existing native hybrid/cumulative value. Its sign differs from measured aggregate 39/98; proxy error expressed as absolute signed-volume difference divided by corresponding closed volume (not percentage return). Never interpret this as a validated trading advantage or change the current native votes based on one cohort.

## Reproduce and test

```sh
python research/core111/delta_calibration.py /path/to/frozen/native-market-evidence research/mike_core101/market_manifest.txt
python -m unittest -v test_core111_delta_calibration.py
```

Exact results: `delta_calibration_results.json`. Eight named tests PASS, including adversarial causal clocks/late prints, conflict, missing/gap, thin exact and balanced proof, strict chain, prefix invariance, numeric residual and frozen result denominator. Independent №6 review required. No live runtime changes; HOLD any trading policy change. The native strict gate remains unchanged while broadened exact aggregate coverage can be examined prospectively against real outcomes and independent exact aligned OI, without raising exposure or claiming a probability from the confidence components.
