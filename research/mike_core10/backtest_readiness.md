# CORE10 №2/#11: native ten-strategy replay readiness

**Verdict: INSUFFICIENT_DATA** for independent native historical execution
backtests, not a zero-performance result. No new exchange GET, no activation,
no change to active PAPER, assets, fees, risk or execution logic. This audit
adds post-CORE9B evidence and an executable necessary eligibility gate;
previous CORE9 metric/ablation files remain unchanged.

## Exact frozen evidence

- Code `3eb89f2e0954e7eb163ae27aed4096df79e953e8`.
- 28 same-code immutable native PAPER state blobs from
  `b65a748713ad1f699fe2968324abc3fdd6bfd043` through
  `c33ec2ee4a4ec26626b40ca486ae906c988564ec`, 31.12.2026 **21:14:39–22:08:39
  Kyiv** (54 minutes, 196 symbol-decision rows). All Git blob SHA1 hashes
  recomputed before reading; manifest SHA256
  `1bdb74e49a4174606507ddeef983234bfcda0f863e92f770d2d6faabcc0eb938`.
- Existing, locally archived MEXC Actions artifacts 18306857353 and
  18307137510, independently parsed GZIP files and partition boundaries.
  Archive SHA256 and every per-symbol span in `backtest_results.json`.

| Source | Real coverage per asset, UTC | Meaning / missing |
|---|---|---|
| Archive M1 OHLCV | 2,562 bars 29.12 10:41 → 31.12 05:23, no gaps or duplicates | Chart only, no contemporaneous tape/BBO/OI execution |
| Archive M5 OHLCV | 103,739 bars 04.01.2026 19:05 → 31.12 00:00 (360.205 days), no gaps or duplicates | Chart only; no 360-day raw tape |
| Archive funding | 100 settlements per asset, six 28.11 00:00 → 31.12 00:00 8h; ORDI 14.12 16:00 → 31.12 04:00 4h | Actual archived rates only, not authority to extrapolate to fresh window |
| New snapshot visual M1 | 254 OHLC 31.12 15:54 → 20:08, no holes/variant changes | No volume or tick order, 10h31m gap after old M1 OHLCV end |
| New snapshot visual M5 | 107 OHLC 31.12 11:10 → 20:05, no holes/variant changes | No volume or tick order; 11h10m gap after old M5 OHLCV end |
| Post-CORE9B BBO/OI/current fee/spec points | 28 per asset, 19:14:40 → 20:08:39; max adjacent 124.149 s | Valid point quotes, not a continuous book or liquidity path; fee=0 may be valid at captured point, not historical fee validity |
| Native minute aggregate receipts with known clock | 512 distinct pair-minute across all 7 (table below) | Not raw aggressor trade IDs; 7 minutes have multiple observed economic versions, preserve as-of versions and censor ambiguity |

Minute aggregate receipt interval [start,end) is exact on available
known-time rows; a receipt may still represent thin/missing/invalid trade
flow and does **not** certify execution. An economic variant is not automatically
a true exchange conflict (it can be a revision).

| Asset | UTC start → 20:08 end | Unique | Missing within declared span | Multiple observed economics |
|---|---:|---:|---:|---:|
| SOL | 19:02 | 66 | 0 | 4 |
| LINK | 18:52 | 75 | 1 | 3 |
| LTC | 18:52 | 76 | 0 | 0 |
| APT | 18:52 | 76 | 0 | 0 |
| ORDI | 18:52 | 73 | 3 | 0 |
| SUI | 18:55 | 73 | 0 | 0 |
| NEAR | 18:55 | 73 | 0 | 0 |

## Actual post-activation upper bound

196/196 rows have causal BBO point, current contract fields and valid OI
point. Native labels report 28 DEALS_14_OI. Recomputing at each original
actual decision timestamp with first-known cutoff:
- 1m tape PASS 52, LOW_COUNT 144; Δ14 PASS 195, UNKNOWN_AVAILABILITY 1.
- Joint M1+Δ14+OI+BBO/spec/quality point proof **51/196**; 50 have actual spot
  ratio; 27 also report native DEALS_14_OI. This is the decision-time evidence
  upper bound, not native fillability.
- 17 candidate route-event geometries total; Avenger Flow 14, Orderflow 1,
  Swing Map 1, Five Elements 1, other six systems zero.
- Joint strict-time point proof for 3 route events (Avenger 1, Swing 1, Five 1),
  only **2 distinct symbol/side/trigger paths**. Of those, just two route
  labels have native DEALS_14_OI (Swing/Five, same SOL geometry), both refused
  NET_RR; SUI Avenger candidate is OHLCV_PROXY and not ready.
- 1 new same-era native entry (LTC, still open at cutoff), **0 new closed**
  positions; 1 closed LINK carryover entered before this revision window,
  excluded. No actual trade-frequency or profit estimate is possible.

None of these 10 route samples can meet 30/15/15 independently mature
execution-replay events. Even if all 17 hypothetical geometries were valid
independent closes (false), they do not reach 60 per route. No selection,
WR, PF, EV, MDD, Net P&L or holdout benefit has been manufactured. All are
UNKNOWN for native independent replay.

## Necessary executable admission to future independent replay

`backtest_gate.py` parses actual local archives, verifies exact immutable
manifest and returns reproducible coverage. It also exports
`event_errors` / `walk_forward_gate` for a prospective source-audited event
table. These functions validate the declared receipt envelope and fixed time
splits. They do **not** independently establish raw-source truth; the paired
manifest files and underlying bytes must first pass independent review of
time order, gap coverage, side, trade IDs, volume, quote availability,
contract effective dates, settlement and executable path.

Each mature label requires:
- Frozen revision and source manifest exact SHA, event identity, native
  execution-replay kind, `terminal=CLOSED`. Chart/scenario/aggregate
  proxies and still-open labels explicitly rejected.
- `decision` means final executable decision clock, not cycle or candle
  timestamp; fresh actual BBO exchange≤receive≤decision. Feature receipts
  contain start/end/known times, closed OHLCV windows (M1/M5/H1),
  continuous first-known perp/spot deals, OI, cross-asset macro context,
  basis/stable and sequential simulated portfolio state. No feature
  availability after decision, no missing intervals.
- Label path from decision to actual/model-verified terminal closure
  contains full M1/M5 OHLCV, raw futures deals, BBO execution receipts,
  effective-dated contract specs/fees and funding settlements. Actual
  terminal label end≤known; unknown or censored path does not become
  an outcome. A settlement-free interval must be demonstrated by schedule,
  not assumed to have zero cost.
- Deterministic economic path grouping symbol/side/trigger-close; duplicate
  same-route events and same-path variants cannot inflate sample.
  Conflicting event IDs excluded outright, and any path reused across
  temporal splits (even through different routes) quarantined everywhere.
  Combined path counts remain upper bounds, **not independent draws**:
  opposite sides of same symbol/trigger and nearby overlapping same-split
  labels may share dependence, as may correlated assets.

## Pre-registration and collection plan

1. Freeze code SHA, candidate parameter grid/hash, exact seven-symbol
   source manifest, date bounds and fee/slippage stress assumptions before
   reading validation/test labels. Fix entry identity, original risk
   2–3 USDT, target 2.50, cap 5, leverage≤5, two slots, original
   lifecycle. Keep all discovered/failed hypotheses in training only.
2. Prefer at least 30–60 calendar days of **prospectively recorded** complete
   synchronized input; duration is necessary but insufficient. Use
   existing collector outputs (no new API authorization here) plus
   first-known, timezone-UTC event receipt archive, raw trade ID/aggressor
   and sequence/reconnection/gap logs, BBO/OI events with receive clocks
   (not merely two-minute points), M1/M5/H1 and cross-asset macro context,
   contract specs with effective-from/until, funding settlement schedule,
   baseline/replay execution path, explicit conflict/coverage reason.
   Persist append-only compressed chunks/hashes separate from live ledger;
   independently audit size, completeness and no state mutation before
   any new collection process is authorized.
3. Split by fixed UTC decision time 60/20/20; minimum mature distinct
   path labels **30 train /15 validation /15 holdout per strategy**, plus
   independent regime representation and route-side/market cluster context.
   Purge labels whose actual availability reaches or exceeds the next
   split boundary; do not move boundaries to rescue sample size. Freeze
   discovery cutoff before validation starts, selection lock before first
   holdout access; one untouched final test. Rerun tuning only on a newly
   reserved, chronologically later holdout if it was examined.
4. Before interpreting performance, independently reproduce each
   strategy's native trigger and execution, shared two-slot portfolio and
   competing candidate substitutions. Run baseline / one change /
   combined, same assumptions and cost stress, signed directional adverse
   gaps and conservative same-bar tie handling. Report actual vs modeled
   separately, n, Net P&L, EV, WR, PF, realized and mark-to-market MDD,
   MAE/MFE, exposures and rejected/censored paths. Apply time-block or
   cluster bootstrap (at least symbol+trigger including opposite sides,
   plus UTC-day/week blocks, correlated-market episodes and common
   portfolio chronology) rather than naive independent trade intervals.
5. If min counts or evidence fail, stop inference, keep flags OFF and
   continue collecting; no parameter activation or forced trades.

## Reproduce

From repository root (immutable evidence downloaded/read-only in a separate
folder; manifest supplied by CORE10 market review):
```bash
python -m research.mike_core10.backtest_gate \
  --snapshot-dir /path/to/native-frozen-json \
  --manifest /path/to/market_manifest.txt \
  --m1-zip /path/to/github-actions-artifact-18306857353.zip \
  --m5-zip /path/to/github-actions-artifact-18307137510.zip
python -m unittest test_core10_backtest_gate -v
```
Output in `backtest_results.json`. Five targeted regressions cover fixed
split and 30/15/15 lower bound (including a synthetic tiny successful
contract), chart proxy/cost/clock missingness, deterministic identity/
version/duplicate filtering, label purging/cross-route leakage, frozen
holdout and Git blob mismatch. No actual holdout profitability has been
computed, because gate fails before that stage.

**NO-GO** for new trading logic from task #11. GO for isolated research-only
data sufficiency gate and future collection specification.
