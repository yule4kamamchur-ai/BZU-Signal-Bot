import copy, unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
from mexc_core_v165 import protect,widen,choose
from mexc_opportunity import cost_r
from test_mexc_regime_v164 import raw_fixture

class Core165Tests(unittest.TestCase):
    def fixture(self,side):
        return {'entry':100.,'risk':1.,'stop':100.-side,'side':side,'tp':100.+side*3.,'alpha_exit_policy':'V165_CORE_LOCK','opened_ts':0,'fee_rate':.0002,'slippage_rate':.0001,'spread_cost_rate':.0002,'funding_r':.03}
    def test_exact_net_floor_both_sides_and_next_bar(self):
        for side in (-1,1):
            a=self.fixture(side);bar=(100,102,98,100+side*1.2)
            p=protect(a,bar,a['stop'],1.15,60000,.01,60000)
            self.assertGreaterEqual(side*(p-a['entry'])/a['risk']-cost_r(a,p,partial=False)-a['funding_r'],.05-1e-9)
            self.assertEqual(a['stop_effective_ts'],60000)
            self.assertGreater(side*(p-a['stop']),0)
            self.assertEqual(protect(a,bar,p,2.,120000,.01,60000),p)
    def test_no_lock_when_price_already_reversed_or_before_trigger(self):
        a=self.fixture(1);b=(100,102,99.5,100.)
        self.assertEqual(protect(a,b,99.,1.5,60000,.01,60000),99.)
        self.assertEqual(protect(a,(100,101.1,99.9,101.1),99.,1.1,60000,.01,60000),99.)
        a['opened_ts']=30000;self.assertEqual(protect(a,(100,102,99.9,101.2),99.,2.,60000,.01,60000),99.)
    def test_lifecycle_checks_old_stop_before_new_floor(self):
        from mexc_lifecycle import advance
        a={**self.fixture(1),'tick':.01,'processed_until_ts':0,'phase':'OPEN','geometry_policy':'STRUCTURAL_V15_1'}
        z=advance(a,{'candles_1m':[{'t':0,'o':100.,'h':101.3,'l':99.9,'c':101.2}], 'tick':.01,'quote_valid':False},60000,round_price=sc.round_price)
        self.assertIsNone(z);self.assertGreater(a['stop'],100.);self.assertEqual(a['stop_effective_ts'],60000)
        z=advance(a,{'candles_1m':[{'t':0,'o':100.,'h':101.3,'l':99.9,'c':101.2},{'t':60,'o':101.2,'h':101.3,'l':100.0,'c':100.5}], 'tick':.01,'quote_valid':False},120000,round_price=sc.round_price)
        self.assertEqual(z['reason'],'BE_STOP');self.assertEqual(z['closed_ts'],120000)
    def test_widen_preserves_known_liquidity_or_fallback(self):
        spec={'symbol':'SOL_USDT','min_stop_pct':.004};c={'family':'TREND_PULLBACK','entry':100.,'risk':.5,'side':1,'stop':99.5,'tp':101.,'tick':.01,'target_kind':'CONFIRMED_LIQUIDITY','atr_m5':.1,'atr_m15':.2,'fee_rate':.0002,'slippage_rate':.0001,'trail_start_r':1.25}
        g={'valid':True,'risk':.9,'stop':99.1,'tp':102.5,'min_rr':1.75,'target_kind':'VOLATILITY_PROJECTION'}
        with patch('mexc_core_v165.geometry',return_value=g):self.assertEqual(widen(c,spec,[1],[1]),c)
        c['tp']=102.;g['tp']=103.
        with patch('mexc_core_v165.geometry',return_value=g):
            z=widen(c,spec,[1],[1]);self.assertEqual(z['tp'],102.);self.assertEqual(z['stop'],99.1);self.assertTrue(z['v165_floor'])
    def test_no_new_ready_from_rejected_research(self):
        row,raw,now,args=raw_fixture();base={k:v for k,v in raw.items() if k!='_alpha_candidates'};c=next(c for c in raw['_alpha_candidates'] if c['status']=='READY');c={**c,'rejection_codes':['GEOMETRY_OR_EXECUTION','RESEARCH_ONLY'],'research_variant':'RETEST_12'}
        z=choose(base,[c],[],{},now,'EQ3_CORE',m1=args['bars_1m'],m5=args['bars_5m'],atr_fn=sc.atr,contract=row['contract_spec'],available_risk=3)
        self.assertEqual(z['status'],'WATCH');self.assertIn('RESEARCH_ONLY',z['rejection_codes'])
