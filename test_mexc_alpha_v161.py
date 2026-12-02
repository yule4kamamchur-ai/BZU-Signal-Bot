import copy, math, unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
from mexc_alpha_selection_v161 import entry_context, execution_size, prepare_live_execution, select, FAMILY_EXITS, PROFILES
from mexc_alpha_route_evidence_v161 import RouteEvidence, HALF_LIFE
from mexc_lifecycle import advance
from test_mexc_opportunity_v154 import T, active, item, bar, candidate
from test_mexc_direction_v153 import fixture

class AlphaV161Tests(unittest.TestCase):
    def test_context_causal_and_symmetric(self):
        now=T+12*60000
        rows=[sc.Bar(T+i*60000,100+i*.1,100.3+i*.1,99.9+i*.1,100.2+i*.1,100) for i in range(12)]
        c={**candidate(),'trigger_tf':'M1','trigger_ts':rows[-1].ts,'reference':100.9,'signal_known_ts':now}
        a=entry_context(c,rows,[],now,101.2,sc.atr)
        self.assertEqual(a,entry_context(c,rows+[sc.Bar(now,101,200,1,150,100)],[],now,101.2,sc.atr))
        mirrored=[sc.Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close,b.volume) for b in rows]
        b=entry_context({**c,'side':-1,'entry':100,'reference':99.1},mirrored,[],now,98.8,sc.atr)
        for k in ('quality','exhaustion','reaction_atr','wick','extension_atr'):
            self.assertAlmostEqual(a[k],b[k],places=8)
    def test_resolved_only_and_side_isolation(self):
        c={**candidate(),'trigger_tf':'M1'};r={**c,'decision_ts':T-60000,'closed_ts':T,'net_r':2.}
        e=RouteEvidence([r]);e.advance(T);self.assertEqual(e.estimate(c,c['symbol'],T)['labels_available'],0)
        e.advance(T+1);x=e.estimate(c,c['symbol'],T+1);self.assertGreater(x['expected_r'],0)
        self.assertEqual(e.estimate({**c,'side':-1},c['symbol'],T+1)['expected_r'],0)
        e.advance(T+HALF_LIFE);self.assertAlmostEqual(e.estimate(c,c['symbol'],T+HALF_LIFE)['effective_route_n'],.25)
        with self.assertRaises(ValueError):e.advance(T)
    def sizing(self,**kw):
        c={**candidate(),'fee_rate':.0002,'slippage_rate':.0001,'sizing':{'position_usdt':100.},'contract_spec':{'contractSize':.1,'volUnit':1,'minVol':1},**kw}
        return c
    def test_round_down_and_reserve(self):
        c=self.sizing();z=execution_size(c,{},dict(risk_usd=3.,notional_usd=500.,deposit_usdt=100.),lambda m:(0.,0.))
        self.assertIsNotNone(z);self.assertEqual(z['contracts'],int(z['contracts']));self.assertGreaterEqual(z['position_usdt'],5);self.assertGreaterEqual(z['portfolio_reserved_risk_usd'],.25);self.assertLessEqual(z['portfolio_reserved_risk_usd'],1.)
        self.assertAlmostEqual(z['position_usdt'],z['contracts']*.1*100)
    def test_no_phantom_or_missing_specs(self):
        for c,used,reason in [(self.sizing(),(3-1e-15,0),'BELOW_MIN_RISK_BUDGET'),(self.sizing(contract_spec=None),(0,0),'MISSING_CONTRACT_SPEC'),(self.sizing(sizing={'position_usdt':.001}),(0,0),'BELOW_MIN_NOTIONAL')]:
            self.assertIsNone(execution_size(c,{},dict(risk_usd=3.,notional_usd=500.,deposit_usdt=100.),lambda m:used));self.assertEqual(c['alpha_execution_reason'],reason)
    def test_guard_ready_only(self):
        watch={'status':'WATCH'};self.assertEqual(prepare_live_execution(watch),{'status':'WATCH'});self.assertTrue(prepare_live_execution({'status':'READY'})['alpha_limit_strict'])
    def test_limit_touch_not_enough_both_sides(self):
        for side in (1,-1):
            a=active(side);a.update(phase='PENDING_LIMIT',placed_ts=T,expires_ts=T+8*60000,opened_ts=None,alpha_limit_strict=True,tp1_enabled=False,idea_review_enabled=False)
            p=100+.2*side; r=bar(T,p,100.3 if side==1 else 100,100 if side==1 else 99.7,p)
            self.assertIsNone(advance(a,item([r],p,T+60000),T+60000,round_price=sc.round_price));self.assertEqual(a['phase'],'PENDING_LIMIT')
            r=bar(T+60000,p,100.3 if side==1 else 100.02,99.98 if side==1 else 99.7,p)
            self.assertIsNone(advance(a,item([r],p,T+120000),T+120000,round_price=sc.round_price));self.assertEqual(a['phase'],'OPEN')
    def test_control_and_meta_off(self):
        with patch.dict('os.environ',{'BZU_ALLOW_M1_ENTRY':'false'}):
            args=fixture(1,'LINK_USDT');direct=sc.analyze_instrument(**args);raw=sc.analyze_instrument(**args,research_candidates=True)
        c=raw.pop('_alpha_candidates');now=raw['quote_ts'];kw=dict(m1=[],m5=[],atr_fn=sc.atr)
        for p in ('CONTROL','META_OFF'):
            got=select(raw,c,[],{},now,p,**kw)
            self.assertEqual(got['signal_id'],direct['signal_id']);self.assertEqual(got['status'],direct['status']);self.assertEqual(got['rank_score'],direct['rank_score'])
    def test_policy_and_workflow_profiles(self):
        self.assertEqual(len(FAMILY_EXITS),9);self.assertEqual(sum(v=='FAST_REVIEW' for v in FAMILY_EXITS.values()),2);self.assertEqual(len(PROFILES),10)
        self.assertTrue(Path('.github/workflows/research_alpha_v161.yml').is_file())
if __name__=='__main__':unittest.main()
