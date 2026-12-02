"""Deterministic causal tests, not profitability estimates."""
import unittest, copy, os
from unittest.mock import patch
import mexc_runner_v1713 as r
import mexc_lifecycle as life
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_asset_dna_v171 as dna
from test_mexc_hybrid_v15 import active,item,packed
from test_mexc_supertrend_v166 import T
NOW=T-T%3600000

def a(side=1,**kw):
    d=active(side,opened=NOW,v171_runner=True,alpha_exit_policy=dna.POLICY,fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0004)
    d.update(v1713_policy=r.POLICY,sizing={'position_usdt':200.,'v168_funding_reserve_rate':.0006},**kw)
    return d

def bar(i,o,h,l,c,side=1):
    if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
    return packed(NOW+i*60000,o,h,l,c)

def five(seq,end=NOW,side=1):
    out=[]
    for i,(o,h,l,c) in enumerate(seq):
        if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
        out.append(packed(end-(len(seq)-i)*300000,o,h,l,c))
    return out

class Retention(unittest.TestCase):
    def setUp(self):self.env=patch.dict(os.environ,{'BZU_V1713_RETENTION':'true'});self.env.start();self.addCleanup(self.env.stop)
    def test_target_touch_monotone_long_short_no_ceiling(self):
        for side in (1,-1):
            with self.subTest(side=side):
                x=a(side);data=item([bar(0,100,103,99.5,102.8,side)])
                self.assertIsNone(life.advance(x,data,NOW+60000,round_price=sc.round_price))
                v=x['v1713_runner_state'];self.assertTrue(v['initial_target_reached']);self.assertGreaterEqual(v['retention_actual_pct'],49.9);self.assertEqual(v['retention_target_pct'],50);self.assertEqual(x['tp'],100+side*2);self.assertEqual(x['stop_effective_ts'],NOW+60000)
                stop=x['stop'];self.assertIsNone(life.advance(x,data,NOW+60000,round_price=sc.round_price));self.assertEqual(x['stop'],stop)
                data['candles_1m'].append(bar(1,102.8,104,102.6,103.8,side));self.assertIsNone(life.advance(x,data,NOW+120000,round_price=sc.round_price));self.assertGreater(side*(x['stop']-stop),0)
    def test_old_stop_first_same_bar(self):
        x=a();res=life.advance(x,item([bar(0,100,103,98,102.5)]),NOW+60000,round_price=sc.round_price);self.assertEqual(res['reason'],'STOP');self.assertNotIn('v1713_runner_state',x)
    def test_drawdown_shortfall_no_retroactive_fill(self):
        x=a();x['stop']=100.2;ctx=r.Context({},NOW+60000)
        stop=r.protect(x,100.2,4,100.8,NOW+60000,.01,{},ctx,'OBSERVED_M1');self.assertLess(stop,100.8);self.assertGreaterEqual(stop,100.2);self.assertTrue(x['v1713_runner_state']['retention_shortfall']);self.assertEqual(x['stop_effective_ts'],NOW+60000)
    def test_targets_causal_swing_zone_and_projection(self):
        seq=[(100,101,99,100)]*4+[(103,106,102,104)]+[(102,103,101,102)]*5
        item5={'candles_5m':five(seq)};ctx=r.Context(item5,NOW)
        z=ctx.targets(1,NOW,104,.01);self.assertFalse(z['projected']);self.assertEqual(z['low'],106);self.assertLessEqual(z['known_ts'],NOW)
        future=packed(NOW,104,999,1,105);ctx2=r.Context({'candles_5m':item5['candles_5m']+[future]},NOW);self.assertEqual(z,ctx2.targets(1,NOW,104,.01))
        z=ctx.targets(1,NOW,110,.01);self.assertTrue(z['projected']);self.assertGreater(z['low'],110)
        self.assertIsNone(r.Context({},NOW).targets(1,NOW,110,.01))
    def test_strong_and_exhausted(self):
        seq=[(100+i*.5,100.7+i*.5,99.9+i*.5,100.5+i*.5) for i in range(8)]
        ctx=r.Context({'candles_5m':five(seq)},NOW);self.assertEqual(ctx.impulse(1,NOW,4,3.8)[0],'STRONG')
        seq=[(100+i*.5,100.8+i*.5,99.8+i*.5,100.5+i*.5) for i in range(6)]+[(103,103.1,100.5,100.6),(100.6,101,100.2,100.4)]
        ctx=r.Context({'candles_5m':five(seq)},NOW);self.assertEqual(ctx.impulse(1,NOW,4,.4)[0],'EXHAUSTED')
        # An unclosed bar is not a reversal confirmation.
        self.assertNotEqual(ctx.impulse(1,NOW-300000,4,.4)[0],'EXHAUSTED')
    def test_exhaustion_exit_fresh_quote_only(self):
        x=a();x.update(stop=100.1,peak_r=3.,v171_locked=True,be_armed=True)
        q=item([bar(0,101,101.2,100.6,100.8)],quote=100.9,ts=NOW+61000,valid=False)
        with patch.object(r.Context,'impulse',return_value=('EXHAUSTED',101.2,-.7)):
            self.assertIsNone(life.advance(x,q,NOW+60000,round_price=sc.round_price));self.assertTrue(x['v1713_runner_state']['exit_pending'])
        q['quote_valid']=True;q['bid']=q['ask']=q['price']=101.
        res=life.advance(x,q,NOW+61000,round_price=sc.round_price);self.assertEqual(res['reason'],'V1713_IMPULSE_EXHAUSTED');self.assertEqual(res['closed_ts'],NOW+61000);self.assertEqual(res['exit'],101.)
    def test_release_limit_does_not_change_quality_and_requires_funding(self):
        x=a();x.update(phase='OPEN',order_type='LIMIT',quality='AMBIGUOUS_LIMIT_FILL',stop=101.,be_armed=True,stop_effective_ts=NOW+60000,v168_checked_ts=NOW+120000,funding_status=p.GOOD_FUND,v1713_runner_state={'observed_until_ts':NOW+120000});x['sizing'].update(v168_leverage=5.,portfolio_reserved_risk_usd=5.)
        self.assertEqual(p.exposure(x,NOW+120000)[0],0);self.assertEqual(x['quality'],'AMBIGUOUS_LIMIT_FILL');self.assertEqual(x['v1713_release_status'],'RELEASED')
        x['funding_status']='FUNDING_HISTORY_UNAVAILABLE';self.assertEqual(p.exposure(x,NOW+120000)[0],5);self.assertEqual(x['v1713_release_status'],'FUNDING_UNCERTAIN')
        x['funding_status']=p.GOOD_FUND;x['data_gap']=True;self.assertEqual(p.exposure(x,NOW+120000)[0],5)
    def test_migration_preserves_old_peak_and_stop(self):
        x=a();del x['v1713_policy'];x.update(stop=101.8,peak_r=3.,be_armed=True,v171_locked=True)
        q=item([bar(0,102,102.5,101.9,102.1)]);self.assertIsNone(life.advance(x,q,NOW+60000,round_price=sc.round_price));self.assertTrue(x['v1713_migrated']);self.assertGreaterEqual(x['stop'],101.8);self.assertEqual(x['v1713_runner_state']['initial_target_known_ts'],NOW+60000)
    def test_funding_cost_net_floor(self):
        x=a();x['funding_r']=.15;stop=r.protect(x,99,3,102.8,NOW+60000,.01,{},r.Context({},NOW+60000),'OBSERVED_M1');self.assertGreaterEqual(r.net_per_unit(x,stop),.5*r.net_per_unit(x,103)-1e-9)

if __name__=='__main__':unittest.main()
