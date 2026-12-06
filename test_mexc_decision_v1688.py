import unittest
from unittest.mock import patch
import mexc_decision_v1688 as d
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import mexc_early_v1687 as early
import mexc_potential_v1684 as pot
import mexc_smc_v1686 as smc
import mexc_supertrend_v166 as st
from test_mexc_early_v1687 import fixture
from test_mexc_supertrend_v166 import T,pack
from test_mexc_regime_v164 import state_fixture

class Decision1688(unittest.TestCase):
    def test_paper_opens_without_prior_both_sides(self):
        for side in (1,-1):
            b,m,f,q,h=fixture(side);b.update(candles_1m=pack(m),candles_5m=pack(f),candles_15m=pack(q),_trend_h1=pack(h))
            zone={'kind':'FVG','side':-side,'low':102.8 if side==1 else 96.8,'high':103.2 if side==1 else 97.2,'known':T-900000,'step':900000,'touches':0,'atr':.5}
            with patch.dict('os.environ',{'BZU_V168_STRUCTURAL_PILOT':'true'}),patch.object(smc,'structure_map',return_value=[zone]),patch.object(smc,'select',return_value=([],{})),patch.object(st,'select',return_value={'status':'WATCH'}),patch.object(p.entries,'select',return_value=([],{})),patch.object(p.setups,'select',return_value=([],{})),patch.object(pot,'analogues',return_value={}):
                book={};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});self.assertEqual(r['open_count'],1,r['v168']);a=p.positions(book)[0];self.assertEqual(a['side'],side);self.assertEqual(a['v167_expected']['status'],'PAPER_STRUCTURAL_EXPLORATION');self.assertFalse(a['v167_expected']['structural_pilot']['validated']);self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],7);self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],15.)
                self.assertIsNone(p.size({**a,'v168':True,'contract_spec':b['contract_spec'],'tick':b['tick']},book))
    def test_substantial_negative_evidence_and_unconfirmed_target(self):
        c={'status':'READY','target_kind':'V1684_CONFIRMED_ZONE','entry':100,'tp':102,'side':1,'order_type':'MARKET','v1685_features':{'target_atr':3}}
        z={'portfolio_reserved_risk_usd':3,'v168_net_tp_usd':8}
        self.assertIsNotNone(d.structural_pilot(c,z,{'n':0},None))
        self.assertIsNone(d.structural_pilot(c,z,{'n':12,'effective_n':3,'expected_r':-.1},None))
        self.assertIsNone(d.structural_pilot({**c,'target_kind':'VOLATILITY_PROJECTION'},z,{},None))
        self.assertIsNone(d.structural_pilot(c,{**z,'v168_net_tp_usd':6.99},{},None))
        self.assertIsNone(d.structural_pilot(c,{**z,'portfolio_reserved_risk_usd':15.01},{},None))
    def test_nearer_target_preferred_not_larger_dollar_potential(self):
        c={'status':'READY','target_kind':'V1684_CONFIRMED_ZONE','entry':100,'tp':102,'side':1,'order_type':'MARKET','v1685_features':{'target_atr':3},'rr':2.0}
        z={'portfolio_reserved_risk_usd':3,'v168_net_tp_usd':8};a=d.structural_pilot(c,z,{},None);b=d.structural_pilot({**c,'tp':110,'v1685_features':{'target_atr':10}},{**z,'v168_net_tp_usd':30},{},None)
        self.assertGreater(a['rank_score'],b['rank_score'])
    def test_conditioned_no_future_and_no_fake_probability(self):
        b,m,f,q,h=fixture(1);series=(m,f,q,h,[]);ix=d.event_index(sc,series,T,b['tick']);future=sc.Bar(T,100,500,1,400,1);self.assertEqual(ix,d.event_index(sc,(m+[future],f+[future],q,h,[]),T,b['tick']))
        c={'order_type':'MARKET','v167_route':early.BOS,'side':1,'entry':100,'stop':99,'tp':103,'risk':1,'v1688_trigger':{'atr':1},'v1685_features':{'target_atr':2}}
        z={'v168_net_tp_usd':8,'portfolio_reserved_risk_usd':4};self.assertIsNone(d.conditioned(c,{},z,T));self.assertIsNone(d.conditioned({**c,'order_type':'LIMIT'},ix,z,T))
    def test_measured_move_not_arbitrary_and_no_future(self):
        step=300000;now=T-T%step
        f=[sc.Bar(now-(25-i)*step,100,102,98,100,100) for i in range(24)]+[sc.Bar(now-step,101,103,101,102.5,100)]
        c={'entry':102.5,'stop':101.,'risk':1.5,'side':1,'tp':104,'tick':.01,'ask':102.5,'bid':102.49,'order_type':'MARKET','target_kind':'SMC_PLACEHOLDER','v167_route':early.BOS,'v1688_trigger':{'atr':2,'known':now,'tf':'M5'}}
        r=pot.levels(c,([],f,[],[],[]),now);projection=next(x for x in r if x['target_kind']=='V1688_MEASURED_MOVE');self.assertAlmostEqual(projection['tp'],106);self.assertEqual(projection['stop'],c['stop']);self.assertEqual(r,pot.levels(c,([],f+[sc.Bar(now,100,1000,1,900,1)],[],[],[]),now));self.assertIn('MEASURED_MOVE',p.potential_targets(c,([],f,[],[],[]),now)[0]['model_schema'])

if __name__=='__main__':unittest.main()
