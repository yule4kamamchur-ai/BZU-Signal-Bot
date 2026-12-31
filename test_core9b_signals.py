import unittest
from zenalgo_delta import Bar
from zenalgo_events import money_flow, oi_changes
from zenalgo_v3 import intermediate
from test_core9a import zone
from zenalgo_suite import route_support, ROUTE_MODULES


class SignalAudit(unittest.TestCase):
    def test_late_revision(self):
        a=zone()
        intermediate(a,Bar(120,100,102,99,102,12),180,245,
                     dict(at=180,valid=True,delta=12,flow_received_ms=179999,known_ms=180001))
        self.assertIsNone(a['intermediate']['flow'])
        self.assertIn('reaction',a['confirmation_timestamps'])

    def test_oi_clock(self):
        h=[dict(oi=10,exchange_time=1),dict(oi=12,exchange_time=121,received=123)]
        self.assertEqual(oi_changes(h,122),{})
        self.assertEqual(oi_changes(h,123)['120']['change'],2)
        self.assertEqual(oi_changes(h+[dict(h[-1],oi=13)],123),{})

    def test_gap(self):
        bars=[Bar(t,1,x,x,x,5) for x,t in enumerate((0,300,900,1200,1500),1)]
        self.assertEqual(money_flow(bars,2),[[1800,100]])

    def test_utc_return(self):
        from zenalgo_math import session_pct
        bars=[Bar(t,100,102,99,102,15) for t in (86400,90000)]
        self.assertAlmostEqual(session_pct(bars,93613),2)
        for seq,now in [(bars,90001),(bars[1:],93613),(bars,97200),(bars,172800)]:
            self.assertIsNone(session_pct(seq,now))

    def test_family_only_diagnostic(self):
        names=ROUTE_MODULES['Market Regime']
        modules={name:dict(available=i<3,side=1 if i<2 else -1) for i,name in enumerate(names)}
        x=route_support(dict(modules=modules),'Market Regime',1)
        self.assertAlmostEqual(x['score'],1/3)
        self.assertEqual(x['family_mean'],0)
        for m in modules.values():m['available']=False
        self.assertIsNone(route_support(dict(modules=modules),'Market Regime',1)['family_mean'])
