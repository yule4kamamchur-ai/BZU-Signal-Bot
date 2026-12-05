import copy,json,time,unittest,tempfile,os
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_parallel_v164 as par
import mexc_microstructure_v164 as micro
from mexc_regime_v164 import regime_features,economic_geometry,choose,PROFILES
from mexc_opportunity import cost_r
from test_mexc_direction_v153 import fixture
from test_mexc_api_v1511 import mock_good

T=1796000000000

def rows(now=T,side=1):
    return [sc.Bar(now-(60-i)*60000,100+side*i*.02,100+side*i*.02+.1,100+side*i*.02-.1,100+side*(i+.5)*.02,100) for i in range(60)]

def raw_fixture():
    args=fixture(1,'LINK_USDT');raw=sc.analyze_instrument(**args,research_candidates=True)
    raw['_v164_oi']=10.;raw['_v164_funding']=.0001
    row=sc.analyze_instrument(**args);row.update(trend_tick_valid=True,contract_spec={'contractSize':.1,'volUnit':1,'minVol':1},require_contract_spec=True)
    return row,raw,args['now_ms'],args

def state_fixture(row,now):return {'instruments':[row],'updated_ts':now,'scan_started_ts':now-1000,'health':{'expected_interval_sec':120},'defaults':{'deposit_usdt':100,'risk_pct':3,'max_leverage':5}}

class Regime164Tests(unittest.TestCase):
    def test_causal_mirror_and_gap(self):
        a=regime_features(rows(),T,.01);b=regime_features(rows(side=-1),T,.01)
        self.assertEqual(a['state'],b['state']);self.assertEqual(a['side'],-b['side']);self.assertAlmostEqual(a['change'],-b['change']);self.assertAlmostEqual(a['reach_up'],b['reach_down'])
        self.assertEqual(a,regime_features(rows()+[sc.Bar(T,100,1000,1,900,1000)],T,.01))
        self.assertEqual(regime_features(rows()[:-2]+rows()[-1:],T,.01)['state'],'UNKNOWN')
    def test_geometry_subtracts_cost_once(self):
        _,raw,now,args=raw_fixture();c=next(c for c in raw['_alpha_candidates'] if c['status']=='READY')
        f=regime_features(args['bars_1m'],now,c['tick']);g=economic_geometry(c,f)
        self.assertAlmostEqual(g['target_net_r'],abs(c['tp']-c['entry'])/c['risk']-cost_r(c,c['tp'],partial=False))
    def test_research_only_marker_and_hard_reasons(self):
        row,raw,now,args=raw_fixture();base={k:v for k,v in raw.items() if k!='_alpha_candidates'};c=next(c for c in raw['_alpha_candidates'] if c['status']=='READY');c.update(family='BREAKOUT_RETEST',research_variant='RETEST_12',rejection_codes=['RESEARCH_ONLY'],status='WATCH');before=copy.deepcopy(c)
        kw=dict(m1=args['bars_1m'],m5=args['bars_5m'],atr_fn=sc.atr,contract=row['contract_spec'],available_risk=3)
        r=choose(base,[c],[],{},now,'REGIME_ADAPTIVE',**kw);self.assertEqual(r['status'],'READY');self.assertEqual(c,before)
        r=choose(base,[{**c,'rejection_codes':['RESEARCH_ONLY','GEOMETRY_OR_EXECUTION']}],[],{},now,'REGIME_FLOW',**kw);self.assertEqual(r['status'],'WATCH');self.assertIn('GEOMETRY_OR_EXECUTION',r['rejection_codes'])
    def test_depth_deals_and_freshness(self):
        payload={'data':{'timestamp':T,'asks':[[101,20,3]],'bids':[[100,10,9]]}}
        d=micro.parse_depth(payload,T);self.assertAlmostEqual(d['depth_qty_imbalance'],.5);self.assertAlmostEqual(d['depth_count_imbalance'],-1/3)
        deals={'data':[{'t':T-1000,'T':1,'p':100,'v':3},{'t':T-2000,'T':2,'p':100,'v':1},{'t':T-40000,'T':2,'p':100,'v':50},{'t':T+1,'T':2,'p':100,'v':50},{'t':T-10,'T':2,'p':100,'v':50,'M':1}]}
        trades=micro.parse_deals(deals,T);self.assertEqual(trades['trade_count'],2);self.assertAlmostEqual(trades['trade_imbalance'],.5)
        self.assertNotIn('trade_imbalance',micro.fresh(trades,T+31000));self.assertNotIn('depth_qty_imbalance',micro.fresh(d,T-1))
        with self.assertRaises(ValueError):micro.parse_depth({'data':{**payload['data'],'bids':[[102,1,1]]}},T)
        with self.assertRaises(ValueError):micro.parse_depth({'data':{**payload['data'],'asks':[[101,float('nan'),1]]}},T)
    def test_missing_flow_is_not_neutral_observation(self):
        z=micro.collect(['LINK_USDT'],'https://example.invalid',lambda url:(_ for _ in ()).throw(TimeoutError()))
        self.assertEqual(z['LINK_USDT'],{'depth_error':'TimeoutError','deals_error':'TimeoutError'})
        self.assertNotIn('trade_imbalance',micro.fresh(z['LINK_USDT'],T))
    def test_retention_and_monotonic_samples(self):
        book={}
        with patch.object(micro,'MAX_BYTES',500),patch.object(micro,'MAX_SAMPLES',4):
            for i in range(9):micro.record(book,T+i,{'LINK_USDT':{'regime':'x'*100}})
            before=copy.deepcopy(book);micro.record(book,T+8,{'LINK_USDT':{'side':1}});self.assertEqual(book,before)
        self.assertLessEqual(book['sample_bytes'],500);self.assertLessEqual(len(book['samples']),4);self.assertGreater(book['discarded_samples'],0)
    def test_five_books_independent_and_budgeted(self):
        row,raw,now,args=raw_fixture();st=state_fixture(row,now);before=copy.deepcopy(st);root={};inputs={row['symbol']:raw};before_raw=copy.deepcopy(inputs)
        with patch.dict(os.environ,{'BZU_PORTFOLIO_RISK_PCT':'3'}):out=par.update(sc,root,st,inputs,{})
        self.assertEqual(st,before);self.assertEqual(inputs,before_raw);self.assertEqual(set(out['accounts']),set(PROFILES))
        for profile,b in root['books'].items():
            self.assertEqual(out['accounts'][profile]['mode'],'PAPER_SEPARATE_ACCOUNT');self.assertLessEqual(sc._reserved(b)[0],3.000001);self.assertLessEqual(sc._reserved(b)[1],500.000001)
        self.assertTrue(any(par.positions({par.KEY:root})));self.assertIsNot(root['books']['CONTROL'],root['books']['REGIME_ADAPTIVE']);self.assertIsNot(root['books']['CONTROL']['consumed_signals'],root['books']['REGIME_ADAPTIVE']['consumed_signals'])
        json.dumps(root,allow_nan=False)
    def test_optional_failure_isolated(self):
        row,raw,now,_=raw_fixture();real=par.choose
        def fail(*a,**kw):
            if a[5]=='REGIME_FLOW':raise ValueError('broken optional flow')
            return real(*a,**kw)
        root={}
        with patch.object(par,'choose',fail),patch.dict(os.environ,{'BZU_PORTFOLIO_RISK_PCT':'3'}):out=par.update(sc,root,state_fixture(row,now),{row['symbol']:raw},{})
        self.assertEqual(out['accounts']['REGIME_FLOW']['mode'],'ERROR');self.assertNotIn('REGIME_FLOW',root['books']);self.assertEqual(len(root['books']),4)
    def test_compact_preserves_totals(self):
        b={'cm_history':[{'net_usd':(-1)**i*.8,'risk_usd':1} for i in range(13)]};before=par.total(b)
        with patch.object(par,'KEEP_TRADES',3):par.compact(b)
        self.assertEqual(len(b['cm_history']),3);after=par.total(b)
        for k,v in before.items():self.assertAlmostEqual(after[k],v)
    def test_primary_scan_unchanged_and_no_market_failures_from_optional(self):
        now=int(time.time()*1000)
        def fetch(url):
            if '/depth/' in url or '/deals/' in url:raise TimeoutError('test')
            return mock_good(url)
        with patch.dict(os.environ,{'BZU_V164_PAPER':'false'}):base=sc.run_scan(fetcher=fetch,now_ms=now,apply_locks=False)
        with patch.dict(os.environ,{'BZU_V164_PAPER':'true','BZU_V164_FLOW':'true'}):other=sc.run_scan(fetcher=fetch,now_ms=now,apply_locks=False)
        self.assertEqual(base['instruments'],other['instruments']);self.assertEqual(base['errors'],other['errors']);self.assertEqual(base['btc_macro'],other['btc_macro']);self.assertEqual(len(other['_v164_inputs']),9)
    def test_cycle_json_and_dashboard_schema(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'BZU_V164_PAPER':'true','BZU_V164_FLOW':'false','BZU_PORTFOLIO_RISK_PCT':'3','MEXC_SCAN_INTERVAL_SEC':'120'}):
            o,m=Path(d)/'state.json',Path(d)/'memory.json';z=sc.run_cycle(o,m,fetcher=mock_good);saved=json.loads(m.read_text())
            self.assertEqual(z['health']['status'],'OK');self.assertEqual(z['parallel_v164']['mode'],'PARALLEL_PAPER_ONLY');self.assertEqual(len(z['parallel_v164']['accounts']),6);self.assertEqual(z['main_profile'],'V168_PROFIT_5_7');self.assertIn(par.KEY,saved);self.assertNotIn('_v164_inputs',z);self.assertEqual(json.loads(o.read_text()),z)
    def test_drain_no_new_positions(self):
        row,raw,now,_=raw_fixture();root={'books':{'CONTROL':{}}}
        with patch.dict(os.environ,{'BZU_PORTFOLIO_RISK_PCT':'3'}):z=par.update(sc,root,state_fixture(row,now),{row['symbol']:raw},{},allow_new=False)
        self.assertEqual(z['mode'],'DRAIN_ONLY');self.assertEqual(z['accounts']['CONTROL']['open_count'],0);self.assertEqual(set(root['books']),{'CONTROL'})
    def test_export_snapshot_roundtrip(self):
        from export_v164_observations import export
        import csv
        root={};micro.record(root,T,{'LINK_USDT':{'regime':'TREND','trade_imbalance':.5}})
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);export({par.KEY:root},out)
            with (out/'microstructure_samples.csv').open() as f:row=list(csv.DictReader(f))[0]
            self.assertEqual(row['symbol'],'LINK_USDT');self.assertEqual(row['regime'],'TREND');self.assertEqual(row['trade_imbalance'],'0.5');self.assertEqual(row['oi'],'')
