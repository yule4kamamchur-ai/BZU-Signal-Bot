import unittest
from zenalgo_systems import routes,elements,regime,sessions,aligned_oi,geometry
from zenalgo_frames import roll,frames,composite
from zenalgo_delta import Bar
from zenalgo_engine import size
from zenalgo_fixture import Fixture
from zenalgo import fresh,cycle
import zenalgo_config as C


class Systems(unittest.TestCase):
    def test_families_independent(self):
        z=dict(lo=100,hi=100)
        x=dict(trend=True,vector=True,pressure=True,divergence=True,pullback=True,
               shift=True,detector=True,wave=True,steep_against=False)
        x.update({key:z for key in ("break","reversal","value","sniper","release")})
        self.assertEqual([(a,b) for a,b,_ in routes(x)],[
            ("Five Elements","TV"),("Five Elements","CV"),("Avenger Flow","PBV"),
            ("Sniper Entry","PBV"),("Breakout Expansion","TV")])
        self.assertFalse(routes(dict(x,pressure=False)))
        self.assertEqual({a for a,b,_ in routes(dict(x,trend=False,steep_against=True))},set())
        self.assertFalse(any(a=="Sniper Entry" for a,b,_ in routes(dict(x,sniper=None))))

    def test_aligned_flow(self):
        bars=[Bar(t,10,11,10,11,20) for t in (0,60,120,180)]
        q=dict(price=11,oi=120)
        f=dict(m1=bars,now=241)
        oi=aligned_oi(q,dict(ts=121,price=10,oi=100),f)
        self.assertEqual((oi["bars"],oi["delta"],oi["tag"]),(2,40,"LONG_ENTER"))
        self.assertTrue(aligned_oi(q,dict(ts=1,price=10,oi=100),f)["valid"])
        self.assertFalse(aligned_oi(q,dict(ts=-2000,price=10,oi=100),f)["valid"])

    def test_factors(self):
        p=dict(volume=2,vector="CLIMAX_UP",basis=.0001,delta=1,cumulative=1)
        oi=dict(valid=True,tag="NEUTRAL")
        v=elements(p,oi,1,1,1,1,1,1)
        self.assertFalse(v["veto"])
        self.assertGreater(v["score"],C.READY_SCORE)
        self.assertIsNone(elements(dict(p,basis=.02),oi,1,1,1,1,1,1)["veto"])
        self.assertIsNone(elements(p,oi,.97,1,1,1,1,1)["veto"])
        self.assertIsNone(elements(dict(p,volume=.1),oi,1,1,1,1,1,1)["veto"])

    def test_causal_roll(self):
        xs=[Bar(t,1,2,.5,1,1) for t in range(0,840,60)]
        self.assertEqual(len(roll(xs,300)),2)
        self.assertEqual(len(roll(xs[1:],300)),1)
        self.assertFalse(roll(xs,900))

    def test_sessions(self):
        from datetime import datetime,timezone
        start=int(datetime(2026,7,7,7,tzinfo=timezone.utc).timestamp())
        xs=[Bar(start+t,10,11,9,10,10) for t in (0,60,120)]
        self.assertEqual(sessions(xs)["EU"],[9,9.5,10,10.5,11])
        self.assertNotIn("US",sessions(xs))

    def test_regime_side(self):
        bars=[Bar(t,10,11,9,10+t/100,10) for t in range(120)]
        macro=dict(btc=1,eth=1,sol=1,ethbtc=1,tag="BTC_UP_ALT_UP",breadth=1,down_breadth=0)
        self.assertFalse(regime(macro,bars,bars,10,-1)["allowed"])
        self.assertTrue(regime(macro,bars,bars,10,1)["allowed"])

    def test_new_extreme(self):
        for side in (1,-1):
            bars=[Bar(i*300,100,100.1,99.9,100,1) for i in range(12)]
            bars.append(Bar(3600,100,100.5,99.5,100+.4*side,1))
            f=dict(m5=bars,m15=[],h1=[],atr=.4,controls={})
            z=dict(name="M5",lo=100+.1*side,hi=100+.1*side)
            d=dict(price=100+.11*side)
            plan=geometry(d,f,z,side,"Five Elements")
            self.assertAlmostEqual(plan["tp"],100+.7*side)
            f["controls"]["W"]=dict(POC=100+.3*side,VAH=101,VAL=99)
            self.assertAlmostEqual(geometry(d,f,z,side,"Five Elements")["tp"],100+.3*side)

    def test_reject_bad_geometry(self):
        for side,entry,sl,tp,tick in [(1,7.717,7.375,7.73,.001),(-1,59.29,59.53,59.16,.01)]:
            q=dict(bid=entry,ask=entry,tick=tick,fee=0,max_lev=5,contract=.1,max_qty=1e5,min_qty=1,step=1)
            plan=dict(side=side,sl=sl,tp=tp)
            self.assertIsNone(size(plan,q,100))
            self.assertEqual(plan["reject"],"NET_RR")

    def test_all_symbols(self):
        f=Fixture()
        s=cycle(fresh(),f)
        cycle(s,Fixture(f.now+120))
        for row in s["rows"].values():
            e=row["engine"]
            self.assertEqual(len(e["anchors"]),6)
            self.assertEqual(row["oi"]["bars"],2)
            self.assertEqual(set(e["sides"]),{"-1","1"})
            self.assertTrue(0<=e["long"]<=100 and 0<=e["short"]<=100)
