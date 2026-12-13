"""Regression tests for the sole primary 5/7 account and the legacy drain."""
import copy,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_profit_main_v1682 as main
from test_mexc_profit_v168 import candidate,hist,T,fixture,state_fixture,select
from test_mexc_api_v1511 import mock_good

class Main1682(unittest.TestCase):
    def test_minimum_risk_and_full_nominal(self):
        for side in (1,-1):
            c=candidate(side,dist=.5,rr=4);before=(c['entry'],c['stop'],c['tp']);z=p.size(c,{});self.assertIsNotNone(z);self.assertLess(z['portfolio_reserved_risk_usd'],4.4);self.assertGreaterEqual(z['v168_net_tp_usd'],7);self.assertEqual(before,(c['entry'],c['stop'],c['tp']))
            c=candidate(side,dist=.8,rr=2.5);z=p.size(c,{});self.assertGreater(z['effective_leverage'],4.8);self.assertLessEqual(z['effective_leverage'],5);self.assertGreaterEqual(z['portfolio_reserved_risk_usd'],4.4);self.assertLessEqual(z['portfolio_reserved_risk_usd'],5.);self.assertGreaterEqual(z['v168_net_tp_usd'],7)
    def test_cancel_only_legacy_pending(self):
        live={'phase':'OPEN','symbol':'LINK_USDT','entry':9.333,'stop':9.405,'tp':9.179,'sizing':{'risk_usd':.792}}
        pending={'phase':'PENDING_LIMIT','symbol':'XPT_USDT','signal_id':'pending'}
        m={'cm_active':copy.deepcopy(live),'metal_active':pending,'cm_history':[{'trade_id':'old'}]};main.drain_legacy_pending(m,T)
        self.assertEqual(m['cm_active'],live);self.assertIsNone(m['metal_active']);self.assertEqual(m['metal_unfilled'][0]['reason'],'LIMIT_LEGACY_RETIRED');self.assertEqual(m['cm_history'],[{'trade_id':'old'}])
    def test_drain_does_not_admit_ready(self):
        from test_mexc_regime_v164 import raw_fixture
        row,raw,now,_=raw_fixture();ready=next(c for c in raw['_alpha_candidates'] if c['status']=='READY');r={**row,**ready,'status':'READY'}
        m={};s=state_fixture(r,now);sc.update_dual_paper_slots(s,m,now_ms=now,allow_new=False)
        self.assertFalse(any(m.get(k+'_active') for k in ('oil','cm','metal')))
    def test_publish_empty_does_not_show_legacy(self):
        r={'symbol':'LINK_USDT','status':'IN_TRADE','entry':9.333,'stop':9.405,'tp':9.179,'sizing':{'risk_usd':.792}}
        a={'symbol':'LINK_USDT','phase':'OPEN','entry':9.333};legacy={'active':a};s={'updated_ts':T,'instruments':[r],'cm_slot':legacy,'closed_history':[{'trade_id':'old'}],'portfolio':{'risk_usd':3},'parallel_v164':{'accounts':{p.PROFILE:{'mode':'PAPER_SEPARATE_ACCOUNT','asof_ts':T,'reserved_usdt':0,'reserved_notional_usdt':0,'margin_used_usdt':0}}}}
        main.publish(sc,s,{})
        self.assertEqual(s['main_profile'],p.PROFILE);self.assertEqual(s['main_status'],'OK');self.assertEqual(s['instruments'][0]['status'],'WATCH');self.assertIsNone(s['instruments'][0]['entry']);self.assertIsNone(s['cm_slot']['active']);self.assertEqual(s['closed_history'],[]);self.assertEqual(s['legacy_paper']['slots']['cm']['active'],a);self.assertEqual(s['legacy_paper']['closed_history'],[{'trade_id':'old'}]);self.assertEqual(s['portfolio']['allocation'],'ONE_UNPROTECTED_ASSET')
    def test_publish_active_and_history_isolated(self):
        c=candidate();z=p.size(c,{});a={**c,'phase':'OPEN','sizing':z,'alpha_profile':p.PROFILE,'opened_ts':T-60000,'pnl_usd':0};k=p.slot(c['symbol']);b={'_v167_slots':[k],k+'_active':a,k+'_history':[hist(c,0,net_usd=8.5)]}
        m={'parallel_v164':{'books':{p.PROFILE:b}}};s={'updated_ts':T,'instruments':[{'symbol':c['symbol'],'status':'IN_TRADE','entry':1}], 'cm_slot':{'active':{'symbol':'LINK_USDT','entry':1}},'closed_history':[{'trade_id':'old'}],'parallel_v164':{'accounts':{p.PROFILE:{'mode':'PAPER_SEPARATE_ACCOUNT','asof_ts':T,'reserved_usdt':z['portfolio_reserved_risk_usd'],'reserved_notional_usdt':z['position_usdt'],'margin_used_usdt':z['v168_margin_usd']}}}}
        main.publish(sc,s,m);r=s['instruments'][0];self.assertEqual(r['entry'],c['entry']);self.assertEqual(r['sizing'],z);self.assertFalse(r['grandfathered_5_7']);self.assertEqual(s['cm_slot']['active'],a);self.assertEqual(s['closed_history'][0]['net_usd'],8.5);self.assertEqual(s['legacy_paper']['closed_history'][0]['trade_id'],'old');self.assertEqual(s['cm_slot']['daily_all']['net_usd'],8.5);json.dumps(s,allow_nan=False)
    def test_profile_error_fails_closed(self):
        s={'updated_ts':T,'health':{'status':'OK'},'instruments':[{'symbol':'LINK_USDT','status':'READY','entry':1}],'parallel_v164':{'accounts':{p.PROFILE:{'mode':'ERROR','error':'ValueError'}}}}
        main.publish(sc,s,{});self.assertEqual(s['main_status'],'ERROR');self.assertIsNone(s['top_pick']);self.assertFalse(s['instruments'][0]['analysis_fresh']);self.assertEqual(s['health']['status'],'DEGRADED')
    def test_production_primary_independent_of_research(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'BZU_V164_PAPER':'false','BZU_V168_PAPER':'true','BZU_V168_H1_DRAIN':'true'}):
            o,m=Path(d)/'state.json',Path(d)/'memory.json';s=sc.run_cycle(o,m,fetcher=mock_good);mem=json.loads(m.read_text());self.assertEqual(s['main_status'],'OK');self.assertEqual(s['main_profile'],p.PROFILE);self.assertEqual(set(s['parallel_v164']['accounts']),{p.PROFILE});self.assertIn(p.PROFILE,mem['parallel_v164']['books']);self.assertFalse(any(mem.get(k+'_active') for k in ('oil','cm','metal')));self.assertEqual(s,json.loads(o.read_text()))

if __name__=='__main__': unittest.main()
