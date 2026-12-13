"""Synthetic causal/geometry regressions; not trading performance evidence."""
import unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_potential_v1684 as pp
import mexc_setups_v1684 as r24
import mexc_supertrend_v166 as st
from test_mexc_profit_v168 import candidate,hist
from test_mexc_supertrend_v166 import fixture,T,select
from test_mexc_regime_v164 import state_fixture


def pivots(side,step=900000):
    out=[];vals=[1.,2.,1.,3.2,1.,8.,1.,1.]
    start=T-T%step-len(vals)*step
    for i,v in enumerate(vals):
        o=100.;c=100.+side*.2;h=100+v if side==1 else 100.3;l=99.7 if side==1 else 100-v
        out.append(sc.Bar(start+i*step,o,h,l,c,10.))
    return out

class Potential1684(unittest.TestCase):
    def test_all_eight_routes_dynamic_structural_targets(self):
        for route in p.ROUTES:
            for side in (1,-1):
                with self.subTest(route=route,side=side):
                    c=candidate(side);c.update(v167_route=route)
                    opts=p.potential_targets(c,([],[],pivots(side),[],[]),T)
                    far=next(x for x in opts if x['rr']>4)
                    self.assertEqual(far['tp'],100+side*8.)
                    self.assertGreaterEqual(far['v168_barrier_count'],2)
                    self.assertEqual(far['risk'],c['risk']);self.assertEqual(far['stop'],c['stop'])
                    self.assertIsNotNone(p.size(far,{}))
                    self.assertIsNone(p.size({**far,'target_kind':'UNSUPPORTED'},{}))
    def test_new_policy_separate_evidence(self):
        c=candidate();far=next(x for x in p.potential_targets(c,([],[],pivots(1),[],[]),T) if x['rr']>4)
        self.assertFalse(p.estimate(far,[hist(c,i) for i in range(15)],[],[],[],T)['eligible'])
        hs=[hist(far,i,net=3.) for i in range(15)]
        self.assertFalse(p.estimate(far,hs[:3],[],[],[],T)['eligible'])
        self.assertTrue(p.estimate(far,hs,[],[],[],T)['eligible'])
        self.assertFalse(p.estimate(far,hs[:3]*5,[],[],[],T)['eligible'])
    def test_analogues_past_only(self):
        c=candidate();c['v1684_barrier_levels']=[101,102]
        step=60000;rows=[sc.Bar(T-(100-i)*step,100+i*.03,100+i*.03+.6,100+i*.03-.3,100+i*.03+.1,10.) for i in range(100)]
        series=(rows,[],[],[],[]);a=pp.analogues(c,series,T)
        self.assertTrue(a['15']['n']);self.assertEqual(a,pp.analogues(c,(rows+[sc.Bar(T,100,200,1,100,10.)],[],[],[],[]),T))
        self.assertGreaterEqual(a['15']['p_barriers'][0],a['15']['p_barriers'][1]);self.assertNotIn('1080',a)
    def test_calibration_dedup_future_and_brier(self):
        c=candidate();hs=[hist(c,i,v1684_raw_tp=.6,v1684_predicted_tp=.6) for i in range(12)]
        pr,n=pp.calibrate(c,.6,hs+[hs[0],hist(c,999,closed_ts=T+1,v1684_raw_tp=.6)],T)
        self.assertEqual(n,12);self.assertAlmostEqual(pr,.8)
        summary=pp.calibration(hs,T);self.assertEqual(next(iter(summary.values()))['n'],12)
        self.assertAlmostEqual(next(iter(summary.values()))['brier'],.16)
    def test_rejected_economics_learns_in_shadow(self):
        b,m,m15,h=fixture();b['funding_events']=[];raw=select(b,m,m15,h,'ST_M15_CONTROL');e=raw['entry'];raw.update(stop=e-.65,tp=e+1.17,risk=.65,rr=1.8,net_rr=1.8)
        with patch.object(st,'select',return_value=raw):
            book={};summary=p.update(sc,book,state_fixture(b,T),{b['symbol']:b})
        self.assertEqual(summary['open_count'],0)
        self.assertTrue(any(a.get('v1684_reject_reason') in ('V168_NET_TP_LT_7','V168_RISK_LT_4_40') for a in book.get('v168_probes',{}).values()))
    def test_reconstruction_registry_research_only(self):
        self.assertEqual(len(set(r24.ROUTES)),24)
        c={**candidate(),'v167_route':r24.ROUTES[0]}
        self.assertIsNone(p.size(c,{}));self.assertIsNotNone(p.size(c,{},research=True))
        for n in r24.ROUTES:
            self.assertEqual(p.route({'setup':n}),n)
        self.assertEqual(r24.patterns([],900000,T,[],0)[1],'DATA_UNAVAILABLE')
    def test_passive_already_traversed_target_not_offered(self):
        c=candidate();c.update(order_type='LIMIT',ask=101,signal_known_ts=T-60000)
        candle=sc.Bar(T-60000,101,110,100,102,10.)
        opts=p.potential_targets(c,([candle],[],pivots(1),[],[]),T)
        self.assertFalse(opts)

if __name__=='__main__':unittest.main()
