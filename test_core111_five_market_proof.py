from copy import deepcopy
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zenalgo_config as C
from zenalgo import cycle
from zenalgo_delta import Bar
from zenalgo_fixture import Fixture
from zenalgo_five_market_proof import FLAG, attach, futures_url, market_receipts, spot_url
from test_core101_five_sources import sample


def proof_inputs():
    d,h,decision,frame=sample()
    end=d["trigger_bar"]+60
    frame.update(now=int(decision),contract=.1)
    # Avoid floating conversion artifacts: values exactly represented in the
    # actual native Market.bars -> frames multiplier path, then compare exact.
    tail=frame["m1"][-C.SPIKE_LOOKBACK-1:]
    raw={k:[] for k in ("time","open","high","low","close","vol")}
    for b in tail:
        for key,v in zip(raw,[b.t,b.o,b.h,b.l,b.c,b.v/.1]):
            raw[key].append(v)
    cache={futures_url("SOL_USDT",end):raw}
    b=frame["spot"][end-60]
    d["engine"]["flow"]["basis"]=h[-1]["basis"]=tail[-1].c/b.c-1
    cache[spot_url("SOL_USDT",end)]=[[b.t*1000,b.o,b.h,b.l,b.c,b.v]]
    stable=frame["stable"]
    cache[spot_url("USDC_USDT",end)]=[[(end-60)*1000,stable,stable,stable,stable,10]]
    rec={k:end*1000+120+i*50 for i,k in enumerate(cache)}
    feed=SimpleNamespace(now=int(decision),cache=cache,receipts_ms=rec)
    return d,h,decision,frame,feed


class FiveMarketProof(unittest.TestCase):
    def test_three_exact_source_clocks_and_combined_current_count(self):
        d,h,decision,f,feed=proof_inputs()
        r=market_receipts(feed,"SOL_USDT",f,d,int(decision*1000))
        self.assertEqual([x["actual_known_ms"] for x in r.values()],[
            feed.receipts_ms[futures_url("SOL_USDT",d["trigger_bar"]+60)],
            max(feed.receipts_ms[futures_url("SOL_USDT",d["trigger_bar"]+60)],
                feed.receipts_ms[spot_url("SOL_USDT",d["trigger_bar"]+60)]),
            feed.receipts_ms[spot_url("USDC_USDT",d["trigger_bar"]+60)]])
        before=deepcopy(d)
        with patch.dict(os.environ,{FLAG:"1"},clear=True):
            self.assertTrue(attach(dict(measurements={"SOL_USDT":h}),"SOL_USDT",d,f,feed,decision))
        result=d["suite"]["modules"]["Five Elements"]["metrics"].pop("research_v6_market_sources")
        self.assertEqual(result["market_current_clock_count"],3)
        self.assertEqual(result["combined_current_factor_clock_count"],5)
        self.assertEqual(result["independent_exact_oi_flow"],"UNKNOWN")
        self.assertEqual(result["vendor_parity"],"UNKNOWN")
        self.assertEqual(d,before)
        self.assertTrue(all(x["clocked_n"]==0 and x["clocked_subset_z"] is None for x in result["z_provenance"].values()))
        self.assertEqual(set(h[-1]["five_market_receipt"]),{"volume","basis","stable"})
        self.assertTrue(all("five_market_receipt" not in r for r in h[:-1]))

    def test_mismatched_future_duplicate_and_missing_cache_not_certified(self):
        end=proof_inputs()[0]["trigger_bar"]+60
        future=futures_url("SOL_USDT",end)
        spot=spot_url("SOL_USDT",end)
        stable=spot_url("USDC_USDT",end)
        for scenario,target in [("clock missing",future),("future stamp",future),
                                ("volume mismatch",future),("duplicate",future),("shape",future),
                                ("spot mismatch",spot),("stable mismatch",stable)]:
            with self.subTest(scenario=scenario):
                d,h,decision,f,feed=proof_inputs()
                if scenario=="clock missing":feed.receipts_ms.pop(target)
                if scenario=="future stamp":feed.receipts_ms[target]=int(decision*1000)+1
                if scenario=="volume mismatch":feed.cache[target]["vol"][-1]+=10
                if scenario=="duplicate":
                    for v in feed.cache[target].values():v.append(v[-1])
                if scenario=="shape":feed.cache[target]["close"].append(0)
                if scenario=="spot mismatch":feed.cache[target][0][4]+=.01
                if scenario=="stable mismatch":feed.cache[target][0][4]+=.01
                r=market_receipts(feed,"SOL_USDT",f,d,int(decision*1000))
                if target==future:
                    self.assertIsNone(r["volume"]["actual_known_ms"])
                    self.assertIsNone(r["basis"]["actual_known_ms"])
                    self.assertIsNotNone(r["stable"]["actual_known_ms"])
                elif target==spot:
                    self.assertIsNone(r["basis"]["actual_known_ms"])
                    self.assertIsNotNone(r["volume"]["actual_known_ms"])
                else:
                    self.assertIsNone(r["stable"]["actual_known_ms"])
                    self.assertIsNotNone(r["basis"]["actual_known_ms"])

    def test_off_and_same_minute_invalidated_proof(self):
        d,h,decision,f,feed=proof_inputs()
        state=dict(measurements={"SOL_USDT":h})
        old=deepcopy((state,d))
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(attach(state,"SOL_USDT",d,f,feed,decision))
        self.assertEqual((state,d),old)
        with patch.dict(os.environ,{FLAG:"1"},clear=True):
            attach(state,"SOL_USDT",d,f,feed,decision)
            self.assertTrue(h[-1]["five_market_receipt"])
            feed.receipts_ms={}
            attach(state,"SOL_USDT",d,f,feed,decision)
        self.assertNotIn("five_market_receipt",h[-1])
        r=d["suite"]["modules"]["Five Elements"]["metrics"]["research_v6_market_sources"]
        self.assertEqual(r["market_current_clock_count"],0)

    def test_no_late_history_clock_or_value_mismatch(self):
        d,h,decision,f,feed=proof_inputs()
        # Prior source clock later than the current decision is not usable.
        prev=h[-2]
        prev["five_market_receipt"]={"stable":dict(status="CLOCKED_USDC_USDT_PROXY_NOT_FIAT",
                     actual_known_ms=int(decision*1000)+1,nominal_close=prev["at"],value=prev["stable"])}
        h[-1]["stable"]+=.01
        with patch.dict(os.environ,{FLAG:"1"},clear=True):
            attach(dict(measurements={"SOL_USDT":h}),"SOL_USDT",d,f,feed,decision)
        r=d["suite"]["modules"]["Five Elements"]["metrics"]["research_v6_market_sources"]
        self.assertEqual(r["market_current_clock_count"],2)
        self.assertEqual(r["market_sources"]["stable"]["status"],"LEDGER_VALUE_MISMATCH")
        self.assertEqual(r["z_provenance"]["stable"]["clocked_n"],0)

    def test_fail_safe_no_partial_receipt(self):
        d,h,decision,f,feed=proof_inputs()
        with patch.dict(os.environ,{FLAG:"1"},clear=True),patch(
           "zenalgo_indicator_diagnostics.five_factor_sources",side_effect=RuntimeError("fixture")):
            self.assertTrue(attach(dict(measurements={"SOL_USDT":h}),"SOL_USDT",d,f,feed,decision))
        self.assertNotIn("five_market_receipt",h[-1])
        self.assertEqual(d["suite"]["modules"]["Five Elements"]["metrics"]["research_v6_market_sources"],{"status":"DIAGNOSTIC_ERROR"})

    def test_native_fixture_cycle_no_requests_or_decision_delta(self):
        from zenalgo import fresh
        class ReceiptFixture(Fixture):
            def get(self,path,**params):
                from urllib.parse import urlencode
                data=super().get(path,**params)
                url="https://api.mexc.com/api/"+("v3/" if path=="klines" else "v1/contract/")+path
                if params:url+="?"+urlencode(params)
                self.receipts_ms[url]=self.now*1000
                return data
        a=fresh();b=deepcopy(a)
        # Native fixture uses deterministic data; source-clock metadata is the
        # only sanctioned difference. Strip only newly introduced receipt fields.
        fa,fb=ReceiptFixture(),ReceiptFixture()
        with patch.dict(os.environ,{},clear=True):a=cycle(a,fa)
        with patch.dict(os.environ,{FLAG:"1"},clear=True):b=cycle(b,fb)
        self.assertEqual(fa.calls,fb.calls)
        self.assertEqual(a["positions"],b["positions"]);self.assertEqual(a["closed"],b["closed"])
        proven=0
        for k,d in b["rows"].items():
            if "suite" not in d:continue
            r=d["suite"]["modules"]["Five Elements"]["metrics"].pop("research_v6_market_sources")
            proven+=r.get("market_current_clock_count",0)
            for row in b["measurements"][k]:row.pop("five_market_receipt",None)
        self.assertGreater(proven,0)
        # Nonfinancial wall clock fields are not compared across separate runs.
        self.assertEqual(a["rows"],b["rows"])
        self.assertEqual(a["measurements"],b["measurements"])


if __name__=="__main__":unittest.main()
