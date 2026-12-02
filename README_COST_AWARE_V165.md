# BZU v16.5 - Cost-Aware Portfolio Intelligence (PAPER only)

Base: the locally retained v16.4 Market Microstructure patch applied to the user's cleaned v16.3 archive. This is not a fresh checkout of the current GitHub repository. Compare the changed files against any newer edits before replacement. Never replace `multi_scanner_memory.json`, `multi_scanner_state.json`, secrets or existing historical artifacts. The patch contains code, tests, workflows and this README only.

## Installation

1. Back up the repository and the current memory/state. Replace the files in this ZIP at their original relative paths. Use `main_v16_5.yml` as `.github/workflows/main.yml`, not as a duplicate main workflow. Install `research_cost_v165.yml` under `.github/workflows/`.
2. Keep cron-job.org and `MEXC_SCAN_INTERVAL_SEC=120`. No server migration. The main account remains PAPER, with total initial stop/cost reserve capped at 3% of conservative capital and notional capped at 5x.
3. Defaults: `BZU_V165_EQUITY_RISK=true`, `BZU_V165_PAPER=true`, `BZU_V165_RISK5_PAPER=false`. Keep `BZU_V164_PAPER=true` and `BZU_V164_FLOW=true`. The 5% books are explicitly opt-in PAPER-only experiments; the main account never gets 5% from these flags. Do not use a real trading key.
4. Run main once. Check seven instruments, health, portfolio risk policy EQUITY_CAPPED, parallel_v164 accounts and errors. Five v16.4 books and three new 3% equity-capped books are expected by default. Existing disabled 5% books, if any, are retained and drained without new entries. Verify total workflow runtime remains below the actual trigger cadence.

## What changed

- Main M1/M5 new admissions: risk/notional caps use min(initial, realized balance, marked equity), never compounding above the original initial cap. Existing positions, stop levels and initial reserves are not forcibly changed. A legacy or newly marked account can temporarily be over the reduced cap; no new exposure can be admitted beyond the applicable admission cap. Gaps and liquidation are not simulated guarantees.
- Equity research accounts: resize requested position from the same conservative capital. Separate 3% and 5% aggregate risk budgets, standard cluster allocation or experimental flexible shared allocation, all with 5x notional. Main sizing keeps its previous requested size and only caps it; the EQ3_CONTROL research profile recomputes it. The profiles must not be confused with a precise forecast for the main account.
- Cost/family policy: bounded priority for FAILED_BREAKOUT and TREND_PULLBACK, causal unique-event shrinkage from the book's own prior outcomes, local momentum invalidation and cost-aware tie-break. Flow confidence accounts for sample age/count/span; missing samples are not inferred as real flow. These are research hypotheses, not calibrated probabilities.
- Six additional research-only core profiles: EQ3_FLOOR (crypto 0.9% floor on valid Retest/Pullback/Sweep routes, geometry recalculated from closed M15/H1, <=1.1% proposed expanded distance, original route retained if invalid); EQ3_LOCK (profit floor after +1.15R on Momentum, Retest, Pullback, Sweep and Failed Breakout, exact estimated fees/spread plus .05R and known adverse funding, only on subsequent candles when still executable); EQ3_PASSIVE (existing valid LIMIT route preferred instead of late Momentum MARKET only if present, TTL capped at 8 minutes; fresh early entry remains possible); EQ3_EQUAL (core risk multiplier floor .7, still subject to cluster and contract caps); EQ3_CORE (all four); EQ5_CORE (same rules, 5% total budget). No removal of existing hard data/structure checks or research-only status. No general LIMIT mandate. The new lock is a virtual closed-candle PAPER rule, not a claim of executable intrabar stop modification on GitHub or guaranteed profit.
- H1 Flex Pure and other H1 engine code are untouched. No unified H1+M1/M5 budget yet. H1 Failed Breakout transfer is not validated, and M1/M5 Failed Breakout was profitable in one previous stress profile, so it is not removed. The full historical Order Flow cannot be reconstructed from candles.

## Research workflow

`research_cost_v165.yml`: select `profile_group=equity`, `core`, or `all`. Start 2026-11-30, end 2026-12-02, split 2026-12-01, development, interval 120, spread 0 then 4 (UTC exclusive end; data only available after 02:00 Kyiv on Dec 2). For a new independent >=7-day forward window, start >=2026-12-01, e.g. Dec 1-Dec 8, split Dec 5. Use the artifact `mexc-v165-cost-research`. Existing November dates are development evidence, not independent validation. Historical funding and true order-book execution are unavailable. LIMIT fills remain ambiguous under OHLC.

## Local verification

210 Python tests passed, 1 skipped, 32 subtests passed; 20 dashboard assertions passed; seven workflow YAML files parsed. New core profiles are replay only. Research outputs include the admission audit, per-trade results, equity and drawdown, and input manifest. The two candle exports share identical OHLCV rows at all 40,320 common minutes per asset. The stress tests do not prove the strategies are profitable. No GitHub push or live workflow timing was verified here.

## Rollback / limitations

The new equity cap protects against continued full-size sizing after losses; it cannot remove market risk or rescue an unprofitable signal. Keep it enabled unless diagnosing on a backup copy. Disable new parallel profiles with BZU_V165_PAPER=false (existing books drain), or flow collection with BZU_V164_FLOW=false. The proposed 5% risk did not improve the tested entry quality. At 100 USDT, 20/week is an ambitious objective, not an attainable guarantee; increasing the deposit cannot create positive expectancy.
