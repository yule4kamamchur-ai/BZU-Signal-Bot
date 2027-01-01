# MOON V3 CORE 11.1 continuation — Draft / OFF

Start from the last published work of the main engineer: PR62 `507ba7cfd9587cb4d175f30fb9e623ce6ae9df4a`, not a second merge of PR56–60. Active main `bf38f7f30ff300ca7ca8b94afc5bc5b7fb5704d9` contains authorized PR61 credit. Original conversation stopped without a completed CORE11.1 response; no PR63 existed at takeover. The previous completed 426-test integration was reconstructed from the verified PR60 tree and 22 individually SHA-verified changed blobs of PR62; independent baseline tests reproduced 426/426.

## Active PAPER as of takeover (08:51 Kyiv)

Read-only immutable `zenalgo-state` commit `5a80980f779681259afac825531bfcc061e8fc98`: balance 100, equity 97.52378, equity-based trading PnL −37.619758899679844 (cash contribution excluded; closed ledger net −35.14291336025988, unrealized −2.47622), 38 closed, WR 26.3158%, PF 0.44336455, recorded MDD 45.16607, 2 APT/SUI SHORT positions, reserved risk 4.30422 <= 5, 7 instruments, HTTP429 0. The one-time cash credit was 35.14353889967988 (64.85646110032012 -> 100); receipt preserved. No additional capital credit, reset, position, config, or main change. No live venue orders or API GETs.

## Regime sensitivity (offline)

24 immutable ordinary scan snapshots selected at every tenth item from the existing publication evidence; 168 symbol-by-scan observations, 168 distinct first symbol/M5 pairs, all independently reproduce native Squeeze width, ROC, compression and expansion. Same published threshold, range and M5 clock; substitute previous completed-window ATR for current ATR to test inflation by the breakout itself. Native compressed 142/168; alternative 142/168; 2 individual compression classifications flip, zero expansion flips (3 each). This does not explain high compression prevalence or establish a better trading regime. No threshold tuning or regime-label change. See `regime_results.json` exact commit manifest and `regime_sensitivity.py` reproduction.

## Scope and readiness

No live changes; all operational feature switches remain OFF. All tests are isolated PAPER fixtures or retrospective native evidence; never treat as actual live attribution or full MEXC profitability. For the initial 12 objectives, engineering status must be kept separate from live proof:

| Objective | Evidence at handoff / further work |
|---|---|
| Real Delta | aggregate 98/98 vs native strict 14/98 in 14-scan study; proxy sign 59/98; exact OI 0/98; durable archive V2 OFF, live coverage not improved |
| Setup Memory | causal sequence persists under earlier stack; actual sequence efficacy and readiness latency UNKNOWN |
| Entry blockers | two Avenger native tolerance reactions reproduced; causal OB formation clock preventive fix OFF; 8/8 NO_STRUCTURE confirmed, no weakening |
| Fast execution | single SQLite WAL authority native full scan and STOP+admission, outbox; 20 local fixture transitions p95 6.28ms; real hosted 2–3 s not proven |
| 10-strategy independence | previous 32 native route fixture cases and independent own predicates; no live economic validation |
| Five Elements | 20/21 current market-factor source clocks in fixture without new GET; historical z and exact OI proof UNKNOWN |
| Momentum | no raw pass in prior 1680; both sides mathematically reachable on actual synthetic OHLCV; Sniper outside EU/US hours in cohort; no forced entry |
| Market Regime | prior-ATR sensitivity above, no reliable independent regime labels |
| ZenAlgo mathematics | 21 reference model audit; proprietary row parity UNKNOWN |
| Position management | reproduced delayed-row funding omission; default-OFF guard and finite source frontier; no automatic historical repricing or health exits |
| Full backtests | missing complete multi-month MEXC raw/timestamps/BBO/funding/specs; no fabricated PF |
| Graphs/visualization | previous real-browser and mobile audit; exact proprietary pixels UNKNOWN |

Production HOLD pending a durable persistent single-owner host or equivalent authoritative storage, verified closed-M1 and actual funding schedule/settlement source, fresh original WS clocks with durable continuity, controlled runner handoff and read-only Git publication, explicit owner GO and actual live measurements. No paid service purchased.

## Candidate switches (all default OFF)

`MOON_DURABLE_OWNER_JOURNAL_ENABLED`, `MOON_OWNER_FRONTIER_V2`, `MOON_FUNDING_CONTINUITY_GUARD`, `MOON_PUBLIC_ARCHIVE_V2` (requires earlier `MOON_PUBLIC_ARCHIVE`), `MOON_CAUSAL_BLOCK_REACTION`, `MOON_FIVE_MARKET_SOURCE_PROOF`. The funding guard can stop ordinary publication while proof is unavailable, so specifically HOLD that switch until recovery is designed.

Local benchmark: 20 separate seeded native STOP+admission fixture decisions persisted into SQLite, median 5.51ms / p95 6.28ms / max 9.26ms; separate local bare Git projection median 42.24ms / p95 48.31ms / max 49.03ms. Setup excluded, no WS or hosted wire, not evidence of real market execution speed. See `local_latency.json`. Each temporary authority already held a coherent native generation; real persistent host and data receipts remain prerequisites.
