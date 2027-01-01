"""Independent native strategy gate/owner contracts; synthetic evidence only.

These tests do not mint signals from historical prices or open live positions.
No route evaluator, admission, sizing, structural reaction or risk function is
mocked. Inputs represent already constructed feature receipts; market-specific
pattern detection outside these gate boundaries is not proven here.
"""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

import zenalgo as owner
import zenalgo_config as C
from zenalgo_core import final_plan,flow_review
from zenalgo_delta import Bar
from zenalgo_suite import CATALOG,SYSTEMS,ROUTE_MODULES,extra_routes,route_support
from zenalgo_systems import routes,reaction
from test_core9b_owner import ready,admit


# One branch witness includes only the native positive features required for
# that route/family. Shared trend OR channel variants are explicitly separate.
# Swing CV intentionally implies the simpler Five Elements CV predicates:
# legitimate co-trigger, not an independent market opportunity.
# Each (key, mutation) below interrupts exactly one named native predicate.
CASES=(
 ("Five Elements","TV","M5",("trend","break","vector","pressure"),(),
  (("trend","trend"),("breakout","break"),("vector","vector"),("pressure","pressure"))),
 ("Five Elements","CV","D Control VAL",("reversal","pressure","divergence"),(),
  (("reverse","reversal"),("pressure","pressure"),("div","divergence"),("slope","steep_against"))),
 ("Avenger Flow","PBV","D VWAP",("trend","stack","value","pullback","pressure","shift"),(),
  (("trend","trend"),("stack","stack"),("value","value"),("pull","pullback"),("pressure","pressure"),("shift","shift"))),
 ("Sniper Entry","PBV","D VWAP",("trend","sniper","pressure","detector"),(),
  (("sniper","sniper"),("bias","trend"),("pressure","pressure"),("detector","detector"),("slope","steep_against"))),
 ("Sniper Entry","CV","D VWAP",("divergence","sniper","pressure","detector"),(),
  (("sniper","sniper"),("bias","divergence"),("pressure","pressure"),("detector","detector"),("slope","steep_against"))),
 ("Breakout Expansion","TV","M5",("trend","release","pressure","wave"),(),
  (("release","release"),("pressure","pressure"),("wave","wave"),("slope","steep_against"))),
 ("Breakout Expansion","CV","M5",("release","pressure","wave"),(),
  (("release","release"),("pressure","pressure"),("wave","wave"),("slope","steep_against"))),
 ("Starter","PBV","LOC",("pressure","level","shift"),("ADX","Channel"),
  (("pressure","pressure"),("adx","@ADX"),("level","level"),("shift","shift"),("channel","@Channel"))),
 ("Starter","PBV","LOC",("pressure","level","shift","trend"),("ADX",),
  (("pressure","pressure"),("adx","@ADX"),("level","level"),("shift","shift"),("channel","trend"))),
 ("Trend Rider","PBV","W VWAP",("pressure","trend","pullback","value"),("Haze","ADX","Avenger"),
  (("pressure","pressure"),("trend","trend"),("pull","pullback"),("value","value"),
   ("haze","@Haze"),("adx","@ADX"),("avenger","@Avenger"))),
 ("Momentum Scalp","CV","M15 FVG",("pressure","reversal"),("Waves","Mars","Advanced RSI","Q"),
  (("pressure","pressure"),("slope","steep_against"),("reverse","reversal"),
   ("cross","$cross"),("extreme","$extreme"),("mars","@Mars"),("rsi","@Advanced RSI"),
   ("qqe","@Q"),("money","$money"))),
 ("Swing Map","PBV","Swing POC",("pressure","trend","pullback","swing"),("ADX","Boxer","Control"),
  (("pressure","pressure"),("trend","trend"),("pull","pullback"),("swing","swing"),
   ("adx","@ADX"),("boxer","@Boxer"),("control","@Control"))),
 ("Swing Map","CV","Swing POC",("pressure","reversal","swing","divergence"),("ADX",),
  (("pressure","pressure"),("slope","steep_against"),("reverse","reversal"),("swing","swing"),
   ("div","divergence"),("di","@ADX"),("counter","trend_counter"))),
 ("Orderflow","PBV","Order Block",("pressure","orderflow","shift","trend"),("Ultimate","Advanced Open Interest","Heavy Delta"),
  (("pressure","pressure"),("slope","steep_against"),("flow_zone","orderflow"),
   ("shift","shift"),("ultimate","@Ultimate"),("oi","@Advanced Open Interest"),("heavy","@Heavy Delta"))),
 ("Orderflow","CV","Order Block",("pressure","orderflow","shift"),("Ultimate","Advanced Open Interest","Heavy Delta"),
  (("pressure","pressure"),("slope","steep_against"),("flow_zone","orderflow"),
   ("shift","shift"),("ultimate","@Ultimate"),("oi","@Advanced Open Interest"),("heavy","@Heavy Delta"))),
 ("Market Regime","PBV","D VWAP",("pressure","trend","pullback","value"),("Coin X","Crypto Trend","Golden Vein"),
  (("pressure","pressure"),("regime","!regime"),("trend","trend"),("pull","pullback"),("value","value"),
   ("coin","@Coin X"),("crypto","@Crypto Trend"),("vein","@Golden Vein"))),
)
ZONE_KEYS=("break","reversal","value","sniper","release","level","swing","orderflow")
FEATURE_KEYS=("trend","pressure","steep_against","vector","divergence","stack","pullback","shift","detector","wave")


def witness(case,side):
    route,family,name,features,modules,gates=case
    z=dict(name=name,lo=99.9,hi=100.1)
    x={key:False for key in FEATURE_KEYS}
    x.update({key:None for key in ZONE_KEYS})
    for k in features:x[k]=deepcopy(z) if k in ZONE_KEYS else True
    m={k:dict(side=0,available=False,metrics={}) for k in CATALOG}
    for k in modules:m[k].update(side=side,available=True)
    m["ADX"]["metrics"]=dict(strong=True,rising=True)
    wave_active="Waves" in modules
    m["Waves"]["metrics"]=dict(cross=side if wave_active else 0,
        low=-C.SUITE_WAVE_EXTREME if side>0 and wave_active else 0,
        high=C.SUITE_WAVE_EXTREME if side<0 and wave_active else 0,
        money=side if wave_active else 0)
    regime=dict(mode="ALIGNED" if route=="Market Regime" else "DEFENSIVE")
    return x,dict(modules=m),regime,z


def detect(x,suite,side,regime):
    trace={}
    result=routes(x,trace)+extra_routes(x,suite,side,regime,trace)
    return result,trace


def interrupt(x,suite,regime,mutation,side):
    if mutation.startswith("@"):
        suite["modules"][mutation[1:]]["available"]=False
    elif mutation=="!regime":
        regime["mode"]="DEFENSIVE"
    elif mutation in ("steep_against","trend_counter"):
        x["steep_against" if mutation=="steep_against" else "trend"]=True
    elif mutation=="$cross":
        suite["modules"]["Waves"]["metrics"]["cross"]=-side
    elif mutation=="$extreme":
        metric="low" if side>0 else "high"
        suite["modules"]["Waves"]["metrics"][metric]=-side*(C.SUITE_WAVE_EXTREME-1e-6)
    elif mutation=="$money":
        suite["modules"]["Waves"]["metrics"]["money"]=0
    else:x[mutation]=None if mutation in ZONE_KEYS else False


def expected_choices(case,z):
    primary=(case[0],case[1],z)
    return [("Five Elements","CV",z),primary] if case[:2]==("Swing Map","CV") else [primary]


def admitted_fixture(case,side):
    """Use actual gate result/branch identity, then a separate certified owner fixture."""
    x,m,regime,z=witness(case,side)
    choices,_=detect(x,m,side,regime)
    if choices!=expected_choices(case,z):raise AssertionError(("unexpected route coupling",case[:2],choices))
    route,family,zone=next(c for c in choices if c[:2]==case[:2])
    st,d,a,q=ready(route,side)
    setup=0 if zone["name"]=="M5" else 300
    d.update(family=family,zone=deepcopy(zone),setup_bar=setup)
    a.update(signal_family=family,zone=dict(zone,center=100),setup_id=f"{route}/{family}/{side}")
    a["review_price"].update(setup_bar=setup,zone=deepcopy(zone))
    st["scenarios"]["X"]={f"{route}/{family}/{side}":a}
    return st,d,a,q


class NativeIsolation(unittest.TestCase):
    def setUp(self):
        # No network even if an accidental new code path reaches Market.get.
        a=patch("zenalgo_market.Market.get",side_effect=AssertionError("network prohibited"))
        a.start();self.addCleanup(a.stop)
        b=patch.dict(os.environ,{"MOON_USED_ROUTE_RETRY":"0","MOON_FAST_OWNER_ENABLED":"0"})
        b.start();self.addCleanup(b.stop)

    def test_all_branch_families_only_intended_route_and_each_unique_gate(self):
        self.assertEqual(set(case[0] for case in CASES),set(SYSTEMS))
        for case in CASES:
            route,family,_,_,_,gates=case
            for side in (-1,1):
                with self.subTest(route=route,family=family,side=side):
                    x,m,regime,z=witness(case,side)
                    actual,trace=detect(x,m,side,regime)
                    self.assertEqual(actual,expected_choices(case,z))
                    self.assertTrue(any(b["family"]==family and not b["missing"] for b in trace[route]))
                    self.assertEqual(set(trace),set(SYSTEMS))
                    for predicate,mutation in gates:
                        with self.subTest(predicate=predicate,mutation=mutation):
                            y,n,r=deepcopy(x),deepcopy(m),deepcopy(regime)
                            interrupt(y,n,r,mutation,side)
                            rejected,why=detect(y,n,side,r)
                            # The base family sometimes derives from trend;
                            # trace can change family. No unrelated route may
                            # be synthesized by disabling this witness gate.
                            self.assertFalse(any(a==route for a,_,_ in rejected),rejected)
                            self.assertTrue(any(b["missing"]==[predicate] for b in why[route]),why[route])
                            # Swing CV shares the Five CV predicate subset;
                            # deleting only Swing, DI or counter-trend keeps
                            # the legitimately independent Five CV proposal.
                            survives=(case[:2]==("Swing Map","CV") and predicate in ("swing","di","counter"))
                            self.assertEqual(rejected,[("Five Elements","CV",z)] if survives else [],
                                             (route,mutation,rejected))

    def test_additional_route_specific_indicators_and_boundary(self):
        for side in (-1,1):
            starter=next(c for c in CASES if c[0]=="Starter")
            x,m,r,_=witness(starter,side)
            for flag in ("strong","rising"):
                broken=deepcopy(m);broken["modules"]["ADX"]["metrics"][flag]=False
                self.assertFalse(detect(x,broken,side,r)[0])
            contra=deepcopy(m);contra["modules"]["ADX"]["side"]=-side
            self.assertFalse(detect(x,contra,side,r)[0])
            momentum=next(c for c in CASES if c[0]=="Momentum Scalp")
            x,m,r,z=witness(momentum,side)
            # Exact threshold passes; epsilon inside is already tested above.
            self.assertEqual(detect(x,m,side,r)[0],[("Momentum Scalp","CV",z)])
            for name in ("Mars","Advanced RSI","Q"):
                bad=deepcopy(m);bad["modules"][name]["side"]=-side
                self.assertFalse(detect(x,bad,side,r)[0])
            # Swing CV needs DI alignment, not ADX strong/rising.
            swing=next(c for c in CASES if c[:2]==("Swing Map","CV"))
            x,m,r,z=witness(swing,side)
            m["modules"]["ADX"]["metrics"].update(strong=False,rising=False)
            self.assertEqual(detect(x,m,side,r)[0],expected_choices(swing,z))

    def test_route_support_no_undeclared_indicator_vote(self):
        skip={"Grid","ABC","Engine"}
        for side in (-1,1):
            base=dict(modules={k:dict(side=0,available=True,metrics={}) for k in CATALOG})
            for indicator in CATALOG:
                m=deepcopy(base)
                m["modules"][indicator]["side"]=side
                for route in SYSTEMS:
                    names=set(ROUTE_MODULES[route])-skip
                    v=route_support(m,route,side)
                    self.assertEqual(set(v["evidence"]),names)
                    expected=1/len(names) if indicator in names else 0
                    self.assertAlmostEqual(v["score"],expected,msg=f"{indicator}/{route}")
                m["modules"][indicator]["available"]=False
                for route in SYSTEMS:
                    v=route_support(m,route,side)
                    self.assertEqual(v["score"],0, (indicator,route))
                    self.assertNotIn(indicator,v["evidence"])

    def test_all_real_route_family_owner_and_common_score_floor(self):
        for case in CASES:
            for side in (-1,1):
                with self.subTest(route=case[0],family=case[1],side=side):
                    st,d,a,q=admitted_fixture(case,side)
                    # Exact common score and gap boundary, not a route bypass.
                    scores=d["suite"]["modules"]["Engine"]["metrics"]["research_v2"]
                    scores[str(side)]["tape_score"]=C.READY_SCORE
                    scores[str(-side)]["tape_score"]=C.READY_SCORE-C.DIRECTION_GAP
                    d["core"]=flow_review(d)
                    self.assertTrue(d["core"]["passed"][str(side)])
                    admit(st,q)
                    p=st["positions"]["X"]
                    self.assertEqual((p["signal"]["system"],p["signal"]["family"],p["side"]),(case[0],case[1],side))
                    self.assertGreaterEqual(p["risk"],C.RISK_MIN)
                    self.assertLessEqual(p["risk"],C.RISK_MAX)
                    self.assertLessEqual(p["leverage"],C.LEVERAGE)
                    self.assertEqual(p["signal"]["execution_review"]["sequence"],a["setup_id"])
                    self.assertGreaterEqual(p["net_rr"],C.MIN_NET_RR)
                    self.assertLessEqual(p["cost_r"],C.MAX_COST_R)
                    for score,gap in ((C.READY_SCORE-1,C.DIRECTION_GAP),(C.READY_SCORE,C.DIRECTION_GAP-1)):
                        st,d,a,q=admitted_fixture(case,side)
                        votes=d["suite"]["modules"]["Engine"]["metrics"]["research_v2"]
                        votes[str(side)]["tape_score"]=score
                        votes[str(-side)]["tape_score"]=score-gap
                        d["core"]=flow_review(d)
                        self.assertFalse(d["core"]["passed"][str(side)])
                        admit(st,q)
                        self.assertFalse(st["positions"])
                        self.assertEqual(d["reason"],"FLOW_READINESS")

    def test_shared_freshness_and_no_margin_across_all_routes(self):
        # One branch per distinct system, both directions. Gate cannot authorize
        # a stale/future BBO or a zero-free-margin final order.
        samples={c[0]:c for c in CASES}
        for case in samples.values():
            for side in (-1,1):
                st,d,a,q=admitted_fixture(case,side)
                stale=dict(q,asof=360)
                self.assertEqual(final_plan(st,"X",d,stale,100,364,100,1),(None,"BBO_UNAVAILABLE"))
                future=dict(q,received=365)
                self.assertEqual(final_plan(st,"X",d,future,100,364,100,1),(None,"BBO_UNAVAILABLE"))
                self.assertEqual(final_plan(st,"X",d,q,0,364,100,1),(None,"MARGIN"))
                self.assertFalse(st["positions"])

    def test_mixed_strategy_shared_rank_and_portfolio_constraints(self):
        specs=[("lower","Starter",60,1),("highest","Trend Rider",95,-1),("middle","Swing Map",80,1)]
        by_name={c[0]:c for c in CASES}
        st=None
        for k,name,score,side in specs:
            row,d,a,q=admitted_fixture(by_name[name],side)
            if st is None:
                st=deepcopy(row);st["rows"]={};st["scenarios"]={}
            d["engine"].update(long=score if side>0 else 20,short=score if side<0 else 20)
            a["setup_id"]+=f"/{k}"
            st["rows"][k]=d;st["scenarios"][k]={f"{name}/{d['family']}/{side}":a}
        admit(st,q)
        self.assertEqual(list(st["positions"]),["highest","middle"])
        self.assertEqual(st["rows"]["lower"]["reason"],"SLOTS")
        self.assertEqual({p["signal"]["system"] for p in st["positions"].values()},{"Trend Rider","Swing Map"})
        self.assertEqual(len(st["positions"]),C.SLOTS)
        self.assertLessEqual(sum(p["risk"] for p in st["positions"].values()),C.RISK_CAP+1e-10)
        self.assertNotIn("lower",st["used"])

    def test_shared_portfolio_cap_across_different_strategy_and_side(self):
        avenger=next(c for c in CASES if c[0]=="Avenger Flow")
        trend=next(c for c in CASES if c[0]=="Trend Rider")
        for side in (-1,1):
            st,d,a,q=admitted_fixture(avenger,side)
            d["risk_target"]=C.RISK_MAX
            admit(st,q)
            held=deepcopy(st["positions"]["X"])
            self.assertGreater(held["risk"],2.6)
            _,candidate,watch,_=admitted_fixture(trend,-side)
            st["rows"]["Y"]=candidate
            st["scenarios"]["Y"]={f"Trend Rider/PBV/{-side}":watch}
            admit(st,q)
            self.assertEqual(candidate["reason"],"RISK_CAP")
            self.assertEqual(st["positions"],{"X":held})
            self.assertNotIn("Y",st["used"])

    def test_legitimate_cotrigger_single_symbol_owner(self):
        swing=next(c for c in CASES if c[:2]==("Swing Map","CV"))
        five=next(c for c in CASES if c[:2]==("Five Elements","CV"))
        for side in (-1,1):
            x,m,r,z=witness(swing,side)
            choices,_=detect(x,m,side,r)
            self.assertEqual(choices,[("Five Elements","CV",z),("Swing Map","CV",z)])
            # Both native gate outcomes exist without forcing a route; the
            # separate synthetic owner transaction has one primary plan and
            # one compact same-symbol alternative.
            st,d,a,q=admitted_fixture(swing,side)
            _,other,b,_=admitted_fixture(five,side)
            other["zone"]=deepcopy(z)
            b["zone"]=dict(z,center=100)
            b["review_price"]["zone"]=deepcopy(z)
            d["alternatives"]=[{k:v for k,v in other.items() if k not in ("engine","suite","quote","core")}]
            st["scenarios"]["X"][f"Five Elements/CV/{side}"]=b
            admit(st,q)
            self.assertEqual(len(st["positions"]),1)
            held=deepcopy(st["positions"]["X"])
            self.assertEqual(held["signal"]["system"],"Swing Map")
            self.assertEqual(b["current_state"],"READY")
            self.assertEqual(st["used"]["X"],d["setup_bar"])
            admit(st,q)
            self.assertEqual(st["positions"],{"X":held})

    def test_route_specific_detector_conflict_does_not_poison_valid_alternative(self):
        sniper=next(c for c in CASES if c[:2]==("Sniper Entry","PBV"))
        starter=next(c for c in CASES if c[0]=="Starter")
        for side in (-1,1):
            st,d,a,q=admitted_fixture(sniper,side)
            _,other,b,_=admitted_fixture(starter,side)
            d["alternatives"]=[{k:v for k,v in other.items() if k not in ("engine","suite","core","quote")}]
            st["scenarios"]["X"][f"Starter/PBV/{side}"]=b
            d["core"]["measured"]["total"]=-side*20
            # M1 confirms; only Sniper has the explicit cumulative-flow veto.
            d["core"]["measured"]["last"]=side*10
            d["core"]["measured"]["blend"]=side*.1
            admit(st,q)
            p=st["positions"]["X"]
            self.assertEqual(p["signal"]["system"],"Starter")
            self.assertEqual(p["signal"]["execution_review"]["sequence"],b["setup_id"])
            self.assertEqual(d["plan_checks"][0]["reason"],"FLOW_DETECTOR")
            self.assertEqual(a["current_state"],"READY")
            self.assertEqual(len(st["positions"]),1)

    def test_formation_reaction_cannot_be_reused_as_zone_receipt(self):
        # The route stage receives only an observed zone. The native reaction
        # predicate cannot make a zone before its causally tagged formation.
        case=next(c for c in CASES if c[0]=="Momentum Scalp")
        for side in (-1,1):
            x,m,r,z=witness(case,side)
            z.update(known_at=900)
            a=Bar(780,100,100.2,99.8,100+.1*side,1)
            b=Bar(840,100,100.2,99.8,100+.1*side,1)
            later=Bar(900,100,100.2,99.8,100+.1*side,1)
            self.assertFalse(reaction(z,a,b,side,.2))
            x["reversal"]=z if reaction(z,a,b,side,.2) else None
            self.assertFalse(detect(x,m,side,r)[0])
            self.assertTrue(reaction(z,b,later,side,.2))
            x["reversal"]=z if reaction(z,b,later,side,.2) else None
            self.assertEqual(detect(x,m,side,r)[0],[("Momentum Scalp","CV",z)])


if __name__=="__main__":unittest.main()
