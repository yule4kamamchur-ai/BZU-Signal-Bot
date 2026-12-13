"""v16.8 independent risk/economics and causal learning regressions."""
import copy,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_parallel_v164 as par
import mexc_supertrend_v166 as st
from test_mexc_supertrend_v166 import fixture,pack,T,CONTRACT,select
from test_mexc_regime_v164 import raw_fixture,state_fixture
from test_mexc_api_v1511 import mock_good


def candidate(side=1,dist=1.5,symbol='LINK_USDT',rr=2.5):
    return dict(symbol=symbol,side=side,entry=100.,stop=100-side*dist,tp=100+side*dist*rr,risk=dist,tick=.01,contract_spec=CONTRACT,fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0004,funding_rate=0.,model_schema=p.SCHEMAS[0],v167_route=p.ROUTES[0],alpha_exit_policy='V168_STRUCTURAL',order_type='MARKET',family='TREND_PULLBACK',regime='TREND',signal_event_key='new')


def hist(c,idx,net=2.,source='PAPER',**kw):
    row=dict(symbol=c['symbol'],side=c['side'],model_schema=c['model_schema'],v167_route=c['v167_route'],alpha_exit_policy='V168_STRUCTURAL',route=c['order_type'],family=c['family'],regime=c['regime'],quality='OBSERVED_M1',cost_status=p.GOOD_FUND,opened_ts=T-900000-idx*60000,placed_ts=T-900000-idx*60000,closed_ts=T-60000-idx*60000,signal_event_key='event'+str(idx),trade_id='trade'+str(idx),source=source,net_r=net,net_usd=0.,entry=c['entry'],initial_stop=c['stop'],risk=c['risk'],tp=c['tp'],exit=c['tp'] if net>0 else c['stop'],reason='TAKE_PROFIT' if net>0 else 'STOP',v168_tp_band=p.tp_band(c['side']*(c['tp']-c['entry'])/c['risk']),v168_barrier_class=c.get('v168_barrier_class','0'))
    return {**row,**kw}


def protected(c,z,now=T):
    return {**c,'sizing':z,'phase':'OPEN','initial_stop':c['stop'],'stop':100+c['side']*.8,'be_armed':True,'stop_effective_ts':now-60000,'v168_checked_ts':now,'quality':'OBSERVED_M1','funding_status':p.GOOD_FUND,'funding_r':0.,'opened_ts':now-180000,'processed_until_ts':now,'v168_checked_quote_ts':now,'v168_checked_quote':100+c['side']*2,'pnl_usd':0.}


class Profit168(unittest.TestCase):
    def test_long_short_money_geometry(self):
        for side in (1,-1):
            with self.subTest(side=side):
                c=candidate(side); z=p.size(c,{})
                self.assertIsNotNone(z); self.assertGreaterEqual(z['portfolio_reserved_risk_usd'],4.4);self.assertLessEqual(z['portfolio_reserved_risk_usd'],5.)
                self.assertGreaterEqual(z['v168_net_tp_usd'],7.); self.assertLessEqual(z['position_usdt'],500.);self.assertEqual(c['stop'],100-side*1.5);self.assertEqual(c['tp'],100+side*3.75)
                qty=z['position_usdt']/c['entry']; loss=qty*(c['risk']+p.price_cost(c,c['stop'],z['v168_funding_reserve_rate']));self.assertAlmostEqual(loss,z['portfolio_reserved_risk_usd'])
                self.assertAlmostEqual(qty*(abs(c['tp']-c['entry'])-p.price_cost(c,c['tp'],z['v168_funding_reserve_rate'])),z['v168_net_tp_usd'])
    def test_invalid_economics_no_mutation_levels(self):
        for c,reason in [(candidate(dist=.15),'V168_STOP_TOO_TIGHT'),(candidate(rr=1.6),'V168_TARGET_R_RANGE'),(candidate(dist=1.,rr=1.8),'V168_NET_TP_LT_7')]:
            e,s,t=c['entry'],c['stop'],c['tp'];self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],reason);self.assertEqual((e,s,t),(c['entry'],c['stop'],c['tp']))
    def test_contract_minimum_margin_and_no_risk_multipliers(self):
        c=candidate();z=p.size(c,{});self.assertEqual(z,p.size({**c,'risk_multiplier':.001},{}));c['contract_spec']={**CONTRACT,'maxLeverage':1};self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'V168_NET_TP_LT_7')
        c=candidate();c['contract_spec']={**CONTRACT,'minVol':100000};self.assertIsNone(p.size(c,{}))
    def test_pending_or_unprotected_reserves_one_risk(self):
        c=candidate();z=p.size(c,{});k=p.slot(c['symbol']);b={'_v167_slots':[k],'_v168_asof':T,k+'_active':{**c,'sizing':z,'phase':'PENDING_LIMIT','pnl_usd':0.}}
        other=candidate(symbol='LTC_USDT');self.assertIsNone(p.size(other,b));self.assertEqual(other['alpha_execution_reason'],'V168_ACTIVE_RISK_BUSY')
        b[k+'_active']['phase']='OPEN';self.assertIsNone(p.size(other,b));self.assertIsNone(p.size(c,b));self.assertEqual(c['alpha_execution_reason'],'V168_SYMBOL_BUSY')
    def test_be_needs_stressed_costs_and_fresh_data(self):
        c=candidate();z=p.size(c,{});a=protected(c,z);self.assertEqual(p.exposure(a,T)[0],0.)
        for update in ({'stop':100.},{'v168_checked_ts':T-1},{'quality':'DATA_GAP'},{'data_gap':True},{'funding_status':'FUNDING_HISTORY_UNAVAILABLE'},{'stop_effective_ts':T+1},{'funding_r':1.}):
            with self.subTest(update=update):self.assertGreater(p.exposure({**a,**update},T)[0],0.)
    def test_profit_lock_releases_risk_not_margin(self):
        c=candidate(dist=2.5,rr=3.);z=p.size(c,{});k=p.slot(c['symbol']);a=protected(c,z);b={'_v167_slots':[k],'_v168_asof':T,k+'_active':a}
        self.assertGreater(p.locked_profit(a,T),0.)
        self.assertEqual(p.risk_slots(b,T)['free_slots'],1)
        q=candidate(symbol='LTC_USDT',dist=2.5,rr=3.);qz=p.size(q,b);self.assertIsNotNone(qz)
        self.assertLessEqual(qz['portfolio_reserved_risk_usd'],5.)
        self.assertLessEqual(p.exposure(a,T)[1]+qz['position_usdt'],500.)
        self.assertLessEqual(p.exposure(a,T)[2]+p.exposure({**q,'sizing':qz,'phase':'PENDING_LIMIT'},T)[2],100.)
        b[p.slot(q['symbol'])+'_active']={**q,'sizing':qz,'phase':'PENDING_LIMIT','pnl_usd':0.}
        other=candidate(symbol='ORDI_USDT',dist=2.5,rr=3.);self.assertIsNone(p.size(other,b));self.assertEqual(other['alpha_execution_reason'],'V168_ACTIVE_RISK_BUSY')
        self.assertEqual(p.risk_slots(b,T)['free_slots'],0)
    def test_compatible_prior_dedup_no_future_no_blind_admission(self):
        c=candidate();x=p.estimate(c,[],[],[],[],T);self.assertFalse(x['eligible']);self.assertEqual(x['status'],'INSUFFICIENT_COMPATIBLE_PRIOR')
        h=[hist(c,i) for i in range(3)];x=p.estimate(c,h,[],[],[],T);self.assertTrue(x['eligible']);self.assertGreater(x['expected_r'],0);self.assertEqual(x['source_counts']['OWN_PAPER'],3)
        bad=[{**h[0],'closed_ts':T+1,'signal_event_key':'future'},{**h[0],'model_schema':p.SCHEMAS[1],'signal_event_key':'other'},{**h[0],'cost_status':'FUNDING_HISTORY_UNAVAILABLE','signal_event_key':'badfund'},{**h[0],'side':-1,'signal_event_key':'wrongside'}];self.assertEqual(x,p.estimate(c,h+[h[0]]+bad,[],[],[],T));self.assertFalse(p.estimate(c,[hist(c,i,net=-1.) for i in range(3)],[],[],[],T)['eligible'])
    def test_shadow_distinct_from_paper_and_old_geometry(self):
        c=candidate();h=[hist(c,i,source='SHADOW') for i in range(3)];x=p.estimate(c,[],h,[],[],T);self.assertEqual(x['source_counts']['OWN_SHADOW'],3);self.assertEqual(x['source_counts']['OWN_PAPER'],0);self.assertLess(x['effective_n'],1.1)
        older=[({**hist(c,i), 'model_schema':sc.MODEL_SCHEMA,'alpha_profile':'ST_M15_CONTROL','alpha_exit_policy':'V166_STATIC','initial_stop':99.5,'entry':100.,'tp':101.25,'exit':101.},'CONTROL_PAPER') for i in range(3)];self.assertEqual(p.estimate(c,[],[],older,[],T)['source_counts']['CONTROL_PAPER'],3)
        for r,_ in older:r['initial_stop']=99.9
        self.assertEqual(p.estimate(c,[],[],older,[],T)['n'],0)
    def test_only_approved_routes(self):
        self.assertEqual(p.route({'setup':'SUPERTREND_M15_M1_PULLBACK'}),'ST_M15_CONTROL');self.assertEqual(p.route({'family':'BREAKOUT_RETEST','research_variant':'RETEST_12'}),'RETEST_12');self.assertEqual(p.route({'family':'BREAKOUT_RETEST','research_variant':'MEMORY_RETEST'}),'MEMORY_RETEST');self.assertEqual(p.route({'family':'LIQUIDITY_SWEEP'}),'LIQUIDITY_SWEEP')
        for family in ('MOMENTUM','FAILED_BREAKOUT','TREND_PULLBACK','BREAKOUT_RETEST'):self.assertIsNone(p.route({'family':family}))
    def test_legacy_routes_integration_and_no_chase_override(self):
        row,raw,now,args=raw_fixture();base={**raw,**row};c=next(c for c in raw['_alpha_candidates'] if c['status']=='READY')
        for variant in ('RETEST_12','MEMORY_RETEST'):
            q={**c,'family':'BREAKOUT_RETEST','research_variant':variant,'rejection_codes':['RESEARCH_ONLY'],'status':'WATCH'}
            z=p.prepare(sc,base,q,[],[],{},now,args['bars_1m'],args['bars_5m'],args['bars_15m'],args['bars_1h'],args['spec']);self.assertIsNotNone(z);self.assertEqual(z['v167_route'],variant);self.assertEqual(z['risk_multiplier'],1.);self.assertFalse(z.get('research_variant'));self.assertTrue(z['v168'])
            self.assertIsNone(p.prepare(sc,base,{**q,'rejection_codes':['RESEARCH_ONLY','OPPOSITE_IMPULSE']},[],[],{},now,args['bars_1m'],args['bars_5m'],args['bars_15m'],args['bars_1h'],args['spec']))
    def test_cold_start_probe_then_rank_and_admit(self):
        b,m,m15,h=fixture();b['funding_events']=[];raw=select(b,m,m15,h,'ST_M15_CONTROL');e=raw['entry'];raw.update(stop=e-1.5,tp=e+3.75,risk=1.5,rr=2.5,net_rr=2.3)
        # Synthetic *detector output* to exercise the real scanner admission; not historical trading results.
        with patch.object(st,'select',return_value=raw):
            book={};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});self.assertEqual(r['open_count'],0);self.assertGreaterEqual(r['shadow_open'],1);self.assertTrue(any(a['v167_route']==p.ROUTES[0] and a['v168_tp_band']=='BASE' for a in book['v168_probes'].values()));self.assertIn('V168_FORECAST_UNCERTAIN',r['v168'][b['symbol']]['rejections'])
            book={p.slot(b['symbol'])+'_history':[hist(candidate(),i) for i in range(3)]};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});self.assertEqual(r['open_count'],1);a=p.positions(book)[0];self.assertEqual(a['alpha_profile'],p.PROFILE);self.assertIn(a['model_schema'],p.SCHEMAS);self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],7);self.assertGreaterEqual(r['reserved_usdt'],4.4);self.assertLessEqual(r['reserved_usdt'],5.);json.dumps(r,allow_nan=False)
    def test_real_scan_integration_h1_drain(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{'BZU_V164_PAPER':'true','BZU_V164_FLOW':'false','BZU_V166_PAPER':'true','BZU_V167_PAPER':'true','BZU_V168_PAPER':'true','BZU_V168_H1_DRAIN':'true'}):
            o,m=Path(d)/'state.json',Path(d)/'memory.json';s=sc.run_cycle(o,m,fetcher=mock_good);self.assertEqual(s['health']['status'],'OK');self.assertEqual(s['parallel_v164']['accounts'][p.PROFILE]['mode'],'PAPER_SEPARATE_ACCOUNT');self.assertEqual(s['parallel_v164']['accounts']['ST_M15_CONTROL']['mode'],'PAPER_SEPARATE_ACCOUNT');self.assertEqual(set(s['portfolio_research']),{'RANGE_ONLY'});self.assertTrue(s['h1_trend']['allow_new']);self.assertTrue(s['portfolio_research']['RANGE_ONLY']['allow_new']);self.assertEqual(s,json.loads(o.read_text()))
    def test_structural_be_only_after_confirmed_m5_and_full_costs(self):
        from test_mexc_structural_v151 import TrailTests,T as start
        from test_mexc_hybrid_v15 import active,item
        from mexc_geometry import POLICY
        from mexc_lifecycle import advance
        for side in (1,-1):
            a=active(side,opened=start,geometry_policy=POLICY,trail_start_ts=start,trail_atr_m5=.4,fee_rate=.0002,slippage_rate=.0001)
            a.update(alpha_exit_policy='V168_STRUCTURAL',spread_cost_rate=.0004,trail_start_r=1.5,tp=100+side*6,v168_funding_reserve_rate=.0006)
            bars=TrailTests().swing_rows(side);old=a['stop'];self.assertIsNone(advance(a,item(bars[:14]),start+14*60000,round_price=sc.round_price));self.assertEqual(a['stop'],old)
            b=copy.deepcopy(a);b['v168_funding_reserve_rate']=.02
            self.assertIsNone(advance(b,item(bars),start+15*60000,round_price=sc.round_price));self.assertEqual(b['stop'],old)
            self.assertIsNone(advance(a,item(bars),start+15*60000,round_price=sc.round_price));self.assertGreater(side*(a['stop']-100),p.price_cost(a,a['stop'],.0006));self.assertEqual(a['stop_effective_ts'],start+15*60000)
    def test_h1_archive_preserves_history_and_avoids_recalculation(self):
        import mexc_h1_trend as h
        from test_mexc_h1_trend import NOW,item
        old={};h.update(old,[item()],NOW,profile='CLOSE_PRIOR',allow_new=False)
        # A real initialized legacy book; already flat at retirement.
        self.assertFalse(old['positions'])
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'BZU_V168_H1_DRAIN':'true','BZU_V164_PAPER':'false'}):
            o,m=Path(d)/'state.json',Path(d)/'memory.json';m.write_text(json.dumps({'h1_close_book':old}))
            first=sc.run_cycle(o,m,fetcher=mock_good);self.assertEqual(first['portfolio_research']['CLOSE_PRIOR']['v168_retirement'],'ARCHIVED');self.assertFalse(first['portfolio_research']['CLOSE_PRIOR']['allow_new']);saved=json.loads(m.read_text())['h1_close_book'];self.assertEqual(saved['history'],old['history'])
            with patch.object(h,'update',wraps=h.update) as spy:
                second=sc.run_cycle(o,m,fetcher=mock_good)
                self.assertNotIn('CLOSE_PRIOR',[x.kwargs.get('profile') for x in spy.call_args_list]);self.assertEqual(second['portfolio_research']['CLOSE_PRIOR'],first['portfolio_research']['CLOSE_PRIOR'])
    def test_probe_fill_model_does_not_count_shadow_as_paper(self):
        c={**candidate(),'order_type':'LIMIT'};h=hist(c,0,source='SHADOW');miss={'symbol':c['symbol'],'side':c['side'],'model_schema':c['model_schema'],'v167_route':c['v167_route'],'order_type':'LIMIT','placed_ts':T-600000,'ts':T-1000,'quality':'OBSERVED_M1','signal_event_key':'miss','v168_barrier_class':'0'}
        filled=p.estimate(c,[],[h],[],[],T);self.assertGreater(filled['p_fill'],.5);self.assertGreater(filled['shadow_fill_weight'],0);self.assertEqual(filled['source_counts']['OWN_PAPER'],0)
        missed=p.estimate(c,[],[],[],[],T,[miss]);self.assertLess(missed['p_fill'],.5);self.assertEqual(missed['n'],0)
    def test_disabled_profile_no_new_probe(self):
        b,*_=fixture();r=p.update(sc,{},state_fixture(b,T),{b['symbol']:b},allow_new=False);self.assertEqual(r['shadow_open'],0);self.assertEqual(r['open_count'],0)

class Profit1681Fix(unittest.TestCase):
    def swing_rows(self,side=1):
        # Peaks at 1.1R, 2.7R, 2.9R, 3.3R and 3.9R. The 2.7R candidate
        # is nearest in its band; the latest unclosed 4R pivot must be ignored.
        vals=[.4,1.1,.4,2.7,.4,2.9,.4,3.3,.4,3.9,.4,4.,.4]
        start=T-T%900000-(len(vals)-1)*900000
        out=[]
        for i,v in enumerate(vals):
            high=100+v;low=99.7;close=100.1
            if side==-1:high,low,close=200-low,200-high,200-close
            out.append(sc.Bar(start+i*900000,100.,high,low,close,100.))
        return out

    def test_structural_targets_both_directions_no_farthest_default(self):
        for side in (1,-1):
            c={**candidate(side,dist=1.),'setup':'SUPERTREND_M15_M1_PULLBACK','status':'READY'}
            before=copy.deepcopy(c);rows=self.swing_rows(side)
            out=p.structural_tp(c,rows,[],T)
            self.assertEqual(c,before);self.assertEqual([x['v168_tp_band'] for x in out],list(p.TP_BANDS))
            self.assertEqual([round(x['rr'],1) for x in out],[2.5,2.7,3.3,3.9]);self.assertTrue(all(x['stop']==c['stop'] for x in out))
            self.assertGreater(out[-1]['v168_barrier_count'],out[1]['v168_barrier_count'])
            self.assertEqual(len({x['model_schema'] for x in out}),4)
            self.assertEqual(out,p.structural_tp(c,rows+[sc.Bar(T+900000,100,999,1,100,10)],[],T))
            self.assertEqual(len(p.structural_tp(c,[],[],T)),1)
    def test_gap_pivot_not_used(self):
        c={**candidate(dist=1.),'setup':'SUPERTREND_M15_M1_PULLBACK','status':'READY'}
        a,b,z=self.swing_rows()[:3]
        b=sc.Bar(b.ts,100,103.2,99.7,100,100)
        z=sc.Bar(z.ts+900000,100,100.4,99.7,100,100)
        self.assertEqual(len(p.structural_tp(c,[a,b,z],[],T)),1)
    def test_instrument_specific_floor_and_tick(self):
        for spec in sc.INSTRUMENTS:
            floor=spec['min_stop_pct'];sym=spec['symbol']
            c=candidate(dist=100*floor*.9,symbol=sym,rr=4.);self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'V168_STOP_TOO_TIGHT')
            c=candidate(dist=100*floor,symbol=sym,rr=4.);p.size(c,{});self.assertNotEqual(c.get('alpha_execution_reason'),'V168_STOP_TOO_TIGHT')
        c=candidate(dist=.5,rr=4.);c['contract_spec']={**CONTRACT,'min_stop_pct':.006};self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'V168_STOP_TOO_TIGHT')
        c=candidate(dist=.5,rr=4.);c['tick']=.3;self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'V168_STOP_TOO_TIGHT')
        c=candidate();c['contract_spec']={**CONTRACT,'min_stop_pct':float('nan')};self.assertIsNone(p.size(c,{}));self.assertEqual(c['alpha_execution_reason'],'V168_INVALID_STOP_SPEC')
    def test_target_evidence_isolated_and_barriers_conditioned(self):
        c=p.tag_target(candidate());extended=p.tag_target(candidate(rr=3.3),2)
        base=[hist(c,i) for i in range(4)]
        transfers=[({**h,'model_schema':sc.MODEL_SCHEMA,'alpha_exit_policy':'V166_STATIC','alpha_profile':'ST_M15_CONTROL'},'CONTROL_PAPER') for h in base]
        self.assertTrue(p.estimate(c,base,[],transfers,[],T)['eligible'])
        self.assertEqual(p.estimate(extended,base,[],transfers,[],T)['n'],0)
        self.assertIsNone(p.estimate(extended,base,[],transfers,[],T)['p_target'])
        old=[{**hist(extended,i),'model_schema':p.OLD_SCHEMAS[0]} for i in range(3)]
        self.assertEqual(p.estimate(extended,old,[],[],[],T)['n'],0)
        wrong=[{**hist(extended,i),'v168_barrier_class':'0'} for i in range(4)]
        self.assertEqual(p.estimate(extended,wrong,[],[],[],T)['n'],0)
        exact=[hist(extended,i,net=2.) for i in range(4)]
        self.assertTrue(p.estimate(extended,exact,[],[],[],T)['eligible'])
        self.assertGreater(p.estimate(extended,exact,[],[],[],T)['p_target'],.5)
        self.assertFalse(p.estimate(extended,[hist(extended,i,net=-1.) for i in range(4)],[],[],[],T)['eligible'])
    def test_reject_mislabeled_target_and_prefer_paper(self):
        c=p.tag_target(candidate());h=hist(c,0);x={**h,'tp':c['entry']+4*c['risk']}
        self.assertEqual(p.estimate(c,[x],[],[],[],T)['n'],0)
        shadow={**h,'source':'SHADOW','net_r':-1.};m=p.estimate(c,[h],[shadow],[],[],T)
        self.assertEqual(m['n'],1);self.assertEqual(m['source_counts']['OWN_PAPER'],1)
    def test_distinct_probe_keys(self):
        a=p.tag_target({**candidate(),'status':'READY','signal_id':'s'});b=p.tag_target({**a,'tp':a['entry']+a['risk']*3.2},2);book={}
        p.probe_start(book,a,T);p.probe_start(book,b,T);p.probe_start(book,b,T)
        self.assertEqual(len(book['v168_probes']),2);self.assertEqual({x['v168_tp_band'] for x in book['v168_probes'].values()},{'BASE','EXT_35'})
    def test_full_update_near_expected_profit_beats_far_and_untrained_is_shadow(self):
        # Use a known READY detector output and closed structural pivots; do not
        # interpret synthetic prices/returns as a historical backtest.
        b,m,m15,h=fixture();b['funding_events']=[];raw=select(b,m,m15,h,'ST_M15_CONTROL');e=raw['entry'];raw.update(stop=e-1.,tp=e+2.5,risk=1.,rr=2.5,net_rr=2.3)
        rows=self.swing_rows();offset=e-100.;rows=[sc.Bar(x.ts,x.open+offset,x.high+offset,x.low+offset,x.close+offset,x.volume) for x in rows]
        b['candles_15m']=pack(rows);base=p.tag_target({**candidate(dist=1.),'regime':raw['regime']});near=p.tag_target({**base,'tp':102.7},1);far=p.tag_target({**base,'tp':103.9},2)
        bh=[hist(base,i,net=2.2) for i in range(5)]
        fh=[hist(far,i,net=-1.) for i in range(4)]
        with patch.object(st,'select',return_value=raw):
            book={p.slot(b['symbol'])+'_history':bh+fh};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b})
            self.assertEqual(r['open_count'],1);active=p.positions(book)[0];self.assertEqual(active['v168_tp_band'],'BASE');self.assertAlmostEqual(active['tp'],e+2.5)
            self.assertTrue(any(a['v168_tp_band']!='BASE' for a in book['v168_probes'].values()))
            self.assertLessEqual(r['reserved_usdt'],5.);self.assertGreaterEqual(active['sizing']['v168_net_tp_usd'],7.);json.dumps(r,allow_nan=False)
    def test_closed_paper_persists_exact_target_and_old_schema_still_settles(self):
        b,m,m15,h=fixture();b['funding_events']=[];raw=select(b,m,m15,h,'ST_M15_CONTROL');e=raw['entry'];raw.update(stop=e-1.5,tp=e+3.75,risk=1.5,rr=2.5,net_rr=2.3)
        for old in (False,True):
            with self.subTest(old=old),patch.object(st,'select',return_value=raw):
                k=p.slot(b['symbol']);book={k+'_history':[hist(candidate(),i) for i in range(3)]};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});self.assertEqual(r['open_count'],1)
                active=book[k+'_active'];tp=active['tp'];schema=active['model_schema']
                if old:active['model_schema']=schema=p.OLD_SCHEMAS[0]
                # No mutation to stored SL/TP or old schema during migration/settlement.
                res={'reason':'TAKE_PROFIT','quality':'OBSERVED_M1','closed_ts':T+60000,'exit':tp}
                with patch.object(sc,'advance',return_value=res):
                    sc._advance_single_slot(k,sc._slot_group(b['cluster']),{'instruments':[b]},book,now_ms=T+60000,advance_only=True)
                closed=book[k+'_history'][-1];self.assertEqual(closed['tp'],tp);self.assertEqual(closed['model_schema'],schema);self.assertEqual(closed['cost_status'],p.GOOD_FUND);self.assertEqual(closed['v168_tp_band'],'BASE');self.assertGreater(closed['net_usd'],0)
                self.assertIsNone(book.get(k+'_active'))
    def test_shadow_close_preserves_target_and_cost_metadata(self):
        c=p.tag_target({**candidate(dist=1.5,rr=3.3),'signal_id':'s','status':'READY'},2);book={};p.probe_start(book,c,T)
        result={'reason':'TAKE_PROFIT','quality':'OBSERVED_M1','closed_ts':T+60000,'exit':c['tp']}
        with patch.object(sc,'advance',return_value=result):
            p.probe_advance(sc,book,{c['symbol']:({'funding_events':[]},)},T+60000)
        self.assertFalse(book['v168_probes']);closed=book['v168_probe_history'][0];self.assertEqual(closed['tp'],c['tp']);self.assertEqual(closed['initial_stop'],c['stop']);self.assertEqual(closed['v168_barrier_class'],'2');self.assertEqual(closed['reason'],'TAKE_PROFIT');self.assertEqual(closed['cost_status'],p.GOOD_FUND)
if __name__=='__main__':unittest.main()
