"""Regression for the opt-in retry of a causally newer native route."""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

import zenalgo_config as C
from zenalgo_route_retry import FLAG, newer_alternatives
from zenalgo_core import final_plan
from test_trading_core import scenario
from test_zenalgo import Q


class UsedRouteRetry(unittest.TestCase):
    def test_default_off_and_strict_chronology(self):
        row=dict(side=1,setup_bar=0,alternatives=[
            dict(side=1,setup_bar=0), dict(side=1,setup_bar=-60),
            dict(side=-1,setup_bar=120), dict(side=True,setup_bar=120), dict(side=1.0,setup_bar=120), dict(side=1,setup_bar=True),
            dict(side=1,setup_bar=360), dict(side=1,setup_bar=120),
            dict(side=1,setup_bar=300), dict(side=1)])
        original=deepcopy(row)
        with patch.dict(os.environ,{FLAG:"false"}):
            self.assertIsNone(newer_alternatives(row,0,300))
        with patch.dict(os.environ,{FLAG:"true"}):
            self.assertEqual([a["setup_bar"] for a in newer_alternatives(row,0,300)],[120,300])
            self.assertIsNone(newer_alternatives(row,60,300))
            self.assertEqual(newer_alternatives(dict(row,alternatives=[]),0,300),[])
            self.assertEqual(newer_alternatives(dict(row,setup_bar=True),1,300),[])
            self.assertEqual(newer_alternatives(dict(row,setup_bar=0.0),0,300),[])
        self.assertEqual(row,original)

    def test_final_plan_checks_each_native_alternative(self):
        for side in (1,-1):
            state,row,_,q=scenario(side)
            # A used M5 winner plus an earlier valid-looking alternate. The
            # latter cannot be proven unused, and must not be accepted first.
            row.update(setup_bar=240)
            state["used"]["X"]=240
            older=dict(row,system="Starter",family="PBV",setup_bar=180)
            newer=dict(row,system="Trend Rider",family="PBV",setup_bar=300)
            row["alternatives"]=[older,newer]
            with patch.dict(os.environ,{FLAG:"true"}):
                position,reason=final_plan(state,"X",row,q,100,364,100,1)
            self.assertIsNone(reason)
            self.assertEqual((row["system"],row["setup_bar"]),("Trend Rider",300))
            self.assertEqual([r.get("reason") for r in row["plan_checks"]],["USED",None])
            self.assertTrue(row["execution_review"]["used_route_retry"])
            self.assertLessEqual(position["risk"],C.RISK_MAX)
            self.assertLessEqual(position["cost_r"],C.MAX_COST_R)
            self.assertGreaterEqual(position["net_rr"],C.MIN_NET_RR)
            self.assertEqual(state["used"]["X"],240)
            self.assertFalse(state["positions"])
            # Once that same setup was used, an equal/older plan cannot retry.
            state["used"]["X"]=300
            with patch.dict(os.environ,{FLAG:"true"}):
                self.assertEqual(final_plan(state,"X",row,q,100,364,100,1),(None,"USED"))

    def test_actual_market_owner_old_vs_new(self):
        from zenalgo_fixture import Fixture
        from zenalgo import cycle, fresh
        from zenalgo_market import Market
        from zenalgo_engine import analyze
        now=1798462805
        key=C.SYMBOLS[0]
        old_setup=now-305
        new_setup=now-65
        for enabled in ("false","true"):
            with self.subTest(enabled=enabled):
                feed=Market(now)
                fixture=Fixture(now)
                feed.request=fixture.request
                state=fresh()
                state["used"][key]=old_setup
                quote=dict(Q,asof=now+.1,received=now+.2,via="push.depth.full")
                def inject(*args):
                    row=analyze(*args)
                    if args[-1]["symbol"]!=key:
                        row.update(status="WAIT_AREA")
                        return row
                    px=args[-1]["m1"][-1].c
                    quote.update(price=px,bid=px-.01,ask=px+.01)
                    zone=dict(name="M5",lo=px-1,hi=px+1)
                    common=dict(side=1,status="READY",risk_target=2.5,sl=px-2,tp=px+7,reason=None)
                    alt=dict(common,system="Starter",family="PBV",proof="PBV",
                             zone=dict(zone,name="TEST"),setup_bar=new_setup)
                    row.update(common,system="Five Elements",family="TV",zone=zone,
                               setup_bar=old_setup,alternatives=[alt])
                    row["engine"]["sides"]["1"]["score"]=70
                    row["engine"]["sides"]["-1"]["score"]=40
                    return row
                with patch("time.time",return_value=now) as clock, patch("zenalgo.analyze",side_effect=inject), patch.dict(os.environ,{FLAG:enabled}):
                    def refreshed(*args,after):
                        self.assertEqual(after,now)
                        clock.return_value=quote["received"]
                        return quote
                    with patch("zenalgo.refresh",side_effect=refreshed) as refresh_mock:
                        result=cycle(state,feed)
                if enabled=="false":
                    self.assertNotIn(key,result["positions"])
                    self.assertEqual(result["rows"][key]["reason"],"USED")
                    refresh_mock.assert_not_called()
                    self.assertEqual(result["used"][key],old_setup)
                else:
                    self.assertIn(key,result["positions"],result["rows"][key].get("reason"))
                    self.assertEqual(result["positions"][key]["signal"]["system"],"Starter")
                    self.assertEqual(result["used"][key],new_setup)
                    self.assertTrue(result["positions"][key]["signal"]["execution_review"]["used_route_retry"])
                    refresh_mock.assert_called_once()
                    self.assertLessEqual(result["stats"]["risk"],C.RISK_CAP)
                    self.assertLessEqual(len(result["positions"]),C.SLOTS)


if __name__=="__main__":
    unittest.main()
