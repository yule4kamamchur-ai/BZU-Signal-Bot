import copy,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_supertrend_v166 as st
import mexc_parallel_v164 as par
from mexc_lifecycle import advance
from mexc_alpha_selection_v161 import execution_size
from mexc_opportunity import cost_r
from test_mexc_api_v1511 import mock_good
from test_mexc_regime_v164 import state_fixture

T=1800000000000+120000
SPEC=next(x for x in sc.INSTRUMENTS if x['symbol']=='LINK_USDT')
CONTRACT={'contractSize':.01,'volUnit':1,'minVol':1}

def fixture(side=1):
    m15=[sc.Bar(T-T%900000-(80-i)*900000,92+i*.1,92+i*.1+.15,92+i*.1-.08,92+i*.1+.07,100) for i in range(80)]
    h1=[sc.Bar(T-T%3600000-(30-i)*3600000,90+i*.3,90+i*.3+.4,90+i*.3-.1,90+i*.3+.25,100) for i in range(30)]
    prices=[99.4+i*.01 for i in range(48)]+[99.88,99.94,100.00,100.06,100.12,100.18,100.13,100.07,100.01,100.09]
    m1=[sc.Bar(T-(len(prices)-i)*60000,prices[i-1] if i else prices[0]-.01,max(prices[i-1] if i else prices[0]-.01,p)+.025,min(prices[i-1] if i else prices[0]-.01,p)-.025,p,100) for i,p in enumerate(prices)]
    if side==-1:
        def mirror(rows):return [sc.Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close,b.volume) for b in rows]
        m15,h1,m1=map(mirror,(m15,h1,m1))
    price=m1[-1].close
    base={**SPEC,'tick':.01,'quote_valid':True,'analysis_fresh':True,'trend_tick_valid':True,'quote_ts':T,'bid':price-.01,'ask':price+.01,'price':price,'rr':None,'status':'WAIT','score':0,'candles_1m':pack(m1),'candles_5m':[],'candles_15m':pack(m15),'_trend_h1':pack(h1),'contract_spec':CONTRACT,'require_contract_spec':True}
    return base,m1,m15,h1

def pack(rows):return [{'t':b.ts//1000,'o':b.open,'h':b.high,'l':b.low,'c':b.close,'v':b.volume} for b in rows]

def select(base,m1,m15,h1,profile='ST_M15_ADAPTIVE',history=None,consumed=None,now=T):
    return st.select(sc,base,history or [],consumed or {},now,profile,m1=m1,m15=m15,h1=h1,contract=CONTRACT,spec=SPEC)

class Supertrend166Tests(unittest.TestCase):
    def test_long_short_and_early_m1(self):
        for side in (1,-1):
            with self.subTest(side=side):
                b,m,m15,h=fixture(side);c=select(b,m,m15,h)
                self.assertEqual(c['status'],'READY');self.assertEqual(c['side'],side);self.assertEqual(c['trigger_tf'],'M1')
                self.assertEqual(c['signal_known_ts'],T);self.assertEqual(T%900000,120000)
                self.assertGreater(side*(c['entry']-c['stop']),0);self.assertGreater(side*(c['tp']-c['entry']),0)
                self.assertAlmostEqual(c['rr'],2.5,delta=.05);self.assertGreaterEqual(c['st166']['net_reward_to_loss'],1.5)
                self.assertEqual(c['alpha_exit_policy'],'V166_STATIC');self.assertFalse(c['tp1_enabled'])
                self.assertAlmostEqual(c['net_rr'],c['rr']-cost_r(c,c['tp'],partial=False))
    def test_no_future_m15_or_m1(self):
        b,m,m15,h=fixture();expected=select(b,m,m15,h)
        future=sc.Bar(T,100,500,1,499,100);m15future=sc.Bar(T-T%900000,100,500,1,499,100)
        self.assertEqual(expected,select(b,m+[future],m15+[m15future],h))
    def test_flat_guard_not_global_h1_gate(self):
        b,m,m15,h=fixture();flat=[sc.Bar(x.ts,100,100.3,99.7,100+(.01 if i%2 else -.01),100) for i,x in enumerate(m15)]
        self.assertEqual(st.context(flat,h,T)['state'],'FLAT');self.assertEqual(select(b,m,flat,h)['st166']['reason'],'ST_FLAT_REGIME')
        self.assertNotEqual(select(b,m,flat,h,'ST_M15_CONTROL')['st166']['reason'],'ST_FLAT_REGIME')
        opposite=[sc.Bar(x.ts,200-x.open,200-x.low,200-x.high,200-x.close,100) for x in h]
        c=select(b,m,m15,opposite);self.assertEqual(c['status'],'READY');self.assertAlmostEqual(c['risk_multiplier'],.55)
    def test_gap_stale_and_consumed(self):
        b,m,m15,h=fixture();c=select(b,m,m15,h)
        self.assertEqual(select(b,m[:-2]+m[-1:],m15,h)['status'],'WATCH')
        self.assertEqual(select(b,m,m15[:-2]+m15[-1:],h)['status'],'WATCH')
        self.assertEqual(select({**b,'quote_ts':T-61000},m,m15,h)['status'],'WATCH')
        self.assertNotEqual(select(b,m,m15,h,consumed={c['signal_event_key']:T})['status'],'READY')
    def test_delayed_trigger_no_chase(self):
        b,m,m15,h=fixture();c=select(b,m,m15,h)
        delayed=sc.Bar(T,100.09,100.13,100.06,100.10,100)
        r=select({**b,'quote_ts':T+60000,'bid':100.09,'ask':100.11,'price':100.10},m+[delayed],m15,h,now=T+60000)
        self.assertEqual(r['status'],'READY');self.assertEqual(r['signal_id'],c['signal_id']);self.assertEqual(r['trigger_offset'],1)
        r=select({**b,'quote_ts':T+60000,'bid':101,'ask':101.02,'price':101.01},m+[delayed],m15,h,now=T+60000)
        self.assertEqual(r['status'],'WATCH')
    def test_sizing_with_cost_and_shared_cap(self):
        b,m,m15,h=fixture();c=select(b,m,m15,h);c['risk_multiplier']=.55;cap=st.budget({});size=execution_size(c,{},cap,sc._reserved)
        self.assertIsNotNone(size);self.assertLessEqual(size['portfolio_reserved_risk_usd'],1.65+1e-9);self.assertLessEqual(size['position_usdt'],500.)
        self.assertGreaterEqual(size['portfolio_reserved_risk_usd'],.25)
        self.assertEqual(st.budget({'cm_history':[{'net_usd':-20}]})['risk_usd'],2.4)
    def test_static_exit_no_automatic_be(self):
        b,m,m15,h=fixture();c=select(b,m,m15,h);active={**c,'phase':'OPEN','opened_ts':T,'placed_ts':T,'processed_until_ts':T,'stop_effective_ts':T,'quality':'OBSERVED_M1','peak_r':0.,'be_armed':False}
        e=c['entry'];d=c['risk'];bar=sc.Bar(T,e,e+1.6*d,e-.1*d,e+1.2*d,1);row={**b,'candles_1m':pack([bar]),'quote_valid':False}
        self.assertIsNone(advance(active,row,T+60000,round_price=sc.round_price));self.assertEqual(active['stop'],c['stop']);self.assertFalse(active['be_armed'])
        stop=sc.Bar(T+60000,e,e+.1*d,c['stop']-.01,c['stop']-.01,1)
        r=advance(active,{**row,'candles_1m':pack([bar,stop])},T+120000,round_price=sc.round_price);self.assertEqual(r['reason'],'STOP')
    def test_unique_causal_asset_prior(self):
        r={'alpha_profile':'ST_M15_ADAPTIVE','symbol':SPEC['symbol'],'side':1,'closed_ts':T-60000,'quality':'OBSERVED_M1','net_r':-1.2,'trade_id':'a'}
        p=st.prior([r],SPEC['symbol'],1,T);self.assertLess(p[0],0);self.assertEqual(p,st.prior([r,r,{**r,'trade_id':'b','closed_ts':T},{**r,'trade_id':'c','quality':'AMBIGUOUS_OHLC'}],SPEC['symbol'],1,T))
    def test_hybrid_cost_and_legacy_restrictions(self):
        b,m,m15,h=fixture();c=select(b,m,m15,h);legacy={**c,'alpha_profile':'V165_EQ3_COST','rank_score':10,'research_variant':'X'}
        self.assertEqual(st.hybrid(c,legacy)['st166']['selected'],'SUPERTREND')
        legacy['research_variant']=None;self.assertEqual(st.hybrid(c,legacy)['st166']['selected'],'LEGACY')
        z=st.stress_legacy([legacy])[0];self.assertAlmostEqual(z['spread_cost_rate']-legacy['spread_cost_rate'],.0004);self.assertLess(z['net_rr'],legacy['net_rr'])
    def test_parallel_actual_admission_and_drain(self):
        b,m,m15,h=fixture();state=state_fixture(b,T);inputs={SPEC['symbol']:copy.deepcopy(b)};root={};before=copy.deepcopy(state)
        with patch.dict(os.environ,{'BZU_V166_PAPER':'true','BZU_V165_PAPER':'false'}):r=par.update(sc,root,state,inputs,{})
        self.assertEqual(state,before)
        for name in st.PROFILES:
            book=root['books'][name];self.assertEqual(r['accounts'][name]['mode'],'PAPER_SEPARATE_ACCOUNT');self.assertEqual(r['accounts'][name]['open_count'],1)
            self.assertLessEqual(sc._reserved(book)[0],3.000001);self.assertLessEqual(sc._reserved(book)[1],500.000001)
            self.assertEqual(book['cm_active']['alpha_exit_policy'],'V166_STATIC')
        self.assertIsNot(root['books'][st.PROFILES[0]]['cm_active'],root['books'][st.PROFILES[1]]['cm_active'])
        # Disabled strategy still closes existing stops; no new entry.
        c=root['books'][st.PROFILES[1]]['cm_active'];bar=sc.Bar(T,c['entry'],c['entry']+.01,c['stop']-.02,c['stop']-.01,1)
        b2={**b,'quote_ts':T+60000,'candles_1m':pack([bar]),'bid':c['stop']-.02,'ask':c['stop']-.01,'price':c['stop']-.01}
        with patch.dict(os.environ,{'BZU_V166_PAPER':'false'}):r2=par.update(sc,root,state_fixture(b2,T+60000),{SPEC['symbol']:b2},{},allow_new=False)
        self.assertEqual(r2['accounts'][st.PROFILES[1]]['trades'],1);self.assertEqual(r2['accounts'][st.PROFILES[1]]['open_count'],0)
        json.dumps(root,allow_nan=False)
    def test_cycle_mock_and_dashboard_state(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'BZU_V164_PAPER':'true','BZU_V164_FLOW':'false','BZU_V166_PAPER':'true','BZU_V165_EQUITY_RISK':'true','MEXC_SCAN_INTERVAL_SEC':'120'}):
            o,m=Path(d)/'state.json',Path(d)/'memory.json';z=sc.run_cycle(o,m,fetcher=mock_good)
            self.assertEqual(z['health']['status'],'OK');self.assertEqual(json.loads(o.read_text()),z)
            for name in st.PROFILES:self.assertEqual(z['parallel_v164']['accounts'][name]['mode'],'PAPER_SEPARATE_ACCOUNT')
    def test_replay_runner_two_synthetic_cycles(self):
        import gzip
        import replay_supertrend_v166 as replay
        b,m,m15,h=fixture();later=[sc.Bar(T,100.1,100.15,98.9,99.0,1),sc.Bar(T+60000,99.0,99.2,98.9,99.1,1)];rows={60:m+later,300:[],900:m15,3600:h};data=(rows,{tf:[x.ts for x in bars] for tf,bars in rows.items()})
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);cache=path/'cache';cache.mkdir();contracts={x['symbol']:CONTRACT for x in sc.INSTRUMENTS};(path/'contract_specs.json').write_text(json.dumps({'specs':contracts}))
            for spec in sc.INSTRUMENTS:
                row={**b,**spec,'bid':100.08,'ask':100.10,'price':100.09,'quote_ts':T,'_alpha_candidates':[]}
                with gzip.open(cache/(spec['symbol']+'.jsonl.gz'),'wt') as f:
                    f.write(json.dumps(row)+'\n');f.write(json.dumps({**row,'quote_ts':T+120000,'bid':99.09,'ask':99.11,'price':99.1})+'\n')
            cfg={'start':T,'end':T+240000,'interval':120,'spread_bps':0,'hashes':{}}
            with patch.object(replay,'data_for',return_value=data):r=replay.replay(path,cache,cfg,'ST_M15_ADAPTIVE',T+120000)
            self.assertEqual(r['cycles'],2);self.assertGreater(r['admission_count'],0);self.assertGreater(r['all']['trades'],0);self.assertLess(r['all']['net_usdt'],0);self.assertLessEqual(r['max_reserved_usdt'],3.000001)
            json.dumps(r,allow_nan=False)
