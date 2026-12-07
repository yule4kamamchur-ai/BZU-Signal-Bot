"""Crypto-only migration, integer leverage, planned loss cap and margin invariant."""
import copy, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import mexc_universe_v1718 as u
import mexc_profit_main_v1682 as pub
import mexc_decision_v1688 as decision
from test_mexc_profit_v168 import candidate, hist, T, CONTRACT
from test_mexc_portfolio_v172 import book, pool, diagnostics
from test_mexc_api_v1511 import mock_good

class CryptoRisk172(unittest.TestCase):
    def test_sizing_grid_both_sides_and_order_types(self):
        leverages=set(); max_risk=0
        for side in (1,-1):
            for order in ('MARKET','LIMIT'):
                for dist in (.5,.8,1,1.5,2,3,4,5,6,7,9,12):
                    for ex in (2,2.7,3,4,5,20):
                        c=candidate(side,dist,symbol='LINK_USDT',rr=2.8)
                        c['contract_spec']={**CONTRACT,'maxLeverage':ex};c['order_type']=order
                        before=(c['entry'],c['stop'],c['tp']); z=p.size(c,book())
                        self.assertEqual(before,(c['entry'],c['stop'],c['tp']))
                        if not z:continue
                        l=z['v168_leverage'];leverages.add(l);self.assertIsInstance(l,int);self.assertIn(l,(2,3,4,5));self.assertLessEqual(l,ex)
                        self.assertLessEqual(z['v168_margin_usd'],100+1e-8);self.assertLessEqual(z['position_usdt'],500);self.assertAlmostEqual(z['position_usdt']/l,z['v168_margin_usd'])
                        self.assertAlmostEqual(z['position_usdt']/c['entry']*(c['risk']+p.price_cost(c,c['stop'],z['v168_funding_reserve_rate'])),z['portfolio_reserved_risk_usd'])
                        self.assertLessEqual(z['portfolio_reserved_risk_usd'],15+1e-8);max_risk=max(max_risk,z['portfolio_reserved_risk_usd'])
        self.assertEqual(leverages,{2,3,4,5});self.assertGreater(max_risk,14.9)
    def test_integer_round_up_not_notional_round_up(self):
        c=candidate(dist=8,rr=3);z=p.size(c,book());self.assertEqual(z['v168_leverage'],2);self.assertLess(z['position_usdt'],200);self.assertLess(z['v168_margin_usd'],100);self.assertLessEqual(z['portfolio_reserved_risk_usd'],15)
        for lev in (1,1.9,float('nan'),float('inf')):
            q={**c,'contract_spec':{**CONTRACT,'maxLeverage':lev}};self.assertIsNone(p.size(q,book()));self.assertEqual(q['alpha_execution_reason'],'V168_CONTRACT_LEVERAGE')
    def test_five_slots_and_total_risk(self):
        b=book();cs=pool(6)
        for i,c in enumerate(cs[:5]):
            c.update(stop=100-c['side']*4,risk=4.,tp=100+c['side']*12,rr=3.,v167_expected={'expected_usd':20+i})
            now=T+120000*i;c['quote_ts']=now;b['_v168_asof']=now
            self.assertEqual(p.admit_ranked(sc,b,[c],diagnostics(),now),{id(c)})
        self.assertEqual(len(p.positions(b)),5);risk,notional,margin=p.reservations(b,now)
        self.assertLessEqual(risk,75+1e-8);self.assertGreater(risk,74);self.assertLessEqual(notional,2500);self.assertLess(margin,1000)
        self.assertEqual(p.capacity_reason(b,cs[5]['symbol'],p.budget(b),now),'V172_MAX_POSITIONS')
        self.assertEqual(p.budget(b)['risk_usd'],75)
    def test_oil_migration_preserves_main_history_and_live_crypto(self):
        c=pool(1)[0];z=p.size(c,book());b=book();k=p.slot(c['symbol']);b[k+'_active']={**c,'phase':'OPEN','sizing':z,'pnl_usd':1.}
        b[p.slot('UKOIL_USDT')+'_history']=[hist(candidate(symbol='UKOIL_USDT'),1,net_usd=-4.)]
        b['_v167_slots'].append(p.slot('UKOIL_USDT'))
        research={'oil_active':{'symbol':'UKOIL_USDT','phase':'OPEN','trade_id':'oil-old','pnl_usd':-2},'oil_history':[{'symbol':'UKOIL_USDT','net_usd':4.}]}
        m={'parallel_v164':{'books':{p.PROFILE:b,'ST_M15_CONTROL':research}}}
        before=copy.deepcopy(b);eq=p.account_equity(b);u.retire(m,T);self.assertEqual(b,before);self.assertEqual(p.account_equity(b),eq)
        self.assertIsNone(research['oil_active']);self.assertEqual(research['oil_history'][0]['net_usd'],4)
        a=next(iter(m['v1718_retired_research']['ST_M15_CONTROL_suspended_open'].values()));self.assertEqual(a['record']['trade_id'],'oil-old');self.assertEqual(a['reason'],'ADMIN_SYMBOL_SUSPENDED_OPEN')
        snapshot=copy.deepcopy(m);u.retire(m,T+1);self.assertEqual(m,snapshot)
        summary={'mode':'PAPER_SEPARATE_ACCOUNT','asof_ts':T};state={'updated_ts':T,'instruments':[],'health':{'status':'OK'},'parallel_v164':{'accounts':{p.PROFILE:summary}}};pub.publish(sc,state,m);self.assertEqual(state['closed_history'][0]['symbol'],'UKOIL_USDT');self.assertEqual(state['main_policy']['max_risk_usd'],15);self.assertEqual(state['main_policy']['min_leverage'],2)
    def test_retired_primary_open_is_not_discarded(self):
        a={'symbol':'UKOIL_USDT','phase':'OPEN','trade_id':'primary-oil'};b={'v168_ukoil_usdt_active':a};m={'parallel_v164':{'books':{p.PROFILE:b}}};u.retire(m,T);self.assertEqual(b['v168_ukoil_usdt_active'],a)
    def test_scan_excludes_oil_and_uses_24_routes(self):
        seen=[]
        def fetch(url):
            seen.append(url);r=mock_good(url)
            if url.endswith('/detail'):
                for row in r['data']:row.update(CONTRACT)
            return r
        with tempfile.TemporaryDirectory() as d,patch.dict('os.environ',{'BZU_V171_ASSET_DNA':'true','BZU_V168_PAPER':'true','BZU_V164_PAPER':'false','BZU_V164_FLOW':'false'}):
            state=sc.run_cycle(Path(d)/'state.json',Path(d)/'memory.json',fetcher=fetch)
        self.assertEqual(state['health']['fresh_quotes'],7);self.assertEqual(state['main_status'],'OK');self.assertFalse(any('/UKOIL_USDT' in url or '/XPT_USDT' in url or '/ATOM_USDT' in url for url in seen));self.assertEqual(set(u.ACTIVE_SYMBOLS),{x['symbol'] for x in state['instruments']});self.assertEqual(len(p.RESEARCH_ROUTES),24)
    def test_structural_pilot_risk_cap(self):
        c={**candidate(),'status':'READY','target_kind':'V1684_CONFIRMED_ZONE'}
        z={'portfolio_reserved_risk_usd':5.,'v168_net_tp_usd':8.}
        self.assertIsNotNone(decision.structural_pilot(c,z,{},None));self.assertIsNone(decision.structural_pilot(c,{**z,'portfolio_reserved_risk_usd':5.01},{},None))
        self.assertIsNone(decision.structural_pilot(c,{'portfolio_reserved_risk_usd':15.,'v168_net_tp_usd':25.},{},None))

if __name__=='__main__': unittest.main()
