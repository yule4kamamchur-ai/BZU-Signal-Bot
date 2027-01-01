# MOON V3 CORE12 — Real Delta/OI, Five and historical validation

Owner decision 01.01.2027 09:23 Kyiv: remove the separate server/2–3s architectural milestone; stay within free GitHub. No paid services, no external execution authority changes. Continue two priorities: genuine Delta/OI with full Five source proof, and independent historical MEXC testing. Base Draft PR63 `5b8942cad4254089a4a13d4f3ace5018ea85350b`, exact tree `4703f9fbefcceb94b5dd82aaf640f1618f34882e`; Active main `bf38f7f30ff300ca7ca8b94afc5bc5b7fb5704d9` unchanged. All new diagnostics default OFF, no trade votes, no new production/API market requests, no asset, position, threshold, ledger or balance changes. No separate merge of stacked PRs.

## Frozen fresh native coverage (not activation results)

Immutable branch cutoff `bf4480a6fd336e455efd3cde96cb7c6a7bec357b`, excluding previous CORE11 cutoff `0de0fc8ac15da8fd9a605ed551b787b251520e86`. All 34 successor commits observed; 33 ordinary scans and one explicitly excluded handoff. Separate revision attribution: 2 old scans/14 rows; 31 PR61 scans/217 rows. Each raw snapshot came from the existing ledger, verified against exact Git blob SHA1 and SHA256; manifest embedded in `native_coverage.json`.

PR61 ordinary cohort 217/217 exact M1 with causal clock; 56/217 strict M1, 161/217 LOW_COUNT; native strict Delta14+nominal OI 16/217 (7.37%, SOL only), 217/217 native nominal OI points, 209/210 consecutive quote interval lengths differ from nominal 120 s (independent audit min/median/max 115.176/119.958/123.230 s), 210/217 reported aggregate 14-minute receipts (7 SOL missing due COVERAGE during the post-handoff period), 20/217 latest WS receipt; 54/217 all five numeric factors; 0/217 independent exact five source proofs recorded. Old 240-cycle native strict pair 124/1680=7.38%; the fresh cohort does NOT demonstrate better live coverage. No new data flags actually enabled. No inference of full source ID integrity from volume alone. Native ordinary scan p50 7.422s/p95 10.703s/max12.022s across both ordinary revision strata, API429 0.

At cutoff: balance 97.8454, equity 97.77194, closed count39, actual net closed−37.29751336 USDT, two positions, risk4.64952/5. Cash contribution is not profit. Intended 7 symbols unchanged. Live results from the old code, not experimental PR effects.

Run `python -m research.core12.native_coverage` with local Git history or supply a folder of exact fetched `sha.json` files; the latter validates their immutable Git blob IDs. The 3 specific tests validate missing/late/invalid receipts and distinguish numeric from independently sourced factors. No venue GET.

## Storage boundaries for free GitHub

Frozen Git tree at the 09:22:55 cutoff: canonical `zenalgo_state.json` 2,976,043 bytes, public `multi_scanner_state.json` 1,722,988 bytes, event index 26,540 bytes. The new source proofs are additive and bounded, not an unlimited new tape archive. Projected worst-case fully clocked Five receipts roughly 699 KB (synthetic) plus up to 24KB minute records per asset and 12 compact quote receipts each; actual size and cadence after enabling are UNKNOWN. Existing GitHub 120 s cadence is retained; no server or new polling loop is part of this task.

## Offline validation outcome

The distinct post-PR61 holdout contains 47 route receipts, 46 rejected, 15 causal geometry candidates, 10 initial economic passes, 6 deduplicated conditional chart paths. 5 paths neither SL nor TP during the next 15 minutes and 1 right-censored; no modeled executable P&L. Exactly one new same-revision native PAPER admission (`LTC SHORT`, Market Regime) was still open at cutoff. Thus same-revision realized WR/PF/EV/MDD remain UNKNOWN. One carryover SUI SHORT STOP −2.1546 USDT recorded; independently reproduced native terminal and LTC entry sizing, no new risk breach. The conservative offline path model explicitly refuses incomplete horizon metrics, missing funding or source, and does not transform chart price into executable fills. See `HOLDOUT_ROUTES.md` and `EXECUTION_EVIDENCE.md`.

Multi-month full executable MEXC replay: HOLD/INSUFFICIENT DATA. Official free static archive verified as spot only; no independently verified longitudinal Futures trades/BBO/OI/settlement/effective-spec sample across months. Source audit is in `research/mike_core12/MARKET_DATA_AUDIT.md`; never substitute Binance or spot. The Git-native ledger has a much shorter span (~3.4 days) and incomplete raw source proof. Existing free GitHub cadence is acceptable; if approved, deploy only separately reviewed passive data-proof code and collect new causal receipts on all seven instruments. Do not activate the stacked server/fast owner experiments or infer trading readiness from delayed research evidence.

## New passive switches

`MOON_OI_RECEIPT_HISTORY_ENABLED=1`: bounded raw public MEXC ID receipts from already fetched data with original quote clock, exact single-page closed-minute reconciliation, retained across existing GitHub ordinary runs; delayed exact observed quote interval is never backdated to an older admission or Five decision. Status RAW_MINUTE_UNPROVEN, CONFLICT_ID or SCAN_GAP remains UNKNOWN.

`MOON_FIVE_CAUSAL_SEQUENCE=1` (also requires existing `MOON_FIVE_MARKET_SOURCE_PROOF=1`): binds each source and causal eligible historical prefix, rejects duplicate or revised/later evidence, validates 14-minute Delta chain. Full independent continuous OI/Five still UNKNOWN. Two ordinary native fixture cycles with all three flags ON vs OFF have equal mocked calls, positions, closed, stats, route rows/measurement histories after removing only additive proof fields; no trading consumers.
