import copy
import json
from pathlib import Path
import unittest

from research.core111.delta_calibration import classify_minute, delta14


END = 1800000000
CUT = END * 1000 + 1000


def minute(t, buy=7., sell=3., count=3, status="THIN"):
    valid = status == "STRICT"
    return dict(at=t, known_ms=t * 1000 + 500,
                flow_received_ms=t * 1000 + 400,
                first_observed_ms=t * 1000 + 500,
                first_verified_ms=(t * 1000 + 500 if valid else None),
                via="WS", valid=valid, reason=None if valid else
                "AMBIGUOUS" if status == "BALANCED" else "LOW_COUNT",
                delta=buy - sell if valid else None, trades=count, buy=buy,
                sell=sell, ohlcv=[10, 11, 9, 9.1, buy + sell])


def rows():
    return [minute(t) for t in range(END-13*60, END+1, 60)]


class TestDeltaCalibration(unittest.TestCase):
    def test_thin_exact_aggregate_does_not_promote_strict(self):
        r = delta14(rows(), END, CUT)
        self.assertEqual(r["authority"], "RESEARCH_ONLY_NO_ADMISSION")
        self.assertTrue(r["complete"])
        self.assertEqual((r["exact_minutes"],r["strict_minutes"],r["thin_minutes"]), (14,0,14))
        self.assertEqual(r["aggregate_delta"], 56)
        self.assertEqual(r["normalized_delta"], .4)
        self.assertEqual(r["trades"], 42)
        self.assertIsNone(r["strict_delta"])
        self.assertLess(r["proxy_delta"], 0)
        self.assertEqual(r["direction"], 1)
        self.assertTrue(r["direction_certified"])

    def test_strict_exact_vs_native_arithmetic(self):
        sample = [minute(t, 8., 2., 11, "STRICT") for t in range(END-13*60, END+1, 60)]
        r = delta14(sample, END, CUT)
        self.assertEqual(r["strict_delta"], 84)
        self.assertEqual(r["aggregate_delta"], 84)
        self.assertEqual(r["thin_volume_fraction"], 0)

    def test_balanced_not_missing_or_strict(self):
        sample = rows()
        sample[0] = minute(sample[0]["at"], 5., 5., 10, "BALANCED")
        r = delta14(sample, END, CUT)
        self.assertEqual(r["balanced_minutes"], 1)
        self.assertEqual(r["aggregate_delta"], 52)
        self.assertIsNone(r["strict_delta"])
        r = delta14([minute(t, 5., 5., 10, "BALANCED") for t in range(END-13*60, END+1,60)],END,CUT)
        self.assertTrue(r["complete"])
        self.assertEqual(r["aggregate_delta"],0)
        self.assertFalse(r["direction_certified"])

    def test_prefix_invariance(self):
        original = rows()
        expected = delta14(original, END, CUT)
        # Neither later closed bars nor a later source observation replace an
        # as-of receipt. Duplicate same-minute input rejects, never selects.
        self.assertEqual(expected, delta14(original+[minute(END+60)],END,CUT))
        self.assertFalse(delta14(original+[original[-1]], END,CUT)["complete"])

    def test_adversarial_minute_sources(self):
        source = rows()
        variants = [("known_ms", CUT+1, "UNKNOWN_OR_LATE_CLOCK"),
                    ("known_ms", None, "UNKNOWN_OR_LATE_CLOCK"),
                    ("first_observed_ms", CUT+1, "INCONSISTENT_CLOCK"),
                    ("flow_received_ms", CUT+1, "UNKNOWN_OR_LATE_RECEIVE"),
                    ("flow_received_ms", None, "UNKNOWN_OR_LATE_RECEIVE"),
                    ("flow_received_ms", 1, "UNKNOWN_OR_LATE_RECEIVE"),
                    ("via", "CANDLE", "UNVERIFIED_SOURCE"),
                    ("reason", "CONFLICT_ID", "CONFLICT"),
                    ("disputed", True, "CONFLICT"),
                    ("trades",0,"NO_PRINT_PROOF"),
                    ("trades",True,"NO_PRINT_PROOF"),
                    ("buy",6.,"VOLUME_NOT_EXACT"),
                    ("buy",float("nan"),"INVALID_VOLUME"),
                    ("valid",0,"INCONSISTENT_RECEIPT"),
                    ("delta",4.,"INCONSISTENT_RECEIPT"),
                    ("reason","AMBIGUOUS","INCONSISTENT_RECEIPT")]
        for field,value,reason in variants:
            with self.subTest(field=field,value=value):
                sample=copy.deepcopy(source);sample[-1][field]=value
                r=delta14(sample, END,CUT)
                self.assertIsNone(r["aggregate_delta"])
                self.assertIsNone(r["strict_delta"])
                self.assertEqual(r["reasons"][reason],1)

    def test_gap_not_zero_and_no_hidden_admission(self):
        r=delta14(rows()[1:],END,CUT)
        self.assertEqual(r["reasons"]["GAP"],1)
        self.assertIsNone(r["aggregate_delta"])
        self.assertIsNone(r["proxy_delta"])
        self.assertFalse(r["direction_certified"])

    def test_volume_residual_bounds_and_thin_fraction(self):
        sample=rows()
        sample[0]=minute(sample[0]["at"],1.,9.,12,"STRICT")
        r=delta14(sample,END,CUT)
        self.assertEqual(r["aggregate_delta"],44)
        self.assertAlmostEqual(r["thin_volume_fraction"],13/14)
        self.assertAlmostEqual(r["largest_minute_volume_fraction"],1/14)
        self.assertGreater(r["normalized_uncertainty"],0)

    def test_results_are_explicitly_research_only(self):
        p=Path(__file__).resolve().parent/"research/core111/delta_calibration_results.json"
        r=json.loads(p.read_text())
        self.assertEqual(r["authority"],"RESEARCH_ONLY_NO_ADMISSION")
        self.assertEqual(r["new_exchange_GET"],0)
        self.assertEqual(sum(x["n"] for x in r["symbols"].values()),98)
        self.assertEqual(sum(x["aggregate_complete"] for x in r["symbols"].values()),98)
        self.assertEqual(sum(x["native_delta14_oi"] for x in r["symbols"].values()),14)
        self.assertEqual(sum(x["exact_aligned_oi_proof"] for x in r["symbols"].values()),0)
        self.assertEqual(sum(x["proxy_sign_agrees"] for x in r["symbols"].values()),59)


if __name__=="__main__":
    unittest.main()
