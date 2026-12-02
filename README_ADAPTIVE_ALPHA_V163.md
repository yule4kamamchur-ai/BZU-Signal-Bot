# BZU v16.3 Adaptive Alpha Research (PAPER only)

Install on the user's 30 Nov 2026 repository snapshot `BZU-Signal-Bot-main (1)(4).zip` (v16.2.1 with Data Guard). This patch changes only research hooks, a storage-only guard and version labels. It does not activate a challenger, change the active entry detector, position sizing, risk limit, portfolio structure, H1 Flex Pure, or edit any persisted state. Retain a backup of memory before the first scan.

## Install
- Replace the Python files and index.html from the patch; add the new research and test files.
- Replace `.github/workflows/main.yml` and add `.github/workflows/research_adaptive_v163.yml`. The separately supplied YAML files are identical to those in the patch. Keep prior H1 and research workflows. Do not change cron-job.org.
- Run `main.yml` manually; verify 7/7 data, dashboard refresh, no workflow errors. The core active model remains v16.2.1 CONTROL despite the new research version label.
- `opportunity_intelligence.storage` reports storage compaction. The compactor only removes transient buffers and UI alerts from resolved old Shadow records and pure WINDOW/ELAPSED diagnostic dedup keys older than 60 minutes. It does not delete resolved/pending financial records or candidate dedup keys. Original 4000 resolved limit remains; this is not a strict byte cap. Export a memory backup regularly.

## Research profiles
CONTROL uses the exact existing EXECUTION selector. ADAPTIVE_RETEST admits only RETEST_12 and MEMORY_RETEST variants of BREAKOUT_RETEST alongside the original short window, removes only RESEARCH_ONLY, retains every other guard and uses a small causal quality adjustment. MOMENTUM_2 revalidates local level acceptance and fades late market routes; it does not rewrite the base detector. No extra M15/H1 requirement. MOMENTUM_M1_SWING adds confirmed three-closed-M1 swing protection after peak >=1R, with tick/volatility buffer, cost floor, one-way stop and next-bar effectiveness. MOMENTUM_M1_LOCK tests a simpler cost-aware lock and peak giveback. ECONOMIC_RANK applies a bounded cost-burden preference (not a calibrated expected USD model). ADAPTIVE_ALPHA combines the four research ideas with the swing exit. RETEST_SWING combines only adaptive retest and the M1 swing exit. ALPHA_CROSS_PRIOR additionally compares raw rank only in free cross-asset crypto-slot conflicts. No global LONG/SHORT or M1 disable. All existing nine families retained (two still shadow-only). H1 is unchanged. Unified account, full predictive price potential and a full momentum detector rewrite are not implemented in this patch.

## Repeat research
`research_adaptive_v163.yml` runs all nine profiles with fixed 100 USDT, max 3 USDT initial reserved stop risk, max 500 USDT gross notional, causal M1 lifecycle, exchange quantity rounding, estimated fees/slippage 0.03% per side, optional additional full quoted spread. No historical funding or order book. Each account independent; open PnL marked at end, no forced closing. Scan MDD is not intraminute MDD. Both historical windows have been inspected already. Use development mode for them. Forward mode requires >=7 full UTC days starting on/after 2026-11-30. Earliest such window: 2026-11-30 to 2026-12-07, split 2026-12-04, run after 02:00 Kyiv on 7 Dec, with spread 0 and then 4. H1 can be tested separately on the previously frozen 28 Nov-5 Dec window. No need to rerun these old windows now.

Local commands (from repository root, with exported candle folder):
```
python mexc_alpha_cache_v161.py --data mexc_replay_cache --out alpha_static --start 2026-11-08 --end 2026-11-28 --interval 180 --spread-bps 0 --workers 3
python replay_adaptive_v163.py --data mexc_replay_cache --cache alpha_static --out adaptive_results --split 2026-11-21 --workers 3
python -m unittest discover -p 'test_mexc*.py'
```

## Findings and limitations
All nine profiles compared on 8-28 Nov and 28-30 Nov; additional 4 bps run on the latter period. ADAPTIVE_ALPHA: -9.35 USDT / +1.36 USDT / -1.81 USDT respectively, last seven days of first run +12.63 USDT (opened and closed within slice). RETEST_SWING: -10.38 / +1.36 / -1.68, last seven days +15.69 USDT. These are development results, not proof of stable edge. All full 20-day results negative. No promotion to active trading. Do not extrapolate last week to guaranteed 20 USDT/week. No historical funding, real order book, stress run on full 20 days, or independent post-30-Nov history available. Live GitHub push/rebase and cron not tested here.
