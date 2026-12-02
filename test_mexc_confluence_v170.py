"""Tests for v17.0 Unified Confluence Engine."""
import os, unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_supertrend_v166 as st
import mexc_confluence_v170 as conf
from test_mexc_supertrend_v166 import fixture, T, CONTRACT, select
from test_mexc_regime_v164 import state_fixture
from test_mexc_profit_v168 import candidate


class ConfluenceV170Tests(unittest.TestCase):
    def test_aligned_high_confluence_passes_without_cold_start_deadlock(self):
        c = candidate(side=1, dist=1.5, rr=2.5)
        z = p.size(c, {})
        htf = {'side': 1, 'state': 'TREND', 'h1_side': 1, 'h1_er': 0.65}
        ev = {'n': 0, 'avg_r': 0.0, 'wr': 0.0, 'proven_loser': False}
        res = conf.score_candidate(c, z, htf, {'ST_M15_CONTROL', 'SMC_ACCUMULATION'}, set(), ev)
        self.assertTrue(res['eligible'])
        self.assertGreaterEqual(res['score'], 75.0)
        self.assertEqual(res['reason'], 'V170_CONFLUENCE_READY')

    def test_rejects_flat_chop_and_countertrend_and_lottery_rr(self):
        c = candidate(side=1, dist=1.5, rr=2.5)
        z = p.size(c, {})
        ev = {'n': 0, 'avg_r': 0.0, 'wr': 0.0, 'proven_loser': False}
        res_flat = conf.score_candidate(c, z, {'side': 1, 'state': 'FLAT', 'h1_side': 0, 'h1_er': 0.1}, {'ST_M15_CONTROL'}, set(), ev)
        self.assertFalse(res_flat['eligible'])
        self.assertEqual(res_flat['reason'], 'V170_FLAT_CHOP_FILTER')
        res_ct = conf.score_candidate(c, z, {'side': -1, 'state': 'TREND', 'h1_side': -1, 'h1_er': 0.6}, {'ST_M15_CONTROL'}, set(), ev)
        self.assertFalse(res_ct['eligible'])
        self.assertEqual(res_ct['reason'], 'V170_COUNTER_M15_TREND')
        res_conf = conf.score_candidate(c, z, {'side': 1, 'state': 'TREND', 'h1_side': 1, 'h1_er': 0.5}, {'SMC_FVG'}, {'SMC_ACCUMULATION'}, ev)
        self.assertFalse(res_conf['eligible'])
        self.assertEqual(res_conf['reason'], 'V170_CONFLICTING_SIGNALS')
        c_far = {**c, 'rr': 12.0}
        res_rr = conf.score_candidate(c_far, z, {'side': 1, 'state': 'TREND', 'h1_side': 1, 'h1_er': 0.5}, {'ST_M15_CONTROL'}, set(), ev)
        self.assertFalse(res_rr['eligible'])
        self.assertEqual(res_rr['reason'], 'V170_RR_OUT_OF_SWEET_SPOT')

    def test_proven_loser_route_blocked(self):
        c = candidate(side=1, dist=1.5, rr=2.5)
        z = p.size(c, {})
        htf = {'side': 1, 'state': 'TREND', 'h1_side': 1, 'h1_er': 0.6}
        ev = {'n': 10, 'avg_r': -0.60, 'wr': 0.10, 'proven_loser': True}
        res = conf.score_candidate(c, z, htf, {'SMC_ORDER_BLOCK'}, set(), ev)
        self.assertFalse(res['eligible'])
        self.assertEqual(res['reason'], 'V170_PROVEN_LOSER_ROUTE')

    def test_live_admission_on_empty_book_when_enabled(self):
        b, m, m15, h = fixture()
        b['funding_events'] = []
        raw = select(b, m, m15, h, 'ST_M15_CONTROL')
        e = raw['entry']
        raw.update(stop=e - 1.5, tp=e + 3.75, risk=1.5, rr=2.5, net_rr=2.3)
        with patch.dict(os.environ, {'BZU_V170_CONFLUENCE': 'true'}),              patch.object(st, 'select', return_value=raw),              patch.object(st, 'context', return_value={'side': 1, 'state': 'TREND', 'h1_side': 1, 'h1_er': 0.6}):
            book = {}
            r = p.update(sc, book, state_fixture(b, T), {b['symbol']: b})
            self.assertEqual(r['open_count'], 1)
            self.assertEqual(r['potential_policy'], 'V170_UNIFIED_CONFLUENCE_PAPER')
            a = p.positions(book)[0]
            self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'], 7.0)
            self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'], 5.0)


if __name__ == '__main__':
    unittest.main()
