# CORE 11.1 — #4 funding/M1 and execution safety

Base: Draft PR62, `507ba7cfd9587cb4d175f30fb9e623ce6ae9df4a`. This is a candidate for independent review, **not deployment**. Both new switches OFF. All economic parameters, positions, and ledger history unchanged.

## Reproduced failure

The native `Market.settlements(k, since)` filters on `since < settleTime//1000 <= now`. The current whole-second `checked` cursor advances even when a provider row is not yet available. In the fixture, a 00:00 settlement is absent in the 00:00:01 history response, then present in the 00:00:03 response. The original native path silently misses the charge forever. This is a reproducible behavior, not evidence of a particular lost real PAPER funding charge. Native entry exactly at the settlement second is also ambiguous with second-only identity.

`MOON_FUNDING_CONTINUITY_GUARD=1` checks the *already fetched* funding history page and initial position cursor against prior ledger rows; identical duplicate provider receipts normalize (native pending duplicates fail safely unless the existing dedup flag has normalized them), conflicting rates, a late omitted row, truncated history, or opening-second tie fail before position mutation. It cannot automatically prove a settlement which the provider has not published yet; nor does it repair prior positions. It may cause the ordinary scan to HOLD without publishing when funding is ambiguous, including an otherwise observed STOP. This is deliberate: an authoritative closure with unknown funding economics cannot safely be finalized. The existing ordinary scan has no partial-account transaction. Do **not** activate this guard until a recovery strategy/source is reviewed; its purpose here is to expose and prevent propagation of unresolved financial chronology rather than fabricate a value or reprice at a later quote.

## Exact prefix contract

`MOON_OWNER_FRONTIER_V2=1` binds an additional immutable `Frontier` to native `ReplayEvidence`. `make_evidence` produces the native replay arguments from actual-receipt shape checks, and OwnerReplayFeed separately rederives all fields before using them. Accepts only:

- exact per-symbol completed REST M1 bars with the original request/receive clocks, contiguous prefix, correct OHLCV, and no bar ending after the executable tick;
- original provider funding schedule receipts from before opening and covering the decision tick, with consistent interval and next settlement; plus original funding history receipt containing actual observed entries at every due boundary through the tick, and an earlier history anchor;
- exact persisted position identity/cursor, old ledger settlement rows matching provider history, chronological known clock, no conflicting or ambiguous timestamps.

The schedule is only an expectation for validating coverage. It never supplies a missing funding rate, and a forecast is not evidence of settlement. A verified midnight/UTC-hour prefix still returns the existing native hour-handoff HOLD from the fast owner; no independent or second owner crosses the fence. Same-hour source replay uses the actual native `advance` and original BBO. If one of two held positions lacks funding proof, the independently verified STOP may produce a protective-only candidate, but equity/free margin stay unknown, the other holding remains byte-equivalent, and no new admission occurs.

## Verification and limits

11 focused tests: both directions, actual native STOP before and after midnight settlement, exact midnight settlement once with JSON restart, absent-then-late provider row, entry/settlement tie, same-hour exact completed M1 and restart, malformed/stale/wrong-symbol/future M1, schedule inconsistency and missing settlement, exact duplicate vs conflict, mandatory receipt binding, and two-position partial protection. The actual native funding calculation remains the existing mark/open-price proxy, not exchange account settlement cashflow proof. No extra GET or live execution.

The current repository's capture/ticker integration does **not** supply the historical/current authenticated provider schedule receipts required here, nor the verified between-scan completed M1 batch. This module is a conservative consumer contract and fail-closed regression; production readiness **HOLD** and actual live coverage **UNKNOWN**. No synthetic tests demonstrate real 2-second availability or profitability.
