import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError

import download_mexc_candles as m


def rows(start, end, step):
    return [(t, 10, 11, 9, 10.5, 4) for t in range(start, end, step)]


def payload(rs):
    return {"success": True, "code": 0, "data": {k: [x[i] for x in rs] for i, k in enumerate(m.FIELDS)}}


class Backfill(unittest.TestCase):
    def test_shards_max_rows_exact_union_and_utc(self):
        for step in m.STEPS.values():
            days = 17 * m.DAY
            bins = list(m.chunks(m.DAY, days, step))
            self.assertEqual(bins[0][0], m.DAY)
            self.assertEqual(bins[-1][1], days)
            self.assertTrue(all(b == c for (_, b), (c, _) in zip(bins, bins[1:])))
            self.assertTrue(all(0 < (b-a)//step <= 1440 for a, b in bins))
        self.assertEqual(m.midnight("1970-01-02"), m.DAY)

    def test_api_boundary_drops_next_open_and_outside_start(self):
        r = m.decode(payload(rows(0, 240, 60)), 60, 180, 60)
        self.assertEqual([x[0] for x in r], [60, 120])
        self.assertTrue(m.complete(r, 60, 180, 60))

    def test_m3_is_only_consecutive_closed_triple(self):
        a = rows(0, 360, 60)
        a.pop(1)
        a[-1] = (300, 10, 15, 8, 13, 6)
        self.assertEqual(m.m3_from_m1(a), [(180, 10, 15, 8, 13, 14)])

    def test_reject_corrupt_conflicting_and_api_failure(self):
        with self.assertRaisesRegex(m.CollectionError, "conflicting"):
            m.decode(payload([(60, 10, 11, 9, 10, 0), (60, 10, 11, 9, 10.5, 0)]), 60, 120, 60)
        with self.assertRaisesRegex(m.CollectionError, "invalid O/H/L/C/V"):
            m.decode(payload([(60, 10, 11, 12, 10, 0)]), 60, 120, 60)
        with self.assertRaisesRegex(m.CollectionError, "code=510"):
            m.decode({"success": False, "code": 510}, 60, 120, 60)

    def test_gap_not_cached_complete_shard_resumes(self):
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            calls = []

            def fetch(sym, frame, start, end):
                calls.append(sym)
                a = rows(start, end, m.STEPS[frame])
                return a[1:] if len(calls) == 1 else a

            for expected, reuse in ((1, False), (2, False), (2, True)):
                rs, cached = m.get_shard(cache, fetch, "SOL_USDT", "M1", 0, 120)
                self.assertEqual(len(rs), expected)
                self.assertEqual(cached, reuse)
            self.assertEqual(len(calls), 2)

    def test_403_is_not_retried(self):
        seen = []

        def fail(url):
            seen.append(url)
            raise HTTPError(url, 403, "Forbidden", {}, None)

        f = m.Fetcher(fail, sleep=lambda _: None)
        with self.assertRaisesRegex(m.CollectionError, "HTTP 403"):
            f("BTC_USDT", "M1", 0, 120)
        self.assertEqual(len(seen), 1)

    def test_transient_http_and_query_epoch_units(self):
        seen = []
        slept = []

        def transient(url):
            seen.append(url)
            if len(seen) == 1:
                raise HTTPError(url, 429, "Rate limited", {"Retry-After": "3"}, None)
            return payload(rows(0, 300, 300))

        f = m.Fetcher(transient, sleep=slept.append, now=lambda: 0)
        self.assertEqual(len(f("BTC_USDT", "M5", 0, 300)), 1)
        self.assertTrue(seen[-1].endswith("?interval=Min5&start=0&end=300"))
        self.assertIn(3, slept)

    def test_collect_native_and_manifest_never_marks_gap_complete(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            calls = []

            def fetch(sym, frame, left, right):
                calls.append(frame)
                a = rows(left, right, m.STEPS[frame])
                return a[1:] if frame == "M15" else a

            r = m.collect(0, 3600, root / "cache", root / "out", symbols=("BTC_USDT",), fetch=fetch)
            self.assertEqual(calls, ["M1", "M5", "M15", "H1"])
            self.assertFalse(r["complete"])
            self.assertEqual(r["frames"]["BTC_USDT/M15"]["observed"], 3)
            self.assertEqual(r["frames"]["BTC_USDT/M3"]["observed"], 20)
            self.assertEqual(r["frames"]["BTC_USDT/M3"]["source"], "three_consecutive_closed_M1")
            self.assertIn("60000,10,11,9,10.5,4", (root/"out"/"BTC_USDT.csv").read_text())
            self.assertEqual(json.loads((root/"out"/"manifest.json").read_text()), r)

    def test_collect_preserves_failure_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            def no_access(*_):
                raise m.CollectionError("HTTP 403")

            r = m.collect(0, 3600, root/"cache", root/"out", symbols=("BTC_USDT",), fetch=no_access)
            self.assertFalse(r["complete"])
            self.assertEqual(r["errors"], [{"error": "HTTP 403"}])
