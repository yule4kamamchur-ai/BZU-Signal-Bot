#!/usr/bin/env python3
"""Read-only MEXC Futures candle backfill: UTC ms CSV, verified resume and manifest."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

MIN = 60
DAY = 86400
STEPS = {"M1": MIN, "M5": 5 * MIN, "M15": 15 * MIN, "H1": 60 * MIN}
ALIAS = {frame: f"Min{step // MIN}" for frame, step in STEPS.items()}
FIELDS = ("time", "open", "high", "low", "close", "vol")
HEADER = ("ts", "open", "high", "low", "close", "volume")
SYMBOLS = ("SOL_USDT", "LINK_USDT", "LTC_USDT", "APT_USDT", "ORDI_USDT", "SUI_USDT", "NEAR_USDT", "BTC_USDT")
BASE = "https://api.mexc.com/api/v1/contract/kline/"
CACHE_FORMAT = "mexc-futures-kline-v1"
TRANSIENT = {429, 500, 502, 503, 504}


class CollectionError(RuntimeError):
    pass


def midnight(text):
    return int(dt.datetime.combine(dt.date.fromisoformat(text), dt.time(), dt.timezone.utc).timestamp())


def chunks(start, end, step):
    """Full-sized stable shards are 1,440 rows; shard edges align to UTC midnight."""
    size = 1440 * step
    cursor = start
    while cursor < end:
        nxt = min(end, ((cursor // size) + 1) * size)
        yield cursor, nxt
        cursor = nxt


def finite_number(value):
    if isinstance(value, bool):
        raise ValueError("boolean price/volume")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError("non-finite price/volume")
    return num


def normalize(rows, start, end, step):
    out = {}
    for values in rows:
        ts, *vs = values
        if type(ts) is not int or ts % step:
            raise CollectionError("invalid candle timestamp/grid")
        if ts < start or ts + step > end:
            continue  # Some API responses include the unclosed/end boundary candle.
        try:
            op, high, low, close, vol = map(finite_number, vs)
        except (TypeError, ValueError, OverflowError) as exc:
            raise CollectionError("invalid O/H/L/C/V") from exc
        if not 0 < low <= min(op, close) <= max(op, close) <= high or vol < 0:
            raise CollectionError("invalid O/H/L/C/V")
        row = (ts, op, high, low, close, vol)
        if ts in out and out[ts] != row:
            raise CollectionError(f"conflicting duplicate at {ts}")
        out[ts] = row
    return [out[k] for k in sorted(out)]


def decode(payload, start, end, step):
    if not isinstance(payload, dict) or payload.get("success") is not True or payload.get("code") != 0:
        raise CollectionError(f"MEXC API did not return success (code={payload.get('code') if isinstance(payload, dict) else 'invalid JSON'})")
    data = payload.get("data")
    if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in FIELDS):
        raise CollectionError("missing candle arrays")
    if len({len(data[k]) for k in FIELDS}) != 1 or len(data["time"]) > 2000:
        raise CollectionError("malformed or oversize candle arrays")
    return normalize(zip(*(data[k] for k in FIELDS)), start, end, step)


def complete(rows, start, end, step):
    return len(rows) == (end - start) // step and all(row[0] == start + i * step for i, row in enumerate(rows))


def request_json(url):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "BZU-PAPER-candle-research/1"})
    with urllib.request.urlopen(req, timeout=20) as response:
        raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise CollectionError("oversize API response")
        try:
            return json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise CollectionError("response was not valid JSON") from exc


class Fetcher:
    def __init__(self, request=request_json, sleep=time.sleep, now=time.monotonic, max_requests=2400):
        self.request, self.sleep, self.now = request, sleep, now
        self.last = None
        self.calls = 0
        self.max_requests = max_requests

    def __call__(self, symbol, frame, start, end):
        if symbol not in SYMBOLS or frame not in ALIAS:
            raise CollectionError("unexpected symbol or interval")
        url = BASE + symbol + "?" + urllib.parse.urlencode({"interval": ALIAS[frame], "start": start, "end": end})
        for attempt in range(4):
            if self.calls >= self.max_requests:
                raise CollectionError("request budget exhausted")
            if self.last is not None:
                self.sleep(max(0.0, 0.25 - (self.now() - self.last)))
            self.last = self.now()
            self.calls += 1
            try:
                return decode(self.request(url), start, end, STEPS[frame])
            except urllib.error.HTTPError as exc:
                if exc.code not in TRANSIENT or attempt == 3:
                    raise CollectionError(f"HTTP {exc.code}") from exc
                retry = exc.headers.get("Retry-After") if exc.headers else None
                self.sleep(min(60, int(retry)) if retry and retry.isdigit() else 2 ** attempt)
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt == 3:
                    raise CollectionError(f"network error: {type(exc).__name__}") from exc
                self.sleep(2 ** attempt)
        raise CollectionError("retry budget exhausted")


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n")
    temp.replace(path)


def get_shard(cache, fetch, symbol, frame, start, end):
    step = STEPS[frame]
    p = cache / CACHE_FORMAT / frame / symbol / f"{start}-{end}.json"
    identity = [CACHE_FORMAT, symbol, frame, start, end]
    try:
        data = json.loads(p.read_text())
        if data["identity"] == identity:
            rows = normalize(data["rows"], start, end, step)
            if complete(rows, start, end, step):
                return rows, True
    except (OSError, KeyError, ValueError, TypeError, CollectionError):
        pass
    rows = fetch(symbol, frame, start, end)
    if complete(rows, start, end, step):
        atomic_json(p, {"identity": identity, "rows": rows})
    return rows, False


def m3_from_m1(rows):
    """Do not bridge a gap or include an incomplete M3 bucket."""
    vals = {r[0]: r for r in rows}
    result = []
    for start in sorted(t for t in vals if t % 180 == 0):
        part = [vals.get(t) for t in (start, start + 60, start + 120)]
        if all(part):
            a, b, c = part
            result.append((start, a[1], max(x[2] for x in part), min(x[3] for x in part), c[4], sum(x[5] for x in part)))
    return result


def write_csv(out, relative, rows):
    dest = out / relative
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(HEADER)
        w.writerows((r[0] * 1000, *r[1:]) for r in rows)
    tmp.replace(dest)
    with dest.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def collect(start, end, cache, out, symbols=SYMBOLS, fetch=None):
    fetch = Fetcher() if fetch is None else fetch
    report = {"schema": CACHE_FORMAT, "source": BASE, "start_s": start, "end_exclusive_s": end, "timestamp_csv": "UTC milliseconds, candle open", "frames": {}, "errors": [], "complete": False}
    out.mkdir(parents=True, exist_ok=True)

    def record(symbol, frame, step, rows, source):
        relative = f"{symbol}.csv" if frame == "M1" else f"{frame}/{symbol}.csv"
        report["frames"][f"{symbol}/{frame}"] = {
            "file": relative, "sha256": write_csv(out, relative, rows),
            "source": source, "observed": len(rows), "expected": (end - start) // step,
            "first_s": rows[0][0] if rows else None, "last_close_s": rows[-1][0] + step if rows else None,
            "complete": complete(rows, start, end, step),
        }

    try:
        for symbol in symbols:
            for frame, step in STEPS.items():
                rows = []
                for left, right in chunks(start, end, step):
                    added, _ = get_shard(cache, fetch, symbol, frame, left, right)
                    rows.extend(added)
                    if not complete(added, left, right, step):
                        report["errors"].append({"symbol": symbol, "frame": frame, "start_s": left, "end_exclusive_s": right, "missing": (right - left) // step - len(added)})
                record(symbol, frame, step, rows, "native")
                if frame == "M1":
                    record(symbol, "M3", 180, m3_from_m1(rows), "three_consecutive_closed_M1")
    except (CollectionError, OSError) as exc:
        report["errors"].append({"error": str(exc)})
    report["api_requests"] = getattr(fetch, "calls", None)
    report["complete"] = len(report["frames"]) == len(symbols) * 5 and not report["errors"] and all(f["complete"] for f in report["frames"].values())
    atomic_json(out / "manifest.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, help="UTC date YYYY-MM-DD inclusive")
    parser.add_argument("--end", required=True, help="UTC date YYYY-MM-DD exclusive")
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        start, end = midnight(args.start), midnight(args.end)
    except ValueError:
        parser.error("start and end must be ISO UTC dates")
    if not 1 <= (end - start) // DAY <= 190 or end > int(time.time()):
        parser.error("request 1–190 completed UTC days; end date is exclusive")
    if args.cache.resolve() == args.out.resolve() or args.out.exists() and any(args.out.iterdir()):
        parser.error("output must be a new or empty directory, distinct from cache")
    r = collect(start, end, args.cache, args.out)
    print(f"complete={r['complete']} series={len(r['frames'])} errors={len(r['errors'])} api_requests={r['api_requests']}")
    return 0 if r["complete"] else 3


if __name__ == "__main__":
    sys.exit(main())
