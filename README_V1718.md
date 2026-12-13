# Atlas v17.1.8 - Adaptive Crypto Expansion (PAPER)

Base: BZU-Signal-Bot-main(20261205-112707).zip.

Active MEXC USDT contracts (9): UKOIL, SOL, LINK, LTC, APT, ORDI, SUI, NEAR, ATOM. XPT is retired from new exposure and normal signals; POWER is not added. The existing XPT history remains in portfolio accounting. If a retired symbol has an already OPEN position, its existing protection is maintained until exit (drain only). Unfilled retired orders and unfinished research are archived without artificial financial outcomes or training labels. Migration is idempotent.

The three new symbols use their own closed M5/H1 volatility and observed bid/ask spread. Structural H1 stop bounds remain within 1.2-3.0%; the new adaptive minimum is 1.2-1.8%, depending on H1 ATR. A measured spread guard of 3-15 bps depends on M5 ATR. These are research defaults, not fitted or proven parameters; top-of-book spread is not proof of depth or execution quality. New symbols do not borrow validated profitability labels from the old ones. All 24 existing research routes are evaluated using the common scanner. Research eligibility is distinct from PAPER trade admission.

The main selection pool compares opportunities across nine symbols using existing eligibility and expected-value ranking. Dashboard includes the nine symbols, live-candle mapping, and per-symbol cumulative accounting (history dialog, asset breakdown). No live orders. Existing entry/exit policies, one unprotected risk, maximum planned risk 5 USDT and maximum leverage 5x remain. Gaps and execution can exceed modeled risk. The 120-second interval stays unchanged.

Install: upload only replacement files from the patch; replace .github/workflows/main.yml last. Do NOT replace or delete multi_scanner_memory.json, multi_scanner_state.json, archives or trading history. Migration happens on the next scanner run. Run Actions and verify nine active assets and history/balance. No new service or credentials needed.

Tests: 10/10 new Python checks; 385/395 full Python checks passed (same nine pre-existing failures/errors, one existing skip); 19/19 Dashboard test suites passed. All nine symbols tested with mocked REST; new symbol kline subscriptions tested on simulated protocol packets. Real archive migration: balance 149.61, equity 151.31, 15 closed trades retained, five XPT closes retained, open UKOIL unchanged, 23 XPT probes administratively archived. No independent financial backtest or verified production MEXC timing was performed. The old failing tests were not repaired in this expansion.
