"""Expansion regressions. Synthetic price paths verify plumbing, not returns."""
import unittest, copy, os, json
from unittest.mock import patch
from pathlib import Path
import tempfile
import mexc_universe_v1718 as u
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_profit_main_v1682 as pub
import mexc_asset_dna_v171 as dna
import mexc_shadow_quota_v1685 as quota
from mexc_equity_v165 import equity
from test_mexc_asset_dna_v171 import NOW,series,displaced_candidate
from test_mexc_profit_v168 import candidate,hist
from test_mexc_supertrend_v166 import CONTRACT
from test_mexc_api_v1511 import mock_good

class Universe1718(unittest.TestCase):
    def test_exact_universe(self):
        self.assertEqual(tuple(s['symbol'] for s in sc.INSTRUMENTS),u.ACTIVE_SYMBOLS)
        self.assertEqual(len(u.ACTIVE_SYMBOLS),7);self.assertNotIn('POWER_USDT',u.ACTIVE_SYMBOLS)
        self.assertEqual(sc.instrument_spec('XPT_USDT')['cluster'],'METALS')
        self.assertEqual(quota.GLOBAL,168)

    def test_administrative_retirement_idempotent(self):
        x={'symbol':'XPT_USDT','entry':123.,'phase':'OPEN'}; a={'symbol':'SUI_USDT','phase':'OPEN'}
        b={'_v167_slots':['v168_xpt_usdt'],'v168_xpt_usdt_active':x,'v168_xpt_usdt_history':[{'symbol':'XPT_USDT','net_usd':-4.65}], 'v168_probes':{'x':copy.deepcopy(x),'a':a},'v168_probe_history':[]}
        m={'parallel_v164':{'books':{p.PROFILE:b}},'opportunity_ledger':{'pending':{'x':copy.deepcopy(x),'a':a},'resolved':[]}}
        before=equity(b);u.retire(m,NOW);self.assertEqual(equity(b),before)
        self.assertEqual(b['v168_xpt_usdt_active'],x);self.assertEqual(list(b['v168_probes']),['a']);self.assertEqual(b['v168_probe_history'],[])
        self.assertEqual(m['v1718_retired_research'][p.PROFILE+'_probes']['x']['record'],x)
        snap=copy.deepcopy(m);u.retire(m,NOW+1);self.assertEqual(snap,m)

    def test_cancel_pending_never_synthesize_trade(self):
        x={'symbol':'XPT_USDT','phase':'PENDING_LIMIT','placed_ts':NOW-1};b={'v168_xpt_usdt_active':x}
        m={'parallel_v164':{'books':{p.PROFILE:b}}};u.retire(m,NOW)
        self.assertIsNone(b['v168_xpt_usdt_active']);self.assertNotIn('v168_xpt_usdt_history',b)
        self.assertEqual(next(iter(m['v1718_retired_research'][p.PROFILE+'_unfilled'].values()))['record'],x)

    def test_preserve_historical_balance_and_publish(self):
        b={'_v167_slots':['v168_xpt_usdt'],'started_ts':NOW-86400000,'v168_xpt_usdt_history':[{'symbol':'XPT_USDT','net_usd':-4.65,'net_r':-1.,'closed_ts':NOW-60000}], 'v168_probe_history':[{'outcome':'TP'}]}
        before=equity(b);state={'updated_ts':NOW,'instruments':[],'health':{'status':'OK'}}
        summary=p.update(sc,b,state,{},allow_new=False)
        self.assertEqual(equity(b),before);self.assertEqual(summary['realised_usdt'],-4.65);self.assertEqual(summary['trades'],1)
        self.assertEqual(summary['asset_stats']['XPT_USDT']['net_usd'],-4.65);self.assertFalse(summary['asset_stats']['XPT_USDT']['active'])
        self.assertEqual(summary['asset_stats']['SUI_USDT']['trades'],0)
        state['parallel_v164']={'accounts':{p.PROFILE:summary}};pub.publish(sc,state,{'parallel_v164':{'books':{p.PROFILE:b}}})
        self.assertEqual(state['closed_history'][0]['symbol'],'XPT_USDT');self.assertAlmostEqual(state['portfolio']['balance_usdt'],95.35);self.assertEqual(summary['capital_migration'],{})

    def test_archive_symbol_stats(self):
        old=[{'symbol':'ATOM_USDT','net_usd':2.,'net_r':.5},{'symbol':'ATOM_USDT','net_usd':-1.,'net_r':-.25}]
        b={'archived':{'trades':2},'v1718_archived_asset_stats':u.add_stats({},old)}
        d=u.asset_stats(b,[{'symbol':'ATOM_USDT','net_usd':3.,'net_r':1.}])['ATOM_USDT']
        self.assertEqual(d['trades'],3);self.assertEqual(d['net_usd'],4.);self.assertEqual(d['pf'],5.);self.assertTrue(d['complete'])

    def test_atom_retirement_preserves_primary_and_completed_history(self):
        atom={'symbol':'ATOM_USDT','phase':'OPEN','trade_id':'atom-main','opened_ts':NOW-1}
        alt={**atom,'trade_id':'atom-research'}
        other={'symbol':'LINK_USDT','phase':'OPEN','trade_id':'link-main'}
        histrow={'symbol':'ATOM_USDT','net_usd':3.,'net_r':1.,'closed_ts':NOW-60000}
        k=p.slot('ATOM_USDT'); lk=p.slot('LINK_USDT')
        main={'_v167_slots':[k,lk],k+'_active':atom,lk+'_active':other,k+'_history':[histrow], 'v168_probes':{'atom':copy.deepcopy(atom)}}
        m={'parallel_v164':{'books':{p.PROFILE:main,'CONTROL':{'cm_active':alt}}},'range_control_book':{'positions':{'ATOM_USDT':copy.deepcopy(alt)}},'opportunity_ledger':{'pending':{'atom':copy.deepcopy(atom)},'resolved':[histrow]}}
        before=copy.deepcopy(main[k+'_history']);u.retire(m,NOW)
        self.assertEqual(main[k+'_active'],atom);self.assertEqual(main[lk+'_active'],other)
        self.assertEqual(main[k+'_history'],before);self.assertEqual(m['opportunity_ledger']['resolved'],before)
        self.assertIsNone(m['parallel_v164']['books']['CONTROL']['cm_active']);self.assertFalse(m['range_control_book']['positions'])
        self.assertFalse(main['v168_probes']);self.assertFalse(m['opportunity_ledger']['pending'])
        self.assertFalse(u.asset_stats(main,before)['ATOM_USDT']['active'])
        self.assertIn(k,u.slots(main,[lk]));snapshot=copy.deepcopy(m);u.retire(m,NOW+1);self.assertEqual(m,snapshot)

    def test_atom_history_remains_in_crypto_dashboard(self):
        k=p.slot('ATOM_USDT');b={'_v167_slots':[k],k+'_history':[{'symbol':'ATOM_USDT','net_usd':3.,'net_r':1.,'closed_ts':NOW-60000}]}
        state={'updated_ts':NOW,'instruments':[],'health':{'status':'OK'},'parallel_v164':{'accounts':{p.PROFILE:{'mode':'PAPER_SEPARATE_ACCOUNT','asof_ts':NOW}}}}
        pub.publish(sc,state,{'parallel_v164':{'books':{p.PROFILE:b}}})
        self.assertEqual(state['closed_history'][0]['symbol'],'ATOM_USDT');self.assertEqual(state['cm_slot']['history'][0]['net_usd'],3.)

    def test_adaptive_geometry_both_directions_and_future_guard(self):
        for sym in u.NEW_SYMBOLS:
            for side in (-1,1):
                with self.subTest(sym=sym,side=side):
                    s=series(side);c={**displaced_candidate(side),'symbol':sym};profile=u.adaptive_profile(sym,s[1],s[3],c['bid'],c['ask'],NOW)
                    self.assertTrue(profile['liquidity_ok']);out,why=dna.displaced(c,s,[],NOW);self.assertTrue(out,why)
                    self.assertTrue(all(.012<=a['risk']/a['entry']<=.030 and a['order_type']=='LIMIT' for a in out))
                    future=sc.Bar(NOW,100,200,1,50,1);self.assertEqual(profile,u.adaptive_profile(sym,s[1]+[future],s[3]+[future],c['bid'],c['ask'],NOW))
                    wide={**c,'bid':99.8,'ask':100.2};self.assertEqual(dna.displaced(wide,s,[],NOW)[1],'V171_NO_DISPLACED_STRUCTURE')

    def test_volatility_and_spread_individual(self):
        s=series();wide=[sc.Bar(b.ts,b.open,b.high+1,b.low-1,b.close,b.volume) for b in s[1]]
        a=u.adaptive_profile('SUI_USDT',s[1],s[3],100,100.03,NOW)
        b=u.adaptive_profile('NEAR_USDT',wide,s[3],100,100.03,NOW)
        self.assertGreater(b['atr_m5_pct'],a['atr_m5_pct']);self.assertGreater(b['spread_limit_bps'],a['spread_limit_bps'])
        self.assertIsNone(u.adaptive_profile('ATOM_USDT',[],s[3],100,100.01,NOW))
        self.assertIsNone(u.adaptive_profile('ATOM_USDT',s[1],s[3],100,100.01,NOW+3600000))

    def test_restored_old_class_prior_not_exact_cross_asset_evidence(self):
        c=dna.tag(p.tag_target(candidate(symbol='SUI_USDT')))
        h=hist(c,1,net=4.,symbol='ORDI_USDT');self.assertEqual(dna.evidence(c,[h],NOW+10**8)['n'],1)
        # Use the historical fixture time directly for a valid observation.
        from test_mexc_supertrend_v166 import T
        self.assertEqual(dna.evidence(c,[h],T)['n'],1);self.assertEqual(dna.evidence(c,[h],T)['exact_n'],0)
        self.assertEqual(dna.evidence(c,[{**h,'symbol':'SUI_USDT'}],T)['n'],1)

    def test_new_symbols_risk_and_single_asset(self):
        c=dna.tag(p.tag_target(candidate(symbol='SUI_USDT',dist=1.8,rr=2.8)));z=p.size(c,{})
        self.assertIsNotNone(z);self.assertLessEqual(z['portfolio_reserved_risk_usd'],5.);self.assertLessEqual(z['effective_leverage'],5.)
        k=p.slot(c['symbol']);b={'_v167_slots':[k],'_v168_asof':NOW,k+'_active':{**c,'sizing':z,'phase':'PENDING_LIMIT','pnl_usd':0.}}
        for sym in ('NEAR_USDT','ATOM_USDT','SOL_USDT'):
            q=dna.tag(p.tag_target(candidate(symbol=sym,dist=1.8,rr=2.8)));self.assertIsNone(p.size(q,b));self.assertEqual(q['alpha_execution_reason'],'V168_ACTIVE_RISK_BUSY')

    def test_full_scanner_24_routes_all_seven(self):
        requested=[]
        def fetch(url):
            requested.append(url);r=mock_good(url)
            if url.endswith('/detail'):
                for row in r['data']:row.update(CONTRACT)
            return r
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'BZU_V171_ASSET_DNA':'true','BZU_V168_PAPER':'true','BZU_V164_PAPER':'false','BZU_V164_FLOW':'false'}):
            state=sc.run_cycle(Path(d)/'state.json',Path(d)/'mem.json',fetcher=fetch)
        self.assertEqual(state['main_status'],'OK',state.get('main_summary'));self.assertEqual(state['health']['fresh_quotes'],7)
        self.assertEqual({r['symbol'] for r in state['instruments']},set(u.ACTIVE_SYMBOLS));self.assertFalse(any('/XPT_USDT' in q or '/POWER_USDT' in q or '/UKOIL_USDT' in q or '/ATOM_USDT' in q for q in requested))
        self.assertEqual(sorted(r['opportunity_rank'] for r in state['instruments']),list(range(1,8)))
        ds=state['parallel_v164']['accounts'][p.PROFILE]['v168'];self.assertEqual(len(p.RESEARCH_ROUTES),24)
        for sym in u.ACTIVE_SYMBOLS:
            self.assertEqual(set(ds[sym]['research24']),set(p.RESEARCH_ROUTES))
        json.dumps(state,allow_nan=False)

if __name__=='__main__':unittest.main()
