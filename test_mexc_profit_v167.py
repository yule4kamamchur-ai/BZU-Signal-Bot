import copy, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v167 as p
import mexc_parallel_v164 as par
import mexc_supertrend_v166 as st
from mexc_lifecycle import advance
from test_mexc_supertrend_v166 import fixture, pack, T, CONTRACT
from test_mexc_regime_v164 import raw_fixture,state_fixture
from test_mexc_api_v1511 import mock_good

class Profit167(unittest.TestCase):
    def legacy(self):
        row,raw,now,args=raw_fixture();row['funding_events']=[]
        c=next(c for c in raw['_alpha_candidates'] if c['status']=='READY')
        return row,raw,now,args,c
    def prepare(self,row,raw,now,args,c,history=(),unfilled=(),consumed=None):
        return p.prepare(sc,{**raw,**row},c,history,unfilled,consumed or {},now,args['bars_1m'],args['bars_5m'],args['bars_15m'],args['bars_1h'],args['spec'],{})
    def test_isolated_schemas_side_route_and_causal_estimator(self):
        c={'model_schema':p.ST_SCHEMA,'order_type':'MARKET','alpha_exit_policy':'V167_TREND','side':1,'family':'TREND_PULLBACK','symbol':'LINK_USDT','regime':'TREND'}
        h={'model_schema':p.ST_SCHEMA,'route':'MARKET','alpha_exit_policy':'V167_TREND','side':1,'family':'TREND_PULLBACK','symbol':'LINK_USDT','regime':'TREND','opened_ts':T-120000,'closed_ts':T-60000,'net_r':2.,'quality':'OBSERVED_M1','trade_id':'a'}
        x=p.estimate(c,[h],[],T);self.assertGreater(x['expected_r'],0);self.assertEqual(x['n'],1)
        variants=[h,{**h,'trade_id':'b','model_schema':p.LEGACY_SCHEMA},{**h,'trade_id':'c','side':-1},{**h,'trade_id':'d','route':'LIMIT'},{**h,'trade_id':'e','alpha_exit_policy':'V167_RETEST'},{**h,'trade_id':'f','closed_ts':T},{**h,'trade_id':'g','cost_status':'FUNDING_HISTORY_UNAVAILABLE'}]
        self.assertEqual(x,p.estimate(c,[h,*variants],[],T));self.assertEqual(p.estimate(c,[],[],T)['expected_r'],0.)
    def test_fill_probability_resolved_attempts_only(self):
        c={'model_schema':p.LEGACY_SCHEMA,'order_type':'LIMIT','alpha_exit_policy':'V167_RETEST','side':1,'family':'BREAKOUT_RETEST','symbol':'LINK_USDT','regime':'TREND'}
        h={'model_schema':p.LEGACY_SCHEMA,'order_type':'LIMIT','alpha_exit_policy':'V167_RETEST','side':1,'symbol':'LINK_USDT','placed_ts':T-600000,'ts':T-60000,'quality':'OBSERVED_M1','signal_id':'m'}
        self.assertEqual(p.estimate(c,[],[],T)['p_fill'],.5);x=p.estimate(c,[],[h],T);self.assertLess(x['p_fill'],.5);self.assertEqual(x,p.estimate(c,[],[h,h,{**h,'signal_id':'future','ts':T}],T))
        f={**h,'route':'LIMIT','trade_id':'fill','signal_id':'fill','opened_ts':T-120000,'closed_ts':T-30000,'net_r':1.,'quality':'AMBIGUOUS_LIMIT_FILL'}
        self.assertGreater(p.estimate(c,[f],[],T)['p_fill'],.5)
    def test_shadow_families_admitted_only_in_new_book(self):
        row,raw,now,args,_=self.legacy()
        for family in ('COUNTERTREND_WAVE','STRUCTURE_CONTINUATION'):
            c=next(c for c in raw['_alpha_candidates'] if c['family']==family)
            z=self.prepare(row,raw,now,args,c);self.assertIsNotNone(z,family);self.assertEqual(z['model_schema'],p.LEGACY_SCHEMA);self.assertFalse(z.get('research_variant'));self.assertEqual(z['alpha_exit_policy'],'V167_'+p.FAMILY_ARCH[family])
        self.assertIsNone(self.prepare(row,raw,now,args,{**c,'rejection_codes':['RESEARCH_ONLY','INVALIDATED_AFTER_TRIGGER']}))
    def test_hard_safety_no_chase_market(self):
        row,raw,now,args,c=self.legacy();self.assertIsNone(self.prepare(row,raw,now,args,{**c,'rejection_codes':['OPPOSITE_IMPULSE']}));self.assertIsNone(self.prepare(row,raw,now,args,{**c,'reference':c['entry']+100*c['risk'],'order_type':'MARKET','rejection_codes':[]}))
    def test_supertrend_unchanged_fixed_exit_and_new_schema(self):
        b,m,m15,h=fixture();old=st.select(sc,b,[],{},T,'ST_M15_ADAPTIVE',m1=m,m15=m15,h1=h,contract=CONTRACT,spec=b);book={};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});a=p.positions(book)[0]
        self.assertEqual(a['model_schema'],p.ST_SCHEMA);self.assertEqual(a['tp'],old['tp']);self.assertEqual(a['stop'],old['stop']);self.assertEqual(a['alpha_exit_policy'],'V167_TREND');self.assertLessEqual(r['reserved_usdt'],3.000001);self.assertEqual(a['v167_expected']['expected_usd'],0.)
        bar=sc.Bar(T,a['entry'],a['entry']+1.6*a['risk'],a['entry']-.1*a['risk'],a['entry']+a['risk'],1);stop=a['stop'];advance(a,{**b,'candles_1m':pack([bar]),'quote_valid':False},T+60000,round_price=sc.round_price);self.assertEqual(a['stop'],stop)
    def test_contract_and_global_risk_correlation(self):
        b,m,m15,h=fixture();c=st.select(sc,b,[],{},T,'ST_M15_ADAPTIVE',m1=m,m15=m15,h1=h,contract=CONTRACT,spec=b);c.update(v167=True,risk_multiplier=.4,model_schema=p.ST_SCHEMA,alpha_exit_policy='V167_TREND',v167_correlations={})
        book={'_v167_slots':[p.slot('LINK_USDT'),p.slot('LTC_USDT')]};z=p.size(c,book,p.cap(book),sc._reserved);self.assertIsNotNone(z);self.assertLessEqual(z['portfolio_reserved_risk_usd'],1.2+1e-8)
        book[p.slot('LINK_USDT')+'_active']={**c,'sizing':z,'pnl_usd':0};other={**c,'symbol':'LTC_USDT','v167_correlations':{'LINK_USDT':.95}}
        a=p.size(other,book,p.cap(book),sc._reserved);self.assertIsNotNone(a);self.assertLess(a['v167_correlation_discount'],1.);self.assertLess(a['portfolio_reserved_risk_usd'],z['portfolio_reserved_risk_usd']);self.assertLessEqual(a['portfolio_reserved_risk_usd']+sc._reserved(book)[0],3.000001)
        self.assertIsNone(p.size(c,book,p.cap(book),sc._reserved));self.assertEqual(p.cap({**book,p.slot('LTC_USDT')+'_history':[{'net_usd':-20}]})['risk_usd'],2.4)
    def test_recovery_requires_new_closed_signal_at_original_level(self):
        b,m,*_=fixture();level=m[-1].close;c={'symbol':'LINK_USDT','side':1,'family':'BREAKOUT_RETEST','model_schema':p.LEGACY_SCHEMA,'signal_known_ts':T,'signal_event_key':'new','tick':.01,'entry':level}
        h={'symbol':'LINK_USDT','side':1,'family':'BREAKOUT_RETEST','model_schema':p.LEGACY_SCHEMA,'ts':T-60000,'entry':level,'risk':1.,'quality':'OBSERVED_M1','signal_event_key':'old'}
        self.assertTrue(p.recover_ok(c,[h],T,m,sc.atr,level));self.assertFalse(p.recover_ok(c,[h],T,m,sc.atr,level+1));self.assertFalse(p.recover_ok({**c,'signal_event_key':'old'},[h],T,m,sc.atr,level));self.assertFalse(p.recover_ok({**c,'signal_known_ts':h['ts']},[h],T,m,sc.atr,level))
    def test_all_assets_rank_before_admission_and_controls_isolated(self):
        b,*_=fixture();b['funding_events']=[];state=state_fixture(b,T);before=copy.deepcopy(state);root={}
        with patch.dict(os.environ,{'BZU_V167_PAPER':'true','BZU_V166_PAPER':'true','BZU_V165_PAPER':'false'}):r=par.update(sc,root,state,{b['symbol']:b},{})
        self.assertEqual(state,before);self.assertEqual(r['accounts'][p.PROFILE]['mode'],'PAPER_SEPARATE_ACCOUNT');self.assertEqual(r['accounts'][p.PROFILE]['open_count'],1);self.assertEqual(root['books']['ST_M15_ADAPTIVE']['cm_active']['alpha_exit_policy'],'V166_STATIC');self.assertEqual(len(par.positions({par.KEY:root})),4)
        self.assertIsNot(root['books'][p.PROFILE]['consumed_signals'],root['books']['ST_M15_ADAPTIVE']['consumed_signals']);json.dumps(root,allow_nan=False)
    def test_close_then_independent_new_symbol_in_same_cycle(self):
        b,m,m15,h=fixture();b['funding_events']=[];book={};p.update(sc,book,state_fixture(b,T),{b['symbol']:b});a=p.positions(book)[0];end=T+60000
        stop=sc.Bar(T,a['entry'],a['entry']+.01,a['stop']-.02,a['stop']-.01,1);closed={**b,'quote_ts':end,'bid':a['stop']-.02,'ask':a['stop']-.01,'price':a['stop']-.01,'candles_1m':pack([stop]),'analysis_fresh':False}
        spec=next(x for x in sc.INSTRUMENTS if x['symbol']=='LTC_USDT');other={**b,**spec,'quote_ts':end,'candles_1m':pack(m+[sc.Bar(T,m[-1].close,m[-1].close+.03,m[-1].close-.03,m[-1].close+.01,1)])}
        state=state_fixture(closed,end);state['instruments'].append(other);r=p.update(sc,book,state,{b['symbol']:closed,other['symbol']:other});self.assertEqual(r['trades'],1);self.assertEqual(r['open_count'],1);self.assertEqual(r['open_positions'][0]['symbol'],'LTC_USDT');self.assertLessEqual(r['reserved_usdt'],r['risk_budget_usdt']+1e-6)
    def test_disabled_drains_not_admits(self):
        b,*_=fixture();book={};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b},allow_new=False);self.assertEqual(r['open_count'],0)
    def test_real_scan_path_mock(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'BZU_V164_PAPER':'true','BZU_V164_FLOW':'false','BZU_V167_PAPER':'true','BZU_V166_PAPER':'true','BZU_V165_PAPER':'false'}):
            o,m=Path(d)/'state.json',Path(d)/'memory.json';s=sc.run_cycle(o,m,fetcher=mock_good);self.assertEqual(s['health']['status'],'OK');self.assertEqual(s['parallel_v164']['accounts'][p.PROFILE]['mode'],'PAPER_SEPARATE_ACCOUNT');self.assertEqual(s,json.loads(o.read_text()))
    def test_replay_two_synthetic_cycles(self):
        import gzip
        import replay_profit_v167 as replay
        b,m,m15,h=fixture();later=[sc.Bar(T,100.1,100.15,98.9,99.,1),sc.Bar(T+60000,99.,99.2,98.9,99.1,1)];series={60:m+later,300:[],900:m15,3600:h};data=series,{tf:[x.ts for x in bars] for tf,bars in series.items()}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);cache=path/'cache';cache.mkdir();contracts={x['symbol']:CONTRACT for x in sc.INSTRUMENTS};(path/'contract_specs.json').write_text(json.dumps({'specs':contracts}))
            for spec in sc.INSTRUMENTS:
                row={**b,**spec,'bid':100.08,'ask':100.10,'price':100.09,'quote_ts':T,'_alpha_candidates':[]}
                with gzip.open(cache/(spec['symbol']+'.jsonl.gz'),'wt') as f:
                    f.write(json.dumps(row)+'\n');f.write(json.dumps({**row,'quote_ts':T+120000,'bid':99.09,'ask':99.11,'price':99.1})+'\n')
            cfg={'start':T,'end':T+240000,'interval':120,'spread_bps':0,'hashes':{}}
            with patch.object(replay,'data_for',return_value=data):r=replay.replay(path,cache,cfg,T+120000)
            self.assertEqual(r['cycles'],2);self.assertGreater(r['all']['trades'],0);self.assertLessEqual(r['max_reserved_usdt'],3.000001);json.dumps(r,allow_nan=False)
    def test_dollar_ev_uses_actual_contract_risk(self):
        b,*_=fixture();b['funding_events']=[];h={'model_schema':p.ST_SCHEMA,'route':'MARKET','alpha_exit_policy':'V167_TREND','side':1,'family':'TREND_PULLBACK','symbol':'LINK_USDT','regime':'TREND','opened_ts':T-180000,'closed_ts':T-120000,'net_r':1.5,'net_usd':1.,'quality':'OBSERVED_M1','trade_id':'h'}
        book={p.slot('LINK_USDT')+'_history':[h]};r=p.update(sc,book,state_fixture(b,T),{b['symbol']:b});a=p.positions(book)[0];m=a['v167_expected'];self.assertGreater(m['expected_r'],0);self.assertAlmostEqual(m['expected_usd'],m['p_fill']*a['sizing']['risk_usd']*m['expected_r']);self.assertLessEqual(r['reserved_usdt'],3.000001)
