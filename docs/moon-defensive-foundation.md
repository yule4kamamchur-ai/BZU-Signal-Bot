# MOON V3 — Foundation (Draft, not an activation)

Base: `d8da8405cd06ca549fda01657540330f0a19d9cc` (funding-only PR66 already merged separately). This branch changes only prospective entry admission for the three independently testable switches. The candidate Python config defaults True as requested; the PAPER workflow normalizes each GitHub Actions repository variable so absent, empty or any value other than `1`/`true` is OFF. **Do not merge or activate without owner GO.** Explicit `0` disables each independently. For all-OFF baseline tests, the CI environment sets all three to `0`; dedicated tests explicitly exercise ON and OFF. Neither funding nor PR65 variables are overridden.

| Switch | Veto reason | Scope |
|---|---|---|
| `BLOCK_SHORT_BTC_UP` | `SHORT_BTC_UP` | SHORT only; closed, contiguous 25-bar BTC native H1 macro proof matching that decision's macro, up by native threshold |
| `BLOCK_SHORT_LONG_CLOSE` | `SHORT_LONG_CLOSE` | SHORT only; adjacent, independently signed native price and OI quote pair both falling, causally bound to the decision |
| `REQUIRE_CONFIRMED_M1_DELTA` | `M1_DELTA_UNCONFIRMED` | Both sides, verified actual DEALS by REST/WS (not OHLCV proxy), exact synchronized closed M1, at least 10 prints, coverage 95% minimum, no conflicts, finite payload with receipt and availability clocks <= original decision; no added direction-sign requirement |

If BTC or OI proof unavailable, the observed source status and explicit UNKNOWN cause are recorded, not a positive/negative vote and not an invented veto. Multiple simultaneous veto reasons are retained, with primary reason priority BTC then OI then Delta. Owner admission checks the selected side after native economics/risk and before mutation of positions/used; read-only fast preview also rejects when proof fails. Native slots remain two. No route removed; no changes to exits, position supervision, NO_STRUCTURE, optional Setup Memory, tick/TTL, leverage, risk, asset list, existing ledger/credit, or funding. No new exchange GET.

## Frozen research comparator and frequency caution

As-of baseline observation `ba9219b332e6d58a10f528eb1424b5e22b5d2093`, 2027-01-01 11:24:55 Kyiv (39 historical closures, realized net -37.29751336 USD excluding credit). It is NOT a clean live epoch for this Draft. Start a distinct prospective attribution cohort only after explicit owner authorization, using first ordinary immutable runtime commit carrying the actual new revision and actual flag combination, its UTC timestamp and identity. Keep prior ledger and open positions intact, do not retroactively assign prior entries to a new strategy epoch.

Frozen 39/39 actual fills across mixed old revisions; removing old outcomes without replacement yields: BTC-UP-alone 26 retained, net -11.7552, PF .70385; LONG_CLOSE-alone 31 retained, net -19.31994, PF .59164; historical native strict Delta alone 16 retained, net -4.54809, PF .80056; all three 10 retained, net +8.92389, PF 1.95627, WR 60%. Combined loses -2.03697/PF .78172 without single +10.96086 NEAR win. Older strict source criteria did not prove all new source clock requirements; hence counts are an *exploratory upper comparator*, not exact replay or expected live results. No substitute fills, no prospective profitability claim.

Historical Delta-only retained counts: SOL4 NEAR4 SUI6 LINK2, ORDI/APT/LTC0. Combined comparator SOL3 NEAR3 SUI4 LINK0, ORDI/APT/LTC0. Actual live coverage and pair activity UNKNOWN; sample one recent immutable live snapshot `f47335266d844db2bd9edd0490edc06feb6fade4` validated 1/7 (SOL) by new strict receipt, other six proxy LOW_COUNT. Do not narrow the asset universe or weaken the evidence threshold to manufacture trades. Retain experiment per flag and separate simultaneous veto reason tags. Do not enable all three together by default in hosted PAPER.

`INVALIDATED` remains read-only passive A/B; not an auto-exit. Historical five same-cycle quote proxy improvements +6.65, newer two post-trigger archived BBO model improvements +2.6955; evidence is observational and not venue execution. Evaluate after 12–15 comparable distinct events with negative or positive evidence, not automatically.
