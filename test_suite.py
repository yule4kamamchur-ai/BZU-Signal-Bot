import unittest,json
from zenalgo import cycle,fresh
from zenalgo_fixture import Fixture
from zenalgo_suite import CATALOG,SYSTEMS,ROUTE_MODULES,extra_routes,route_support,rsi,adx,season
from zenalgo_performance import performance
from zenalgo_delta import Bar
from zenalgo_fvg import active_gaps,gaps
from zenalgo_adapter import export

class SuiteTests(unittest.TestCase):
    def test_catalog_on_two_cycles(self):
        f=Fixture();s=cycle(fresh(),f);cycle(s,Fixture(f.now+120))
        for d in s["rows"].values():
            suite=d["suite"]
            self.assertEqual(set(suite["modules"]),set(CATALOG))
            self.assertEqual(len(suite["modules"]),35)
            self.assertEqual(set(suite["routes"]),set(SYSTEMS))
            self.assertTrue(suite["modules"]["Advanced Open Interest"]["available"])
            self.assertTrue(suite["modules"]["MoniThor"]["available"])
            self.assertTrue(all(x[0]<=s["updated"] for line in suite["curves"].values() for x in line))
            self.assertTrue(all(v["side"] in (-1,0,1) for v in suite["modules"].values()))
            self.assertEqual(len(suite["volume_profile"]),48)
        self.assertEqual(len(s["system_stats"]["systems"]),10)
        self.assertEqual(export(dict(s,mode="FIXTURE"))[0]["zen"]["system_stats"],s["system_stats"])
        json.dumps(s,allow_nan=False)

    def test_routes_positive_and_negative(self):
        z=dict(name="level",lo=100,hi=100)
        for side in (1,-1):
            m={k:dict(side=side,available=True,metrics={}) for k in CATALOG}
            m["ADX"]["metrics"]=dict(strong=True,rising=True)
            m["Waves"]["metrics"]=dict(cross=side,low=-70,high=70,money=side)
            x=dict(level=z,swing=z,orderflow=z,value=z,reversal=z,trend=True,pullback=True,
                   pressure=True,shift=True,steep_against=False,divergence=True)
            suite=dict(modules=m)
            r=dict(mode="ALIGNED")
            self.assertEqual({a for a,_,_ in extra_routes(x,suite,side,r)},{"Starter","Trend Rider","Momentum Scalp","Swing Map","Orderflow","Market Regime"})
            self.assertFalse(extra_routes(dict(x,pressure=False),suite,side,r))
            self.assertFalse(extra_routes(dict(x,level=None,swing=None,orderflow=None,value=None,reversal=None),suite,side,r))
            for name in SYSTEMS:
                self.assertGreater(route_support(suite,name,side)["score"],0)
            m["Q"]["side"]=-side
            self.assertNotIn("Momentum Scalp",[a for a,_,_ in extra_routes(x,suite,side,r)])
            m["Haze"]["side"]=-side
            self.assertNotIn("Trend Rider",[a for a,_,_ in extra_routes(x,suite,side,r)])
            m["ADX"]["metrics"]["strong"]=False
            self.assertNotIn("Starter",[a for a,_,_ in extra_routes(x,suite,side,r)])
    def test_all_catalog_functions_used(self):
        # Engine consumes readiness; Grid/ABC shape each candidate plan.
        self.assertEqual(set().union(*map(set,ROUTE_MODULES.values())),set(CATALOG))
    def test_performance_attribution(self):
        def p(name,family,net,t): return dict(signal=dict(system=name,family=family),net=net,closed=t)
        s=dict(closed=[p("Starter","PBV",3,1),p("Starter","PBV",-2,2),p("Orderflow","CV",-1,3)],
               positions={"X":dict(signal=dict(system="Starter",family="PBV"),unrealized=-2)},updated=4)
        a=performance(s);start=a["systems"]["Starter"]
        self.assertEqual((start["trades"],start["open"],start["wr"],start["pf"],start["net"],start["mdd"]),(2,1,50,1.5,1,4))
        self.assertEqual(sum(x["net"] for x in a["systems"].values()),0)
        self.assertEqual(a["families"]["CV"]["net"],-1)
        self.assertEqual(a["systems"]["Swing Map"]["wr"],None)
        s["positions"]["X"]["unrealized"]=6;s["updated"]=5
        self.assertEqual(performance(s)["systems"]["Starter"]["mdd"],4)
    def test_rsi_and_adx(self):
        self.assertEqual(rsi([10]*40,14)[-1],50)
        self.assertEqual(rsi(list(range(40)),14)[-1],100)
        bars=[Bar(i*300,i+1,i+2,i+.5,i+1.8,10) for i in range(60)]
        a,p,m=adx(bars,14)
        self.assertGreater(a[-1],20);self.assertGreater(p[-1],m[-1])
    def test_basis_coverage(self):
        from zenalgo_systems import pressure
        bars=[Bar(i*60,100,103,99,100+(i%7)/10,10) for i in range(80)]
        spot={b.t:Bar(b.t,100,100,100,100,10) for b in bars}
        for i in (51,53,55):spot.pop(bars[i].t)
        p=pressure(dict(m1=bars,spot=spot))
        self.assertEqual(p["basis_samples"],27)
        self.assertIsNotNone(p["z"])
        spot.pop(bars[-1].t)
        self.assertIsNone(pressure(dict(m1=bars,spot=spot))["z"])
        thin={b.t:Bar(b.t,100,100,100,100,10) for b in bars[-10:]}
        self.assertIsNone(pressure(dict(m1=bars,spot=thin))["z"])

    def test_timestamped_fvg(self):
        b=[Bar(0,1,2,.8,1.5,1),Bar(60,2,3,2,2.5,2),Bar(120,4,5,4,4.5,3)]
        self.assertEqual(active_gaps(b,False),[(2,4,1,120)])
        self.assertEqual(gaps(b,False),[(2,4,1)])
        self.assertEqual(active_gaps(b+[Bar(180,4,5,2.9,4.4,1)],False),[])

if __name__=="__main__":unittest.main()
