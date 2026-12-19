import math
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import mexc_paired_entry_v178 as p
import mexc_profit_v168 as profit
import mexc_setups_v1684 as setups
import mexc_asset_dna_v171 as dna
import mexc_btc_impulse_v175 as btc
import mexc_relative_alpha_v176 as alpha
import mexc_multi_scanner as sc

T=1800000000000
def candidate(order='LIMIT',side=1):
    c=dict(symbol='ORDI_USDT',v167_route='SMC_FVG',side=side,entry=100.,stop=100.-side*2,tp=100.+side*6,risk=2.,tick=.1,
           order_type=order,signal_id='id',signal_event_key='episode',v171_runner=True,limit_ttl_min=8,alpha_limit_strict=True,
           v178_context={'htf_state':'TREND','relative':'ALIGNED'},v178_origin={'level':101. if side==1 else 99.},
           _v178_pair_sizing=dict(contracts=5,contract_size=1.,portfolio_reserved_risk_usd=11.))
    return c

def bar(t,o,h,l,c):
    return dict(t=t//1000,o=o,h=h,l=l,c=c)

class Fixes(unittest.TestCase):
    def test_r24_routing(self):
        for name in setups.ROUTES:
            self.assertEqual(profit.route({'setup':name}),name)
            c=dict(candidate(),setup=name)
            with patch.object(profit.prev,'prepare',return_value=c) as prepared,patch.object(profit.prev,'recover_ok',return_value=True):
                out=profit.prepare(sc,{'ask':101,'bid':100},c,[],[],{},T,[],[],[],[],{'min_stop_pct':.012})
                self.assertEqual(out['v167_route'],name)
                self.assertTrue(prepared.call_args.kwargs['supertrend_route'])
    def test_dna_retains_named_zone(self):
        c=candidate()
        c.update(bid=101.,ask=101.1,structural_stop=98.7,stop=98.5,
                 v1686_zone={'kind':'FVG','side':1,'known':T-300000,'low':99.8,'high':100.2})
        def rows(step,n):
            return [sc.Bar(T-(n-i)*step,100,101,99,100,1) for i in range(n)]
        with patch.object(dna,'_pivots',return_value=iter([(98.,T-3600000)])):
            out,_=dna.displaced(c,(None,rows(300000,30),None,rows(3600000,30)),[{'kind':'ORDER_BLOCK','side':1,'known':T-300000,'low':96,'high':97}],T)
        self.assertTrue(out)
        for x in out:
            self.assertTrue(99.8-1e-9<=x['entry']<=100.2+1e-9)
            self.assertLess(x['stop'],c['structural_stop'])
            self.assertTrue(x['v171_entry']['kind'].startswith('ORIGIN_'))
    def test_rounding_one_r(self):
        a=dict(side=-1,entry=2.284,risk=2.315-2.284,symbol='ORDI_USDT',fee_rate=.0002,slippage_rate=.0001)
        peak=(2.284-2.253)/a['risk']
        self.assertLess(peak,1)
        with patch('mexc_adaptive_profit_lock.trigger_r',return_value=1.5):
            stop=dna.protect(a,2.315,peak,2.253,T,.001,{})
        self.assertLess(stop,a['entry'])
        self.assertTrue(a['be_armed'])
    def test_calibration_unknown_is_not_loss_metadata(self):
        c=dna._route_calibration('SMC_FVG',[dict(net_r=-1,route='LIMIT',regime='TRANSITION')]*4)
        self.assertFalse(c['require_htf_trend']);self.assertFalse(c['strict_expansion'])
        losses=[dict(net_r=-1,route='LIMIT',regime='TRANSITION',v178_context={'htf_state':'TREND'},peak_r=.2)]*4
        c=dna._route_calibration('SMC_FVG',losses)
        self.assertFalse(c['require_htf_trend']);self.assertTrue(c['strict_expansion'])
        self.assertFalse(dna._shadow_matches_calibration({'side':1},c))
        self.assertTrue(dna._shadow_matches_calibration({'side':1,'v178_context':{'local_er':.8,'local_move_atr':1.4,'local_side':1}},c))
    def test_gap_and_full_horizon(self):
        rows=[SimpleNamespace(ts=T+i*900000,close=100+math.sin(i/2)+i*.1) for i in range(80)]
        self.assertTrue(alpha.compute_relative_alpha(rows,rows)['available'])
        self.assertIsNone(alpha.compute_relative_alpha(rows,rows)['alpha_24h_pct'])
        gap=rows[:-4]+rows[-3:]
        self.assertFalse(alpha.compute_relative_alpha(gap,rows)['available'])
        self.assertFalse(alpha.compute_relative_alpha(rows[:-1],rows)['available'])
    def test_shock_direction_matches_horizon(self):
        # 4h fall, last hour rising, last 15m above flat threshold but no M15 shock.
        closes=[100.]*20+[99.7,99.3,99,98.7,98.4,98.1,97.8,97.5,97.2,97,96.8,96.5,96.6,96.7,96.8,97.0]
        rows=[SimpleNamespace(ts=T+i*900000,open=c-.2,close=c,high=c+.5,low=c-.5) for i,c in enumerate(closes)]
        h1=[SimpleNamespace(ts=T+i*3600000,open=100,close=100,high=101,low=99) for i in range(9)]
        now=rows[-1].ts+900000
        with patch.object(btc,'pressure_enabled',return_value=True):
            q=btc.evaluate_pressure({'price':97.,'state':'TREND','side':1},rows,h1,[],now)
        self.assertLess(q['ret_4h'],0);self.assertGreater(q['ret_1h'],0)
        self.assertEqual(q['pressure_side'],-1);self.assertEqual(q['pressure_cause'],'H4_SHOCK')
    def test_residual_has_no_future_or_gap(self):
        b=[SimpleNamespace(ts=T+i*900000,close=100+math.sin(i/3)+i*.05) for i in range(100)]
        a=[SimpleNamespace(ts=x.ts,close=x.close*(1+.002*math.sin(i/2))) for i,x in enumerate(b)]
        now=T+90*900000
        self.assertEqual(p.residual_state(a,b,now),p.residual_state(a[:90],b[:90],now))
        self.assertIsNone(p.residual_state(a[:40]+a[41:],b,now))

class PairTests(unittest.TestCase):
    def test_equal_risk_and_no_confirmation_bar_fill(self):
        book={};c=candidate()
        self.assertTrue(p.register(book,c,T))
        self.assertFalse(p.register(book,c,T))
        pair=next(iter(book[p.KEY]['active'].values()));a,b=(pair['arms'][k] for k in ('A','B'))
        for key in ('entry','stop','tp','risk','sizing'):
            self.assertEqual(a[key],b[key])
        item=dict(candles_1m=[bar(T,102,102.5,99.5,101.5)],quote_valid=True,bid=101.4,ask=101.5,quote_ts=T+60000)
        p._wait(b,item,T+60000)
        self.assertEqual(b['phase'],'PENDING_LIMIT');self.assertIsNone(b['opened_ts']);self.assertEqual(b['placed_ts'],T+60000)
        sc.advance(b,item,T+60000,round_price=sc.round_price)
        self.assertEqual(b['phase'],'PENDING_LIMIT')
        self.assertEqual(pair['risk_usd'],10.)
    def test_invalidated_reclaim_is_miss(self):
        book={};p.register(book,candidate(),T);b=next(iter(book[p.KEY]['active'].values()))['arms']['B']
        p._wait(b,dict(candles_1m=[bar(T,101,102,97,101.5)]),T+60000)
        self.assertEqual(b['status'],'expired');self.assertEqual(b['net_r'],0.)
    def test_gap_censored(self):
        b={};p.register(b,candidate(),T);a=next(iter(b[p.KEY]['active'].values()))['arms']['B']
        p._wait(a,{'candles_1m':[]},T+180000)
        self.assertEqual(a['status'],'censored');self.assertIsNone(a['net_r'])
    def test_labels_only_available_in_past(self):
        row=dict(group='x',end_ts=T,arms={'A':dict(status='closed',net_r=-1.),'B':dict(status='expired',net_r=0.)})
        rows=[row]*30
        self.assertEqual(p.learn(rows,'x',T)['n'],0)
        self.assertEqual(p.learn(rows,'x',T+1)['choice'],'B')
        self.assertEqual(p.learn(rows[:29],'x',T+1)['choice'],'A')
        row['arms']['B']['status']='censored'
        self.assertEqual(p.learn(rows,'x',T+1)['n'],0)
    def test_complete_pair_and_metrics(self):
        book={};c=candidate(order='MARKET');p.register(book,c,T)
        pair=next(iter(book[p.KEY]['active'].values()))
        item=dict(candles_1m=[bar(T,100,101,97,98)],tick=.1,quote_valid=True,bid=97.9,ask=98.,quote_ts=T+60000,funding_events=[])
        p.advance(sc,book,{c['symbol']:(item,)},T+60000)
        r=p.summary(book)
        self.assertEqual(r['window_pairs'],1);self.assertEqual(r['A']['fills'],1);self.assertEqual(r['B']['fills'],0);self.assertEqual(r['B']['mean_opportunity_r'],0.)
        self.assertFalse(r['automatic_selection'])

if __name__=='__main__':unittest.main()
