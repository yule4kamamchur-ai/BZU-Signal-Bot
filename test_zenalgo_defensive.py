import copy
import math
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import zenalgo_config as C
from zenalgo_defensive import (BTC_FLAG, OI_FLAG, DELTA_FLAG, FLAG_NAMES,
        build_btc_receipt, build_oi_receipt, evaluate, flags)

# Native decision 3.1 seconds after a closed minute. Final execution 7.3 s later.
END = 1800000060
DECISION = END + 3.1
AT = END + 10.4
CYCLE = END+1
PREV_CYCLE = CYCLE - 120
ALL_ON = dict.fromkeys(FLAG_NAMES, True)
ALL_OFF = dict.fromkeys(FLAG_NAMES, False)


def btc_bars(direction):
    end=int(CYCLE//C.BAR_SECONDS*C.BAR_SECONDS)
    return [SimpleNamespace(t=end-(C.MACRO_LOOKBACK+1-i)*C.BAR_SECONDS,
                c=100 + direction*.5*i) for i in range(C.MACRO_LOOKBACK+1)]


def make(direction=1, move=-1, change=-1, tape=True):
    bars=btc_bars(direction)
    br=build_btc_receipt(bars,CYCLE)
    previous=dict(price=100,oi=1000,asof=PREV_CYCLE-1,received=PREV_CYCLE-.5)
    current=dict(price=100+move,oi=1000+change*10,asof=CYCLE-1,received=CYCLE+.5)
    prior=dict(price=previous["price"],oi=previous["oi"],ts=PREV_CYCLE)
    oi=build_oi_receipt(prior,previous,current,CYCLE)
    # Sell-dominant exact receipt proves measurement; direction not a new vote.
    t=dict(source="DEALS",via="REST",valid=True,reason=None,at=END,delta=-60,
           buy=20,sell=80,coverage=1.,trades=10,ohlcv=[100,102,98,100,100],
           known_ms=(END+2)*1000,flow_received_ms=(END+1.5)*1000,
           first_observed_ms=(END+2)*1000,first_verified_ms=(END+2)*1000)
    if not tape:
        t.update(source="OHLCV_PROXY",valid=False,delta=None,reason="LOW_COUNT",trades=5)
    return dict(defensive_btc=br,defensive_oi=oi,quote=current,
                macro=dict(btc=direction,btc_return=br["btc_return"]),
                oi=dict(valid=True,price=current["price"],oi=current["oi"],
                        previous_oi=previous["oi"],
                        price_pct=100*(current["price"]/previous["price"]-1),
                        oi_pct=100*(current["oi"]/previous["oi"]-1),
                        tag="NEUTRAL"),
                trigger_bar=END-60,data_quality=dict(decision_timestamp=DECISION),
                suite=dict(tape=t,mtf=dict(M1=dict(valid=True,asof=END))),
                entry_flow=dict(source="DEALS",delta=-60))


class DefensiveTest(unittest.TestCase):
    def run_one(self,d,side=-1,enabled=ALL_ON,at=AT):
        old=copy.deepcopy(d)
        result=evaluate(d,side,at,enabled=enabled)
        self.assertEqual(d,old)
        return result

    def test_default_and_explicit_off_flags(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(flags(),ALL_ON)
        for off in ("0","false","False","OFF","no"," 0 "):
            with self.subTest(off=off), patch.dict(os.environ,{BTC_FLAG:off,OI_FLAG:"1",DELTA_FLAG:"1"},clear=True):
                self.assertEqual(flags(),{BTC_FLAG:False,OI_FLAG:True,DELTA_FLAG:True})
        with patch.dict(os.environ,{BTC_FLAG:"typo"},clear=True):
            self.assertTrue(flags()[BTC_FLAG])

    def test_order_and_complete_hit_list(self):
        result=self.run_one(make(tape=False))
        self.assertEqual(result["reasons"],["SHORT_BTC_UP","SHORT_LONG_CLOSE","M1_DELTA_UNCONFIRMED"])
        self.assertEqual(result["oi"]["quadrant"],"LONG_CLOSE")
        self.assertEqual(result["btc"]["direction"],"UP")
        self.assertEqual(result["delta"]["reason"],"LOW_COUNT")

    def test_off_each_gate(self):
        all_reasons=["SHORT_BTC_UP","SHORT_LONG_CLOSE","M1_DELTA_UNCONFIRMED"]
        for i,name in enumerate(FLAG_NAMES):
            with self.subTest(name=name):
                active=dict(ALL_ON,**{name:False})
                r=self.run_one(make(tape=False),enabled=active)
                self.assertEqual(r["reasons"],[v for j,v in enumerate(all_reasons) if j!=i])

    def test_all_off_ignores_bad_evidence(self):
        r=self.run_one({},enabled=ALL_OFF)
        self.assertEqual(r["reasons"],[])
        self.assertEqual([r[x]["status"] for x in ("btc","oi","delta")],["DISABLED"]*3)

    def test_long_only_delta(self):
        self.assertEqual(self.run_one(make(),1)["reasons"],[])
        self.assertEqual(self.run_one(make(tape=False),1)["reasons"],["M1_DELTA_UNCONFIRMED"])

    def test_confirmed_delta_not_direction_gate(self):
        d=make(direction=-1,move=-1,change=1)
        for side in (1,-1):
            self.assertEqual(self.run_one(d,side)["reasons"],[])
        t=d["suite"]["tape"];t.update(buy=80,sell=20,delta=60)
        for side in (1,-1):
            self.assertEqual(self.run_one(d,side)["reasons"],[])

    def test_btc_h1_window_gap_incomplete_stale_future(self):
        rows=btc_bars(1)
        for bad in (rows[:-1], rows[1:], rows[:-1]+[SimpleNamespace(t=rows[-1].t+3600,c=112)],
                    rows[:2]+rows[3:]+[rows[-1]], []):
            with self.subTest(bad=len(bad)):
                self.assertEqual(build_btc_receipt(bad,CYCLE)["status"],"UNKNOWN")
        self.assertEqual(build_btc_receipt(rows,CYCLE+3600)["status"],"UNKNOWN")

    def test_btc_source_clocks_mismatch_not_block(self):
        for mutation in (
            lambda d:d.pop("defensive_btc"),
            lambda d:d["macro"].update(btc=-1),
            lambda d:d["macro"].update(btc_return=0),
            lambda d:d["defensive_btc"].update(direction=0),
            lambda d:d["defensive_btc"].update(cycle_now=AT+60),
            lambda d:d["defensive_btc"].update(source="PROXY"),
            lambda d:d["defensive_btc"].update(first_asof=END),
        ):
            d=make(move=-1,change=1)
            mutation(d)
            r=self.run_one(d)
            self.assertEqual(r["btc"]["status"],"UNKNOWN")
            self.assertEqual(r["reasons"],[])

    def test_btc_neutral_or_down_nonblock(self):
        for direction in (-1,0):
            r=self.run_one(make(direction,change=1))
            self.assertEqual(r["reasons"],[])
            self.assertEqual(r["btc"]["direction"],"DOWN" if direction<0 else "NEUTRAL")

    def test_oi_quadrants_independent_from_native_flow_display(self):
        for move,change,expected in [(1,1,"LONG_ENTER"),(-1,1,"SHORT_ENTER"),(1,-1,"SHORT_CLOSE"),(-1,-1,"LONG_CLOSE"),(0,-1,"NEUTRAL"),(-1,0,"NEUTRAL")]:
            d=make(direction=-1,move=move,change=change)
            r=self.run_one(d)
            self.assertEqual(r["oi"]["quadrant"],expected)
            self.assertEqual(r["reasons"],["SHORT_LONG_CLOSE"] if expected=="LONG_CLOSE" else [])

    def test_oi_missing_invalid_stale_inconsistent(self):
        for mutation in (
            lambda d:d.pop("defensive_oi"),
            lambda d:d["oi"].update(valid=False),
            lambda d:d["oi"].update(price_pct=1.),
            lambda d:d["oi"].update(previous_oi=5),
            lambda d:d["quote"].update(price=15),
            lambda d:d["defensive_oi"].update(previous_cycle=CYCLE-C.MAX_OI_GAP-1),
            lambda d:d["defensive_oi"]["previous"].update(received=CYCLE+10),
            lambda d:d["defensive_oi"]["current"].update(received=DECISION+1),
        ):
            d=make(direction=-1)
            mutation(d)
            r=self.run_one(d)
            self.assertEqual(r["oi"]["status"],"UNKNOWN")
            self.assertEqual(r["reasons"],[])

    def test_oi_previous_quote_must_match_persisted_prior(self):
        d=make()
        q=d["defensive_oi"]["current"];prev=d["defensive_oi"]["previous"]
        prior={**prev,"ts":PREV_CYCLE,"oi":3}
        self.assertEqual(build_oi_receipt(prior,prev,q,CYCLE)["status"],"UNKNOWN")

    def test_delta_native_receipt_constraints(self):
        bad=[
            {"source":"OHLCV_PROXY"},{"valid":False},{"via":"CANDLE"},{"reason":"LOW_COUNT"},
            {"disputed":True},{"conflict":True},{"reason":"SOURCE_DISAGREEMENT"},{"reason":"CONFLICT_ID"},
            {"at":END-60},{"at":END+60},{"known_ms":(DECISION+1)*1000},
            {"flow_received_ms":(DECISION+1)*1000},{"known_ms":(END-1)*1000},
            {"flow_received_ms":(END-1)*1000},{"first_observed_ms":(DECISION+1)*1000},
            {"first_verified_ms":(DECISION+1)*1000},{"revised_ms":(DECISION+1)*1000},
            {"trades":9},{"trades":True},{"trades":"10"},{"coverage":.949},
            {"coverage":1/.95+.0001},{"coverage":math.nan},{"delta":math.inf},
            {"delta":0},{"delta":-50},{"buy":-20},{"sell":79},{"ohlcv":[1,2,0,1,0]},
            {"ohlcv":[1,2,0,1,1000]},{"ohlcv":[]}
        ]
        for fields in bad:
            with self.subTest(fields=fields):
                for side in (1,-1):
                    d=make(direction=-1,change=1)
                    d["suite"]["tape"].update(fields)
                    r=self.run_one(d,side)
                    self.assertEqual(r["reasons"],["M1_DELTA_UNCONFIRMED"])
                    self.assertEqual(r["delta"]["status"],"UNKNOWN")

    def test_delta_missing_source_and_frame_clocks(self):
        cases=[lambda d:d["suite"]["tape"].pop("known_ms"),
               lambda d:d["suite"]["tape"].pop("flow_received_ms"),
               lambda d:d["suite"].pop("tape"),
               lambda d:d["suite"]["mtf"]["M1"].update(asof=END-60),
               lambda d:d["suite"]["mtf"]["M1"].update(valid=False),
               lambda d:d.update(trigger_bar=END+1),
               lambda d:d["data_quality"].update(decision_timestamp=END-1)]
        for fn in cases:
            d=make(direction=-1,change=1)
            fn(d)
            self.assertEqual(self.run_one(d,1)["reasons"],["M1_DELTA_UNCONFIRMED"])

    def test_delta_native_95_percent_coverage_and_ws_last_receipt(self):
        d=make(direction=-1,change=1)
        t=d["suite"]["tape"]
        t.update(coverage=.95,buy=15,sell=80,delta=-65,via="WS",
                 flow_received_ms=(END-.5)*1000)
        self.assertEqual(self.run_one(d)["delta"]["delta"],-65)

    def test_delta_ambiguous_imbalance_fails_even_if_marked_valid(self):
        d=make(direction=-1,change=1)
        d["suite"]["tape"].update(coverage=.95,buy=47,sell=48,delta=-1)
        self.assertEqual(self.run_one(d)["reasons"],["M1_DELTA_UNCONFIRMED"])

    def test_delta_clock_stale_admission(self):
        d=make(direction=-1,change=1)
        r=self.run_one(d,1,at=END+C.SIGNAL_AGE+1)
        self.assertEqual(r["reasons"],["M1_DELTA_UNCONFIRMED"])

    def test_future_decision_unknown_not_forced_short(self):
        d=make()
        d["data_quality"]["decision_timestamp"]=AT+1
        r=self.run_one(d)
        self.assertEqual(r["reasons"],["M1_DELTA_UNCONFIRMED"])
        self.assertEqual(r["btc"]["status"],"UNKNOWN")
        self.assertEqual(r["oi"]["status"],"UNKNOWN")


if __name__=="__main__":
    unittest.main()
