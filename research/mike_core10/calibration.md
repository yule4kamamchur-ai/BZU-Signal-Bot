# CORE 10 / №2 calibration, 31 Dec 2026

Baseline `3eb89f2e0954e7eb163ae27aed4096df79e953e8`. This is not a vendor
ZenAlgo reproduction and is not authorization to change strategy votes, gates,
risk, or PAPER. Earlier CORE9 audit of the 21 partially implemented models
remains 13 PARTIAL / 8 APPROXIMATION / 0 vendor originals VERIFIED. The one new
conventional reference receipt is limited to RSI/DMI/ADX and EMA100; it does
not reclassify those 21 models. No additional exchange GETs.

## Reproduced causal and numerical differences

1. Baseline optional `q_ema100` checked order across all input bars *before*
   selecting closed rows. A 120-bar closed prefix at decision cutoff 36000
   gives AVAILABLE. Appending three later ineligible M5 rows
   (indices 124, 122, 122) changes the baseline verdict to INVALID_ORDER.
   Reproduced directly using baseline source from git; the patched prefix and
   extended input are both AVAILABLE and entire receipts are equal. Eligible
   duplicate/unsorted bars still reject. This fixes only optional diagnostics.
2. Conventional SMA-seeded Wilder math is numerically distinct from native
   recursive zero-seeded calculations. With n=3 and closes
   [100,102,101,104,103,106,105], high/low=close±1, first warmed RSI=83.333333
   vs native 85.365854; at 6 candles first standard ADX=54.970760 vs native
   46.847657. These are numeric differences, not evidence one is a better
   trading signal. Flat-market convention is RSI=50 and DMI/ADX=0.
3. Real period boundaries: RSI/DMI14 require 15 closed candles, ADX14 requires
   28, RSI14→SMA-seeded EMA100 requires 114 (115 for a crossing). Unwarmed,
   missing, stale, invalid or discontinuous data never become directional
   observations. Reference uses only latest contiguous, fully closed suffix.

## Native MEXC snapshot check

Read-only immutable `zenalgo-state` commit
`c33ec2ee4a4ec26626b40ca486ae906c988564ec`, `zenalgo_state.json`,
native revision exact baseline above, updated epoch 1798747719.
7/7 symbols, M5 public visual tail 96 closed bars per symbol, common final
close 1798747500. The state does not expose 114 contiguous M5 bars in this
tail, so reference EMA100 is UNKNOWN for every archived symbol. No attempt
to reconstruct missing warmup or compare unlike full-vs-truncated Q values.

| Symbol | RSI local native recurrence on same suffix | RSI reference | ADX local recurrence on same suffix | ADX reference |
|---|---:|---:|---:|---:|
| SOL | 52.84569 | 52.89557 | 26.21238 | 25.59131 |
| LINK | 48.46788 | 48.48917 | 26.09302 | 25.82258 |
| LTC | 39.53741 | 39.55645 | 28.14092 | 27.90085 |
| APT | 54.67927 | 54.69961 | 19.18498 | 18.98837 |
| ORDI | 44.25477 | 44.27536 | 17.61478 | 17.29539 |
| SUI | 55.07982 | 55.10528 | 16.35741 | 16.16236 |
| NEAR | 31.05982 | 31.08945 | 25.16386 | 24.88932 |

Median/max absolute same-suffix difference RSI 0.021295 / 0.049881,
ADX 0.270440 / 0.621070; DMI direction agrees 7/7 (including native
full published direction), and ADX strong threshold 15 agrees 7/7.
No evidence of a material directional admission change on this one snapshot.
Native full-window versus reference-tail difference is confounded by start
date and must not be called a seed-only effect. This is a narrow measurement,
not out-of-sample profitability or vendor formula parity.

Reproduce from the immutable state downloaded as JSON to a local path; no
exchange API, no state writes:
```python
import json
from zenalgo_delta import Bar
from zenalgo_indicator_diagnostics import reference_wilder
from zenalgo_suite import rsi, adx
d = json.load(open("zenalgo_state.json"))
assert d["revision_sha"] == "3eb89f2e0954e7eb163ae27aed4096df79e953e8"
for symbol, row in d["rows"].items():
    bars = [Bar(*x, 0) for x in row["suite"]["visual"]["tail"]["M5"]]
    ref = reference_wilder(bars, d["updated"])
    print(symbol, rsi([x.c for x in bars],14)[-1], ref["rsi"],
          adx(bars,14)[0][-1], ref["adx"], ref["q_ema100"])
```

## Integration and acceptance

New independent `MOON_INDICATOR_REFERENCE_DIAGNOSTICS=1` opt-in, absent/OFF
by default. One bounded receipt under
`suite.modules["Advanced RSI"].metrics.research_v4_reference`, not a score
or gate; no native curve or route change. Existing optional warmup flag
independent. Both flags can be OFF by omission. Exact fixture `cycle`
with reference ON/OFF: 7/7 rows native modules, engine, candidate lists,
status/reason identical after removing exactly one new telemetry field;
positions and closed ledgers identical. 288 fixture M5 candles enable every
reference value. No live activation or vendor verification implied.

Targeted tests 10/10 (4 new, 6 prior CORE9B); exact first-seed fixture,
closed timestamp boundaries, gaps/stale/invalid input, future-prefix
invariance and no native vote mutation. Full suite separately run by
integration/audit. GO only for optional non-gating diagnostics in Draft;
NO-GO for changing native RSI, ADX, Q, route weights or risk on current
evidence. No claims of ZenAlgo equivalence.
