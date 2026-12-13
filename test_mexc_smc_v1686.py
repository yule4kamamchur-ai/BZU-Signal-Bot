"""Causal zone tests and PAPER admission; synthetic, not financial results."""
import copy,unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_smc_v1686 as smc
import mexc_potential_v1684 as pp
import mexc_supertrend_v166 as st
from test_mexc_profit_v168 import candidate,hist,T
from test_mexc_supertrend_v166 import fixture,pack,SPEC,CONTRACT
from test_mexc_regime_v164 import state_fixture


def five_bars():
    step=300000;end=T-T%step
    # compression with a last opposing candle; bullish displacement breaks range.
    b=[sc.Bar(end-(22-i)*step,100.1,100.3,99.9,100.05 if i%2 else 100.2,100) for i in range(20)]
    b += [sc.Bar(end-2*step,100.05,100.95,100.,100.9,150),sc.Bar(end-step,100.9,101.2,100.6,101.1,100)]
    return b

def mirror(xs):return [sc.Bar(x.ts,200-x.open,200-x.low,200-x.high,200-x.close,x.volume) for x in xs]

class SMC1686(unittest.TestCase):
    def test_detect_ob_fvg_compression_long_short_and_no_future(self):
        for side in (1,-1):
            rows=five_bars() if side==1 else mirror(five_bars())
            series=([],rows,[],[],[]);z=smc.structure_map(series,T,.01)
            self.assertTrue({'ORDER_BLOCK','FVG','ACCUMULATION'}<={x['kind'] for x in z if x['side']==side})
            self.assertEqual(z,smc.structure_map(([],rows+[sc.Bar(T-T%300000,100,300,1,150,1)],[],[],[]),T,.01))
    def test_invalidated_zone_removed(self):
        r=five_bars();now=T+300000;last=r[-1]
        z=smc.structure_map(([],r,[],[],[]),T,.01);ob=next(x for x in z if x['kind']=='ORDER_BLOCK' and x['side']==1)
        r.append(sc.Bar(last.ts+300000,101,101.1,98,99,100))
        z2=smc.structure_map(([],r,[],[],[]),now,.01)
        self.assertFalse(any(x['kind']=='ORDER_BLOCK' and x['side']==1 and x['known']==ob['known'] for x in z2))
    def test_target_from_opposing_zone_without_pivot(self):
        for side in (1,-1):
            c={**candidate(side,dist=.6,rr=2.5),'target_kind':'SMC_PLACEHOLDER','v167_route':'SMC_FVG','v1684_deferred_target':True}
            zone={'side':-side,'kind':'ORDER_BLOCK','low':103. if side==1 else 96.5,'high':103.5 if side==1 else 97.,'step':900000,'touches':0}
            out=p.potential_targets(c,([],[],[],[],[]),T,[zone]);self.assertEqual(len(out),1);a=out[0]
            self.assertAlmostEqual(a['tp'],100+side*3);self.assertEqual(a['v1686_target_zone'],'ORDER_BLOCK');self.assertEqual(a['risk'],c['risk']);self.assertIn(a['model_schema'],p.SCHEMAS)
            self.assertIsNotNone(p.size(a,{}));self.assertFalse(p.potential_targets(c,([],[],[],[],[]),T))
    def test_no_minimum_risk_but_target_and_max_cap(self):
        for side in (1,-1):
            c=candidate(side,dist=.5,rr=4);z=p.size(c,{})
            self.assertIsNotNone(z);self.assertLess(z['portfolio_reserved_risk_usd'],4.4);self.assertGreaterEqual(z['v168_net_tp_usd'],7);self.assertLessEqual(z['effective_leverage'],5)
            c['tp']=100+side*.5*2;self.assertIsNone(p.size(c,{}))
    def test_placeholder_cannot_execute(self):
        c={**candidate(), 'target_kind':'SMC_PLACEHOLDER'}
        self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'SMC_NO_STRUCTURAL_TARGET')
    def test_limit_without_m1_pattern_and_m5_reaction(self):
        b,m,m15,h=fixture();five=five_bars();end=five[-1].ts+300000
        # Untouched demand zone near a fresh quote. No directional M1 candle needed.
        m=[sc.Bar(x.ts,100.15,100.18,100.12,100.15,100) for x in m]
        b.update(price=100.15,bid=100.14,ask=100.16)
        zone={'kind':'FVG','side':1,'low':99.70,'high':100.0,'known':end-600000,'step':300000,'touches':0,'atr':.4}
        out,diag=smc.select(sc,b,(m,five,m15,h,[]),SPEC,T,{},[zone]);self.assertTrue(out,diag);self.assertEqual(out[0]['order_type'],'LIMIT')
        # A closed M5 reaction is sufficient even with a flat last M1 bar.
        five[-1]=sc.Bar(five[-1].ts,99.98,100.24,99.90,100.19,100)
        zone={**zone,'kind':'ORDER_BLOCK','high':100.1,'touches':1}
        out,diag=smc.select(sc,b,(m,five,m15,h,[]),SPEC,T,{},[zone]);self.assertTrue(out,diag);self.assertEqual(out[0]['order_type'],'MARKET');self.assertEqual(out[0]['trigger_tf'],'M5')

    def test_analogue_evidence_not_smoothed_zero_hits_or_cherry_pick(self):
        z=p.size(candidate(dist=.5,rr=4),{});meta={'p_fill':1.,'n':0,'effective_n':0,'expected_r':0}
        self.assertIsNone(smc.analogue_edge({'60':{'n':30,'tp':0,'p_tp':.9}},z,meta,{'target_atr':2}))
        self.assertIsNone(smc.analogue_edge({'240':{'n':30,'tp':30}},z,meta,{'target_atr':2}))
        good={'60':{'n':20,'tp':16}};self.assertGreater(smc.analogue_edge(good,z,meta,{'target_atr':2})['expected_usd'],0)
        self.assertIsNone(smc.analogue_edge(good,z,{**meta,'n':5,'effective_n':1,'expected_r':-.1},{'target_atr':2}))
    def test_real_detector_reaction_independent_of_supertrend_and_paper_path(self):
        for side in (1,-1):
            b,m,m15,h=fixture(side);five=five_bars();m=list(m)
            # fresh rejection at a pre-existing order block, independently of ST context.
            m[-1]=sc.Bar(T-60000,100.,100.19,99.97,100.15,100)
            if side==-1:
                m[-1]=mirror([m[-1]])[0];five=mirror(five)
            q=m[-1].close;b.update(price=q,bid=q-.01,ask=q+.01,candles_1m=pack(m),candles_5m=pack(five),funding_events=[])
            zone={'kind':'ORDER_BLOCK','side':side,'low':99.7 if side==1 else 99.85,'high':100.15 if side==1 else 100.3,'known':T-600000,'step':300000,'touches':1,'atr':.4}
            target={'kind':'FVG','side':-side,'low':102.6 if side==1 else 97.,'high':103. if side==1 else 97.4,'known':T-900000,'step':900000,'touches':0,'atr':.5}
            series=(m,five,m15,h,[]);raw,diag=smc.select(sc,b,series,SPEC,T,{},[zone,target]);self.assertTrue(raw,diag);c=next(x for x in raw if x['side']==side)
            self.assertEqual(c['setup'],'SMC_ORDER_BLOCK');self.assertEqual(c['order_type'],'MARKET')
            self.assertLessEqual(side*(c['stop']-(zone['low'] if side==1 else zone['high'])),0)
            self.assertEqual(smc.select(sc,{**b,'ask':q+2 if side==1 else q-.99,'bid':q+1.99 if side==1 else q-1},series,SPEC,T,{},[zone])[0],[])
            # Integration test: isolate the structural detector, inject known first-passage counts.
            # Actual admission, contract sizing and one-risk rule run unmocked.
            with patch.object(smc,'structure_map',return_value=[zone,target]),patch.object(st,'select',return_value={'status':'WATCH'}),patch.object(p.entries,'select',return_value=([],{})),patch.object(p.setups,'select',return_value=([],{})),patch.object(pp,'features',return_value={'target_atr':2.}),patch.object(pp,'analogues',return_value={'60':{'n':20,'tp':16,'p_tp':.77}}):
                book={};res=p.update(sc,book,state_fixture(b,T),{b['symbol']:b})
            self.assertEqual(res['open_count'],1,res['v168']);a=p.positions(book)[0];self.assertEqual(a['v167_route'],'SMC_ORDER_BLOCK');self.assertEqual(a['v167_expected']['status'],'PAPER_ANALOGUE_LOWER_BOUND');self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],7);self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],15.)

if __name__=='__main__':unittest.main()
