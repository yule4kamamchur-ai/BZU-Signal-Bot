"""CORE 9B indicator diagnostics; pure tests, no market contact."""
import copy
import os
import unittest
from unittest.mock import patch
from zenalgo_delta import Bar
from zenalgo_suite import rsi,ema
from zenalgo_math import rsi_signals
from zenalgo_indicator_diagnostics import FLAG, q_ema100, ultimate_coverage, attach

def bars(n,start=0):
    return [Bar((i+start)*300,100,130,80,100+(i%11)-i*.04,10) for i in range(n)]

class TestIndicatorDiagnostics(unittest.TestCase):
    def test_real_boundary_pr50(self):
        b=bars(101)
        rs=rsi([x.c for x in b],14)
        self.assertIsNotNone(rsi_signals(rs,ema(rs,5))["ema100"])
        self.assertEqual(q_ema100(b,30300)["warmed_rsi"],87)
        self.assertIsNone(q_ema100(b,30300)["ema100"])
        for n in (99,100,113):
            self.assertFalse(q_ema100(bars(n),n*300)["points"])
        first=q_ema100(bars(114),114*300)
        self.assertEqual(len(first["points"]),1)
        self.assertEqual(first["points"][0][0],34200)
        self.assertIsNone(first["cross"])
    def test_gap_and_stale(self):
        b=bars(130)+bars(30,start=131)
        self.assertEqual(q_ema100(b,161*300)["warmed_rsi"],16)
        self.assertEqual(q_ema100(b,162*300)["status"],"STALE_END")
        bad=bars(130)+bars(1,start=129)
        self.assertEqual(q_ema100(bad,130*300)["status"],"INVALID_ORDER")
    def test_future_and_prefix_invariance(self):
        b=bars(120);cut=114*300
        self.assertEqual(q_ema100(b,cut),q_ema100(b[:114],cut))
        old=q_ema100(b,cut)["points"]
        nxt=q_ema100(b,115*300)["points"]
        self.assertEqual(nxt[:len(old)],old)
    def test_cutoff_order_is_local_to_closed_bars(self):
        prefix=bars(120)
        now=120*300
        tail=bars(5,start=120)
        future=[tail[4],tail[2],tail[2]]
        expected=q_ema100(prefix,now)
        self.assertEqual(expected['status'],'AVAILABLE')
        for seq in (prefix+future, future+prefix, prefix[:2]+future+prefix[2:]):
            self.assertEqual(q_ema100(seq,now),expected)
        self.assertEqual(q_ema100(prefix+future,125*300)['status'],'INVALID_ORDER')
        self.assertEqual(q_ema100(future,now)['status'],'NO_CLOSED_BARS')

    def test_local_arithmetic_no_vendor_claim(self):
        b=bars(120)
        r=q_ema100(b,120*300)
        rs=rsi([x.c for x in b],14)[14:]
        self.assertEqual(r["ema100"],ema(rs,100)[-1])
        self.assertEqual(r["basis"],"LOCAL_RSI14_EMA100")
    def test_ultimate_retention(self):
        rows={"M1":{"actual_ratio":0,"proxy_ratio":.1},
              "M5":{"actual_ratio":None,"proxy_ratio":-.2},
              "M15":{"actual_ratio":None,"proxy_ratio":.4},
              "H4":{"actual_ratio":.2}}
        out=ultimate_coverage(rows)
        self.assertEqual(out["M1"]["status"],"AVAILABLE")
        self.assertEqual(out["M1"]["actual_ratio"],0)
        self.assertEqual(out["M5"]["status"],"STRICT_TAPE_UNAVAILABLE")
        self.assertEqual(out["M15"]["status"],"RETENTION_LIMIT")
        self.assertEqual(out["H1"]["required_m1"],840)
        self.assertEqual(out["H4"]["required_m1"],3360)
        self.assertEqual(out["H4"]["status"],"INCONSISTENT_SCOPE")
        self.assertIsNone(out["H4"]["actual_ratio"])
    def test_off_and_no_native_vote_change(self):
        d={"suite":{"modules":{"Q":{"side":-1,"metrics":{"research_v2":{"ema100":1}}},
          "Ultimate":{"side":1,"metrics":{"research_v2":{"M1":{"actual_ratio":.1}}}}}}}
        f={"m5":bars(114),"now":34200}
        before=copy.deepcopy(d)
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(attach(d,f));self.assertEqual(d,before)
        with patch.dict(os.environ,{FLAG:"1"},clear=True):
            self.assertTrue(attach(d,f))
        self.assertEqual(d["suite"]["modules"]["Q"]["side"],-1)
        del d["suite"]["modules"]["Q"]["metrics"]["research_v3_warmup"]
        del d["suite"]["modules"]["Ultimate"]["metrics"]["research_v3_coverage"]
        self.assertEqual(d,before)

if __name__=="__main__": unittest.main()
