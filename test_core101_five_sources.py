"""CORE10.1 passive Five Elements/source-proof regressions."""
import copy
import os
from statistics import mean, pstdev
import unittest
from unittest.mock import patch
import zenalgo_config as C
from zenalgo_delta import Bar
from zenalgo_indicator_diagnostics import FIVE_SOURCE_FLAG, attach_five_sources, five_factor_sources


def sample():
    base=1800000000
    h=[]
    for i in range(31):
        end=base+i*60
        buy,sell=60+i,40
        h.append(dict(at=end,valid=True,reason=None,via="REST",buy=buy,sell=sell,
            delta=buy-sell,trades=20,ohlcv=[100,101,99,100,buy+sell],
            flow_received_ms=end*1000+50,known_ms=end*1000+100,
            first_verified_ms=end*1000+100,first_observed_ms=end*1000+100,
            volume=buy+sell,oi=1000+i,exchange_time=end+.2,received=end+.5,
            quote_time=end,basis=.001+i*.00001,stable=1+i*.00001))
    current=h[-1];end=current["at"];decision=end+2
    tape=dict(current,source="DEALS",spot_buy=80,spot_sell=20,spot_delta=60,
              spot_coverage=1.0,spot_ratio_actual=.6)
    prior=h[:-1]
    z={k:(current[k]-mean(r[k] for r in prior))/pstdev(r[k] for r in prior)
       for k in ("delta","volume","oi","basis","stable")}
    volume=current["volume"]/mean(r["volume"] for r in prior[-C.SPIKE_LOOKBACK:])
    d=dict(trigger_bar=end-60,engine=dict(flow=dict(volume=volume,basis=current["basis"]),
           stable=current["stable"],sides={str(s):dict(votes={k:s==1 for k in z}) for s in (-1,1)}),
           quote=dict(asof=current["exchange_time"],received=current["received"],oi=current["oi"]),
           oi=dict(valid=True,oi=current["oi"],previous_oi=prior[-1]["oi"]),
           suite=dict(tape=tape,modules={"Five Elements":{"metrics":{"z":z}}}))
    f=dict(m1=[Bar(r["at"]-60,100,101,99,100,r["volume"]) for r in h],
        spot={end-60:Bar(end-60,100,101,99,100/(1+current["basis"]),100)},
        stable=current["stable"])
    return d,h,decision,f


class FiveSources(unittest.TestCase):
    def test_finite_z_not_all_factor_clocks(self):
        d,h,now,f=sample()
        r=five_factor_sources(d,h,now,f)
        self.assertEqual(r["native_non_null_z"],5)
        self.assertEqual(r["clocked_factor_count"],2)
        self.assertEqual(r["source"]["volume"]["status"],"CLOSED_PREFIX_NO_RAW_SOURCE_CLOCK")
        self.assertEqual(r["source"]["basis"]["status"],"CLOSED_PAIR_NO_RAW_SOURCE_CLOCK")
        self.assertEqual(r["source"]["stable"]["status"],"USDC_PROXY_NO_RAW_SOURCE_CLOCK")
        self.assertEqual(r["source"]["delta"]["status"],"EXACT_STRICT_WINDOWS_CLOCKED")
        self.assertEqual(r["source"]["oi"]["status"],"CLOCKED_QUOTE_PAIR_NOT_CONTINUOUS")
        self.assertEqual(r["spot_components"]["status"],"MATCHED_COMPONENTS_NO_SOURCE_CLOCK")
        self.assertTrue(all(x["same_native_distribution"] for x in r["z_provenance"].values()))
        self.assertTrue(all(r["z_provenance"][k]["clock_only_z"] is None for k in ("volume","basis","stable")))
        self.assertEqual(r["z_provenance"]["delta"]["clock_proven_observations"],30)
        self.assertEqual(r["z_provenance"]["oi"]["clock_proven_observations"],30)

    def test_later_or_missing_tape_clock_not_strict(self):
        d,h,now,f=sample()
        h[-4]["first_verified_ms"]=int(now*1000)+1
        r=five_factor_sources(d,h,now,f)
        self.assertEqual(r["native_non_null_z"],5)
        self.assertEqual(r["source"]["delta"]["status"],"CLOCK_OR_SOURCE_UNPROVEN")
        self.assertIsNone(r["source"]["delta"]["actual_known_ms"])
        self.assertEqual(r["clocked_factor_count"],1)
        h[-4]["first_verified_ms"]=h[-4]["known_ms"]
        h[-4]["known_ms"]=int(now*1000)+1
        x=five_factor_sources(d,h,now,f)
        self.assertEqual(x["source"]["delta"]["status"],"NOT_YET_KNOWN")

    def test_stale_spot_alias_arithmetic_failure_and_source_mismatch(self):
        d,h,now,f=sample()
        # Same-minute retained historical ratio cannot stand in for current
        # buys/sells. Old flow assembly could leave only those historical keys.
        del d["suite"]["tape"]["spot_buy"]
        del d["suite"]["tape"]["spot_sell"]
        r=five_factor_sources(d,h,now,f)
        self.assertEqual(r["spot_components"]["status"],"MISSING_CURRENT_COMPONENTS")
        self.assertIsNone(r["spot_components"]["ratio"])
        f["spot"]={}
        f["stable"]+=.001
        r=five_factor_sources(d,h,now,f)
        self.assertEqual(r["source"]["basis"]["status"],"SOURCE_PAIR_MISSING")
        self.assertEqual(r["source"]["stable"]["status"],"UNAVAILABLE_OR_MISMATCH")
        self.assertIsNone(r["source"]["basis"]["actual_known_ms"])

    def test_causal_prefix_and_quote_pair(self):
        d,h,now,f=sample()
        r=five_factor_sources(d,h,now,f)
        later=dict(h[-1],at=h[-1]["at"]+60)
        self.assertEqual(r,five_factor_sources(d,h+[later,later],now,f))
        h[-2]["received"]=now+1
        broken=five_factor_sources(d,h,now,f)
        self.assertEqual(broken["source"]["oi"]["status"],"POINT_OR_PAIR_UNPROVEN")
        self.assertEqual(broken["clocked_factor_count"],1)
        # Repeated eligible minute cannot establish a unique causal record.
        self.assertEqual(five_factor_sources(d,h+[h[-1]],now,f)["status"],
                         "CURRENT_RECEIPT_MISSING_OR_DUPLICATE")

    def test_flag_unchanged_and_fail_safe(self):
        d,h,now,f=sample();before=copy.deepcopy(d)
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(attach_five_sources(d,h,now,f));self.assertEqual(d,before)
        with patch.dict(os.environ,{FIVE_SOURCE_FLAG:"1"},clear=True):
            self.assertTrue(attach_five_sources(d,h,now,f))
        receipt=d["suite"]["modules"]["Five Elements"]["metrics"].pop("research_v5_sources")
        self.assertEqual(receipt["clocked_factor_count"],2)
        self.assertEqual(d,before)
        with patch.dict(os.environ,{FIVE_SOURCE_FLAG:"1"},clear=True),patch(
            "zenalgo_indicator_diagnostics.five_factor_sources",side_effect=RuntimeError("fixture")):
            self.assertTrue(attach_five_sources(d,h,now,f))
        self.assertEqual(d["suite"]["modules"]["Five Elements"]["metrics"]["research_v5_sources"],
                         {"status":"DIAGNOSTIC_ERROR"})
        del d["suite"]["modules"]["Five Elements"]["metrics"]["research_v5_sources"]
        self.assertEqual(d,before)

if __name__=="__main__":unittest.main()
