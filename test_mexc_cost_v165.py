import copy, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_parallel_v164 as par
import mexc_cost_v165 as cost
from mexc_equity_v165 import limits, equity
from mexc_alpha_selection_v161 import execution_size
from test_mexc_regime_v164 import raw_fixture,state_fixture,T
from test_mexc_api_v1511 import mock_good

class Equity165Tests(unittest.TestCase):
    def test_equity_capped_after_loss_and_open_mark(self):
        book={'cm_history':[{'net_usd':-20}], 'metal_active':{'pnl_usd':-5}}
        self.assertEqual(equity(book),(80.,75.))
        self.assertEqual(limits(book)['risk_usd'],2.25)
        self.assertEqual(limits(book,pct=5,flex=True)['risk_usd'],3.75)
        self.assertEqual(limits(book)['notional_usd'],375.)
    def test_no_spending_unrealised_profit_or_exceeding_initial(self):
        book={'oil_history':[{'net_usd':-20}], 'metal_active':{'pnl_usd':40}}
        self.assertEqual(limits(book)['deposit_usdt'],80)
        book['oil_history'][0]['net_usd']=20
        self.assertEqual(limits(book)['deposit_usdt'],100)
    def test_archive_and_insolvency(self):
        self.assertEqual(limits({'archived':{'net':-25},'oil_history':[{'net_usd':-5}]})['deposit_usdt'],70)
        self.assertEqual(limits({'archived':{'net':-101}})['risk_usd'],0)
        with self.assertRaises(ValueError):limits({},pct=6)
        with self.assertRaises(ValueError):limits({},leverage=6)
    def test_flex_cap_and_pending_reservations(self):
        pick={'entry':100.,'stop':98.,'tp':105.,'risk_multiplier':1.,'risk':2.,'sizing':{'position_usdt':100.},'contract_spec':{'contractSize':.01,'volUnit':1,'minVol':1},'fee_rate':.0002,'slippage_rate':.0001}
        b=limits({},pct=5,flex=True,resize=True)
        z=execution_size(copy.deepcopy(pick),{},b,sc._reserved)
        self.assertGreater(z['portfolio_reserved_risk_usd'],4.95)
        self.assertLessEqual(z['portfolio_reserved_risk_usd'],5.)
        self.assertLessEqual(z['position_usdt'],500)
        # Existing reserved risk and notional consume shared budget, no additional entry.
        mem={'cm_active':{'entry':100.,'risk':2.,'sizing':z,'fee_rate':.0002,'slippage_rate':.0001,'phase':'PENDING_LIMIT','alpha_limit_strict':True}}
        self.assertIsNone(execution_size(copy.deepcopy(pick),mem,b,sc._reserved))
    def test_over_cap_after_mark_does_not_resize_old(self):
        book={'cm_active':{'entry':100.,'risk':2.,'sizing':{'position_usdt':200.},'pnl_usd':-20}}
        before=copy.deepcopy(book);self.assertGreater(sc._reserved(book)[0],limits(book)['risk_usd']);self.assertEqual(before,book)
    def test_family_learner_uses_only_prior_unique_observed(self):
        h={'family':'FAILED_BREAKOUT','signal_event_key':'a','quality':'OBSERVED_M1','closed_ts':T-1000,'net_r':2.}
        good=cost.family_prior([h],T)
        self.assertEqual(good,cost.family_prior([h,h,{**h,'signal_event_key':'b','closed_ts':T},{**h,'signal_event_key':'c','quality':'AMBIGUOUS_OHLC'}],T))
        self.assertGreater(good['FAILED_BREAKOUT'],0);self.assertLess(good['FAILED_BREAKOUT'],.2)
    def test_flow_confidence_requires_age_count_and_span(self):
        z={'trade_ts':T-1000,'trade_received_ts':T-500,'trade_count':30,'trade_window_ms':12000,'trade_imbalance':.5}
        c,i=cost.flow_confidence(z,T);self.assertGreater(c,.9);self.assertEqual(i,.5)
        self.assertEqual(cost.flow_confidence(z,T+31000),(0.,None))
        self.assertEqual(cost.flow_confidence({**z,'trade_count':2},T),(0.,None))
        self.assertEqual(cost.flow_confidence({**z,'trade_window_ms':0},T)[0],0.)
    def test_hard_reasons_preserved_and_no_research_leak(self):
        row,raw,now,args=raw_fixture();base={k:v for k,v in raw.items() if k!='_alpha_candidates'};c=next(c for c in raw['_alpha_candidates'] if c['status']=='READY')
        kw=dict(m1=args['bars_1m'],m5=args['bars_5m'],atr_fn=sc.atr,contract=row['contract_spec'],available_risk=3)
        r=cost.choose(base,[{**c,'rejection_codes':['GEOMETRY_OR_EXECUTION','RESEARCH_ONLY'],'research_variant':'RETEST_12'}],[],{},now,'EQ3_COST',**kw)
        self.assertEqual(r['status'],'WATCH');self.assertIn('RESEARCH_ONLY',r['rejection_codes']);self.assertIn('GEOMETRY_OR_EXECUTION',r['rejection_codes'])
    def test_ten_accounts_isolated_and_risk_pct_not_env_override(self):
        row,raw,now,_=raw_fixture();st=state_fixture(row,now);root={};before=copy.deepcopy(st);inputs={row['symbol']:raw};before_raw=copy.deepcopy(inputs)
        with patch.dict(os.environ,{'BZU_V165_PAPER':'true','BZU_V165_RISK5_PAPER':'true','BZU_PORTFOLIO_RISK_PCT':'5'}):
            z=par.update(sc,root,st,inputs,{})
        self.assertEqual(st,before);self.assertEqual(inputs,before_raw);self.assertEqual(len(root['books']),10)
        for name,b in root['books'].items():
            self.assertEqual(z['accounts'][name]['mode'],'PAPER_SEPARATE_ACCOUNT')
            r,n=sc._reserved(b);self.assertLessEqual(r,5. if name.startswith('EQ5') else 3.000001);self.assertLessEqual(n,500.000001)
        self.assertIsNot(root['books']['EQ3_COST'],root['books']['EQ5_COST'])
        self.assertIsNot(root['books']['EQ3_COST']['consumed_signals'],root['books']['EQ5_COST']['consumed_signals'])
        json.dumps(root,allow_nan=False)
    def test_default_no_risk5_live(self):
        row,raw,now,_=raw_fixture();root={}
        with patch.dict(os.environ,{'BZU_V165_PAPER':'true','BZU_V165_RISK5_PAPER':'false'}):
            z=par.update(sc,root,state_fixture(row,now),{row['symbol']:raw},{})
        self.assertEqual(len(z['accounts']),8)
        self.assertNotIn('EQ5_FLEX',root['books'])
    def test_drain_new_profiles_not_create(self):
        row,raw,now,_=raw_fixture();root={'books':{'EQ5_FLEX':{}}}
        with patch.dict(os.environ,{'BZU_V165_PAPER':'false'}):z=par.update(sc,root,state_fixture(row,now),{row['symbol']:raw},{},allow_new=False)
        self.assertEqual(set(root['books']),{'EQ5_FLEX'});self.assertEqual(z['accounts']['EQ5_FLEX']['open_count'],0)
    def test_cycle_main_equity_and_parallel_json(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'BZU_V164_PAPER':'true','BZU_V164_FLOW':'false','BZU_V165_PAPER':'true','BZU_V165_RISK5_PAPER':'true','BZU_V165_EQUITY_RISK':'true','BZU_PORTFOLIO_RISK_PCT':'3','MEXC_SCAN_INTERVAL_SEC':'120'}):
            o,m=Path(d)/'state.json',Path(d)/'memory.json';z=sc.run_cycle(o,m,fetcher=mock_good)
            self.assertEqual(z['health']['status'],'OK');self.assertEqual(z['legacy_paper']['portfolio']['risk_policy'],'EQUITY_CAPPED');self.assertEqual(z['portfolio']['risk_policy'],'V172_MULTI_POSITION');self.assertEqual(len(z['parallel_v164']['accounts']),11);self.assertEqual(json.loads(o.read_text()),z);self.assertIn('EQ5_FLEX',json.loads(m.read_text())['parallel_v164']['books'])
