"""v17.6 signal freshness, LIMIT lifetime and order-flow entry gate (PAPER only)."""
import copy, json, os, unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_signal_gate_v176 as g
import mexc_supertrend_v166 as st
from test_mexc_supertrend_v166 import fixture, T, select
from test_mexc_regime_v164 import state_fixture
from test_mexc_profit_v168 import candidate, hist

MIN = 60000
ENV_KEYS = [k for k in os.environ if k.startswith('BZU_V176_')]


def snap(side=1, dq=0., dc=0., ti=0., tc=20, now=T, bid=99.99, ask=100.01):
    """Fresh public snapshot; imbalances are given side-adjusted (negative = against)."""
    return dict(depth_ts=now - 1000, depth_received_ts=now - 500, best_bid=bid, best_ask=ask,
                depth_count_imbalance=side * dc, depth_qty_imbalance=side * dq,
                trade_received_ts=now - 500, trade_ts=now - 2000, trade_count=tc, trade_window_ms=20000,
                trade_imbalance=side * ti)


def cand(side=1, order='MARKET', **kw):
    return {'symbol': 'LINK_USDT', 'side': side, 'order_type': order, 'signal_known_ts': T - 2 * MIN,
            'signal_event_key': 'E1', 'signal_id': 'S1', 'v167_route': 'ST_M15_CONTROL', **kw}


class Defaults(unittest.TestCase):
    def test_default_settings(self):
        with patch.dict(os.environ, {}, clear=False):
            for k in ENV_KEYS:
                os.environ.pop(k, None)
            s = g.settings()
        self.assertEqual((s['max_signal_age_min'], s['limit_ttl_min'], s['limit_ttl_max']), (10, 10, 15))
        self.assertFalse(s['flow_required'])
        self.assertTrue(g.enabled() and g.freshness_enabled() and g.ttl_enabled() and g.flow_enabled())

    def test_bad_environment_falls_back_to_defaults(self):
        with patch.dict(os.environ, {'BZU_V176_MAX_SIGNAL_AGE_MIN': 'abc', 'BZU_V176_LIMIT_TTL_MIN': '20',
                                     'BZU_V176_LIMIT_TTL_MAX': '12', 'BZU_V176_TRADE_ADVERSE': 'nan'}):
            s = g.settings()
        self.assertEqual((s['max_signal_age_min'], s['limit_ttl_min'], s['limit_ttl_max'], s['trade_adverse']), (10, 10, 15, .7))

    def test_master_switch_off_changes_nothing(self):
        pool = [cand(), cand(signal_known_ts=None)]
        with patch.dict(os.environ, {'BZU_V176_GATE': 'false'}):
            kept, report = g.filter_pool(pool, {}, {}, T)
            self.assertEqual(kept, pool)
            self.assertEqual(report, {})
            c = cand(order='LIMIT', limit_ttl_min=45)
            self.assertIs(g.apply_ttl(c), c)
            a = {'phase': 'PENDING_LIMIT', 'opened_ts': None, 'placed_ts': T, 'expires_ts': T + 45 * MIN}
            self.assertEqual(g.cap_pending_expiry([a], T), 0)
            self.assertEqual(a['expires_ts'], T + 45 * MIN)


class Freshness(unittest.TestCase):
    def test_age_boundaries(self):
        for age_min, ok in ((0, True), (9.99, True), (10, True), (10.01, False), (60, False)):
            with self.subTest(age=age_min):
                r = g.freshness(cand(signal_known_ts=T - int(age_min * MIN)), T)
                self.assertEqual(r['ok'], ok)
                if not ok:
                    self.assertEqual(r['reason'], 'V176_SIGNAL_STALE')

    def test_unknown_or_future_age_is_refused_not_guessed(self):
        for bad in (None, 0, -5, 'x', True, float('nan')):
            with self.subTest(bad=bad):
                self.assertEqual(g.freshness(cand(signal_known_ts=bad), T)['reason'], 'V176_SIGNAL_AGE_UNKNOWN')
        c = cand()
        c.pop('signal_known_ts')
        self.assertEqual(g.freshness(c, T)['reason'], 'V176_SIGNAL_AGE_UNKNOWN')
        self.assertEqual(g.freshness(cand(signal_known_ts=T + MIN), T)['reason'], 'V176_SIGNAL_FROM_FUTURE')
        self.assertTrue(g.freshness(cand(signal_known_ts=T + 2000), T)['ok'])

    def test_age_limit_is_configurable(self):
        with patch.dict(os.environ, {'BZU_V176_MAX_SIGNAL_AGE_MIN': '3'}):
            self.assertFalse(g.freshness(cand(signal_known_ts=T - 4 * MIN), T)['ok'])
            self.assertTrue(g.freshness(cand(signal_known_ts=T - 2 * MIN), T)['ok'])


class LimitLifetime(unittest.TestCase):
    def test_clamp_band(self):
        for original, expected in ((6, 10), (8, 10), (None, 10), (10, 10), (12, 12), (15, 15), (45, 15), (0, 10), ('bad', 10)):
            with self.subTest(original=original):
                c = cand(order='LIMIT', limit_ttl_min=original)
                before = copy.deepcopy(c)
                out = g.apply_ttl(c)
                self.assertEqual(out['limit_ttl_min'], expected)
                self.assertEqual(c, before, 'input must not be mutated')
                self.assertIsInstance(out['limit_ttl_min'], int)

    def test_market_orders_and_in_band_values_are_untouched(self):
        m = cand(order='MARKET', limit_ttl_min=45)
        self.assertIs(g.apply_ttl(m), m)
        l = cand(order='LIMIT', limit_ttl_min=12)
        self.assertIs(g.apply_ttl(l), l)

    def test_existing_pending_is_only_shortened(self):
        long_ = {'phase': 'PENDING_LIMIT', 'opened_ts': None, 'placed_ts': T, 'expires_ts': T + 45 * MIN}
        short = {'phase': 'PENDING_LIMIT', 'opened_ts': None, 'placed_ts': T, 'expires_ts': T + 6 * MIN}
        filled = {'phase': 'OPEN', 'opened_ts': T, 'placed_ts': T, 'expires_ts': T + 45 * MIN}
        odd = {'phase': 'PENDING_LIMIT', 'opened_ts': None, 'placed_ts': None, 'expires_ts': T + 45 * MIN}
        self.assertEqual(g.cap_pending_expiry([long_, short, filled, odd], T), 1)
        self.assertEqual(long_['expires_ts'], T + 15 * MIN)
        self.assertEqual(long_['v176_expiry_capped_from'], T + 45 * MIN)
        self.assertEqual(short['expires_ts'], T + 6 * MIN)
        self.assertEqual(filled['expires_ts'], T + 45 * MIN)
        self.assertEqual(odd['expires_ts'], T + 45 * MIN)
        self.assertEqual(g.cap_pending_expiry([long_], T), 0, 'idempotent')

    def test_capped_order_really_expires_at_cap_and_earlier_fill_is_kept(self):
        def bars(first, last, low):
            return [{'t': (T + i * MIN) // 1000, 'o': 101., 'h': 102., 'l': low, 'c': 101.5, 'v': 1} for i in range(first, last)]

        def order():
            return {'phase': 'PENDING_LIMIT', 'side': 1, 'entry': 100., 'stop': 98.5, 'tp': 103.75, 'risk': 1.5, 'tick': .01,
                    'placed_ts': T, 'processed_until_ts': T, 'expires_ts': T + 45 * MIN, 'opened_ts': None, 'quality': 'OBSERVED_M1',
                    'fee_rate': .0002, 'slippage_rate': .0001, 'alpha_limit_strict': True, 'sizing': {'position_usdt': 500.}}

        def item(now):
            return {'candles_1m': bars(0, (now - T) // MIN, 101.), 'bid': 101., 'ask': 101.02, 'price': 101., 'quote_ts': now,
                    'quote_valid': True, 'analysis_fresh': True, 'tick': .01}

        now = T + 16 * MIN
        uncapped = order()
        self.assertIsNone(sc.advance(uncapped, item(now), now, round_price=sc.round_price, legacy_cursor=T))
        capped = order()
        g.cap_pending_expiry([capped], now)
        res = sc.advance(capped, item(now), now, round_price=sc.round_price, legacy_cursor=T)
        self.assertEqual(res['reason'], 'LIMIT_EXPIRED')
        self.assertEqual(res['closed_ts'], T + 15 * MIN)
        # A touch at minute 5 happened before the cap: the fill must survive.
        touched = order()
        g.cap_pending_expiry([touched], now)
        it = item(now)
        it['candles_1m'][5]['l'] = 99.5
        res = sc.advance(touched, it, now, round_price=sc.round_price, legacy_cursor=T)
        self.assertTrue(res is None or res['reason'] != 'LIMIT_EXPIRED')
        self.assertIsNotNone(touched.get('opened_ts'))


class FlowCheck(unittest.TestCase):
    def check(self, c, s, book=None, **env):
        with patch.dict(os.environ, env):
            return g.flow_check(c, s, book if book is not None else {})

    def test_neutral_and_supportive_flow_passes_both_sides(self):
        for side in (1, -1):
            for dq, dc, ti in ((0, 0, 0), (.5, .6, .9), (-.1, -.2, -.3)):
                with self.subTest(side=side, v=(dq, dc, ti)):
                    r = self.check(cand(side), snap(side, dq, dc, ti))
                    self.assertTrue(r['ok'], r)

    def test_adverse_flow_is_mirrored_for_long_and_short(self):
        cases = (('V176_DEPTH_QTY_AGAINST', dict(dq=-.31)), ('V176_DEPTH_COUNT_AGAINST', dict(dc=-.41)),
                 ('V176_TRADE_FLOW_AGAINST', dict(ti=-.71, tc=10)))
        for side in (1, -1):
            for reason, kw in cases:
                with self.subTest(side=side, reason=reason):
                    r = self.check(cand(side), snap(side, **kw))
                    self.assertFalse(r['ok'])
                    self.assertEqual(r['reason'], reason)
        # the SAME raw book is fine for the opposite side
        raw = snap(1, dq=-.5)
        self.assertFalse(self.check(cand(1), raw)['ok'])
        self.assertTrue(self.check(cand(-1), raw)['ok'])

    def test_thresholds_are_inclusive_and_configurable(self):
        self.assertFalse(self.check(cand(), snap(dq=-.30))['ok'])
        self.assertTrue(self.check(cand(), snap(dq=-.29))['ok'])
        self.assertTrue(self.check(cand(), snap(dq=-.5), BZU_V176_DEPTH_QTY_ADVERSE='0.6')['ok'])

    def test_thin_trade_window_is_ignored(self):
        self.assertTrue(self.check(cand(), snap(ti=-1., tc=7))['ok'])
        self.assertFalse(self.check(cand(), snap(ti=-1., tc=8))['ok'])

    def test_spread_absolute_and_relative(self):
        wide = snap(bid=99.80, ask=100.20)  # 40 bps
        self.assertEqual(self.check(cand(), wide)['reason'], 'V176_SPREAD_WIDE')
        book = {g.KEY: {'spread_bps': {'LINK_USDT': [2.0] * 30}}}
        self.assertEqual(self.check(cand(), snap(bid=99.97, ask=100.03), book)['reason'], 'V176_SPREAD_WIDENED')  # 6 bps vs 2 bps norm
        self.assertTrue(self.check(cand(), snap(bid=99.98, ask=100.02), book)['ok'])  # 4 bps = 2.0x, not above
        young = {g.KEY: {'spread_bps': {'LINK_USDT': [2.0] * 5}}}
        self.assertTrue(self.check(cand(), snap(bid=99.97, ask=100.03), young)['ok'], 'no relative test before enough samples')

    def test_missing_flow_is_fail_open_unless_required(self):
        c = cand(bid=99.99, ask=100.01)
        r = self.check(c, {})
        self.assertTrue(r['ok'])
        self.assertEqual(r['status'], 'FLOW_UNAVAILABLE')
        r = self.check(c, {}, BZU_V176_FLOW_REQUIRED='true')
        self.assertEqual(r['reason'], 'V176_FLOW_UNAVAILABLE')

    def test_garbage_values_are_not_evidence(self):
        bad = snap()
        bad.update(depth_qty_imbalance=float('nan'), depth_count_imbalance=5., trade_imbalance='x')
        r = self.check(cand(), bad)
        self.assertTrue(r['ok'])
        self.assertIsNone(r['dq'])
        self.assertIsNone(r['dc'])
        self.assertEqual(self.check({**cand(), 'side': 0}, snap())['reason'], 'V176_SIDE_UNKNOWN')

    def test_baseline_is_bounded_idempotent_and_finite(self):
        book = {}
        for i in range(200):
            g.observe(book, {'LINK_USDT': snap(bid=99.99, ask=100.01 + i * 1e-4)}, T + i)
        g.observe(book, {'LINK_USDT': snap()}, T + 199)  # same timestamp: ignored
        rows = book[g.KEY]['spread_bps']['LINK_USDT']
        self.assertEqual(len(rows), g.BASELINE_N)
        json.dumps(book, allow_nan=False)
        g.observe(book, {'LINK_USDT': {}, 'SOL_USDT': None}, T + 500)
        self.assertNotIn('SOL_USDT', book[g.KEY]['spread_bps'])


class Pool(unittest.TestCase):
    def test_order_identity_and_stats(self):
        a, b, c = cand(), cand(signal_known_ts=T - 30 * MIN, signal_event_key='E2'), cand(side=-1, signal_event_key='E3')
        pool = [a, b, c]
        book = {}
        kept, report = g.filter_pool(pool, {'LINK_USDT': snap(1, dq=-.5)}, book, T)
        # b is stale (freshness first), c is SHORT so the long-adverse book is supportive for it, a is vetoed by flow
        self.assertEqual([x is c for x in kept], [True])
        self.assertIn('v176_gate', c)
        self.assertNotIn('v176_gate', a)
        reasons = {r['why'] for r in report['LINK_USDT']}
        self.assertEqual(reasons, {'V176_DEPTH_QTY_AGAINST', 'V176_SIGNAL_STALE'})
        stats = book[g.KEY]['stats']
        self.assertEqual((stats['checked'], stats['passed']), (3, 1))
        self.assertEqual(stats['rejected'], {'V176_DEPTH_QTY_AGAINST': 1, 'V176_SIGNAL_STALE': 1})
        json.dumps(book, allow_nan=False)
        json.dumps(g.summary(book), allow_nan=False)

    def test_duplicate_target_variants_count_once(self):
        pool = [cand(tp=1.), cand(tp=2.), cand(tp=3.)]
        book = {}
        g.filter_pool(pool, {'LINK_USDT': snap(dq=-.5)}, book, T)
        self.assertEqual(book[g.KEY]['stats']['rejected'], {'V176_DEPTH_QTY_AGAINST': 1})
        self.assertEqual(len(book[g.KEY]['log']), 1)

    def test_log_is_bounded(self):
        book = {}
        for i in range(400):
            g.filter_pool([cand(signal_event_key='E%d' % i)], {'LINK_USDT': snap(dq=-.5)}, book, T + i)
        self.assertEqual(len(book[g.KEY]['log']), g.LOG_CAP)


class FullUpdate(unittest.TestCase):
    """Real v168.update with a synthetic detector output (same harness as the v168 suite)."""

    def run_update(self, flow=None, known_age_min=0, **overrides):
        b, m, m15, h = fixture()
        b['funding_events'] = []
        raw = select(b, m, m15, h, 'ST_M15_CONTROL')
        e = raw['entry']
        raw.update(stop=e - 1.5, tp=e + 3.75, risk=1.5, rr=2.5, net_rr=2.3, signal_known_ts=T - int(known_age_min * MIN), **overrides)
        book = {p.slot(b['symbol']) + '_history': [hist(candidate(), i) for i in range(3)]}
        with patch.object(st, 'select', return_value=raw):
            r = p.update(sc, book, state_fixture(b, T), {b['symbol']: b}, flow=flow)
        json.dumps(book, allow_nan=False)
        json.dumps(r, allow_nan=False)
        return b, raw, book, r

    def test_fresh_signal_and_neutral_flow_opens(self):
        b, raw, book, r = self.run_update(flow={'LINK_USDT': snap(raw_side(), dq=.1, dc=.1, ti=.2)})
        self.assertEqual(r['open_count'], 1)
        self.assertEqual(r['v176_gate']['stats']['passed'], 1)

    def test_no_flow_at_all_still_opens(self):
        self.assertEqual(self.run_update(flow=None)[3]['open_count'], 1)
        self.assertEqual(self.run_update(flow={})[3]['open_count'], 1)

    def test_adverse_flow_blocks_main_but_shadow_probe_still_learns(self):
        b, raw, book, r = self.run_update(flow={'LINK_USDT': snap(1, dq=-.5, dc=-.5, ti=-.9)})
        self.assertEqual(r['open_count'], 0)
        self.assertGreaterEqual(r['shadow_open'], 1)
        rows = r['v168']['LINK_USDT']['v176_gate']
        self.assertTrue(rows and rows[0]['why'] == 'V176_DEPTH_QTY_AGAINST')
        self.assertEqual(r['v176_gate']['stats']['rejected']['V176_DEPTH_QTY_AGAINST'], 1)

    def test_stale_signal_blocks_main_but_shadow_probe_still_learns(self):
        # Existing detectors already drop old M1/M5 triggers earlier, so a stale signal cannot be
        # produced through the ST fixture. Force the age at the gate to test the wiring itself.
        with patch.object(g, 'signal_age_ms', return_value=11 * MIN):
            b, raw, book, r = self.run_update()
        self.assertEqual(r['open_count'], 0)
        self.assertGreaterEqual(r['shadow_open'], 1)
        self.assertEqual(r['v168']['LINK_USDT']['v176_gate'][0]['why'], 'V176_SIGNAL_STALE')

    def test_disabled_gate_restores_previous_behaviour(self):
        with patch.dict(os.environ, {'BZU_V176_GATE': 'false'}), patch.object(g, 'signal_age_ms', return_value=11 * MIN):
            b, raw, book, r = self.run_update(flow={'LINK_USDT': snap(1, dq=-.9, dc=-.9, ti=-1.)})
        self.assertEqual(r['open_count'], 1)
        self.assertFalse(r['v176_gate']['enabled'])

    def test_stale_flow_snapshot_is_dropped_before_the_gate(self):
        old = snap(1, dq=-.9, dc=-.9, ti=-1., now=T - 120000)
        self.assertEqual(self.run_update(flow={'LINK_USDT': old})[3]['open_count'], 1)

    def test_limit_lifetime_reaches_real_orders(self):
        """A 45 min detector TTL and a 6 min passive variant both land inside 10..15 min."""
        b, m, m15, h = fixture()
        b['funding_events'] = []
        raw = select(b, m, m15, h, 'ST_M15_CONTROL')
        e = round(b['bid'] - .3, 2)
        raw.update(order_type='LIMIT', entry=e, stop=e - 1.5, tp=e + 3.75, risk=1.5, rr=2.5, net_rr=2.3,
                   limit_ttl_min=45, maker_pullback=True, signal_known_ts=T)
        book = {p.slot(b['symbol']) + '_history': [hist(candidate(), i) for i in range(3)]}
        with patch.object(st, 'select', return_value=raw):
            p.update(sc, book, state_fixture(b, T), {b['symbol']: b})
        lives = sorted((a['expires_ts'] - a['placed_ts']) / MIN for a in book['v168_probes'].values() if a['order_type'] == 'LIMIT')
        self.assertTrue(lives)
        self.assertTrue(all(10 <= x <= 15 for x in lives), lives)

    def test_update_applies_the_pending_cap(self):
        calls = []
        real = g.cap_pending_expiry
        with patch.object(g, 'cap_pending_expiry', side_effect=lambda a, n, cfg=None: calls.append((len(a), n)) or real(a, n, cfg)):
            self.run_update()
        self.assertEqual(calls, [(0, T)])


def raw_side():
    b, m, m15, h = fixture()
    return int(select(b, m, m15, h, 'ST_M15_CONTROL')['side'])


if __name__ == '__main__':
    unittest.main()
