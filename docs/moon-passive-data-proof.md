# MOON passive data proof — isolated optional evidence

The existing ordinary PAPER scan remains the only owner. It records the original decision cutoff for each instrument and processes these optional diagnostics only **after** native admissions, closes, management and accounting. The collector reads already cached market responses and native measurement rows; it makes zero exchange requests and has no trading authority. No server, cadence, risk, strategy, order, position, history, or dashboard projection change is introduced.

## Operation and rollback

- Default: OFF. Existing GitHub Actions repository variable `MOON_PASSIVE_DATA_PROOF_ENABLED` is absent or any value other than literal `1`; the collector performs no processing.
- Owner-approved ON: set that repository variable to literal `1`. No new workflow/job or secret is required.
- Rollback: remove the variable or set it to `0`. Existing bounded diagnostic metadata remains unchanged on subsequent OFF cycles; no native history is deleted.
- The canonical state namespace `moon_passive_data_proof_v1` is storage-isolated, **not a privacy boundary**. It contains only market evidence, is excluded from the separate dashboard projection and is never added to trading signal/position/closed/event records. Existing canonical-state publication behavior is unchanged.

## Exact bounds

| Component | Limit |
|---|---:|
| Raw OI prints | 14 latest closed minutes, whole receipts only; 15,000 compact JSON bytes per symbol |
| Raw ticker points | 3 adjacent ordinary scan observations; gap >150 s resets quote continuity |
| Five provenance | Latest current + 30 finite native samples per factor, union only; bounded 20 KiB maximum, reduced dynamically |
| Full diagnostic symbol entry | 36 KiB |
| Complete canonical namespace, including root key | 448 KiB |

Bounds use the existing state writer's compact UTF-8 JSON settings. The Five record stores exact millisecond offsets from the nominal close/decision (not rounded timestamps), field codes `v/d/o/b/s` and two full SHA-256 digests in a compact base64url string: original source commitment and native binding. It does not duplicate native OHLCV, trade history or measurement windows.

Exact raw-ID aggregation uses a single complete REST page corroborated by actual cached closed M1 and native economic receipts per minute. Never combine partial pages, treat an absent print as zero, infer missing receipts, or certify cross-minute conflicting IDs. Whole oldest proofs may be evicted; any missing receipt or oversized source results in UNKNOWN, not a synthetic confirmation. Higher-frequency raw pages may not fit the cap; sparse/evicted Five records cannot establish full historical distribution coverage. Original native histories remain intact.

A Five current clock or matched native z-score is not independent exchange authentication, evidence of complete aligned OI/tick flow, vendor parity, or any trading vote. A ticker's timestamp is only the ticker payload timestamp, and an OI pair is only a nominal quote pair. All new evidence is prospective.
