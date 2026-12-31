# CORE10 №3 · causal market evidence (Draft / OFF)
Baseline `3eb89f2e0954e7eb163ae27aed4096df79e953e8`. Frozen 28 consecutive ordinary Active PAPER cycles 31.12.2026 21:14:39–22:08:39 Kyiv on this exact revision. State SHA endpoints `b65a7487` → `c33ec2ee`; 28 immutable blob identities in `market_manifest.txt`, verified before computation. No exchange GET or state/position edits. Run from repository with `python research/mike_core10/market_audit.py /path/to/verified/snapshots`; JSON is `market_results.json`.

## Actual observed data
| Metric | CORE9 baseline (16 cycles) | Current (28 cycles) |
| --- | ---: | ---: |
| Exact M1 totals | 107/112 | 196/196 |
| Strict M1 (≥10 trades and certified coverage) | 38/112 | 52/196 |
| Thin exact M1 | 69/112 | 144/196 |
| Δ14 strict + OI native basis | 16/112, only SOL | 28/196, only SOL |
| Strict M5 actual | not compared | 30/196 |
| Spot/perp matched | 37/112 | 50/196 |
| Full Five Elements z metrics | 36/112 | 50/196 |
| Valid OI | — | 196/196 |
| Macro regime BTC_UP_ALT_UP | 16/16 scans | 28/28 scans |

All 196 data rows quality OK. Native flow basis fallback LOW_COUNT 144, SHORT_CHAIN 24. Thin volume is exact economic evidence, **not** strict permission. Different time samples, cannot attribute coverage change to CORE9B or claim profitability. Momentum sequence paths/after-timing/sequence-ready zero for all windows 1/2/3/5 and both sides; 168 unique observed asset-side-M5 latest checks, 0 ready. Missing extreme 163, cross 155, reverse 135, Mars/RSI/QQE/money each 84 (overlapping); no evidence to loosen. Current macro regime homogeneous, no independent regime comparison. No native entry improvement asserted.

## P0 measurement defect
Across immutable overlapping histories, all 161 observed changes in `known_ms` had equal exact economic quantities under strict representational equivalence: 149 REST→WS continuous and 12 cycle WS→continuous. Example SOL close 1798745340: buy 236.50000000000003→236.5, sell 214.10000000000002 unchanged, Delta 22.400000000000006→22.399999999999977 (subtraction cancellation), old clock 1798745441966→1798745681798. A later independent source corroboration is not evidence that originally known economics became unknown earlier. The latest source itself *was not* known earlier. Most later final-history replay would discard real as-of economic windows:

| Window | As-of cutoff passes | Later historical NOT_YET_KNOWN | Same Δ restored via separate economic proof |
|---|---:|---:|---:|
| 1m | 52 | 44 | 44 |
| 2m | 194 | 91 | 91 |
| 3m | 196 | 95 | 95 |
| 5m | 196 | 99 | 99 |
| 14m | 195 | 108 | 108 |

These are retrospective diagnostic restorations using chronological immutable witnesses, not new signals or fills. Never reconstruct from final ledger alone. First cycle b65a7487 SOL Δ14 — native dashboard value −17133.1, but two legacy minute receipts (1798743660/1798743720) lacked known clocks: causal window must remain UNKNOWN_AVAILABILITY. No imputed ancient timestamps. The remaining production strict proof gate is unchanged.

## Default OFF fix
`MOON_CAUSAL_ECONOMICS_DIAGNOSTICS=1` records one bounded fingerprinted `economic_receipt` with original anchor payload for volume-exact observations and separate `suite.economic_windows` computed at actual decision timestamp. Native `known_ms`, strict flag, `via`, stream, source trust, execution votes and decisions are unmodified. Compare every subsequent receipt against its original anchor, not cumulatively against prior nearby revisions. Require clock no earlier than first observed/verified when those timestamps exist. Carry original exact economic source/time only if unchanged candle, count, strict/low-count classification, reason, gross quantities within representational ULP tolerance, and propagated subtraction rounding bound; conflicts invalidate, genuine revisions start a newly known proof. Unknown/malformed clocks fail closed. OFF reversion retains only inert historic metadata; fingerprint checks consistency after a changed OFF interval, not authenticated source lineage. No trade permission from economic diagnostic.

Tests: seven distinct targeted regressions (actual source upgrade both directions, thin→strict cannot promote past, exact native SOL arithmetic, material change, conflict, invalid/tampered clock, full fixture ON/OFF decision and request equivalence); full local Python 246/246 before final narrow rounding refinement and final rerun required on integrated tree, Node watcher PASS. Independent auditor must review exact patch before any activation. Owner GO required for future production activation. Profitability, real execution quality, independent regime/strategy performance remain insufficient.
