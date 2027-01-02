import unittest
import json
from research.core16.replay16 import replay
from zenalgo_engine import manage
from zenalgo_fast import apply
from zenalgo_delta import Bar


class Replay(unittest.TestCase):
    def setUp(self):
        self.p = dict(symbol="SOL",id="one",side=1,entry=100,qty=1,entry_fee=0,sl=95,
                      tp=105,risk=1,asof_ms=60000,stop_reason="STOP",opened=60,
                      spread_cost=0,slippage_cost=0,funding=0)
        self.e = dict(symbol="SOL",mode="M1",o=100,h=101,l=94,c=100,event_ms=120000,
                      received_ms=120010,cutoff_ms=120020)
        self.q = dict(symbol="SOL",source="BBO",bid=99.99,ask=100.01,tick=.01,fee=0,
                      exchange_ms=119990,received_ms=119998)
        self.f = dict(symbol="SOL",position_id="one",cost=0,source="signed book",
                      through_ms=120000,received_ms=120000,exchange_ms=120000)

    def simulate(self, *extra, **event):
        return replay(self.p,dict(self.e,**event),[self.q,*extra],self.f,max_age_ms=20)

    def test_unknown_source_and_boolean_side(self):
        self.p["side"]=True
        self.assertEqual(self.simulate()["status"],"UNKNOWN")
        self.p["side"]=1
        for source in ("UNKNOWN"," ",False):
            self.q["source"]=source
            self.assertEqual(self.simulate()["status"],"UNKNOWN")

    def test_future_spread(self):
        for side in (1,-1):
            self.p.update(side=side,sl=100-5*side,tp=100+5*side)
            bar = Bar(60,100,106,94,100,1)
            closed = self.simulate(h=106)
            self.assertTrue(closed["stop_first_tie"])
            self.assertEqual(closed["exit_reason"],"STOP")
            wide = dict(self.q,ask=100.5,bid=99.5,exchange_ms=120001,received_ms=120010)
            baseline, changed = self.p.copy(), self.p.copy()
            manage(baseline,self.q,bar)
            manage(changed,wide,bar)
            self.assertEqual(closed["model_price"],baseline["exit"])
            self.assertNotEqual(changed["exit"],baseline["exit"])
            self.assertEqual(closed,self.simulate(wide,h=106))
            self.assertEqual(closed,self.simulate(dict(wide,tick=.1,fee=.02,exchange_ms=120000),h=106))

    def test_price_and_fee(self):
        self.q.update(fee=.001)
        self.f.update(cost=.01)
        self.p.update(entry_fee=.02)
        self.assertAlmostEqual(self.simulate(o=94)["model_net"],93.97-100-.09397-.03)
        self.p.update(side=-1,sl=105,tp=95)
        self.assertEqual(self.simulate(o=106,h=107)["model_price"],106.04)
        self.assertEqual(self.simulate()["exit_reason"],"TAKE_PROFIT")

    def test_protection(self):
        for s in (1,-1):
            self.p.update(side=s,sl=100-5*s,tp=100+5*s)
            event = dict(self.e,h=102,l=98,c=100+s*1.10)
            wide = dict(self.q,ask=100.30,bid=99.70,received_ms=120010)
            self.assertEqual(self.simulate(wide,**event)["next_reason"],"BE_STOP")
            self.assertEqual(self.simulate(**event)["next_reason"],"BE_STOP")
            native = self.p.copy()
            manage(native,wide,Bar(60,100,102,98,event["c"],1))
            self.assertEqual(native["stop_reason"],"STOP")
            trail = dict(self.q,level=100+s*.5)
            locked = replay(self.p,event,[self.q],self.f,max_age_ms=20,trail=trail)
            self.assertEqual(locked["next_reason"],"PROFIT_LOCK_STOP")
            self.assertEqual(locked["next_stop"],trail["level"])

    def test_fast_gap(self):
        for side in (1,-1):
            self.p.update(side=side,sl=100-5*side,tp=100+5*side)
            mid=100-5*side
            self.q.update(bid=mid-.01,ask=mid+.01)
            p=self.p.copy()
            apply(p,self.q,[119990,119998,mid-.01,mid+.01],None)
            result=self.simulate(mode="FAST",o=mid,h=mid,l=mid,c=mid)
            self.assertEqual(result["model_price"],p["exit"])
            self.assertEqual(result["exit_reason"],p["reason"])

    def test_unknown(self):
        for row in ([], [dict(self.q,exchange_ms=119970)], [dict(self.q,received_ms=120001)],
                    [dict(self.q,fee=None)], [dict(self.q,source=None)], [dict(self.q,symbol="NEAR")],
                    [self.q,dict(self.q,tick=.1)]):
            self.assertEqual(replay(self.p,self.e,row,self.f,max_age_ms=20)["status"],"UNKNOWN")
        self.assertEqual(self.simulate(cutoff_ms=120009)["status"],"UNKNOWN")
        self.assertEqual(self.simulate(event_ms=119999)["missing"],"PARTIAL_MINUTE")
        self.f["received_ms"]=120001
        self.assertEqual(self.simulate()["missing"],"FUNDING")

    def test_restart(self):
        args = [self.p,self.e,[self.q],self.f]
        first=json.dumps(args)
        a = replay(*args,max_age_ms=20)
        self.assertEqual(first,json.dumps(args))
        self.assertEqual(a,replay(*json.loads(first),max_age_ms=20))
