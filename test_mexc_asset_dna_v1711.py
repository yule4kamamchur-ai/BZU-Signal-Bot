"""v17.1.1 regression: structural stop band, protected second position, regime and evidence."""
import unittest
from unittest.mock import patch
import mexc_asset_dna_v171 as d
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
from test_mexc_asset_dna_v171 import NOW, series, displaced_candidate
from test_mexc_profit_v168 import candidate, hist, protected, T


def tagged(symbol='LINK_USDT', dist=1.8, rr=3., route='ST_M15_CONTROL', side=1):
    c=candidate(symbol=symbol,dist=dist,rr=rr,side=side)
    c['v167_route']=route
    c=d.tag(p.tag_target(c))
    if rr>4: c['target_kind']='V1684_CONFIRMED_ZONE'
    return c

class V1711(unittest.TestCase):
    def test_wider_h1_band_real_swings_both_sides(self):
        for side in (1,-1):
            for swing,accepted in ((98.2,True),(96.95,True),(99.2,False),(96.2,False)):
                with self.subTest(side=side,swing=swing):
                    x=series();h=list(x[3]);b=h[23]
                    h[23]=sc.Bar(b.ts,b.open,b.high,swing,b.close,b.volume)
                    f=x[1]
                    if side==-1:
                        mirror=lambda b:sc.Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close,b.volume)
                        f=list(map(mirror,f));h=list(map(mirror,h))
                    out,_=d.displaced(displaced_candidate(side),(x[0],f,x[2],h,x[4]),[],NOW)
                    self.assertEqual(bool(out),accepted)
                    for q in out:
                        pct=q['risk']/q['entry'];self.assertTrue(.012<=pct<=.03)
                        self.assertTrue(pct<.015 or pct>.022)
    def test_protected_first_allows_oil_and_metal_with_available_margin(self):
        first=tagged(dist=2.5,rr=3.);z=p.size(first,{});k=p.slot(first['symbol']);a=protected(first,z)
        book={'_v167_slots':[k],'_v168_asof':T,k+'_active':a}
        self.assertEqual(p.exposure(a,T)[0],0.)
        for sym in ('UKOIL_USDT','XPT_USDT'):
            c=tagged(sym,.42,6.);q=p.size(c,book);self.assertIsNotNone(q,c.get('alpha_execution_reason'))
            self.assertLess(q['portfolio_reserved_risk_usd'],4.5);self.assertGreaterEqual(q['v168_net_tp_usd'],7.)
            self.assertLessEqual(z['position_usdt']+q['position_usdt'],1000.)
            self.assertLessEqual(p.exposure(a,T)[2]+q['v168_margin_usd']+q['position_usdt']/c['entry']*p.price_cost(c,c['stop'],q['v168_funding_reserve_rate']),1000.)
            with patch.dict('os.environ',{'BZU_V171_STRICT_RISK':'true'}):
                self.assertIsNone(p.size(c,book));self.assertEqual(c['alpha_execution_reason'],'V171_FULL_RISK_UNAVAILABLE')
        a['v168_checked_ts']=T-1
        c=tagged('UKOIL_USDT',.42,6.);self.assertIsNotNone(p.size(c,book));self.assertGreater(p.exposure(a,T)[0],0.)
    def test_class_tp_floor(self):
        for sym in ('UKOIL_USDT','XPT_USDT'):
            c=tagged(sym,.42,4.);q=p.size(c,{})
            self.assertTrue(7<=q['v168_net_tp_usd']<8)
            self.assertIsNone(p.size(tagged(sym,.42,3.5),{}))
        c=tagged('LINK_USDT',1.8,1.8);c['contract_spec']={**c['contract_spec'],'maxVol':250};self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'V171_NET_TP_LT_8')
    def test_flat_trend_vs_local_break_and_sweep(self):
        c=tagged('UKOIL_USDT',1.5,3.);z=p.size(c,{})
        flat={'state':'FLAT','side':-1};weak={'side':0,'er':.1,'move_atr':.2};strong={'side':1,'er':.7,'move_atr':1.2}
        self.assertEqual(d.admission(c,z,[],T,flat,weak)['status'],'V1711_FLAT_WITHOUT_BREAK')
        self.assertTrue(d.admission(c,z,[],T,flat,strong)['eligible'])
        self.assertTrue(d.admission(c,z,[],T,{'state':'TREND','side':-1},strong)['eligible'])
        sweep=tagged('UKOIL_USDT',1.5,3.,'LIQUIDITY_SWEEP');self.assertTrue(d.admission(sweep,z,[],T,flat,weak)['eligible'])
    def test_ignition_not_standalone(self):
        c=tagged('LINK_USDT',1.8,3.,'LOCAL_M1_IGNITION');z=p.size(c,{})
        self.assertEqual(d.admission(c,z,[],T,{'state':'TREND'}, {})['status'],'V1711_IGNITION_NEEDS_LOCAL_STRUCTURE')
        self.assertTrue(d.admission(c,z,[],T,{'state':'TRANSITION','side':-1},{'side':1,'er':.7,'move_atr':1.2})['eligible'])
    def test_weak_route_prior_with_dedup_and_class_direction(self):
        c=tagged();z=p.size(c,{})
        h=[hist(c,i,net=-1.,model_schema='MEXC_V171_ALT_ST_M15_CONTROL_BASE',alpha_exit_policy=d.POLICY) for i in range(8)]
        h+= [dict(h[0],net_r=-4.,signal_id='clone'),dict(h[0],symbol='UKOIL_USDT',signal_event_key='oil'),dict(h[0],side=-1,signal_event_key='short'),dict(h[0],closed_ts=T+1,signal_event_key='future')]
        m=d.admission(c,z,h,T);self.assertEqual(m['v171_evidence']['n'],8);self.assertEqual(m['v171_evidence']['exact_n'],0);self.assertEqual(m['status'],'V1711_PRIOR_ROUTE_WEAK')
        # Rehabilitation with independent new-policy events across TP bands.
        h+=[hist(c,i+20,net=1.2,model_schema=d.schema(c,'EXT_30'),alpha_exit_policy=d.POLICY) for i in range(8)]
        m=d.admission(c,z,h,T);self.assertTrue(m['eligible']);self.assertEqual(m['v171_evidence']['route_exact_n'],8)
    def test_no_cold_start_veto_for_new_route(self):
        c=tagged(route='SMC_ACCUMULATION');z=p.size(c,{});m=d.admission(c,z,[],T,{'state':'TRANSITION'}, {})
        self.assertTrue(m['eligible']);self.assertIsNone(m['p_target']);self.assertFalse(m['validated'])
    def test_schema_old_and_new_recognized(self):
        c=tagged();self.assertTrue(c['model_schema'].startswith('MEXC_V1711_'));self.assertIn(c['model_schema'],p.SCHEMAS)
        self.assertIn(c['model_schema'].replace('MEXC_V1711_','MEXC_V171_'),p.SCHEMAS)
