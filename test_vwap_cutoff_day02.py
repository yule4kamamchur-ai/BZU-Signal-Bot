"""Independent day02 R16-02 acceptance; deterministic PAPER fixtures only."""
from dataclasses import replace
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

import zenalgo_config as C
from zenalgo import fresh, cycle
from zenalgo_adapter import export
from zenalgo_audit import research
from zenalgo_delta import Bar
from zenalgo_fixture import Fixture
from zenalgo_vwap import vwap, daily_trail
from test_vwap_failsafe import FLAG, PAIR, START, position, restart
from test_core9b_funding_chronology import Q, FundingFeed, position as sized

DAY = START - 3665  # 00:00 UTC


def hour_inputs():
    return [Bar(DAY-3600, 98, 100, 96, 98, 9),
            Bar(DAY, 100, 103, 98, 101, 80),
            Bar(DAY+3600, 101, 105, 100, 103, 120)]


def zero_minutes(start, end):
    return [Bar(t, 100, 100, 100, 100, 0) for t in range(start, end, 60)]


@patch.dict(os.environ, {FLAG: "1", "MOON_LATE_FUNDING_RECONCILIATION_ENABLED": "1"})
class CutoffProof(unittest.TestCase):
    def test_positive_h1_and_truncated_zero_m1_retains_anchor(self):
        hours = hour_inputs()
        now = DAY+7205
        # Partial tail cannot disprove volume in earlier closed H1s.
        frames = dict(now=now, m1=zero_minutes(DAY+7080, DAY+7200))
        with patch.dict(os.environ, {FLAG: "0"}):
            baseline = vwap(hours, frames)
        observed = vwap(hours, frames)
        self.assertEqual(observed["anchors"], baseline["anchors"])
        self.assertEqual(observed["status"], "UNKNOWN")
        self.assertEqual(observed["minute_scope"], "PARTIAL_ZERO")
        self.assertIsNone(observed["vein"])
        for side in (-1, 1):
            self.assertEqual(daily_trail(dict(vwap=observed, atr=1.), side),
                             daily_trail(dict(vwap=baseline, atr=1.), side))

    def test_full_zero_conflict_and_future_minute_excluded(self):
        hours = hour_inputs()
        now = DAY+7205
        # Full elapsed-day coverage contradicts positive H1. An unfinished
        # current M1 with positive volume is not a closed observation.
        frames = dict(now=now, m1=zero_minutes(DAY, DAY+7200) +
                      [Bar(DAY+7200, 100, 100, 100, 100, 1)])
        observed = vwap(hours, frames)
        self.assertEqual(observed["status"], "UNKNOWN")
        self.assertEqual(observed["minute_scope"], "H1_M1_CONFLICT")
        self.assertIsNone(observed["anchors"]["D"])
        self.assertTrue(observed["anchors"]["W"] > 0)
        self.assertTrue(observed["anchors"]["M"] > 0)
        for side in (-1, 1):
            self.assertIsNone(daily_trail(dict(vwap=observed, atr=1.), side))

    def test_new_day_no_closed_positive_minute(self):
        hours = hour_inputs()[:1]
        for n in (0, 2):
            now = DAY + n*60 + 5
            frames = dict(now=now, m1=zero_minutes(DAY, DAY+n*60))
            observed = vwap(hours, frames)
            self.assertEqual(observed["status"], "UNKNOWN")
            self.assertEqual(observed["anchors"], dict.fromkeys("DWM"))
            self.assertIsNone(observed["daily_open"])
        # Positive, closed current M1 still follows the existing conservative
        # H1 rules; the patch does not change the normal valid path.
        hours = hour_inputs()
        frames = dict(now=DAY+7205, m1=[Bar(DAY+7140,100,100,100,100,1)])
        with patch.dict(os.environ, {FLAG: "0"}):
            baseline = vwap(hours, frames)
        self.assertEqual(vwap(hours, frames), baseline)

    def test_actual_owner_truncated_tail_retains_position_and_null_geometry(self):
        class Truncated(Fixture):
            def bars(self, k, seconds=C.BAR_SECONDS, count=C.HISTORY):
                rows = super().bars(k, seconds, count)
                if k == PAIR and seconds == 60 and count == C.MINUTE_HISTORY:
                    # Valid closed suffix only, not the whole UTC day.
                    return [replace(b, v=0) for b in rows[-60:]]
                return rows

            def settlements(self, k, since):
                return [(self.now-5, .001)]*2

        now = DAY+4*3600+5
        state = fresh()
        state["mode"] = "PAPER"
        p = position(state, PAIR, 1)
        p.update(opened=now-30, checked=now-30, sl=99,
                 stop_reason="PROFIT_LOCK_STOP")
        before = {k:p[k] for k in ("opened","entry","initial_sl","sl","tp","risk","qty","stop_reason")}
        result = restart(cycle(state, Truncated(now)))
        row = result["rows"][PAIR]
        self.assertEqual(row["reason"], "VWAP_UNKNOWN")
        self.assertEqual(row["vwap"]["minute_scope"], "PARTIAL_ZERO")
        self.assertGreater(row["vwap"]["anchors"]["D"], 0)
        self.assertIsNone(row["vwap"]["vein"])
        self.assertNotIn("engine", row)
        self.assertNotIn("suite", row)
        active = result["positions"][PAIR]
        self.assertEqual({k:active[k] for k in before}, before)
        self.assertEqual(active["checked"], now)
        self.assertEqual(len(active["funding_events"]), 1)
        self.assertFalse(result["closed"])
        restart(export(result))
        # The missing minute geometry did not overwrite the H1 anchor or
        # replace the current stop; next owner workflow still manages it.
        self.assertIsNotNone(daily_trail(row, 1))

    def test_research_book_missing_anchor_holds_and_exits_native_stop(self):
        f = FundingFeed()
        f.now = 3661
        p = sized(1, 3599)
        p.update(symbol=PAIR, checked=3600, sl=99, stop_reason="PROFIT_LOCK_STOP",
                 signal=dict(system="Starter"))
        key = PAIR+"/Starter"
        state = dict(research=dict(open={key: p}, closed=[], recent=[], counts={}, since=3599))
        row = dict(vwap=dict(anchors=dict(D=None)), atr=1., quote=Q)
        research(state, {PAIR: row}, {PAIR: [Bar(3600,100,100,100,100,0)]}, f)
        self.assertEqual(state["research"]["open"][key]["sl"], 99)
        self.assertEqual(state["research"]["open"][key]["stop_reason"], "PROFIT_LOCK_STOP")
        self.assertFalse(state["research"]["closed"])
        f.now = 3721
        research(state, {PAIR: row}, {PAIR: [Bar(3660,100,100,98,99,0)]}, f)
        self.assertEqual(state["research"]["closed"][0]["reason"], "PROFIT_LOCK_STOP")
        self.assertNotIn(key,state["research"]["open"])


    def test_frozen_apt_native_trail_off_byte_parity(self):
        # Read-only compact receipt from immutable 15bab485e5aaadb3527fbd7031049eea54184d85.
        # Compare the old calculation and helper on the actual pre-existing
        # position fields and quote, on copies only. No live replay.
        import json
        from zenalgo_fast import apply
        row = dict(vwap=dict(anchors=dict(D=.3033798784907752)),
                   atr=.0048214285714285755)
        p = dict(symbol="APT_USDT", side=-1, opened=1798845902, entry=.3092,
                 sl=.3061, initial_sl=.3121, tp=.2868, risk=2.4998400000000385,
                 qty=806.4000000000001, funding=.03593963520000001, entry_fee=0,
                 spread_cost=.04031999999999556, slippage_cost=.08064000000003589,
                 stop_reason="PROFIT_LOCK_STOP", mae=-1.2096000000000011,
                 mfe=7.902719999999981, unrealized=6.737820364799971)
        q = dict(tick=.0001,fee=0,bid=.3004,ask=.3005)
        tick = [1798875895237,1798875896583,.3004,.3005]
        a,b=deepcopy(p),deepcopy(p)
        old = row["vwap"]["anchors"]["D"] - p["side"]*C.ATR_BUFFER*row["atr"]
        with patch.dict(os.environ, {FLAG:"0"}):
            trail = daily_trail(row,p["side"])
            self.assertEqual(trail,old)
            self.assertEqual(apply(a,q,tick,old),apply(b,q,tick,trail))
        self.assertEqual(json.dumps(a,allow_nan=False),json.dumps(b,allow_nan=False))


if __name__ == "__main__":
    unittest.main()
