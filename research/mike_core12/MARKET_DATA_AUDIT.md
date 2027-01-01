# CORE12 • №3 market-data availability and provenance (research only)

**Verdict:** no independently verifiable multi-month MEXC **perpetual** execution-grade dataset in the audited sources. No multi-month MOON profitability claim. No trade-rule change, paid service, account credentials, provider endpoint request, server deployment, or runtime write. The native Git branch and inherited historical files were only read. This is a source audit and reproducible offline inventory, not a new trading strategy.

## Official free sources, checked 1 January 2027

| Source | What it documents | Consequence |
|---|---|---|
| [MEXC historical market data](https://www.mexc.com/api-docs/spot-v3/market-data-endpoints/download-historical-market-data) / [linked download page](https://www.mexc.co/zh-hans/market-data-download) | Spot kline and trades since 2023; spot chart download | No verified futures coverage. Spot cannot substitute for the perpetual contract tape, OI, BBO, funding, lot/specs or contract execution. |
| [Futures candlestick history](https://www.mexc.com/api-docs/futures/market-endpoints/get-candlestick-data) | Historical interval requests, max 2,000 bars/request, OHLCV | May offer a chart-only historical lane if separately authorized and retrieved, but no independent tape/OI/BBO in candles. Not called in this work. |
| [Futures recent trades](https://www.mexc.com/api-docs/futures/market-endpoints/get-recent-trades) | Recent trade results, maximum 100; side, price, quantity and time | No historical timestamp-range archive in this documented endpoint. |
| [Futures ticker](https://www.mexc.com/api-docs/futures/market-endpoints/get-ticker-contract-market-data) | Current point `bid1`, `ask1`, `holdVol` (one-sided OI in contracts), current rate, timestamp | Point observations, not a historical full quote-to-quote trade interval or continuous BBO record. |
| [Last N depth snapshots](https://www.mexc.com/api-docs/futures/market-endpoints/get-the-last-n-depth-snapshots) | Last-N book update/readback, version, no historical date-range parameter documented | Cannot establish multi-month chronological BBO/depth. |
| [Futures funding history](https://www.mexc.com/api-docs/futures/market-endpoints/get-funding-rate-history) | Paged settled rates, timestamp and cycle, up to 1,000/page | Potential historical funding source, but not obtained here; cannot infer absent funding intervals from current rate. |

This is an availability statement about these official sources, not an exhaustive claim no provider can ever supply free perpetual archives. The fresh workspace had no prior local historical OHLCV-only cache. Existing CORE9B docs mention an earlier 360-day M5 analysis, not an independently re-readable multi-month native execution archive. No substitute Binance data, downloaded spot data, paid vendor, or conjectured OHLCV is promoted to a MEXC perpetual backtest. No bypass of an access denial.

## New native coverage audit

Read-only immutable `zenalgo-state` head `5717aecb5e5d650cd827c965b135e95c824c6562`. Git metadata: **2,228 ledger commits with cycle subject**, 28 Dec 2026 21:26:17 to 1 Jan 2027 07:25:02 UTC, **3.4158 days**, maximum commit gap 19,362 s. Do not call every ledger commit an ordinary independent decision or claim every one was decoded. Deterministic sample: latest cycle-subject commit in each UTC hour + first/last, **80/80 raw state blobs** verified by both Git blob SHA-1 and SHA-256; selected state times 28 Dec 21:26:10 to 1 Jan 07:24:55 UTC. Each selected state includes 7 target pairs; handoff flag explicitly false 38/80, unknown 42/80; flags outside sample unknown. Across selected states, 18 distinct explicit source revisions plus one unknown bucket (10 unlabelled). No assumed common candidate code version.

- Visual OHLC, deduplicated with contradictory times excluded: **27,628 M1**, **5,915 M5**, **2,415 M15**, **1,134 H1**, **525 H4** across seven assets. M1 29 Dec 13:37 to 1 Jan 07:23 UTC (one APT conflicting minute); M5 29 Dec 08:55 to 1 Jan 07:15 UTC; H4 19 Dec 16:00 to 1 Jan 00:00 UTC. Visual tails include prior chart bars, not continuous decision/quote data, and have no volume column. Longer-tail span isn't longer native trading observation.
- **26,157** unique M1 OHLCV records from the measurement histories, 29 Dec 16:18 to 1 Jan 07:23 UTC, with per-symbol gaps of 49–50 minutes and one APT conflicting tuple excluded. Only **5,244** unique records have an in-range recorded `known_ms` at the selected decision cutoff, primarily 31 Dec 18:52 to 1 Jan 07:23 UTC; not independent original provider timestamps. Current decision clock available 59/80 selected states per pair. Historical records lacking valid clocks are not assumed causal.
- **5,230** distinct M1 volume-matched arithmetic aggregates, corroborated by the existing exact/thin/balanced receipt classifier after excluding 13 conflicting minutes. This does not establish completeness/uniqueness of constituent exchange trade IDs; it includes sparse low-count observations, not promotion to a native vote. **1,280** recorded strict minutes after cross-conflict exclusions. Strict coverage is highly concentrated in SOL. **1,258** finite recorded spot Delta values, not proof of independently covered spot raw tape. No exact exchange-synchronised historical quote-to-quote Delta/OI proof or longitudinal raw aggressive prints was reconstructed.
- **413** valid BBO and OI point observations in selected row quotes (59/asset); further **2,622** distinct recorded-clock measurement quote points (overlap with row quotes possible, so not summed), and 2,622 associated current funding-rate point observations. No original packet/sequence proof for historical quotes, no continuous BBO/depth, no inferred between-point fills. One distinct recorded spec tuple (tick/contract size/step/min/max qty/max lev/fee) per asset; 80 observed snapshot specs each, not proof the same spec existed at arbitrary historical instants.
- **16** deduplicated PAPER-position funding events in the sampled state records, not full venue schedule/funding history.

| Pair | Recorded M1 OHLCV | Clocked M1 | Corroborated aggregate | Recorded strict | Recorded spot Delta | Recorded measurement BBO/OI points | PAPER funding events |
|---|---:|---:|---:|---:|---:|---:|---:|
| SOL | 3737 | 742 | 737 | 695 | 259 | 371 | 2 |
| LINK | 3737 | 751 | 744 | 73 | 239 | 375 | 1 |
| LTC | 3737 | 752 | 751 | 7 | 256 | 376 | 4 |
| APT | 3736 | 752 | 751 | 31 | 0 | 376 | 3 |
| ORDI | 3737 | 749 | 749 | 2 | 0 | 374 | 2 |
| SUI | 3737 | 749 | 749 | 206 | 231 | 375 | 1 |
| NEAR | 3736 | 749 | 749 | 266 | 273 | 375 | 3 |
| **Total** | **26157** | **5244** | **5230** | **1280** | **1258** | **2622** | **16** |

These totals count unique historical per-symbol minute records, not individual decision opportunities. The earlier PR62 240 consecutive scan cohort used a different denominator (124/1680 strict Delta14+nominal OI = 7.38%); **do not compare these as a before/after live improvement**. In particular, the per-minute source receipts are retrospective snapshots and the actual stored timestamp may be re-stamped by older capture code. Raw missing fields remain UNKNOWN; no assumption that missing prices imply zero movement. The independent current CORE12 holdout is separate.

## Other inherited repository archives

81 `research_archive/microstructure_samples-*.json.gz` files SHA-256 inventoried, **13,184 distinct point timestamps** from 2 Dec 22:06:50 to 21 Dec 05:16:36 UTC; 94,400 symbol rows (includes older non-MOON assets); 21 fields per row. Five target contracts SOL/LINK/LTC/APT/ORDI each 13,184 points; SUI/NEAR each 11,333 starting 5 Dec 11:54 UTC. Per-asset median gap about 119.8s, max 1,412.06s, no conflicting duplicate point key. These inherited pre-MOON ALFA point/derived setup streams are not the native MOON detector inputs. Even the sampling gap precludes treating price points as complete M1 OHLCV or tick-level execution. Other inherited opportunity/probe streams include ALFA-derived hypotheses, shadow outcomes, and older risk semantics; excluded. No reverse-engineered array field assignment is used as execution proof.

## Reproduction

Source commit/each raw file SHA-256, per-symbol contiguous lengths, gaps, conflicts, tuple values and observed revisions are in `market_data_manifest.json`; its SHA-256 at audit completion: `0c23727830fbd5335d82151592ea73e868922649c028e611369125f43811804c`.

```sh
# On an isolated research checkout only; no exchange access.
# Fetch ledger metadata and the 80 immutable Git blobs named in the manifest
# from the user's GitHub source, then run with a local object cache.
python -B -m research.mike_core12.market_data_audit . --ref 5717aecb5e5d650cd827c965b135e95c824c6562 --output /tmp/market_data_manifest.json
cmp /tmp/market_data_manifest.json research/mike_core12/market_data_manifest.json
python -B -m unittest -v test_core12_market_data_audit.py
```

Five offline regression tests for deterministic sample selection, closure and numeric validation, conflict quarantine, Git hash, and explicit missing data handling: PASS. Loader never invokes a market provider. No alterations to native scanner, history, positions, risk, workflow or active settings. Multi-month PF/WR/EV/MDD **UNKNOWN** until a complete chronological native input archive is available. Candidate collection can remain local to free GitHub with documented retention and bounded passive logging, but retroactively lost data cannot be reconstructed.
