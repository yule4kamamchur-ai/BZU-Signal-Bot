"""Retention for the write-only research archive (Atlas accumulation cleanup).

Only two high-volume diagnostic streams are ever pruned:
  - opportunity_observations
  - microstructure_samples
Both are documented as write-only in live algorithms (mexc_storage_v1716).
Trade evidence streams (probe_history, probe_unfilled, opportunity_resolved)
are NEVER touched. Hot lists in multi_scanner_memory.json are NEVER touched.

Safety model
  * Only a contiguous prefix of the OLDEST chunks can be dropped, and only when
    the newest row inside the chunk is older than the cutoff.
  * The newest KEEP_MIN_CHUNKS chunks of every stream always stay.
  * The manifest keeps the cumulative `count`; a new `pruned_count` records how
    many rows were dropped, so `read_stream` / `archive_health` stay consistent
    and future chunk start offsets / file names never collide.
  * The manifest is rewritten atomically BEFORE any file is deleted. A crash can
    only leave orphan files, never a manifest pointing to missing chunks.
  * Chunk files that are already MISSING at the very head of a prunable stream are
    dropped from the manifest as well (repair of an archive that lost its oldest
    chunks). A missing file anywhere else, or any corrupt chunk, makes it refuse.
  * Refuses to run when the archive is not fully valid (SHA256) beforehand, or
    when rewriting multi_scanner_memory.json would change anything except the
    manifest (byte-exact round-trip check).
  * Verifies the whole archive again afterwards.
"""
from __future__ import annotations
import argparse, gzip, json, os, sys, tempfile, time
from pathlib import Path

from mexc_storage_v1716 import KEY, ARCHIVE
from mexc_storage_v17181 import archive_health

DAY = 86_400_000
PRUNABLE = ('opportunity_observations', 'microstructure_samples')
DEFAULT_DAYS = {'opportunity_observations': 14, 'microstructure_samples': 45}
KEEP_MIN_CHUNKS = 4


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _row_ts(row):
    if isinstance(row, str):               # microstructure samples are stored as compact JSON strings
        try:
            row = json.loads(row)
        except ValueError:
            return None
    if isinstance(row, dict):
        v = row.get('ts')
    elif isinstance(row, (list, tuple)) and row:
        v = row[0]
    else:
        v = None
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def chunk_bounds(path):
    """(oldest_ts, newest_ts) of a chunk, or (None, None) when unreadable."""
    obj = json.loads(gzip.decompress(Path(path).read_bytes()))
    stamps = [t for t in map(_row_ts, obj['rows']) if t is not None]
    return (min(stamps), max(stamps)) if stamps else (None, None)


def plan(memory, directory, now_ms, days=None, keep_min=KEEP_MIN_CHUNKS):
    """Return per-stream prune plan. Reads chunks only to learn their time span."""
    days = {**DEFAULT_DAYS, **(days or {})}
    streams = memory.get(KEY, {}).get('streams', {})
    out = {}
    for name in PRUNABLE:
        meta = streams.get(name)
        if not meta:
            continue
        cutoff = now_ms - int(days[name] * DAY)
        chunks = meta.get('chunks', [])
        drop = []
        for ref in chunks[:max(0, len(chunks) - keep_min)]:
            path = Path(directory) / ref['file']
            if not path.is_file():
                drop.append(ref); continue  # already gone from disk: repair the manifest
            try:
                _, newest = chunk_bounds(path)
            except (OSError, ValueError, KeyError, EOFError):
                break                      # unreadable: stop, never skip over it
            if newest is None or newest >= cutoff:
                break                      # contiguous prefix only
            drop.append(ref)
        keep = chunks[len(drop):]
        size = lambda refs: sum((Path(directory) / r['file']).stat().st_size for r in refs
                                if (Path(directory) / r['file']).is_file())
        out[name] = dict(retention_days=days[name], cutoff_ts=cutoff, chunks_total=len(chunks),
                         drop_chunks=len(drop), drop_rows=sum(r['count'] for r in drop),
                         drop_missing_files=sum(not (Path(directory) / r['file']).is_file() for r in drop),
                         drop_bytes=size(drop), keep_chunks=len(keep), keep_rows=sum(r['count'] for r in keep),
                         keep_bytes=size(keep), drop=drop)
    return out


def apply_plan(memory, plan_, directory):
    """Mutate manifest in `memory` only; returns list of files to delete AFTER the write."""
    files = []
    for name, p in plan_.items():
        if not p['drop_chunks']:
            continue
        meta = memory[KEY]['streams'][name]
        meta['chunks'] = meta['chunks'][p['drop_chunks']:]
        meta['pruned_count'] = int(meta.get('pruned_count', 0)) + p['drop_rows']
        meta['pruned_chunks'] = int(meta.get('pruned_chunks', 0)) + p['drop_chunks']
        meta['pruned_until_ts'] = p['cutoff_ts']
        files += [Path(directory) / r['file'] for r in p['drop']]
    return files


def _atomic_write(path, text):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix='.retention-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def run(memory_path, mode, days=None, now_ms=None, keep_min=KEEP_MIN_CHUNKS):
    memory_path = Path(memory_path)
    directory = memory_path.parent / ARCHIVE
    raw = memory_path.read_text(encoding='utf-8')
    memory = json.loads(raw)
    if _dump(memory) != raw:
        raise SystemExit('REFUSED: memory file would not round-trip byte-exact; nothing changed.')
    before = archive_health(memory, directory, verify=True)
    p = plan(memory, directory, int(now_ms if now_ms is not None else time.time() * 1000), days, keep_min)
    repairable = {r['file'] for v in p.values() for r in v['drop'] if not (directory / r['file']).is_file()}
    if before['invalid'] or set(before['missing']) - repairable:
        raise SystemExit('REFUSED: archive is not valid before cleanup: ' + json.dumps(before)[:500])
    report_pre = dict(before, repairable_missing=sorted(repairable))
    report = dict(mode=mode, archive_before=report_pre,
                  streams={k: {a: b for a, b in v.items() if a != 'drop'} for k, v in p.items()},
                  untouched=[k for k in memory.get(KEY, {}).get('streams', {}) if k not in PRUNABLE])
    total = sum(v['drop_bytes'] for v in p.values())
    report['will_free_bytes'] = total
    if mode != 'clean' or not any(v['drop_chunks'] for v in p.values()):
        return report
    files = apply_plan(memory, p, directory)
    _atomic_write(memory_path, _dump(memory))          # manifest first ...
    for f in files:                                     # ... files second
        try:
            f.unlink()
        except FileNotFoundError:
            pass
    after = archive_health(json.loads(memory_path.read_text(encoding='utf-8')), directory, verify=True)
    report.update(archive_after=after, deleted_files=len(files))
    if after['status'] != 'OK':
        raise SystemExit('FAILED post-check: ' + json.dumps(after)[:500])
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--memory', type=Path, default=Path('multi_scanner_memory.json'))
    ap.add_argument('--mode', choices=('preview', 'clean'), default='preview')
    ap.add_argument('--observations-days', type=float, default=DEFAULT_DAYS['opportunity_observations'])
    ap.add_argument('--samples-days', type=float, default=DEFAULT_DAYS['microstructure_samples'])
    ap.add_argument('--keep-min-chunks', type=int, default=KEEP_MIN_CHUNKS)
    a = ap.parse_args(argv)
    if a.observations_days < 3 or a.samples_days < 3:
        raise SystemExit('REFUSED: retention below 3 days is not allowed.')
    rep = run(a.memory, a.mode, {'opportunity_observations': a.observations_days,
                                 'microstructure_samples': a.samples_days}, keep_min=max(1, a.keep_min_chunks))
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
