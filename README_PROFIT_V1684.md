# v16.8.4 Predictive Price Potential - PAPER research release

Apply over v16.8.3. Replace the included source files and `.github/workflows/main.yml`. Do not overwrite memory, state, or existing position journals.

- All eight existing entry routes now evaluate confirmed multi-timeframe structural targets, including real levels above 4R. No arbitrary farther TP or wider SL to pass the money filter.
- Confirmed pivots and merged zones on M5/M15/H1/H4; intermediate barrier count, strength, and historical crossing observations. Closed bars only.
- Historical non-overlapping ATR-normalised analogue windows at 15m, 1h, 4h and 18h, stop-first on same-bar ambiguity. Estimates are descriptive, not validated predictive probabilities. Missing windows remain unavailable.
- Passive retest variants use existing anchors, executable quotes, structural SL and contract rounding. Chase, invalidation, spread and stale-data checks remain.
- Valid but money-rejected variants get bounded Shadow probes. New entry/target policies have separate schemas and need >=12 distinct compatible outcomes, >=3 effective weight, observed positive target hits and positive shrunk expected R for PAPER admission. Analogue probabilities do not bypass evidence. Calibration uses only past observed outcomes, with local shrinkage after >=10 comparable labels and raw/adjusted prequential Brier metrics.
- The 24 documented setup names have independent research reconstructions. Original v12 core is absent from the supplied archive; these are NOT exact restorations or validated trade systems. They remain Shadow-only; session hypotheses use complete observed UTC windows on crypto only. No missing market sessions are fabricated.
- Main profile remains V168_PROFIT_5_7; net target >=7 USDT, planned risk 4.40-5 USDT, max leverage 5x, one unprotected risk at a time. Lower-risk opportunities are researched but not admitted. No real-money orders. Profit is not guaranteed.
- Dashboard displays candidate target/risk, relevant rejection reason, route research counts and analogue sample sizes. Historical control portfolios are unchanged.

Verification: 284 Python tests run, 279 passed, one skipped, four existing failures/errors caused by missing older research workflow files. Seven new targeted tests passed; eight dashboard test suites passed. These are engineering tests, not a historical financial replay. No full historical candle cache or original detector core supplied; no GitHub deployment performed.
