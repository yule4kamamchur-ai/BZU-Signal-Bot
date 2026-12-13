"""Deterministic tests for the v17.1 policy. Not financial backtest evidence."""
import unittest, copy
from unittest.mock import patch
import mexc_asset_dna_v171 as d
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import mexc_lifecycle as life
import mexc_supertrend_v166 as st
from mexc_opportunity import cost_r
from test_mexc_profit_v168 import candidate,hist
from test_mexc_early_v1687 import fixture
from test_mexc_supertrend_v166 import T,pack
from test_mexc_regime_v164 import state_fixture
from test_mexc_hybrid_v15 import active,item,packed

NOW=T-T%3600000

def series(side=1):
    # Realistic-scale deterministic control fixture: confirmed H1 swing, M5
    # liquidity low, higher current price. Mirrored to test short symmetry.
    hour=[];five=[]
    for i in range(30):
        lo=97.80 if i==23 else 98.9+.015*i;hi=100.4+.01*i
        hour.append(sc.Bar(NOW-(30-i)*3600000,100,hi,lo,100.05,100))
    for i in range(30):
        lo=99.65 if i==23 else 99.9+.002*i;hi=100.3+.002*i
        five.append(sc.Bar(NOW-(30-i)*300000,100.1,hi,lo,100.15,100))
    if side==-1:
        mirror=lambda b:sc.Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close,b.volume)
        hour=list(map(mirror,hour));five=list(map(mirror,five))
    return ([],five,[],hour,[])

def displaced_candidate(side=1):
    c=candidate(side,dist=1.5);c.update(bid=100.14 if side==1 else 99.85,ask=100.15 if side==1 else 99.86,signal_id='new',status='READY');return c

class AssetDNA(unittest.TestCase):
    def test_real_displaced_h1_structure_both_sides(self):
        for side in (1,-1):
            with self.subTest(side=side):
                c=displaced_candidate(side);s=series(side);out,reason=d.displaced(c,s,[],NOW)
                self.assertTrue(out,reason);x=out[0];self.assertEqual(x['order_type'],'LIMIT');self.assertEqual(x['v171_entry']['kind'],'M5_SWEEP_PROXY');self.assertGreater(side*(x['v171_entry']['level']-x['entry']),0);self.assertGreater(side*(x['v171_entry']['h1_anchor']-x['stop']),0);self.assertTrue(.015<=x['risk']/x['entry']<=.022);self.assertTrue(x['alpha_limit_strict'])
                future=sc.Bar(NOW,100,999,1,200,1);self.assertEqual((out,reason),d.displaced(c,(s[0],s[1]+[future],s[2],s[3]+[future],s[4]),[],NOW))
    def test_no_fake_h1_and_no_market_fallback(self):
        c=displaced_candidate();s=series();self.assertEqual(d.displaced(c,(s[0],s[1],s[2],[],s[4]),[],NOW)[1],'V171_H1_STRUCTURE_UNAVAILABLE');self.assertFalse(d.displaced(c,(s[0],s[1],s[2],s[3][-5:],s[4]),[],NOW)[0])
    def test_asset_class_dedup_no_future_no_cross_asset(self):
        c=d.tag(p.tag_target(candidate(symbol='UKOIL_USDT')));h=hist(c,0,net=2.,model_schema='old');rows=[h,{**h,'net_r':100,'closed_ts':h['closed_ts']+1},{**h,'symbol':'SOL_USDT','signal_event_key':'alt','net_r':-9},{**h,'closed_ts':T+1,'signal_event_key':'future','net_r':-9},{**h,'cost_status':'FUNDING_HISTORY_UNAVAILABLE','signal_event_key':'funding'}]
        a=d.evidence(c,rows,T);self.assertEqual(a['n'],1);self.assertEqual(a['observed_mean_r'],2);self.assertEqual(a['exact_n'],0)
    def test_8_net_and_5_max_risk_full_for_alt(self):
        c=d.tag(p.tag_target(candidate(dist=1.8,rr=2.8)));z=p.size(c,{})
        self.assertIsNotNone(z);self.assertTrue(4.5<=z['portfolio_reserved_risk_usd']<=5);self.assertGreaterEqual(z['v168_net_tp_usd'],8);self.assertLessEqual(z['effective_leverage'],5)
        x=d.tag(p.tag_target(candidate(dist=.6,rr=4.)));self.assertIsNone(p.size(x,{}));self.assertEqual(x['alpha_execution_reason'],'V171_FULL_RISK_UNAVAILABLE')
    def test_oil_capped_not_invent_stop_strict_optional(self):
        c=d.tag(p.tag_target(candidate(symbol='UKOIL_USDT',dist=.42,rr=6.)));c.update(target_kind='V1684_CONFIRMED_ZONE');z=p.size(c,{})
        self.assertIsNotNone(z);self.assertEqual(z['v171_risk_status'],'MARGIN_OR_CONTRACT_CAPPED');self.assertLess(z['portfolio_reserved_risk_usd'],4.5);self.assertEqual(c['stop'],99.58)
        with patch.dict('os.environ',{'BZU_V171_STRICT_RISK':'true'}):self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'V171_FULL_RISK_UNAVAILABLE')
    def test_runner_no_tp_ceiling_costed_lock_and_causal_stop(self):
        for side in (1,-1):
            a=active(side,opened=NOW,v171_runner=True,alpha_exit_policy=d.POLICY,fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0004,v168_funding_reserve_rate=.0006)
            def bar(t,o,h,l,c):return packed(t,o,h,l,c) if side==1 else packed(t,200-o,200-l,200-h,200-c)
            first=bar(NOW,100,102.8,99.2,102.3);self.assertIsNone(life.advance(a,item([first]),NOW+60000,round_price=sc.round_price));self.assertTrue(a['v171_locked']);stop=a['stop'];self.assertGreaterEqual(side*(stop-100)-cost_r(a,stop,partial=False)-.0004*max(100,stop)-.0006*100,.4-1e-9);self.assertEqual(a['stop_effective_ts'],NOW+60000)
            self.assertIsNone(life.advance(a,item([first]),NOW+60000,round_price=sc.round_price));self.assertEqual(a['stop'],stop)
            second=bar(NOW+60000,102.3,103.4,102,103);self.assertIsNone(life.advance(a,item([first,second]),NOW+120000,round_price=sc.round_price))
            self.assertGreater(side*(a['stop']-stop),0);stop=a['stop']
            third=bar(NOW+120000,103,103.2,100.1,100.4);result=life.advance(a,item([first,second,third]),NOW+180000,round_price=sc.round_price);self.assertEqual(result['reason'],'PROFIT_LOCK_STOP');self.assertEqual(result['exit'],stop)
    def test_runner_same_bar_stop_first_no_retroactive_lock(self):
        a=active(opened=NOW,v171_runner=True,alpha_exit_policy=d.POLICY);result=life.advance(a,item([packed(NOW,100,103,98,102.5)]),NOW+60000,round_price=sc.round_price);self.assertEqual(result['reason'],'STOP');self.assertFalse(a.get('v171_locked'))
        a=active(opened=NOW,v171_runner=True,alpha_exit_policy=d.POLICY);self.assertIsNone(life.advance(a,item([packed(NOW,100,102,99.5,100.1)]),NOW+60000,round_price=sc.round_price));self.assertEqual(a['stop'],99.);self.assertFalse(a.get('v171_locked'))
    def test_trailing_h1_and_m15_monotonic_no_future(self):
        a=active(opened=NOW,v171_runner=True);tr={900000:[(NOW,{'side':1,'line':101.1}),(NOW+900000,{'side':1,'line':109.})],3600000:[(NOW,{'side':1,'line':102.})]};x=d.protect(a,99,2,103,NOW,.01,tr);self.assertEqual(x,101.1);y=d.protect(a,x,3.2,104,NOW,.01,tr);self.assertEqual(y,102.);self.assertEqual(d.protect(a,y,3.2,104,NOW,.01,{900000:[(NOW,{'side':1,'line':100.4})]}),y)
    def test_new_policy_has_no_confluence_veto_or_claimed_probability(self):
        c=d.tag(p.tag_target(candidate(symbol='UKOIL_USDT',dist=1.5,rr=2.8)));z=p.size(c,{})
        m=d.admission(c,z,[],T);self.assertTrue(m['eligible']);self.assertIsNone(m['p_target']);self.assertFalse(m['validated']);self.assertTrue(m['v171_preferred'])
    @unittest.skip("Oil is retired in the retained current asset universe; historical strategy test only")
    def test_integration_oil_admits_and_persists_new_policy(self):
        b,m,f,q,h=fixture(1);b.update(next(x for x in sc.INSTRUMENTS if x['symbol']=='UKOIL_USDT'));b.update(candles_1m=pack(m),candles_5m=pack(f),candles_15m=pack(q),_trend_h1=pack(h))
        # Mock only zone availability; actual early detection and PAPER admission.
        zone={'kind':'FVG','side':-1,'low':104.8,'high':105.2,'known':T-900000,'step':900000,'touches':0,'atr':.5}
        with patch.dict('os.environ',{'BZU_V171_ASSET_DNA':'true','BZU_V170_CONFLUENCE':'true'}),patch.object(p.smc,'structure_map',return_value=[zone]),patch.object(p.smc,'select',return_value=([],{})),patch.object(st,'select',return_value={'status':'WATCH'}),patch.object(p.entries,'select',return_value=([],{})),patch.object(p.setups,'select',return_value=([],{})):
            book={};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});self.assertEqual(r['open_count'],1,r['v168']);a=p.positions(book)[0];self.assertTrue(a['v171_runner']);self.assertIn(a['model_schema'],p.SCHEMAS);self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],8);self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],5)

if __name__=='__main__':unittest.main()
