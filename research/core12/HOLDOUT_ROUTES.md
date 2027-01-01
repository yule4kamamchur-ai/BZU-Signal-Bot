# CORE12 — MOON route holdout, actual post-PR61 observations
**Recommendation: HOLD all new trading rules.** Server work excluded by owner. This is an isolated read-only evaluation, not a new route or deployed strategy. No market API, live order, state mutation, financial threshold changes or asset changes. Base Draft PR63 `5b8942cad4254089a4a13d4f3ace5018ea85350b`. Frozen active source `bf38f7f30ff300ca7ca8b94afc5bc5b7fb5704d9`. PR63 is OFF and this evidence does **not** represent PR63 performance.

## Non-overlapping sample
Previous CORE11 frozen end `0de0fc8ac15da8fd9a605ed551b787b251520e86` is included as a boundary only. Fetch the 35 immutable blobs in `holdout_manifest.txt` (first boundary +34 successor commits (including one handoff) through `bf4480a6fd336e455efd3cde96cb7c6a7bec357b`). Each blob is independently hash-checked as a Git object, ledger/universe/mode checked, clock increments exactly 120 s. Exclude prior revision two scans and one prior-revision handoff. Eligible current revision **31 scans**, 06:22:55–07:22:55 UTC = 08:22:55–09:22:55 Kyiv, 217 asset rows. This is a one-hour chronological prospective holdout after the previous sample, not multi-month data and not an independent parameter-fitted validation. Current paper has 2 slots occupied after 30 scans, 1 after one scan. Closed-M1 causal decision timestamps: 217/217; actual analysis BBO freshness ≤2 s: only 5/217; **0/15 candidate analysis BBO points** at that strict freshness. A later actual native final BBO is not substituted for the analysis quote.

## Exact ten-route funnel
No silent dropping of receipt records: diff the native cumulative counters at the immediately preceding state and the end, reconcile every route count and every terminal reason to per-cut `execution_audit.recent`. Match route/family/side/symbol/trigger, first occurrence only for candidate plan; zero missing/ambiguous receipt matches. Native route observation ≠ independent opportunity (routes can co-trigger).

| Route | Detected | Geometry candidates | Initially economically valid | Actual entry | Actual same-revision closes |
|---|---:|---:|---:|---:|---:|
| Five Elements | 6 | 6 | 3 | 0 | 0 |
| Avenger Flow | 15 | 3 | 3 | 0 | 0 |
| Sniper Entry | 0 | 0 | 0 | 0 | 0 |
| Breakout Expansion | 0 | 0 | 0 | 0 | 0 |
| Market Regime | 5 | 5 | 3 | 1 | 0 |
| Starter | 10 | 0 | 0 | 0 | 0 |
| Trend Rider | 8 | 0 | 0 | 0 | 0 |
| Momentum Scalp | 0 | 0 | 0 | 0 | 0 |
| Swing Map | 0 | 0 | 0 | 0 | 0 |
| Orderflow | 3 | 1 | 1 | 0 | 0 |
| **Total** | **47** | **15** | **10** | **1** | **0** |

Exact 46 rejections: NO_STRUCTURE 21, ZONE_SIDE 11, NET_RR 5, SLOTS 3, OCCUPIED 3, READINESS 2, RANK 1. These are actual recorded terminal reasons, not proposed bypasses. Initial economic fit does not establish the common/final gates or a real fill.

## Actual ledger and conditional chart screen, kept separate
Only one new observed entry (LTC SHORT Market Regime PBV, snapshot `16226324163951bcb62f17bbe2fb084baef06000`), still open at freeze, so all same-revision realized WR/PF/EV/MDD and net are UNKNOWN; **n=0 actual closed**. The one carryover from prior revision is SUI SHORT Market Regime STOP −2.1546 USDT, never pooled into the new-entry holdout. No inference from n=1 unclosed.

Ten initially economic route-geometries reduce to six distinct (symbol, side, trigger, entry, stop, target) market paths; the native LTC execution and its competing Avenger route count as one path, not two trades. Conditional, chart-only 15-minute boundary screen uses saved raw visual M1 OHLC tails with no volume, window starts after the partial decision minute; require complete timestamps known by 15-minute end plus fixed grace 210 s; missing, conflicting and same-candle ordering explicitly unknown, right censor near cutoff. No late receipts or future data can improve the decision. Results: five paths hit neither original boundary; one right-censored. **Not fills, not counterfactual P&L, not WR/PF, not attribution to rank/slot adjustment.** Rejected candidate initial price is not assumed executable. Marked stop/target boundary screen is an evidence-bounded proxy only. No claims about profitability or removal of protection. Effective contract metadata changes, raw longitudinal trade receipts, continuous original-clock BBO/OI, funding and actual order path are absent from these chart tails.

## Reproduce
In a connected local research clone, fetch `zenalgo-state` history and the immutable blob SHAs in the manifest; use a local directory containing `<commit>.json` from `git cat-file blob <blob>` for each row. Verify `git rev-list --reverse <first>..<last>` equals manifest (excluding first boundary). Then:
```sh
python -m research.core12.holdout_routes /path/to/native/blobs research/core12/holdout_manifest.txt > /tmp/core12-holdout.json
cmp /tmp/core12-holdout.json research/core12/holdout_results.json
python -m unittest -v test_core12_holdout_routes
```
Eight tests verify every consecutive ledger prefix and unique terminal/open identity, corrupted manifest rejection, no future BBO or unfinished M1, both-side boundary arithmetic, simultaneous touch uncertainty, missing/partial minute, censor, prefix invariance beyond deadline/conflicts, and no metrics for empty closed cohort. Result JSON contains exact per-candidate immutable commit, receipt key, geometry, and deduplicated path detail for audit. The independent market specialist found no verified free MEXC perpetual static archive (official static download observed is spot only); spot or Binance must not be substituted for this contract strategy. Full executable multi-month MEXC backtest **INSUFFICIENT_DATA** unless authentic complete longitudinal datasets are separately demonstrated.
