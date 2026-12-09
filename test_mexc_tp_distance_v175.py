"""TP distance saturation is a ranking change only, not a target/exit change."""
import copy
import math
import os
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import mexc_geometry_trend_v174 as g
import mexc_btc_impulse_v175 as b
import mexc_profit_v168 as p
from test_mexc_geometry_trend_v174 import bars, candidate
from test_mexc_portfolio_v172 import book, pool, diagnostics, sc, T
from test_mexc_supertrend_v166 import fixture, pack


def at_distance(n, side=1, barriers=11):
    c = candidate(side, barriers)
    c['v1685_features']['target_atr'] = n
    return c


class TPDistance175(unittest.TestCase):
    def setUp(self):
        self.ctx = g.context(bars(300000, T), bars(900000, T), T)

    def test_exact_original_below_cap(self):
        for side in (-1, 1):
            for n in (.1, 8., 15.99, g.TP_DISTANCE_CAP_ATR):
                c = at_distance(n, side)
                self.assertEqual(g.geometry(c, cap_tp=True), g.geometry(c, cap_tp=False))
                self.assertEqual(g.score(c, self.ctx, cap_tp=True)['score'], g.score(c, self.ctx, cap_tp=False)['score'])

    def test_no_reward_past_training_mean(self):
        for side in (-1, 1):
            c = at_distance(g.TP_DISTANCE_CAP_ATR, side)
            q = g.score(c, self.ctx, cap_tp=True)
            for n in (20., 37.2514619883039, 80., 10000.):
                far = at_distance(n, side)
                self.assertEqual(g.score(far, self.ctx, cap_tp=True), q)
                self.assertGreater(g.score(far, self.ctx, cap_tp=False)['score'], q['score'])

    def test_exact_formula_only_removes_distance_bonus(self):
        for n in (1., g.TP_DISTANCE_CAP_ATR, 17., 19.111111111111185, 37.2514619883039, 100.):
            for side in (-1, 1):
                c = at_distance(n, side)
                old = g.score(c, self.ctx, cap_tp=False)
                new = g.score(c, self.ctx, cap_tp=True)
                delta = g.COEFS[2]*max(0., n-g.TP_DISTANCE_CAP_ATR)/g.SCALES[2]
                self.assertAlmostEqual(old['score']-new['score'], delta, places=12)
                self.assertEqual(old['penalty'], new['penalty'])

    def test_original_geometry_and_btc_untouched(self):
        c = at_distance(37.25)
        snapshot = copy.deepcopy(c)
        ctx = dict(btc_return_pct=.8, relative_atr=-1.)
        old = b.score(g.score(c, self.ctx, cap_tp=False)['score'], c['side'], ctx)
        new = b.score(g.score(c, self.ctx, cap_tp=True)['score'], c['side'], ctx)
        self.assertEqual(c, snapshot)
        self.assertEqual(old['btc_impulse'], new['btc_impulse'])
        self.assertEqual(old['relative_strength'], new['relative_strength'])
        self.assertLess(new['score'], old['score'])
        self.assertEqual(b.THRESHOLD, 0.)

    def test_invalid_atr_not_imputed(self):
        for n in (None, 0., -1., float('nan'), float('inf'), 'bad'):
            self.assertIsNone(g.geometry(at_distance(n), cap_tp=True))
            self.assertIsNone(g.score(at_distance(n), self.ctx, cap_tp=True))
        self.assertIsNone(g.score(at_distance(37.), None, cap_tp=True))

    def test_default_and_opt_out(self):
        c = at_distance(37.)
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(g.tp_distance_cap_enabled())
            self.assertEqual(g.geometry(c), g.geometry(c, cap_tp=True))
        for key in ('BZU_V175_TP_DISTANCE_CAP','BZU_V175_BTC_IMPULSE'):
            with patch.dict(os.environ, {key:'false'}, clear=True):
                self.assertFalse(g.tp_distance_cap_enabled())
                self.assertEqual(g.geometry(c), g.geometry(c, cap_tp=False))

    def test_mirror(self):
        mirror = g.context(bars(300000,T,-1),bars(900000,T,-1),T)
        for n in (8., 20., 40.):
            self.assertEqual(g.score(at_distance(n,1),self.ctx,cap_tp=True),g.score(at_distance(n,-1),mirror,cap_tp=True))

    def test_frozen_example_gate_flip(self):
        # Archived LTC LONG from 08 Dec, 37.25 ATR. Use the original saved
        # base total and unchanged BTC overlay; isolate the exact feature delta.
        old=.17973068766306916
        n=37.2514619883039
        c=at_distance(n)
        new=old+g.geometry(c,cap_tp=True)-g.geometry(c,cap_tp=False)
        self.assertAlmostEqual(new,-.09311489382249766,places=12)
        self.assertTrue(b.score(old,1,None)['passed'])
        self.assertFalse(b.score(new,1,None)['passed'])

    def test_real_update_admission_and_limit(self):
        # Keep detectors and feature inputs deterministic. Real update,
        # geometry/Trend/BTC score, threshold, admission and sizing.
        base,*_=fixture();sym=base['symbol']
        base['candles_5m']=pack([sc.Bar(x.ts,x.open,x.high,x.low,x.close,100.) for x in bars(300000,T)])
        base['candles_15m']=pack([sc.Bar(x.ts,x.open,x.high,x.low,x.close,100.) for x in bars(900000,T)])
        base['relative_strength']={'available':False}
        raw=next(c for c in pool() if c['symbol']==sym)
        raw.update(side=1,side_ua='LONG',entry=100.,stop=98.,tp=106.,risk=2.,rr=3.,order_type='LIMIT',
                   v167_route='ST_M15_CONTROL',setup='SUPERTREND_M15_M1_PULLBACK',signal_id='cap-tp',signal_event_key='cap-tp',
                   price=base['price'],bid=base['bid'],ask=base['ask'],limit_ttl_min=45)
        target=p.tag_target(raw,12)
        # Baseline distance bonus alone admits the candidate. New cap removes it.
        for flag,should_open in [('false',True),('true',False)]:
            with self.subTest(flag=flag), ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ,{'BZU_V171_ASSET_DNA':'true','BZU_V174_GEOMETRY_TREND':'true','BZU_V175_BTC_IMPULSE':'true','BZU_V175_TP_DISTANCE_CAP':flag,'BZU_V173_QUALITY':'false','BZU_V1713_RETENTION':'false','BZU_V1715_POSITION_INTELLIGENCE':'false'}))
                for obj,attr,val in [(p.st,'select',raw),(p.entries,'select',([],{})),(p.early,'select',([],{},{'side':1,'er':.8,'move_atr':2.})),(p.smc,'structure_map',[]),(p.smc,'select',([],{})),(p.setups,'select',([],{})),(p,'prepare',raw),(p.dna,'displaced',([raw],None)),(p.prev,'recover_ok',True),(p,'potential_targets',[copy.deepcopy(target)]),(p.st,'context',{'state':'TREND'}),(p.potential,'features',{'version':'ATR_ER_V1685','target_atr':37.25,'stop_atr':37.25/3.,'er':.8,'barriers':2})]:
                    stack.enter_context(patch.object(obj,attr,return_value=val))
                mem={};row=copy.deepcopy(base); summary=p.update(sc,mem,{'instruments':[row],'updated_ts':T,'btc_macro':{'state':'NEUTRAL'}},{sym:row})
                self.assertEqual(len(p.positions(mem)),int(should_open))
                self.assertEqual(summary['btc_impulse_ranking']['positive'],int(should_open))
                if should_open:
                    a=p.positions(mem)[0]
                    self.assertEqual((a['entry'],a['stop'],a['tp']),(100.,98.,106.))
                    self.assertEqual(a['expires_ts']-a['placed_ts'],45*60000)
                    self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],15.)
                    self.assertLessEqual(a['sizing']['v168_margin_usd'],100.)
                    self.assertEqual(a['v1685_features']['target_atr'],37.25)
                else:
                    self.assertIn(b.NEGATIVE,summary['v168'][sym]['rejections'])
                    self.assertFalse(mem.get('consumed_signals'))
                    self.assertTrue(mem.get('v168_probes'))

if __name__=='__main__':unittest.main()
