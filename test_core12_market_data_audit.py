import hashlib
import json
import unittest
from unittest.mock import patch
from research.mike_core12.market_data_audit import (
    add_visual, audit_native, coverage, git_blob_sha, good_ohlc,
    hourly_selection, record,
)
from collections import Counter


class OfflineArchiveAudit(unittest.TestCase):
    def test_fixed_hourly_selection_preserves_endpoints(self):
        rows=[(3601,"D"),(1,"A"),(30,"B"),(3599,"C"),(7201,"E")]
        self.assertEqual(hourly_selection(rows),[(1,"A"),(3599,"C"),(3601,"D"),(7201,"E")])

    def test_conflicting_duplicates_are_permanently_quarantined(self):
        rows={};conflicts=set()
        for t,v in [(60,[1]),(120,[2]),(120,[3]),(120,[2]),(180,[4]),(300,[5])]:
            record(rows,conflicts,t,v)
        c=coverage(rows,60,conflicts)
        self.assertEqual((c["unique"],c["conflicts"],c["span_missing"],c["longest_contiguous"]),(3,1,2,1))

    def test_reject_unclosed_ohlc_and_numeric_corruption(self):
        rows={};conflicts=set();c=Counter()
        add_visual(rows,conflicts,[[60,2,3,1,2],[120,2,3,1,2],
                   [60,2,1,3,2],[61,2,3,1,2],[60,float("nan"),3,1,2]],60,150,c)
        self.assertEqual(list(rows),[60])
        self.assertEqual(c["visual_invalid"],4)
        self.assertFalse(good_ohlc([True,3,1,2]))

    def test_blob_hash_verification_known_git_encoding(self):
        raw=b"native state\n"
        self.assertEqual(git_blob_sha(raw),hashlib.sha1(b"blob 13\0native state\n").hexdigest())

    def test_unavailable_blobs_explicit_and_no_fabricated_coverage(self):
        state={"mode":"PAPER","updated":3660,"rows":{"SOL_USDT":{
            "data_quality":{"decision_timestamp":3660},"suite":{"visual":{"tail":{"M1":[[3600,2,3,1,2]]}}}
        }},"measurements":{"SOL_USDT":[{"at":3660,"ohlcv":[2,3,1,2,10],"known_ms":3660000,
                "buy":8,"sell":2,"trades":12,"delta":6,"valid":True,"via":"WS","flow_received_ms":3660000}]}}
        raw=json.dumps(state).encode();blob=git_blob_sha(raw)
        def fake_git(repo,*args):
            if args[0]=="log":return b"b 3661 ZenAlgo PAPER cycle [skip ci]\na 0 ZenAlgo PAPER cycle [skip ci]\n"
            if args[0]=="rev-parse":return blob.encode() if args[1].startswith("b:") else b"invalid"
            if args[0]=="cat-file":return raw
            raise AssertionError(args)
        with patch("research.mike_core12.market_data_audit.git",side_effect=fake_git):
            a=audit_native("fixture","b")
        self.assertEqual((a["selected_count"],a["verified_count"]),(2,1))
        self.assertEqual(a["manifest"][0]["status"],"UNAVAILABLE")
        p=a["per_symbol"]["SOL_USDT"]
        self.assertEqual(p["m1_ohlcv_clocked"]["unique"],1)
        self.assertEqual(p["strict_recorded"]["unique"],1)
        self.assertIsNone(p["raw_full_trade_ids"])
        self.assertEqual(a["per_symbol"]["LTC_USDT"]["m1_ohlcv_clocked"]["unique"],0)


if __name__=="__main__":
    unittest.main()
