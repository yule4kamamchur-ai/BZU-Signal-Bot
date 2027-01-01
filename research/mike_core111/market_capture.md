# CORE11.1 market intake and archive integrity (Draft/OFF)

Base exact PR62 `507ba7cfd9587cb4d175f30fb9e623ce6ae9df4a`. No exchange requests, decision consumers, trading thresholds, orders, ledger, production flags or active PAPER changed. This is a prospective native public socket archive candidate only. It requires both `MOON_PUBLIC_ARCHIVE=1` and `MOON_PUBLIC_ARCHIVE_V2=1`; both are OFF by default. Removing the V2 switch returns the PR62 archive exactly, and removing the original switch disables both.

## Proven PR62 defects and fixes

* PR62 calls flush then marks stopped on cap; if the asynchronous write is busy, flush returns, leaving previously accepted queued data behind. Its unref timer also cannot keep the process alive for final partial segments. V2 maintains separate intake/committed counts, queues accepted rows through in-flight writes, drains on graceful end, and explicitly marks capped sessions. The legacy behavior remains untouched when the new switch is OFF.
* Each independently bounded stream has a unique session/sequence, exclusive local writer lock, 1 MiB queue ceiling by default, rotated 256 KiB target payload segments, cumulative 64 MiB stream directory budget including conservative header/manifest allowances. A stream stops rather than deleting old data. A single unusually large accepted frame may exceed the segment payload target, but not the queue or cumulative cap. A final file is linked atomically without overwriting; file and directory are fsynced. Incomplete temp files, missing terminal manifest, sequence gaps, invalid file types, unexpected segment set, checksum mismatch, or wrong chain are never treated as a clean archive. SHA-256 detects corruption of checked content, not source authenticity against an attacker able to rewrite all content.
* Each segment binds session, stream, part, first record, count, previous digest, raw-body digest. Terminal manifest binds accepted/committed counts, last digest, reason, and timestamp. `CLOSED` means local orderly intake shutdown only; `DISK_CAP`, `QUEUE_CAP`, `IO_ERROR`, `INCOMPLETE` or explicit gaps must not be interpreted as venue completeness. `IO_ERROR` may leave an integrity-verified prefix, never a complete session.
* V2 writes exact original wire text (including very large trade IDs), original receiver timestamps, lifecycle open/close, control frames and explicit parse/non-text/socket error records alongside the existing collectors. No new socket/API requests. The tape process handles SIGTERM/SIGINT only when V2 recorder exists and awaits its own book/deals drain before exiting. The workflow's parent shell must wait for that child on termination if this optional mode is eventually enabled.
* Clean shutdown releases its writer lock after manifest durability; restart on the **same retained local directory** accounts already written files. Abnormal termination leaves the lock fail closed. A verified supervisor must reconcile the prior session before clearing abandoned lock metadata; no heuristic lock takeover or archive deletion. Separate hosted runners currently have ephemeral storage, so no cross-runner durable retention or archive upload is assumed. Durable owner-approved storage, graceful runner wait, capacity reconciliation and retention policy are prerequisites; no second writer, paid service or automatic deployment added.

## Offline replay

`verifySession(dir, stream, id)` validates byte/sequence/chain/manifests and exposes disconnect intervals and gaps, but explicitly returns provider completeness UNKNOWN. `replayMinute(dir, id, symbol, {start, known_ms, volume}, cutoff)` consumes a verified non-IO-error deals session with causal closed-bar volume proof (bar milliseconds/known time, original received times, no data beyond cutoff). It deduplicates exact opaque IDs and rejects conflicts, malformed deals and volume disagreement. Exact volume is a corroboration of observed prints, never proof of whole-exchange delivery. Low-count exact volume is labeled `EXACT_VOLUME_LOW_COUNT`, not promoted to a strict trading vote. One session only, no REST/WS synthesis, no cross-session aggregation, no assumption missing = zero. This reader has no trading consumer.

## Native frozen prior evidence (PR62 manifests, not post-activation)

Source `research/core11/observations.json`, `validation.json` with 240 ordinary cycles / 1680 asset-decision rows (00:16:55–08:14:55 Kyiv 01.01). The old state has no raw trade identity or reconnect completeness evidence, so independent raw source attribution remains UNKNOWN. Exact volume appears across all fourteen-minute research windows; this is evidence against assuming every LOW_COUNT means missing volume, but it does not distinguish WS omission, provider trade aggregation, REST cap or true activity at raw identity level.

| symbol | exact M1 | strict M1 | LOW_COUNT | WS latest witness | strict Delta14+OI | aggregate14 incl thin (research only) |
|---|---:|---:|---:|---:|---:|---:|
| SOL | 240 | 215 | 25 | 30 | 124 | 240 |
| LINK | 240 | 21 | 219 | 27 | 0 | 240 |
| LTC | 240 | 2 | 238 | 12 | 0 | 240 |
| APT | 240 | 13 | 227 | 18 | 0 | 240 |
| ORDI | 240 | 0 | 240 | 24 | 0 | 240 |
| SUI | 240 | 60 | 180 | 0 | 0 | 240 |
| NEAR | 240 | 66 | 174 | 1 | 0 | 240 |
| total | 1680 | 377 | 1303 | 112 | 124 | 1680 |

All 1680 current OI points valid per PR62 but independently time-aligned voting intervals and raw WS completeness remain UNKNOWN. Native strict coverage 124/1680 = 7.38% unchanged. Aggregate14 research window count is not a vote, improvement or actual new collection. Post-activation real coverage remains UNKNOWN, because V2 is OFF.

Reproduce new offline checks with `node test_core111_capture.cjs`, `node test_watch.cjs`, and `python -m unittest -v test_core111_capture`. Test covers cap drain during active write, single local writer, clean and missing terminal record, byte tamper/missing segment, no deletion/restart budget, raw exact IDs beyond JS safe precision, duplicate/conflict, volume mismatch and causal cutoff. Existing watcher confirms default behavior and PR62 archive flag unchanged.
