"""Restored v17.1.2 strategy, current asset universe and preserved accounting."""
import copy, unittest
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_asset_dna_v171 as dna
import mexc_decision_v1688 as dec
import mexc_universe_v1718 as u
from test_mexc_profit_v168 import candidate, protected, T

class Restore(unittest.TestCase):
    def test_risk_cap_and_all_assets(self):
        for sym in u.ACTIVE_SYMBOLS:
            for side in (-1,1):
                c=dna.tag(p.tag_target(candidate(side,dist=1.8,symbol=sym,rr=3.)))
                z=p.size(c,{})
                self.assertIsNotNone(z,(sym,side,c.get('alpha_execution_reason')))
                self.assertLessEqual(z['portfolio_reserved_risk_usd'],5.)
                self.assertLessEqual(z['position_usdt'],500.)
                self.assertLessEqual(z['effective_leverage'],5.)
                self.assertGreaterEqual(z['v168_net_tp_usd'],8.)
    def test_single_risk_even_without_slot_index(self):
        c=candidate(dist=2.5,rr=3.);z=p.size(c,{});k=p.slot(c['symbol'])
        for phase in ('OPEN','PENDING_LIMIT'):
            a=protected(c,z);a.update(phase=phase,be_armed=False)
            book={k+'_active':a,'_v168_asof':T}
            q=candidate(symbol='NEAR_USDT',dist=2.5,rr=3.)
            self.assertIsNone(p.size(q,book));self.assertEqual(q['alpha_execution_reason'],'V168_ACTIVE_RISK_BUSY')
        a=protected(c,z);book={k+'_active':a,'_v168_asof':T}
        q=candidate(symbol='NEAR_USDT',dist=2.5,rr=3.)
        self.assertIsNotNone(p.size(q,book));self.assertIsNone(p.size(c,book));self.assertEqual(c['alpha_execution_reason'],'V168_SYMBOL_BUSY')
    def test_new_session_no_balance_mint(self):
        c=candidate();a={**c,'phase':'PENDING_LIMIT','placed_ts':T-60000,'sizing':{**p.size(c,{}),'portfolio_reserved_risk_usd':8.}}
        k=p.slot(c['symbol']);book={p.CAPITAL_KEY:{'starting_balance_usdt':1000.,'pre_upgrade_realised_usdt':0.},'_v167_slots':[k],k+'_active':a,k+'_history':[{'symbol':c['symbol'],'net_usd':-72.71,'net_r':-1.,'closed_ts':T-100000}]}
        before=copy.deepcopy(book[k+'_history']);r=p.update(sc,book,{'updated_ts':T,'instruments':[]},{},allow_new=False)
        self.assertEqual(book[k+'_history'],before);self.assertIsNone(book[k+'_active']);self.assertEqual(book['v1712_restore_cancelled'][0]['record'],a);self.assertAlmostEqual(p.budget(book)['balance_usdt'],927.29);self.assertEqual(p.budget(book)['deposit_usdt'],100.);self.assertEqual(r['open_count'],0)
    def test_research_routes_preserved(self):
        self.assertEqual(len(p.RESEARCH_ROUTES),24)
        self.assertEqual(len(set(p.RESEARCH_ROUTES)),24)

if __name__=='__main__':unittest.main()
