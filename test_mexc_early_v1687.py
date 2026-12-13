"""Deterministic engineering tests. Mocked evidence is not financial performance."""
import unittest
from unittest.mock import patch
import mexc_early_v1687 as e
import mexc_entry_v1683 as legacy
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_smc_v1686 as smc
import mexc_supertrend_v166 as st
import mexc_potential_v1684 as potential
from test_mexc_entry_v1683 import setup,mirror
from test_mexc_supertrend_v166 import T,SPEC,pack
from test_mexc_regime_v164 import state_fixture


def fixture(side):
    b,m,f,m15,h=setup('m5',side)
    return b,m,f,mirror(m15),mirror(h)


def select(b,m,f,q,h,now=T,consumed=None):
    return e.select(sc,b,consumed or {},now,m1=m,m5=f,m15=q,h1=h,spec=SPEC)


class Early1687(unittest.TestCase):
    def test_independent_m5_bos_both_directions(self):
        for s in (1,-1):
            b,m,f,q,h=fixture(s)
            self.assertEqual(st.context(q,h,T)['side'],-s)
            old,_=legacy.select(sc,b,{},T,m1=m,m5=f,m15=q,h1=h,spec=SPEC,defer_target=True)
            self.assertFalse(any(x['setup']==legacy.STRUCTURE and x['side']==s for x in old))
            cs,diag,ctx=select(b,m,f,q,h)
            c=next(x for x in cs if x['setup']==e.BOS and x['side']==s and x['order_type']=='MARKET')
            self.assertEqual(c['target_kind'],'SMC_PLACEHOLDER')
            self.assertGreater(s*(c['entry']-c['stop']),0)
            self.assertEqual(ctx['st_side'],-s)
            self.assertEqual(c['trigger_tf'],'M5')
            self.assertIsNone(p.size(c,{}))  # placeholder cannot be executed
    def test_early_m1_independent_of_m15(self):
        for s in (1,-1):
            b,m,f,q,h=setup('ignition',s)
            cs,diag,_=select(b,m,f,q,h)
            self.assertTrue(any(c['setup']==e.IGNITION and c['side']==s for c in cs),diag)
    def test_no_future_no_gap_no_stale_quote_and_no_chase(self):
        b,m,f,q,h=fixture(1);cs,_,_=select(b,m,f,q,h)
        self.assertTrue(cs)
        future=sc.Bar(T,100,500,1,400,1)
        self.assertEqual(select(b,m,f,q,h),select(b,m+[future],f+[future],q+[future],h+[future]))
        self.assertFalse(select(b,m[:-2]+m[-1:],f,q,h)[0]);self.assertFalse(select({**b,'quote_ts':T-61000},m,f,q,h)[0]);self.assertFalse(select({**b,'ask':103,'bid':102.99},m,f,q,h)[0]);self.assertFalse(select(b,m,f,q,h,consumed={x['signal_event_key']:T for x in cs})[0])
    def test_break_fails_and_pretrigger_quote_rejected(self):
        b,m,f,q,h=fixture(1)
        self.assertFalse(any(x['setup']==e.BOS for x in select({**b,'bid':99.8,'ask':99.81},m,f,q,h)[0]))
        # At the exact M5 close, the quoted observation predates the signal.
        end=f[-1].ts+300000
        mm=[x for x in m if x.ts+60000<=end]
        self.assertFalse(any(x['setup']==e.BOS for x in select({**b,'quote_ts':end-1},mm,f,q,h,now=end)[0]))
    def test_no_bos_continuation_clone(self):
        for s in (1,-1):
            b,m,f,q,h=fixture(s)
            a=e.trigger(f,s,300000,b['tick'],e.BOS,sc.atr);z=e.trigger(f,s,300000,b['tick'],e.CONTINUATION,sc.atr)
            self.assertFalse(a and z)
    def test_untrained_remains_shadow_and_actual_paper_admission(self):
        for s in (1,-1):
            b,m,f,q,h=fixture(s);b.update(candles_1m=pack(m),candles_5m=pack(f),candles_15m=pack(q),_trend_h1=pack(h))
            zone={'kind':'FVG','side':-s,'low':102.8 if s==1 else 96.8,'high':103.2 if s==1 else 97.2,'known':T-900000,'step':900000,'touches':0,'atr':.5}
            with patch.object(smc,'structure_map',return_value=[zone]),patch.object(smc,'select',return_value=([],{})),patch.object(st,'select',return_value={'status':'WATCH'}),patch.object(p.entries,'select',return_value=([],{})),patch.object(p.setups,'select',return_value=([],{})),patch.object(potential,'features',return_value={'target_atr':2.}),patch.object(potential,'analogues',return_value={}):
                r=p.update(sc,{},state_fixture(b,T),{b['symbol']:b});self.assertEqual(r['open_count'],0);self.assertIn('V168_FORECAST_UNCERTAIN',r['v168'][b['symbol']]['rejections'])
            with patch.object(smc,'structure_map',return_value=[zone]),patch.object(smc,'select',return_value=([],{})),patch.object(st,'select',return_value={'status':'WATCH'}),patch.object(p.entries,'select',return_value=([],{})),patch.object(p.setups,'select',return_value=([],{})),patch.object(potential,'features',return_value={'target_atr':2.}),patch.object(potential,'analogues',return_value={'60':{'n':20,'tp':16,'p_tp':.77}}):
                book={};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});self.assertEqual(r['open_count'],1,r['v168']);a=p.positions(book)[0];self.assertIn(a['v167_route'],e.ROUTES);self.assertEqual(a['side'],s);self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],7);self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],15.);self.assertIn(a['model_schema'],p.SCHEMAS)
    def test_boundary_refresh_causal_and_bounded(self):
        cut=T-1000;sync=T+1000
        key=('LINK_USDT','Min1');old=sc.Bar(T-120000,100,101,99,100,1);closed=sc.Bar(T-60000,100,101,99,100,1);future=sc.Bar(T,100,200,1,150,1);data={key:[old]};errors=[]
        with patch.object(sc,'fetch_klines',return_value=[closed,future]) as fetch:
            done=sc.refresh_boundary_rows(data,{key:300},cut,sync,None,set(),lambda *a,**k:errors.append(a));self.assertEqual(done,['LINK_USDT/Min1']);self.assertEqual(data[key],[old,closed]);self.assertLessEqual(fetch.call_args.args[2],5);self.assertFalse(errors)
        with patch.object(sc,'fetch_klines',side_effect=OSError('missing')):
            data={key:[old]};self.assertFalse(sc.refresh_boundary_rows(data,{key:300},cut,sync,None,set(),lambda *a,**k:errors.append(a)));self.assertEqual(data[key],[old]);self.assertTrue(errors)

if __name__=='__main__':unittest.main()
