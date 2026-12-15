import unittest
from types import SimpleNamespace
import mexc_btc_impulse_v175 as v175

STEP = 900000

def make_bars(closes, step=STEP, base_ts=1797200000000):
    bars = []
    for i, c in enumerate(closes):
        o = closes[i-1] if i > 0 else c
        hi = max(o, c) * 1.001
        lo = min(o, c) * 0.999
        bars.append(SimpleNamespace(ts=base_ts + i*step, open=o, high=hi, low=lo, close=c, volume=100.0))
    return bars

class TestBTCImpulsePressure(unittest.TestCase):
    def test_calm_allows_all(self):
        b15 = make_bars([50000.0]*20)
        b1 = make_bars([50000.0]*20, step=3600000)
        macro = {'price': 50050.0, 'vwap': 50000.0, 'side': 0, 'bias_15m': 0, 'state': 'NEUTRAL'}
        p = v175.evaluate_pressure(macro, b15, b1)
        self.assertEqual(p['level'], 0)
        macro['pressure'] = p
        pool = [{'symbol': 'LTC_USDT', 'side': 1, 'order_type': 'MARKET', 'v167_route': 'SMC_ORDER_BLOCK'}]
        kept, rep = v175.filter_pool(pool, macro, {}, 1797220000000)
        self.assertEqual(len(kept), 1)
        self.assertEqual(rep, {})

    def test_tier1_blocks_counter_market_allows_limit(self):
        b15 = make_bars([50000.0]*16 + [49900.0, 49800.0, 49650.0, 49400.0])
        b1 = make_bars([50000.0]*20, step=3600000)
        macro = {'price': 49400.0, 'vwap': 49900.0, 'side': -1, 'bias_15m': -1, 'state': 'BEARISH'}
        p = v175.evaluate_pressure(macro, b15, b1)
        self.assertEqual(p['level'], 1)
        self.assertEqual(p['label_ua'], 'Рівень 1 — Помірний тиск')
        macro['pressure'] = p
        pool = [
            {'symbol': 'NEAR_USDT', 'side': 1, 'order_type': 'MARKET', 'v167_route': 'SMC_FVG'},
            {'symbol': 'NEAR_USDT', 'side': 1, 'order_type': 'LIMIT', 'v167_route': 'SMC_FVG'},
            {'symbol': 'SOL_USDT', 'side': -1, 'order_type': 'MARKET', 'v167_route': 'MEMORY_RETEST'},
        ]
        kept, rep = v175.filter_pool(pool, macro, {}, 1797220000000)
        self.assertEqual([c['order_type'] for c in kept], ['LIMIT', 'MARKET'])
        self.assertEqual([c['side'] for c in kept], [1, -1])
        self.assertEqual(rep['NEAR_USDT'][0]['why'], v175.TIER1_VETO)

    def test_tier2_shock_blocks_both_market_and_limit_counter(self):
        b15 = make_bars([50000.0]*19 + [49400.0]) # -1.2% in 15m
        b1 = make_bars([50000.0]*20, step=3600000)
        macro = {'price': 49400.0, 'vwap': 50000.0, 'side': -1, 'bias_15m': -1, 'state': 'BEARISH'}
        p = v175.evaluate_pressure(macro, b15, b1)
        self.assertEqual(p['level'], 2)
        self.assertEqual(p['label_ua'], 'Рівень 2 — Сильний шок')
        macro['pressure'] = p
        pool = [
            {'symbol': 'LTC_USDT', 'side': 1, 'order_type': 'MARKET', 'v167_route': 'SMC_ORDER_BLOCK'},
            {'symbol': 'LTC_USDT', 'side': 1, 'order_type': 'LIMIT', 'v167_route': 'SMC_ORDER_BLOCK'},
            {'symbol': 'SOL_USDT', 'side': -1, 'order_type': 'MARKET', 'v167_route': 'MEMORY_RETEST'},
        ]
        kept, rep = v175.filter_pool(pool, macro, {}, 1797220000000)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]['symbol'], 'SOL_USDT')

    def test_rebound_releases_tier2_immediately(self):
        # 4h drop -3.0%, but last 15m bounced +0.5%
        b15 = make_bars([50000.0]*4 + [49600.0]*8 + [49000.0]*6 + [48250.0, 48500.0])
        b1 = make_bars([50000.0]*16 + [49500.0, 49000.0, 48500.0, 48500.0], step=3600000)
        macro = {'price': 48500.0, 'vwap': 49500.0, 'side': -1, 'bias_15m': -1, 'state': 'BEARISH'}
        p = v175.evaluate_pressure(macro, b15, b1)
        self.assertTrue(p['hard_veto_released'])
        self.assertEqual(p['status'], 'NORMALIZED')
        self.assertEqual(p['label_ua'], 'рух нормалізовано - знято жорстке вето BTC')
        self.assertTrue(p['allow_counter_limit'])


    def test_hysteresis_prevents_2min_flicker(self):
        b15 = make_bars([50000.0]*19 + [50405.0]) # +0.81%
        b1 = make_bars([50000.0]*20, step=3600000)
        book = {}
        t0 = 1797220000000
        m1 = {'price': 50405.0, 'vwap': 51600.0, 'side': 1, 'bias_15m': 1, 'state': 'NEUTRAL'}
        m1['pressure'] = v175.evaluate_pressure(m1, b15, b1, now=t0)
        s1 = v175.summary(book, m1, t0)
        self.assertEqual(s1['level'], 2)
        # 2 minutes later: price dips slightly so 15m = +0.74% (still inside hysteresis > 0.45%)
        m2 = {'price': 50370.0, 'vwap': 51600.0, 'side': 1, 'bias_15m': 1, 'state': 'NEUTRAL'}
        m2['pressure'] = v175.evaluate_pressure(m2, b15, b1, now=t0 + 120000)
        s2 = v175.summary(book, m2, t0 + 120000)
        self.assertEqual(s2['level'], 2)
        self.assertEqual(s2['status'], 'SHOCK')

if __name__ == '__main__':
    unittest.main()
