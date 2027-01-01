"""Necessary sufficiency and causal split tests; no archive or exchange contact."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from research.mike_core10.backtest_gate import (
    RECEIPT_STREAMS, SYSTEMS, C, event_errors, snapshot_gate, walk_forward_gate,
)

A=10_000_000
CUTS=(A,A+100,A+200,A+300)
PROTOCOL=dict(strategy_revision="a"*40,candidate_manifest_sha256="b"*64,
              source_manifest_sha256="c"*64,pre_registered_at=1,
              selection_locked_at=2,holdout_unsealed_at=3,
              holdout_previously_used=False)


def event(route,number,d,path=None):
    idx=SYSTEMS.index(route)
    symbol,side,trigger=path or (C.SYMBOLS[idx%7],1 if idx<7 else -1,d//60*60)
    receipts={}
    for key,(kind,lookback) in RECEIPT_STREAMS.items():
        if kind=="feature":
            # Deliberately extend beyond minimum history, but only through d.
            step={"m1_ohlcv":60,"m5_ohlcv":300,"h1_ohlcv":3600,
                  "perp_deals":60,"spot_deals":60,"oi_history":1,
                  "cross_asset_context":3600,"spot_basis_stable":1,
                  "portfolio_state":1}[key]
            receipts[key]=dict(status="VERIFIED_CONTIGUOUS",sha256="d"*64,
                               start=d-lookback-3600,end=d//step*step,known=d)
        else:
            receipts[key]=dict(status="VERIFIED_CONTIGUOUS",sha256="d"*64,
                               start=d,end=d+5,known=d+7)
    return dict(route=route,event_id=str(number),path_id=f"{symbol}/{side}/{trigger}",
                symbol=symbol,side=side,trigger_close=trigger,
                revision_sha=PROTOCOL["strategy_revision"],source_manifest_sha256=PROTOCOL["source_manifest_sha256"],
                terminal="CLOSED",kind="NATIVE_EXECUTION_REPLAY",decision=d,
                label_end=d+5,label_known=d+7,receipts=receipts,
                entry_bbo_exchange=d-1,entry_bbo_received=d)


class BacktestGate(unittest.TestCase):
    def test_all_routes_minimums_and_no_metrics_claim(self):
        rows=[event(route,i,CUTS[i]+10) for route in SYSTEMS for i in range(3)]
        self.assertFalse(walk_forward_gate(rows,CUTS,A-1,PROTOCOL)["all_routes_eligible"])
        result=walk_forward_gate(rows,CUTS,A-1,PROTOCOL,(1,1,1))
        self.assertTrue(result["all_routes_eligible"])
        self.assertEqual(result["status"],"ELIGIBLE_FOR_INDEPENDENT_REPLAY")
        self.assertIsNone(result["performance_metrics"])
        self.assertEqual(result["combined_path_counts"],[10,10,10])

    def test_missing_history_proxy_and_causal_funding(self):
        row=event(SYSTEMS[0],0,A+10)
        self.assertEqual(event_errors(row),[])
        proxy=copy.deepcopy(row);proxy["kind"]="OHLCV_CHART_ONLY"
        self.assertIn("PROXY_OR_UNCLASSIFIED",event_errors(proxy))
        missing=copy.deepcopy(row);del missing["receipts"]["bbo_execution"]
        self.assertIn("UNVERIFIED/bbo_execution",event_errors(missing))
        future=copy.deepcopy(row);future["receipts"]["perp_deals"]["known"]+=1
        self.assertIn("CLOCK/perp_deals",event_errors(future))
        stale=copy.deepcopy(row);stale["entry_bbo_exchange"]=A-100
        self.assertIn("ENTRY_BBO_CLOCK",event_errors(stale))
        label=copy.deepcopy(row);label["receipts"]["funding_settlements"]["end"]=A+11
        self.assertIn("LABEL_COVERAGE/funding_settlements",event_errors(label))
        warmup=copy.deepcopy(row);warmup["receipts"]["m5_ohlcv"]["start"]=A+9
        self.assertIn("COVERAGE/m5_ohlcv",event_errors(warmup))
        open_trade=copy.deepcopy(row);open_trade["terminal"]="OPEN"
        self.assertIn("NOT_MATURE_CLOSURE",event_errors(open_trade))
        forged=copy.deepcopy(row);forged["path_id"]="arbitrary"
        self.assertIn("MARKET_PATH_ID",event_errors(forged))
        unfrozen=copy.deepcopy(row);unfrozen["revision_sha"]="f"*40
        self.assertEqual(walk_forward_gate([unfrozen],CUTS,A-1,PROTOCOL)["exclusions"]["UNFROZEN_EVENT_VERSION"],1)

    def test_label_purge_duplicate_path_and_cross_route_leak(self):
        r=SYSTEMS[0]
        same=(C.SYMBOLS[0],1,(A+10)//60*60)
        a=event(r,1,A+10,path=same)
        later=event(SYSTEMS[1],2,A+210,path=same)
        edge=event(r,3,A+93) # label_known exactly train boundary
        one=(C.SYMBOLS[0],1,(A+110)//60*60)
        b=event(r,4,A+110,path=one)
        c=event(r,5,A+120,path=one)
        bad=event(r,6,A+130)
        conflict=copy.deepcopy(bad);conflict["path_id"]="conflict"
        result=walk_forward_gate([a,later,edge,b,b,c,bad,conflict],CUTS,A-1,PROTOCOL,(1,1,1))
        self.assertEqual(result["counts"][r],[0,1,0])
        self.assertEqual(result["counts"][SYSTEMS[1]],[0,0,0])
        self.assertEqual(result["combined_path_counts"],[0,1,0])
        for k,n in {"PURGED_LABEL_OVERLAP":1,"CROSS_SPLIT_PATH":1,
                    "DUPLICATE_PATH":1,"DUPLICATE_EVENT_ID":1,"CONFLICTING_EVENT_ID":2}.items():
            self.assertEqual(result["exclusions"][k],n)

    def test_no_post_selection_or_previously_used_holdout(self):
        for protocol in (dict(PROTOCOL,holdout_previously_used=True),
                         dict(PROTOCOL,selection_locked_at=4),
                         dict(PROTOCOL,candidate_manifest_sha256="")):
            with self.assertRaises(ValueError):
                walk_forward_gate([],CUTS,A-1,protocol)
        with self.assertRaises(ValueError):
            walk_forward_gate([],CUTS,CUTS[1],PROTOCOL)
        with self.assertRaises(ValueError):
            walk_forward_gate([], [1,2,2,3], A-1, PROTOCOL)

    def test_manifest_mismatch_before_interpretation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);sha="a"*40
            (p/(sha+".json")).write_text(json.dumps({}))
            m=p/"manifest";m.write_text(sha+" "+"b"*40+"\n")
            with self.assertRaisesRegex(ValueError,"blob mismatch"):
                snapshot_gate(p,m)

if __name__=="__main__":unittest.main()
