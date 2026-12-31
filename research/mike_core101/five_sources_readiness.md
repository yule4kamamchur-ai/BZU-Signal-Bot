# CORE10.1 №2 — Five Elements point evidence and decision clocks

Base Draft PR56 198f1d863521f8be855269e6cdfd3ca7fd69f36a. Native runtime still
3eb89f2e0954e7eb163ae27aed4096df79e953e8. Read-only 14 consecutive immutable
native blobs c33ec2ee→72bc4b8c, **31.12 22:08:39–22:34:39 Kyiv**, 98
asset-decision rows, exact Git blob hashes recomputed. Manifest hash in
five_sources_results.json. No new exchange GET or activated trade logic.

## Actual evidence

490/490 native Five Elements Z numbers (including missing values) exactly
reproduced from same snapshot aggregate histories. Native code computes
30 prior **observations**, not 30 consecutive M1. All 98 volume, OI, basis
and stability windows have 30 observations with exactly 29 skipped nominal
minutes; Delta windows have 0–100 skipped nominal minutes. This is the
current sparse-sample distribution, not a contiguous 30-minute claim.
Delta native ≥24 samples in 42/98 rows, but source-clock-checked historical
subset ≥24 in 34/98 and finite clock-only z in 23/98. OI quote receipt
clocks ≥24 in 98/98; no source-known clock for raw volume or spot-basis candle
receipt or USDC proxy should be silently borrowed from the contract ticker.

| Point source result | Rows |
|---|---:|
| Native finite Z coverage 5 / 4 | 25 / 73 |
| Native finite Z coverage 5 without strict Delta receipt chain | 11 |
| Actual current strict M1 + exact strict 14-minute Delta windows with each receipt and first-verification clock known by decision | 14 |
| Current low-count strict minute / exact aggregate contains thin minutes | 72 / 12 |
| OI positive same-price quote-pair-clock proof | 98 |
| Volume ratio reconstructed from contiguous 21 closed nominal M1 values; raw kline source clock unavailable | 98 |
| Archived spot-basis value reported, raw matched pair not separately archived | 98 |
| USDC price proxy available, no original source clock/dominance equivalence | 98 |
| Present spot ratio reconciles to buy/sell/delta/coverage | 68 |
| Spot ratio absent | 30 |
| Full native source clock count 2 / 1 | 14 / 84 |

Native CORE DEALS_14_OI 14/98, all 14 independently source-clock-compatible
in this as-of sample. A complete set of finite Z numbers is not a complete
set of verified entry factors, much less proof all five support the
direction. Clocks for OI validate **two sampled points**, not continuous
OI or perfectly aligned intraminute trade-flow path. Actual Delta factor
receipt time is the latest valid source-known time across all 14 minutes.

### Actual Five Elements strategy progression

30 same-decision setup reviews across 10 distinct setup IDs, nine provisional
reviews. Native observed=5 in 14, observed=3 in 16; all five true in **0**.
First incomplete stage: TOUCH18, REACTION4, FLOW5, OI3. No PRICE_REVIEW setup.
Votes volume3 true/27 false, delta4 true/10 false/16 absent, OI5 true/9
false/16 absent, basis/stable each30 true. No actual-ready Five Elements
population from which to measure a 2–3s execution target. These are repeated
observations, not 30 independent trades; no implied entry decision or profit.

### Specific alias edge and bounded fix

Base zenalgo_data.enrich creates flow=dict(current, ...) before spot
revalidation. A prior scan of the same minute can leave stored
spot_ratio_actual/spot_delta even when the current spot receipt does not
provide spot_buy/spot_sell; native zenalgo_math.extended can then consider
paired merely because the ratio and perpetual flow are non-null. This is
a causal source-proof concern, not an observed live trade bug: 0/68 actual
reported spot pairs showed missing or mismatched components in the audited
cohort. Synthetic witness in test_core101_five_sources supplies ratio/delta
without current buy/sell; new diagnostic returns MISSING_CURRENT_COMPONENTS
and ratio null. No native spot flow behavior is changed by this patch; the
source owner may separately verify/fix the actual persistence edge. No
duplicate work or claim of profit improvement.

## Implementation

One bounded optional research_v5_sources receipt under
suite.modules["Five Elements"].metrics, after actual decision time in the
journal, before existing observe/admit. Flag
MOON_FIVE_FACTOR_SOURCE_DIAGNOSTICS=1, absent/off by default. It records
native votes intact, source status and separate nominal close, actual
receipt/known clocks, delta strict-window reasons/thin counts, OI quote
pair, volume/basis/stable missing-clock distinction and per-field prior
sample provenance. Fail-safe constant DIAGNOSTIC_ERROR on optional
calculation error (no raw exception leak). Future ineligible minutes do
not rewrite prior eligible-prefix receipt. No change to thresholds,
order decisions, existing votes, history, rank, or capital. No vendor
parity claim.

5/5 new tests PASS: finite-Z != clock coverage, prior late receipt, spot
alias arithmetic, causal prefix and broken OI clock, exact OFF and error
containment. Fixture cycle ON/OFF 7/7 identical native modules, engine,
candidates, status/reason and ledgers after deleting exactly the one
opt-in receipt. Fixture cannot establish live timing or efficacy.

## Reproduce

    python -m research.mike_core101.five_sources_audit /path/to/frozen/native-json /path/to/manifest.txt
    python -m unittest test_core101_five_sources -v

**GO only for Draft optional source diagnostics. NO-GO for altering Five
Elements, thresholds, or activating execution from this result.**
