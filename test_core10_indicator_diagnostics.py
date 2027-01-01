"""Reference math/causality regression. No market requests or vendor claims."""
import copy
import os
import unittest
from unittest.mock import patch
import zenalgo_config as C
from zenalgo_delta import Bar
from zenalgo_indicator_diagnostics import (
    FLAG, REFERENCE_FLAG, q_ema100, reference_wilder, attach)
from zenalgo_suite import adx, rsi


def bars(closes, start=0):
    return [Bar((i+start)*300,c,c+1,c-1,c,10) for i,c in enumerate(closes)]


class Core10Reference(unittest.TestCase):
    def test_exact_seed_warmup_mixed_sequence(self):
        # Manually derived n=3 gains/losses [2,0,3]/[0,1,0].
        xs = bars([100,102,101,104,103,106,105])
        with patch.object(C,"SUITE_RSI_LENGTH",3),patch.object(C,"SUITE_ADX_LENGTH",3):
            early=reference_wilder(xs,900)
            self.assertEqual(early["status"],"WARMUP")
            self.assertIsNone(early["rsi"])
            self.assertIsNone(early["plus_di"])
            self.assertIsNone(early["adx"])
            r=reference_wilder(xs,1200)
            # First TR=[3,2,4], +DM=[2,0,3], -DM=[0,1,0].
            self.assertAlmostEqual(r["rsi"],100*5/6)
            self.assertAlmostEqual(r["plus_di"],100*5/9)
            self.assertAlmostEqual(r["minus_di"],100/9)
            self.assertEqual(r["coverage"]["adx"],"WARMUP")
            self.assertIsNone(r["adx"])
            self.assertEqual(r["first_nominal_close_at"],{"rsi":1200,"dmi":1200})
            self.assertNotAlmostEqual(r["rsi"],rsi([x.c for x in xs[:4]],3)[-1])
            # n DX seed = mean(100*4/6, 100/3, 100*37/57).
            at6=reference_wilder(xs,1800)
            self.assertAlmostEqual(at6["adx"],(100*4/6+100/3+100*37/57)/3)
            self.assertNotAlmostEqual(at6["adx"],adx(xs[:6],3)[0][-1])
            self.assertEqual(at6["first_nominal_close_at"]["adx"],1800)
            self.assertEqual(at6["vendor_parity"],"UNKNOWN")

    def test_real_period_edges_and_monotonic_flat(self):
        b=bars([100+i for i in range(115)])
        self.assertIsNone(reference_wilder(b,14*300)["rsi"])
        self.assertEqual(reference_wilder(b,15*300)["rsi"],100)
        self.assertIsNone(reference_wilder(b,27*300)["adx"])
        self.assertEqual(reference_wilder(b,28*300)["adx"],100)
        self.assertIsNone(reference_wilder(b,113*300)["q_ema100"])
        x=reference_wilder(b,114*300)
        self.assertEqual(x["q_ema100"],100)
        self.assertEqual(x["first_nominal_close_at"]["q_ema100"],114*300)
        self.assertIsNone(x["q_cross"])
        self.assertEqual(reference_wilder(b,115*300)["q_cross"],0)
        f=[Bar(i*300,100,100,100,100,0) for i in range(28)]
        r=reference_wilder(f,28*300)
        self.assertEqual((r["rsi"],r["plus_di"],r["minus_di"],r["adx"]),(50,0,0,0))

    def test_gap_stale_invalid_and_future_prefix(self):
        a=bars([100+i/10 for i in range(125)])
        cut=120*300
        prefix=a[:120]
        # Later duplicate/unsorted observations must not change prior receipts.
        tail=[a[124],a[122],a[122]]
        self.assertEqual(reference_wilder(prefix,cut),reference_wilder(prefix+tail,cut))
        self.assertEqual(q_ema100(prefix,cut),q_ema100(prefix+tail,cut))
        self.assertEqual(reference_wilder(prefix+[a[119]],cut)["status"],"INVALID_ORDER")
        gap=a[:70]+a[90:100]
        self.assertEqual(reference_wilder(gap,100*300)["candles"],10)
        self.assertEqual(reference_wilder(gap,101*300)["status"],"STALE_END")
        self.assertEqual(reference_wilder([],cut)["status"],"NO_CLOSED_BARS")
        bad=prefix[:-1]+[Bar(a[119].t,100,99,101,100,10)]
        self.assertEqual(reference_wilder(bad,cut)["status"],"INVALID_OHLC")

    def test_flag_independent_and_byte_invariance_native(self):
        d={"suite":{"modules":{"Advanced RSI":{"side":-1,"metrics":{"rsi":35}},
             "Q":{"side":1,"metrics":{}},"Ultimate":{"side":0,"metrics":{}}}}}
        f={"m5":bars([100+i/10 for i in range(114)]),"now":34200}
        baseline=copy.deepcopy(d)
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(attach(d,f))
        self.assertEqual(d,baseline)
        with patch.dict(os.environ,{REFERENCE_FLAG:"1"},clear=True):
            self.assertTrue(attach(d,f))
        ref=d["suite"]["modules"]["Advanced RSI"]["metrics"].pop("research_v4_reference")
        self.assertEqual(ref["q_ema100"],100)
        self.assertEqual(d,baseline)
        with patch.dict(os.environ,{FLAG:"1"},clear=True):
            self.assertTrue(attach(d,f))
        self.assertNotIn("research_v4_reference",d["suite"]["modules"]["Advanced RSI"]["metrics"])

if __name__=="__main__":
    unittest.main()
