# CORE12 — raw Delta14 and quote-to-quote OI receipt retention (Draft/OFF)

## Verified historical evidence, not a trade replay

Frozen ordinary MEXC PAPER state `700760360ad8e104ee02b79154824dfb4ea41187`, Git blob `66aaa0b3aba56c28c49b5783965d82bff044a802` (locally retrieved from exact commit and re-hashed). 120 retained minute measurements and 60 quote observations on each of seven assets; 413 adjacent quote pairs, 406 mature by snapshot cutoff. The chosen mature pairs overlap boundary minutes and are NOT independent trading opportunities.

| Asset | Mature pairs | Complete native exact-volume M1 evidence | All strict |
|---|---:|---:|---:|
| SOL | 58 | 58 | 33 |
| LINK | 58 | 58 | 0 |
| LTC | 58 | 58 | 0 |
| APT | 58 | 58 | 1 |
| ORDI | 58 | 58 | 0 |
| SUI | 58 | 58 | 1 |
| NEAR | 58 | 58 | 1 |
| Total | 406 | 406 | 36 |

370/406 complete exact-volume pairs include at least one sparse or balanced/non-strict M1 (the native strict volume/participation gates remain unchanged). All 406 lack preserved historical ticker-price proof and original raw trade identities. **Verified raw aligned Delta/OI intervals = 0/406.** This is an opportunity for improved prospective receipts, not a raw historical result, not measured performance after activation. The snapshot retains aggregates only. The original provider's internal holdVol update time is not independently exposed; even a clocked ticker/OI pair represents the MEXC ticker payload timestamp ONLY.

Reproduction: `python -m research.core12.oi_receipt_opportunity <exact JSON blob>` and compare `oi_receipt_opportunity.json`. All inputs local/immutable GitHub; no exchange request.

## Defect and optional candidate

Existing delayed OI diagnostic depends on a single current REST page carrying every touched M1 token, including already-closed boundary minutes, and every minute passing the native ≥10 trades gate. A two-minute scan can observe complete raw IDs in different ordinary REST pages. Later rolling pages may no longer carry prior IDs. Also, repeated `Market.quotes()` accesses can stamp a new local `received` despite an unchanged cached ticker payload. Original `Market.get()` receipt exists on the same in-process cache; the candidate binds exact unique symbol, exact ticker timestamp/last price/holdVol/bid/ask, original REST receipt (never re-stamped), actual scan identity and digest. The earlier diagnostic, native count thresholds and current trading logic are not touched.

Under `MOON_OI_RECEIPT_HISTORY_ENABLED=1` (default OFF):

- Use only existing REST1000 deals + existing exact raw closed M1 kline and ticker cache with original receipt clocks. No new GET/WS or server infrastructure. Recover independent raw IDs only from one whole, exact-volume, native-split-confirmed minute page. Require matching OHLCV/units, positive finite trades, exact opaque ID/time and side; no pooling partial pages, no fabricated missing volume. Retained receipt clock/digest does not claim independent provider provenance; raw transport authenticity remains UNKNOWN.
- Keep at most 18 minutes and 24,000 bytes of raw minute metadata **per asset** plus ≤12 compact quote receipts, whole-witness cap/drop, conflict tombstones prioritized. No market or canonical trading ledger value modified. Diagnostic state is added only ON and is bounded; no archive service or durable cross-host new requirement. When cap reached, exact proof is UNKNOWN, not partially promoted. Corrupt history resets diagnostic namespace, not trading state.
- Compare duplicate identities across partial and full pages and previous exact receipts (even new occurrence outside rolling window), reject incompatible content or malformed duplicate; never resurrect a known in-window conflict. Do not mix symbols or use missing quote clocks. A missing scan gap >150s resets delayed quote chain, not active bot or trade history.
- Independently calculate exact observed Delta14 only for 14 current closed contiguous minutes with distinct raw IDs. Still separate from native votes. Compute quote-to-quote trade volume only for newest two prior consecutive scan points, with all touched boundary minutes fully known; millisecond ties UNKNOWN. The interval is intentionally delayed; `known_ms` is the current cutoff and `source_known_ms` is the latest constituent availability. It cannot be backdated into past Five/admission decisions or retroactively certify a past entry. All outputs `RESEARCH_ONLY_NO_TRADING_VOTE`; no new gate or scoring.
- Entire feature OFF returns before any new state/row mutation. Offline native fixture parity for decisions, rows minus diagnostic fields, native measurements, positions, closed, used, account stats and calls exact.

## Verification

`python -m unittest -v test_core12_oi_receipt_history`: 14 Python tests, including real-code native fixture, exact complete interval only obtainable by combining **whole** verified minutes across pages, NO union of partial pages, original clock bound, raw opaque integer IDs, all-14 research aggregate, low-count not upgraded, missing cache/future clock, same/cross-scan conflict including outside wanted range and malformed ID, cap and gap, quote/malformed history binding, byte-bounded retention, no extra simulated calls. Before/after actual live coverage remains UNKNOWN until separate activation and collection; do not claim profit improvement.
