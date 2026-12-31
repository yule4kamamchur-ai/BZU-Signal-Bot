# MOON V3 §10 — position management and executable-side review

Independent Draft based on main `3eb89f2e0954e7eb163ae27aed4096df79e953e8`.
No change to main, actual PAPER, account, risk, leverage, entry routes, position
history, fees, funding, stop/target geometry, BE threshold, Profit Lock threshold,
scheduled cycle, exchange requests, or workflow flags. No real orders. Two independent
flags, absent/OFF by default; exact rollback remove or set to `0`.

## Confirmed defects / bounded change

1. Native `manage_thesis` used last trade price and collapsed all missing orderflow/OI
   into UNKNOWN. It could not show actual distance to stop even with known BBO, and
   a hard price invalidation could be masked by missing structural frames. The new
   `MOON_POSITION_REVIEW_V2=1` receipt separates quote/stop risk, original thesis
   invalidation and a structural warning. LONG liquidation-side bid and SHORT ask
   are used, with exchange/receipt/decision chronology, age, strict post-fill M1,
   native tape count/coverage, matching snapshot OI, preserved immutable thesis,
   actual price/R and protected-stop distinction. OI is expressly a native
   **ticker interval approximation**, not exact exchange-synchronized OI or proof
   of predictive efficacy. Missing evidence is specific and stays UNKNOWN.
   A verified original-SL quote crossing does not depend on indicator readiness;
   a zone breach alone is not a confirmed reversal. Price/health review never
   requests an automatic exit; existing position owner remains sole authority.
   UI shows snapshot age and explanatory source gaps, not a stale live label.
2. Native final scan point fed last-price OHLC to `manage`. On both LONG and SHORT,
   a BBO can cross the stop while last price remains inside, or last price can
   cross a target while the executable side cannot. Both original symptoms have
   red/green regressions through actual `advance`. Independent
   `MOON_SNAPSHOT_BBO_PROTECTION=1` uses already-received valid BBO only at the last
   scan point, after unchanged closed-minute replay and verified fast proposals.
   Stops use gap-side/native slippage once; target only if exit-side market has
   reached it, with the existing conservative target fill. Native SL/TP/BE/PL
   reasons and financial accounting remain intact. Current-snapshot BE/trail
   threshold is NOT changed. No-trigger mark math unchanged. Exact source,
   receipt, owner observation and executable price recorded on candidate terminal
   exits. Unknown, conflicting, post-hour or pre-open/pre-reviewed/pre-fast
   quotes and manual closure retain baseline behavior; this draft does not claim
   to solve stale-quote owner recovery. No extra GET.

## Native evidence (not a changed run)

Read-only `zenalgo-state` commit
`eb14e0caf7cc6a4e7a44492cb4910d91f82faed1`,
`zenalgo_state.json` blob `277abdc49045cb5b4e5b24f5a801bf8e26312334`;
31 Dec 23:22:39 Kyiv, revision main 3eb89f2e, HTTP429=0.
LTC SHORT entry39.78 / SL40.16; last39.89, bid39.90 / ask39.91;
7 strict-M1 prints (LOW_COUNT), missing OI tape vote, current state UNKNOWN.
Off-line new review: health stays UNKNOWN, price risk NORMAL_PRICE at
34.21% adverse initial distance, 0.6264% to active SL, estimate -0.35R;
quote age 7.268s at review, BBO_SNAPSHOT, not a 2-second live receipt.
No existing financial/trade fields changed. Prior native CORE10 risk replay had
30/30 unknown health observations, CORE10.1 13/13 unknown; no grounded
early-exit advantage on that sample. Do not activate automatic INVALIDATED exit
or alter protective geometry from these observations.

## Tests and integration

`python -m unittest test_position_review_v2 -v` exercises both-side adverse
quotes, independent unknown indicators, actual invalidation, stale/pre-entry/
future snapshots, strict full M1, matched OI, mismatched immutable thesis,
protected stop distinction, rollback, real native cycle non-trading identity,
native BE/PL/SL priority, and both-sided scan point STOP/TP with cost accounting.
`node test_position_review_ui.cjs` tests age, missing data, protected risk, OFF;
also called by existing dashboard test.

This branch is **independent of PR56/57 and PR58**. During Astra integration
review shared file hunks (zenalgo.py and zenalgo_v3.py, multi_scanner.js);
particularly retain PR56 chronology receipt semantics for the new BBO point,
rather than dropping either record. PR57 hosted authoritative owner remains
unfinished; this is not a second writer or proof of real 2–3s cycle. Confirm
prospective, causally matched orderflow/OI and executable prices before any
early thesis-based liquidation proposal. Independent #6 narrow audit: targeted 14/14 and UI PASS; 16 independent assertions
covered both sides, WS pre-close arrival, conflicting/unknown tape and OI clocks,
strict post-open minute, equal-open quote rejection and exact native fast-apply
equivalence (STOP and TP; fee, funding, spread, slippage, reason, timestamp).
GO Draft/OFF only. Hosted CI and explicit owner permission required before any
activation. No live profitability claim.
