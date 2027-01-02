import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
import zenalgo_config as C
from zenalgo import advance, fresh, cycle, run, stats
from zenalgo_channel import channel, swings, breakout
from zenalgo_delta import Bar, delta, vector, split, smooth
from zenalgo_engine import context, manage, size, exit_value, decision
from zenalgo_fixture import Fixture
from zenalgo_fvg import gaps, invalid
from zenalgo_oi import classify
from zenalgo_profile import Profile, controls, historical, interaction, ditch
from zenalgo_trend import Average, cross, trend, macro
from zenalgo_vwap import vwap

Q = dict(price=100,ask=100.01,bid=99.99,fee=.0004,tick=.001,contract=.1,
         step=1,min_qty=1,max_qty=100000,max_lev=10)


def trade(s=1):
    return size(dict(side=s,sl=100-2*s,tp=100+8*s),Q,100)


def point(x):
    return Bar(1,x,x,x,x,1)


def history():
    return Fixture().bars(C.SYMBOLS[0])


class Flow(unittest.TestCase):
    def test_body_shadow_flat_and_fallback(self):
        b = Bar(0,10,13,9,12,100)
        self.assertEqual(split(b,[(1,1)]),(75,25,"CANDLE"))
        self.assertEqual(split(b,[(2,10)]*10),(0,100,"DEALS"))
        self.assertEqual(split(point(2))[:2],(.5,.5))

    def test_delta_spike_and_cross(self):
        ds = [Bar(0,2,2,1,1,10)]*20
        d = delta(ds+[Bar(1,1,2,1,2,8)],spot=4)
        self.assertEqual((d["cumulative"],d["cross"],d["spot_ratio"]),(-122,1,.5))
        self.assertTrue(d["spike"])
        self.assertFalse(delta(ds+[Bar(1,1,2,1,2,7)])["spike"])
        self.assertEqual(smooth([4,2,0],2,"SMA"),1)
        self.assertAlmostEqual(smooth([4,2,0],2),8/9)

    def test_vectors(self):
        prev = [Bar(0,1,5,1,4,10)]*10
        for a,b,tag in [(1,2,"UP"),(2,1,"DOWN")]:
            for v,key in [(15,"ABOVE_AVG_"),(20,"CLIMAX_")]:
                self.assertEqual(vector(prev+[Bar(1,a,2,1,b,v)]),key+tag)
        self.assertEqual(vector(prev),"NEUTRAL")

    def test_oi(self):
        for p,q,d,want in [(1,1,1,"LONG_ENTER"),(-1,1,-1,"SHORT_ENTER"),
                           (-1,-1,1,"LONG_CLOSE"),(1,-1,-1,"SHORT_CLOSE"),
                           (1,1,-1,"NEUTRAL"),(0,1,1,"NEUTRAL")]:
            x = classify(100+p,100+q,dict(price=100,oi=100),dict(buy_vol=1,sell_vol=1,delta=d))
            self.assertEqual(x["tag"],want)
            self.assertAlmostEqual(x["oi_pct"],q)

    def test_avg_and_trend(self):
        avg = Average()
        for i in range(101):
            avg.push(i)
        self.assertEqual(avg.push(101),51.5)
        self.assertEqual(len(avg.buf),100)
        tr = trend([point(i+1) for i in range(200)])
        self.assertEqual((tr["avg"],tr["regime"],len(tr["emas"])),(150.5,"FULL_BULL",6))
        self.assertEqual(tr["squeeze"],"RELEASE")
        self.assertEqual(trend([point(5)]*201)["squeeze"],"ACTIVE")
        self.assertEqual(trend([point(100+i%2) for i in range(201)])["squeeze"],"WARNING")
        self.assertEqual(cross(2,3,2,2.5),1)
        self.assertEqual(cross(3,2,4,1),0)
        self.assertEqual(cross(3,2,3,2.5),-1)

    def test_macro(self):
        series = {k:list(range(1,26)) for k in C.SYMBOLS+("BTC_USDT","ETH_USDT")}
        self.assertEqual(macro(series)["tag"],"BTC_UP_ALT_UP")
        series["BTC_USDT"] = [1]*25
        self.assertEqual(macro(series)["tag"],"ALT_STRONG")


class Structure(unittest.TestCase):
    def test_profile_conservation_and_cache(self):
        bars = [Bar(0,10,12,10,12,100),Bar(1,12,12,11,11,80)]
        cache = {}
        first = Profile(bars[:1],cache)
        self.assertAlmostEqual(first.vol[0],100/C.BINS)
        p = Profile(bars,cache)
        self.assertTrue(p.incremental)
        self.assertEqual(p.vol,Profile(bars).vol)
        self.assertAlmostEqual(sum(p.vol),180)
        self.assertAlmostEqual(sum(p.delta),20)
        levels = p.levels()
        self.assertLess(levels["+DPOC"],levels["-DPOC"])
        self.assertTrue(levels["VAL"]<=levels["POC"]<=levels["VAH"])
        self.assertFalse(Profile(bars+[point(13)],cache).incremental)
        self.assertEqual(ditch([10,0,0,0,9,0],3,2),[5,11])

    def test_control_and_touches(self):
        b = Bar(1,3,4,2,4,10)
        self.assertEqual(interaction(3,2,b),dict(TOUCH=True,CROSS=True,HIT=True))
        self.assertEqual(interaction(1,0,b),dict(TOUCH=False,CROSS=True,HIT=True))
        self.assertEqual(historical("nPOC",3,[b])["state"],"FRESH")
        self.assertEqual(historical("nPOC",3,[b,b])["touch_count"],1)
        c = controls(history(),{})
        for k in "WM":
            self.assertIn("extensions",c[k]["prev"])
            self.assertIn("POC",c[k]["developing"])
        self.assertEqual(c["daily_range"]["1"],c["D"]["developing"]["VAH"])

    def test_vwap(self):
        vw = vwap(history())
        self.assertEqual(len(vw["bands"]),6)
        self.assertAlmostEqual(vw["vein"],sum(vw["anchors"].values())/3)
        self.assertEqual(len(vw["monday"]),2)
        self.assertTrue(vw["history"])
        self.assertEqual(vwap([point(3),point(7)])["vein"],5)

    def test_channel(self):
        for mode in ("WICKS","BODIES"):
            ch = channel(history(),mode)
            self.assertLess(ch["a"][0],ch["b"][0])
            self.assertTrue(ch["VAL"]<=ch["LOC"]<=ch["VAH"])
            self.assertTrue(all(p[0]<1600-C.PIVOT for p in swings(history(),mode)))

    def test_breakout(self):
        for xs,want in [([12],"POTENTIAL"),([12,13],"CONFIRMED"),([12,9],"CANCEL"),
                        ([12,11],"POTENTIAL"),([7,6],"CONFIRMED")]:
            self.assertEqual(breakout(xs,[(8,10)]*2)[0],want)

    def test_gap(self):
        bars = [point(1),point(2),point(3)]
        self.assertFalse(gaps(bars))
        self.assertEqual(gaps(bars,False),[(1,3,1)])
        self.assertTrue(invalid((1,3,1),Bar(1,3,4,2,4,1)))
        self.assertFalse(invalid((1,3,1),Bar(1,3,4,2.01,4,1)))
        self.assertTrue(invalid((1,3,1),point(.9)))
        self.assertTrue(invalid((1,3,-1),point(2)))


class Execution(unittest.TestCase):
    def test_context(self):
        self.assertFalse(context("NEUTRAL","MIXED","SHORT_CLOSE",101,100,1))
        self.assertFalse(context("BULLISH","MIXED","NEUTRAL",101,100,1))
        self.assertFalse(context("BEARISH","ALT_STRONG","SHORT_ENTER",90,100,-1))
        self.assertTrue(context("BULLISH","MIXED","LONG_ENTER",101,100,1))

    def test_full_signal(self):
        bars = [point(99),Bar(1,99,101,98,101,1)]
        profile = {k:dict(prev=None,developing={}) for k in "DWM"}
        profile.update(naked=[],daily_range={"1":108})
        vw = dict(vein=100,anchors={"D":100},history=[],daily_open=100,monday=[],bands=[105])
        d = dict(trend=dict(regime="BULLISH",avg=100,prev_avg=100),channel=None,
                 oi=dict(tag="LONG_ENTER"),macro=dict(tag="MIXED"),atr=5,flow={},
                 profile=profile,vwap=vw,fvg=[])
        signal = decision(bars,d,vw,101)
        self.assertEqual((signal["status"],signal["tp"]),("READY",105))
        self.assertEqual(decision(bars,d,vw,112)["status"],"WAIT_AREA")
        self.assertEqual(decision([point(101)]*2,d,vw,101)["status"],"WAIT_CONFIRM")

    def test_cost_size(self):
        for s in (1,-1):
            p = trade(s)
            self.assertTrue(2<=p["risk"]<=2.5)
            self.assertLessEqual(p["cost_r"],.20)
            self.assertEqual(p["leverage"],5)
            self.assertAlmostEqual(exit_value(p,p["sl"],Q)[2],-p["risk"])
        self.assertIsNone(size(dict(side=1,sl=99.9,tp=110),Q,100))
        self.assertIsNone(size(dict(side=1,sl=98,tp=110),Q,1))

    def test_be_and_lock(self):
        for s in (1,-1):
            p = trade(s)
            p["funding"] = .015
            manage(p,Q,point(100+3*s))
            self.assertEqual(p["stop_reason"],"BE_STOP")
            self.assertGreaterEqual(exit_value(p,p["sl"],Q)[2],0)
            self.assertEqual(manage(p.copy(),Q,point(p["sl"])),"BE_STOP")
            manage(p,Q,point(100+4*s),100+2*s)
            self.assertEqual(manage(p,Q,point(p["sl"])),"PROFIT_LOCK_STOP")
            self.assertGreater(p["net"],0)

    def test_exits(self):
        self.assertEqual(manage(trade(),Q,Bar(0,100,110,90,100,1)),"STOP")
        self.assertEqual(manage(trade(),Q,point(109)),"TAKE_PROFIT")
        self.assertEqual(manage(trade(),Q,point(100),manual=True),"MANUAL")

    def test_funding(self):
        feed = Fixture()
        feed.settlements = lambda *_: [(feed.now,.001)]
        p = dict(trade(),checked=feed.now-1)
        self.assertFalse(advance(p,"SOL_USDT",Q,feed,None,False))
        self.assertAlmostEqual(p["funding"],p["qty"]*.1)
        self.assertAlmostEqual(stats(dict(fresh(),positions={"SOL":p}))["equity"],100+p["unrealized"])


class Integration(unittest.TestCase):
    def test_cache_and_circuit_breaker(self):
        feed = Fixture()
        feed.quotes()
        feed.quotes()
        self.assertEqual(feed.calls,2)
        with patch.object(feed,"request",side_effect=HTTPError("url",429,"busy",{},None)):
            with self.assertRaises(HTTPError):
                feed.get("deals/SOL_USDT")
            with self.assertRaises(RuntimeError):
                feed.get("deals/LTC_USDT")
            self.assertEqual((feed.calls,feed.limited),(3,1))

    def test_caps_and_reentry(self):
        feed = Fixture()
        with patch("zenalgo_engine.decision",return_value=dict(status="READY",side=1,sl=98,tp=108)):
            state = cycle(fresh(),feed)
            self.assertEqual(len(state["positions"]),2)
            k = C.SYMBOLS[0]
            cycle(state,Fixture(feed.now+1),k)
            self.assertEqual(state["closed"][0]["reason"],"MANUAL")
            self.assertNotIn(k,state["positions"])
            self.assertEqual(len(state["positions"]),2)

    def test_smoke_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp),True)
            state = json.loads((Path(tmp)/"zenalgo_state.json").read_text())
            self.assertEqual((state["stats"]["equity"],state["closed"]),(100,[]))
            self.assertEqual(set(state["rows"]),set(C.SYMBOLS))
            self.assertEqual(state["health"]["http429"],0)
            self.assertIsNone(state["rows"]["ORDI_USDT"]["flow"]["spot_ratio"])
            for d in state["rows"].values():
                self.assertIn(d["status"],("CHOP_NEUTRAL","WAIT_AREA","WAIT_CONFIRM","READY","IN_TRADE"))
                self.assertEqual(d["oi"]["tag"],"UNKNOWN")
                self.assertFalse(d["oi"]["valid"])
                self.assertTrue(d["chart"])
            with self.assertRaises(ValueError):
                run(Path(tmp))

    def test_reject_legacy(self):
        with self.assertRaises(ValueError):
            cycle({"schema":1},Fixture())


class Replay(unittest.TestCase):
    def test_stop_in_previous_partial_minute(self):
        feed = Fixture(660)
        feed.settlements = lambda *_: []
        feed.bars = lambda *_: [Bar(600,100,100,97,100,1)]
        p = dict(trade(),opened=470,checked=610)
        self.assertTrue(advance(p,"SOL_USDT",Q,feed,None,False))
        self.assertEqual(p["reason"],"STOP")

    def test_skip_pre_entry_prices(self):
        feed = Fixture(660)
        feed.settlements = lambda *_: []
        p = dict(trade(),opened=610,checked=610)
        self.assertFalse(advance(p,"SOL_USDT",Q,feed,None,False))
        self.assertEqual(feed.calls,0)

    def test_optional_cache(self):
        state = cycle(fresh(),Fixture())
        feed = Fixture(state["updated"]+1)
        cycle(state,feed)
        self.assertEqual(feed.calls,42)
        self.assertEqual(len(state["prior"]),12)

    def test_same_bar_all_spot_cached(self):
        first = Fixture()
        with patch.object(first,"optional",return_value=(42,[])):
            state = cycle(fresh(),first)
        later = Fixture(first.now+1)
        cycle(state,later)
        self.assertEqual(later.calls,40)
        self.assertEqual(state["rows"]["SOL_USDT"]["flow"]["spot_volume"],42)

    def test_portable_preview_and_isolation(self):
        from preview import preview
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            run(path,True)
            html = preview(path/"zenalgo_state.json")
            self.assertNotIn("fetch(",html)
            self.assertIn("ЗНІМОК",html)
            self.assertIn("SOL_USDT",html)
            self.assertNotIn("script defer",html)

    def test_separate_visits(self):
        a,b = point(10),point(12)
        self.assertEqual(historical("nPOC",10,[a]*51)["touch_count"],1)
        self.assertFalse(historical("nPOC",10,[a,a])["latest_touch"])
        self.assertTrue(historical("nPOC",10,[a,b,a])["latest_touch"])
        self.assertEqual(historical("nPOC",10,[a,a,b,a,a,b])["touch_count"],2)

    def test_oi_restart(self):
        state = json.loads(json.dumps(cycle(fresh(),Fixture())))
        self.assertIsNone(state["rows"]["SOL_USDT"]["oi"]["oi_pct"])
        feed = Fixture(state["updated"]+120)
        quotes = feed.quotes()
        quotes["SOL_USDT"]["oi"] *= 1.015
        feed.quotes = lambda: quotes
        cycle(state,feed)
        self.assertAlmostEqual(state["rows"]["SOL_USDT"]["oi"]["oi_pct"],1.5)
        self.assertEqual(state["rows"]["LINK_USDT"]["oi"]["oi_pct"],0)
