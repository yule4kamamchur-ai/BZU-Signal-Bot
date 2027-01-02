"""Offline R16-02 tests including an actual atomic cycle and restart."""
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
import unittest
from unittest.mock import patch

import zenalgo_config as C
from zenalgo import cycle, fresh
from zenalgo_adapter import export
from zenalgo_bridge import capture
from zenalgo_delta import Bar
from zenalgo_engine import analyze, size
from zenalgo_fast import observe, verified
from zenalgo_fixture import Fixture
from zenalgo_vwap import vwap

FLAG = 'MOON_VWAP_FAILSAFE_ENABLED'
PAIR, OTHER = C.SYMBOLS[:2]
START = int(datetime(2027, 2, 1, 1, 1, 5, tzinfo=timezone.utc).timestamp())


class EmptyDay(Fixture):
    all_zero = False

    def bars(self, k, seconds=C.BAR_SECONDS, count=C.HISTORY):
        result = super().bars(k, seconds, count)
        if k == PAIR and seconds == 3600:
            return [replace(b, v=0) if self.all_zero or b.t >= START-3665 else b for b in result]
        return result

    def settlements(self, k, since):
        return [(START-5, .001)]*2


def position(state, symbol, side):
    q = Fixture(START).quotes()[symbol]
    p = size(dict(side=side, sl=100-side*4, tp=100+side*10), q, C.START)
    p.update(symbol=symbol, opened=START-60, checked=START-60, signal={})
    state['positions'][symbol] = p
    return p


def restart(state):
    return json.loads(json.dumps(state, allow_nan=False))


@patch.dict(os.environ, {FLAG:'1', 'MOON_LATE_FUNDING_RECONCILIATION_ENABLED':'1'})
class FailSafe(unittest.TestCase):
    def test_rollover_day_only_and_off(self):
        day = START-3665+86400
        bars = [Bar(day-3600, 10, 11, 9, 10, 1), Bar(day, 11, 12, 10, 11, 0)]
        with patch.dict(os.environ, {FLAG:'0'}):
            with self.assertRaisesRegex(ValueError, 'zero VWAP volume'):
                vwap(bars)
        self.assertEqual(vwap(bars)['anchors'], dict(D=None, W=10, M=10))
        self.assertIsNone(vwap(bars)['vein'])
        for bad in (-1, float('nan'), float('inf')):
            self.assertEqual(vwap([replace(bars[-1], v=bad)])['status'], 'UNKNOWN')
        bars.append(replace(bars[-1], t=day+3600, v=1))
        self.assertEqual(vwap(bars)['anchors']['D'], 11)

    def test_m1_midnight_never_substitutes_previous_h1(self):
        class EmptyMinutes(Fixture):
            def bars(self, k, seconds=C.BAR_SECONDS, count=C.HISTORY):
                result = super().bars(k, seconds, count)
                if k == PAIR and seconds == 60:
                    return [replace(b,v=0) if b.t >= START-3665 else b for b in result]
                return result
        state = cycle(fresh(), EmptyMinutes(START-3600))
        d = state["rows"][PAIR]
        self.assertEqual(d["reason"], "VWAP_UNKNOWN")
        self.assertIsNone(d["vwap"]["anchors"]["D"])
        self.assertNotIn("engine", d)

    def test_cold_warm_zero_restart_recovery(self):
        state = fresh()
        for i in range(2):
            feed = EmptyDay(START+i*120)
            feed.all_zero = True
            state = restart(cycle(state, feed))
            d = state['rows'][PAIR]
            self.assertEqual(d['vwap']['anchors'], dict.fromkeys('DWM'))
            self.assertEqual(d['reason'], 'VWAP_UNKNOWN')
            self.assertNotIn('engine', d)
            self.assertNotIn(PAIR, state['positions'])
            self.assertEqual(d['data_quality']['quality'], 'UNKNOWN')
        d = cycle(state, Fixture(START+3600))['rows'][PAIR]
        self.assertGreater(d['vwap']['anchors']['D'], 0)
        self.assertIn('engine', d)

    def test_other_rows_unchanged_and_off_parity(self):
        with patch.dict(os.environ, {FLAG:'0'}):
            baseline = cycle(fresh(), Fixture(START))
        self.assertEqual(cycle(fresh(), Fixture(START)), baseline)
        # All rows include shared market breadth for PAIR. Freeze the *same*
        # feed for both runs and stub only the failing analysis in the control.
        def control(bars, *args):
            if bars[-1].v == 0:
                bars = bars[:-1]+[replace(bars[-1],v=1)]
            return analyze(bars, *args)
        with patch.dict(os.environ, {FLAG:'0'}), patch('zenalgo.analyze', control):
            control_state = cycle(fresh(), EmptyDay(START))
        degraded = cycle(fresh(), EmptyDay(START))
        for k in C.SYMBOLS[1:]:
            self.assertEqual(degraded['rows'][k], control_state['rows'][k])
        self.assertLessEqual(degraded['health']['requests'], baseline['health']['requests'])

    def test_two_positions_lock_funding_and_fast_exit_after_restart(self):
        state = fresh()
        state['mode'] = 'PAPER'
        long = position(state, PAIR, 1)
        long.update(sl=99, stop_reason='PROFIT_LOCK_STOP')
        short = position(state, OTHER, -1)
        short.update(sl=99.99)
        state = restart(cycle(state, EmptyDay(START)))
        self.assertEqual(state['closed'][0]['symbol'], OTHER)
        self.assertEqual(state['closed'][0]['reason'], 'STOP')
        self.assertEqual(state['positions'][PAIR]['sl'], 99)
        self.assertEqual(state['positions'][PAIR]['checked'], START)
        self.assertEqual(state['positions'][PAIR]['health'], 'UNKNOWN')
        self.assertEqual(len(state['positions'][PAIR]['funding_events']), 1)
        restart(export(state))
        def tick(at, bid):
            return [json.dumps([PAIR, [at, at, bid, bid+.01]])]
        now = (START+1)*1000
        fast = list(observe(state, tick(now, 98), lambda: now))
        self.assertEqual(fast[0]['event']['action'], 'PROFIT_LOCK_STOP')
        end = (START+C.CYCLE_SECONDS)*1000
        bridge = list(capture(state, tick(end, 111), lambda: end))
        self.assertEqual(bridge[0]['event']['action'], 'TAKE_PROFIT')
        state['watch'] = dict(parent=START, fast=fast)
        self.assertEqual(verified(state, PAIR, START+120), [fast[0]['event']])
        state = restart(cycle(state, EmptyDay(START+120)))
        self.assertEqual(state['closed'][-1]['reason'], 'PROFIT_LOCK_STOP')
        self.assertEqual(len(state['closed'][-1]['funding_events']), 1)
        self.assertEqual(len(cycle(state, EmptyDay(START+240))['closed']), 2)

    def test_be_upgrade_without_new_trail(self):
        state = fresh()
        state['mode'] = 'PAPER'
        position(state, PAIR, 1)
        cycle(state, EmptyDay(START))
        at = (START+1)*1000
        ack = list(observe(state, [json.dumps([PAIR, [at, at, 106, 106.01]])], lambda: at))
        self.assertEqual(ack[0]['event']['action'], 'BE_STOP')
