"""Tests for V172 1R->BE reversal+exhaustion filter, LIVE gate, priority, and telemetry."""
import copy
import os
import unittest
from unittest.mock import patch

import mexc_lifecycle as life
import mexc_local_exit_v172 as local_exit
import mexc_multi_scanner as sc
import mexc_position_v1715 as p
import mexc_runner_v1713 as r
from test_mexc_hybrid_v15 import item, packed
from test_mexc_position_v1715 import START, market, position, tf
from test_mexc_runner_v1713 import NOW, bar


def eligible_pos(side=1, **extra):
    x = position(side)
    x.update(
        alpha_profile='V168_PROFIT_5_7',
        v1713_policy=r.POLICY,
        v1715_policy=p.POLICY,
        alpha_limit_strict=True,
        v167_route='SMC_ACCUMULATION',
        label='ORDI (ORDI)',
        cluster_ua='КРИПТА',
        side_ua='LONG ↑' if side == 1 else 'SHORT ↓',
        setup='SMC_ORDER_BLOCK',
        order_type='LIMIT',
        fee_rate=0.0002,
        slippage_rate=0.0001,
        spread_cost_rate=0.0004,
        peak_r=1.15,
    )
    x['sizing'].update(risk_usd=2.0, v168_funding_reserve_rate=0.0006)
    x.update(extra)
    return x


class LocalExit1RBE(unittest.TestCase):
    def setUp(self):
        env = patch.dict(
            os.environ,
            {
                'BZU_V1713_RETENTION': 'true',
                'BZU_V1715_POSITION_INTELLIGENCE': 'true',
                'BZU_V172_LOCAL_EXIT_MODE': 'SHADOW',
                'BZU_V172_1R_BE_LIVE': 'true',
            },
        )
        env.start()
        self.addCleanup(env.stop)

    def test_iterative_net_be_stop_covers_costs_and_margin_r(self):
        for side in (1, -1):
            x = eligible_pos(side, funding_r=0.08)
            stop, target_net_r = local_exit.compute_1r_net_be_stop(x, 0.01)
            self.assertIsNotNone(stop)
            self.assertGreater(side * (stop - x['entry']), 0)
            net_unit = r.net_per_unit(x, stop)
            self.assertGreater(net_unit, 0)
            self.assertGreaterEqual(net_unit / x['risk'], local_exit.FALLBACK_MARGIN_R - 1e-9)
            self.assertGreaterEqual(target_net_r, local_exit.FALLBACK_MARGIN_R)

    def test_requires_peak_1r_and_rejects_weakening_or_single_confirmation(self):
        # 1) peak_r < 1.0 never triggers even with M5+HTF reversal
        x = eligible_pos(1, peak_r=0.95)
        q = market('flat', 1)
        q.update(price=100.35, bid=100.35, ask=100.35)
        with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', return_value=None):
            d = p.assess(x, r.Context(q, NOW), q['price'], x['stop'], x['peak_r'], NOW, NOW, 0.01)
        self.assertNotEqual(d['reason'], local_exit.FALLBACK_REASON)
        self.assertIsNone(d['early_stop'])

        # 2) Broad WEAKENING (d5=0, d15=0, impulse=WEAKENING) even with stalled=True does not trigger
        x2 = eligible_pos(1, peak_r=1.2)
        p.seed(x2, START, at_admission=True)
        x2['v1715_decision'] = {'last_progress_ts': START, 'last_progress_r': 1.2, 'observed_peak_r': 1.2}
        q2 = market('flat', 1)
        q2.update(price=100.40, bid=100.40, ask=100.40)
        with patch.object(p, 'direction', side_effect=[0, 0, 0]), patch.object(p, 'defended', return_value=None), patch.object(r.Context, 'impulse', return_value=('WEAKENING', 100.1, 0.05)):
            d2 = p.assess(x2, r.Context(q2, NOW), q2['price'], x2['stop'], x2['peak_r'], NOW, NOW, 0.01)
        self.assertNotEqual(d2['reason'], local_exit.FALLBACK_REASON)
        self.assertIsNone(d2['early_stop'])

        # 3) Single confirmation (M5_REVERSAL alone with d15=0, dh=0, not stalled) does not trigger
        x3 = eligible_pos(1, peak_r=1.2)
        q3 = market('flat', 1)
        q3.update(price=100.40, bid=100.40, ask=100.40)
        with patch.object(p, 'direction', side_effect=[-1, 0, 0]), patch.object(p, 'defended', return_value=None):
            d3 = p.assess(x3, r.Context(q3, NOW), q3['price'], x3['stop'], x3['peak_r'], NOW, NOW, 0.01)
        self.assertNotEqual(d3['reason'], local_exit.FALLBACK_REASON)
        self.assertIsNone(d3['early_stop'])

        # 4) Normal pullback (d5=-1, d15=1) never triggers
        x4 = eligible_pos(1, peak_r=1.2)
        q4 = market('pullback', 1)
        d4 = p.assess(x4, r.Context(q4, NOW), q4['price'], x4['stop'], x4['peak_r'], NOW, NOW, 0.01)
        self.assertEqual(d4['reason'], 'NORMAL_PULLBACK')
        self.assertIsNone(d4['early_stop'])

    def test_triggers_on_1r_peak_plus_two_independent_confirmations_long_short(self):
        for side in (1, -1):
            x = eligible_pos(side, peak_r=1.25)
            q = market('flat', side)
            price = 100.0 + side * 0.45
            q.update(price=price, bid=price, ask=price)
            with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', return_value=None):
                d = p.assess(x, r.Context(q, NOW), price, x['stop'], x['peak_r'], NOW, NOW, 0.01)
            self.assertEqual(d['state'], 'PROTECT')
            self.assertEqual(d['reason'], local_exit.FALLBACK_REASON)
            self.assertEqual(d['be_trigger_reasons'], ['M5_REVERSAL', 'HTF_ADVERSE'])
            self.assertGreaterEqual(d['be_target_net_r'], local_exit.FALLBACK_MARGIN_R)
            self.assertGreater(r.net_per_unit(x, d['early_stop']), 0)
            self.assertGreater(side * (price - d['early_stop']), 0.02)

    def test_live_gate_isolates_fallback_from_experimental_local_exit_rules(self):
        # In SHADOW + BZU_V172_1R_BE_LIVE=true, LOCAL_REVERSAL_CONFIRMED and
        # LOCAL_STRUCTURAL_LOCK must NOT fire in LIVE (ADAPTIVE) mode, while
        # V172_1R_REVERSAL_NET_BE DOES fire.
        x = eligible_pos(1, peak_r=1.30)
        q = market('flat', 1)
        price = 100.60
        q.update(price=price, bid=price, ask=price)
        fake_p5 = {'price': 100.35, 'known_ts': NOW - 900000, 'bar_ts': NOW - 1800000, 'step': p.M5}

        # Case A: EARLY_STRUCTURAL_LOCK disabled (defended returns None for M15 and M5 in assess,
        # but M5 defended would return fake_p5 for LOCAL_STRUCTURAL_LOCK if it were enabled)
        with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', side_effect=[None, None, fake_p5]):
            d = p.assess(x, r.Context(q, NOW), price, x['stop'], x['peak_r'], NOW, NOW, 0.01)
        self.assertEqual(d['reason'], local_exit.FALLBACK_REASON)

        # Case B: When BZU_V172_1R_BE_LIVE=false in SHADOW, fallback must NOT fire in LIVE
        with patch.dict(os.environ, {'BZU_V172_1R_BE_LIVE': 'false'}):
            with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', return_value=None):
                d_off = p.assess(x, r.Context(q, NOW), price, x['stop'], x['peak_r'], NOW, NOW, 0.01)
        self.assertNotEqual(d_off['reason'], local_exit.FALLBACK_REASON)
        self.assertIsNone(d_off['early_stop'])

    def test_early_and_local_structural_lock_priority_preserved(self):
        # 1) EARLY_STRUCTURAL_LOCK found a pivot -> fallback must NOT overwrite it
        x = eligible_pos(1, peak_r=1.30)
        q = market('flat', 1)
        q.update(price=100.60, bid=100.60, ask=100.60)
        early_p5 = {'price': 100.35, 'known_ts': NOW - 900000, 'bar_ts': NOW - 1800000, 'step': p.M5}
        with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', side_effect=[None, early_p5, None]):
            d = p.assess(x, r.Context(q, NOW), q['price'], x['stop'], x['peak_r'], NOW, NOW, 0.01)
        self.assertEqual(d['reason'], 'EARLY_STRUCTURAL_LOCK')
        self.assertGreater(d['early_stop'], 100.20)

        # 2) In PAPER mode, LOCAL_STRUCTURAL_LOCK wins if it finds a pivot when EARLY didn't
        with patch.dict(os.environ, {'BZU_V172_LOCAL_EXIT_MODE': 'PAPER'}):
            x2 = eligible_pos(1, peak_r=1.30)
            q2 = market('flat', 1)
            q2['candles_5m'] = tf([100.5, 100.6, 100.7, 100.8, 100.7, 100.6, 100.55, 100.52], p.M5, 1, NOW)
            q2['candles_15m'] = tf([100.45, 100.5, 100.6, 100.7, 100.65, 100.6, 100.55, 100.52], p.M15, 1, NOW)
            q2.update(price=100.60, bid=100.60, ask=100.60)
            local_p5 = {'price': 100.35, 'known_ts': NOW - 900000, 'bar_ts': NOW - 1800000, 'step': p.M5}
            with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', side_effect=[None, None, local_p5]):
                d2 = p.assess(x2, r.Context(q2, NOW), q2['price'], x2['stop'], x2['peak_r'], NOW, NOW, 0.01)
        self.assertEqual(d2['reason'], 'LOCAL_STRUCTURAL_LOCK')

    def test_adaptive_protect_priority_and_full_telemetry_logging(self):
        # Step 1: Price advances above 1R, then reverses on M5+M15 -> LIVE 1R->BE moves stop
        x = eligible_pos(1, peak_r=0.95, processed_until_ts=NOW - 120000)
        q1 = market('flat', 1, now=NOW)
        q1['candles_1m'] = [
            bar(-2, 100.9, 101.20, 100.85, 101.00, 1),
            bar(-1, 101.0, 101.05, 100.40, 100.45, 1),
        ]
        q1.update(price=100.45, bid=100.45, ask=100.45)
        with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', return_value=None):
            res = life.advance(x, q1, NOW, round_price=sc.round_price)
        self.assertIsNone(res)
        self.assertEqual(x['trail_reason'], local_exit.FALLBACK_REASON)
        self.assertEqual(x['be_trigger_reasons'], ['M5_REVERSAL', 'HTF_ADVERSE'])
        self.assertGreaterEqual(x['be_target_net_r'], local_exit.FALLBACK_MARGIN_R)
        be_stop = x['stop']
        self.assertGreater(r.net_per_unit(x, be_stop), 0)

        # Step 2: Next candle hits the BE stop -> _advance_single_slot logs telemetry in history
        q2 = copy.deepcopy(q1)
        q2['candles_1m'].append(bar(0, 100.40, 100.42, be_stop - 0.02, be_stop - 0.01, 1))
        q2.update(price=be_stop - 0.01, bid=be_stop - 0.01, ask=be_stop - 0.01, quote_ts=NOW + 60000)
        q2['symbol'] = 'ORDI_USDT'
        q2['tick'] = 0.01
        book = {'_v167_slots': ['v168_ordi_usdt'], 'v168_ordi_usdt_active': x}
        sc._advance_single_slot('v168_ordi_usdt', 'CRYPTO', {'instruments': [q2]}, book, now_ms=NOW + 60000, advance_only=True)
        self.assertIsNone(book['v168_ordi_usdt_active'])
        h = book['v168_ordi_usdt_history'][-1]
        self.assertAlmostEqual(h['peak_r'], 1.20, places=2)
        self.assertEqual(h['be_trigger_reasons'], ['M5_REVERSAL', 'HTF_ADVERSE'])
        self.assertEqual(h['be_target_net_r'], x['be_target_net_r'])
        self.assertEqual(h['close_r'], h['net_r'])
        self.assertGreater(h['close_r'], 0)

        # Step 3: adaptive_protect priority check: if adaptive_protect already moved stop
        # higher than BE candidate, be_trigger_reasons must NOT be recorded
        x_tp = eligible_pos(1, peak_r=3.0, stop=99.0, processed_until_ts=NOW - 120000)
        q3 = market('flat', 1, now=NOW)
        q3['candles_1m'] = [
            bar(-2, 102.5, 103.0, 102.0, 102.8, 1),
            bar(-1, 102.8, 102.9, 102.7, 102.8, 1),
        ]
        q3.update(price=102.8, bid=102.8, ask=102.8)
        with patch.object(p, 'direction', side_effect=[-1, -1, 0]), patch.object(p, 'defended', return_value=None):
            self.assertIsNone(life.advance(x_tp, q3, NOW, round_price=sc.round_price))
        self.assertGreater(x_tp['stop'], 101.0)
        self.assertIsNone(x_tp.get('be_trigger_reasons'))

    def test_structure_break_and_no_followthrough_confirmations_and_shadow_telemetry(self):
        # 1) M5_REVERSAL + STRUCTURE_BREAK (saved M5 pivot broken)
        x = eligible_pos(1, peak_r=1.15)
        x[local_exit.KEY] = {'pivot': {'price': 100.35, 'known_ts': NOW - 900000, 'bar_ts': NOW - 1800000, 'registered_ts': NOW - 900000}}
        q = market('flat', 1)
        q.update(price=100.40, bid=100.40, ask=100.40)
        with patch.object(p, 'direction', side_effect=[-1, 0, 0]), patch.object(p, 'defended', return_value=None), patch.object(p, 'broken', return_value=True):
            d = p.assess(x, r.Context(q, NOW), q['price'], x['stop'], x['peak_r'], NOW, NOW, 0.01)
        self.assertEqual(d['reason'], local_exit.FALLBACK_REASON)
        self.assertEqual(d['be_trigger_reasons'], ['M5_REVERSAL', 'STRUCTURE_BREAK'])

        # 2) M5_REVERSAL + NO_FOLLOWTHROUGH_DATA (stalled)
        x2 = eligible_pos(1, peak_r=1.15)
        p.seed(x2, START, at_admission=True)
        x2['v1715_decision'] = {'last_progress_ts': START, 'last_progress_r': 1.15, 'observed_peak_r': 1.15}
        q2 = market('flat', 1)
        q2.update(price=100.40, bid=100.40, ask=100.40)
        with patch.object(p, 'direction', side_effect=[-1, 0, 0]), patch.object(p, 'defended', return_value=None):
            d2 = p.assess(x2, r.Context(q2, NOW), q2['price'], x2['stop'], x2['peak_r'], NOW, NOW, 0.01)
        self.assertEqual(d2['reason'], local_exit.FALLBACK_REASON)
        self.assertEqual(d2['be_trigger_reasons'], ['M5_REVERSAL', 'NO_FOLLOWTHROUGH_DATA'])

        # 3) Paired exit comparison (v1715_exit_comparison) telemetry
        x3 = eligible_pos(1, peak_r=1.20, processed_until_ts=NOW - 120000)
        b = {}
        p.register(b, x3, NOW - 120000)
        q3 = market('flat', 1, now=NOW)
        q3['candles_1m'] = [
            bar(-2, 100.9, 101.25, 100.85, 101.00, 1),
            bar(-1, 101.0, 101.05, 100.40, 100.45, 1),
        ]
        q3.update(price=100.45, bid=100.45, ask=100.45)
        with patch.object(p, 'direction', side_effect=lambda xs, s, n=8: -1 if len(xs) >= 2 and (xs[-1].ts - xs[-2].ts) in (p.M5, p.M15) else 0), patch.object(p, 'defended', return_value=None):
            p.compare_advance(sc, b, {'ORDI_USDT': (q3,)}, NOW)
        pair = next(iter(b[p.COMPARE]['active'].values()))
        adaptive_track = pair['tracks']['ADAPTIVE']
        be_stop = adaptive_track['stop']
        q4 = copy.deepcopy(q3)
        q4['candles_1m'].append(bar(0, 100.40, 100.42, be_stop - 0.02, be_stop - 0.01, 1))
        q4.update(price=be_stop - 0.01, bid=be_stop - 0.01, ask=be_stop - 0.01, quote_ts=NOW + 60000)
        p.compare_advance(sc, b, {'ORDI_USDT': (q4,)}, NOW + 60000)
        pair = next(iter(b[p.COMPARE]['active'].values()))
        out = pair['outcomes']['ADAPTIVE']
        self.assertGreaterEqual(out['peak_r'], 1.20)
        self.assertEqual(out['be_trigger_reasons'], ['M5_REVERSAL', 'HTF_ADVERSE'])
        self.assertGreaterEqual(out['be_target_net_r'], local_exit.FALLBACK_MARGIN_R)
        self.assertEqual(out['close_r'], out['net_r'])


if __name__ == '__main__':
    unittest.main()
