"""Read-only audit of immutable MOON PAPER git snapshots (no exchange traffic).

Use explicit snapshot SHA list; no mutable head lookup inside the analysis.
Reports operations and native receipt evidence, not modeled trades or P&L forecasts.
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
import math
import statistics
import subprocess

def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def audit(states, base_sha):
    if not states:
        raise ValueError("empty immutable snapshot sequence")
    if len({sha for sha, _ in states}) != len(states):
        raise ValueError("duplicate snapshot SHA")
    base = states[0][1]
    prior = base
    rows = []
    entry_events = {}
    close_events = {}
    for sha, state in states:
        if state["ledger"] != base["ledger"] or state["schema"] != base["schema"] or state["start"] != base["start"]:
            raise ValueError(f"ledger identity changed: {sha}")
        if state["limits"] != base["limits"] or state["slots"] != base["slots"]:
            raise ValueError(f"limits changed: {sha}")
        if state["updated"] < prior["updated"]:
            raise ValueError(f"nonmonotonic snapshots: {sha}")
        if state["closed"][:len(prior["closed"])] != prior["closed"]:
            raise ValueError(f"closed ledger rewrite: {sha}")
        for row in state["closed"][len(prior["closed"]):]:
            ident=(row["symbol"],row["opened"],row["closed"])
            close_events[ident]={"symbol":row["symbol"],"side":row["side"],"net":row["net"],"reason":row["reason"],"opened":row["opened"],"closed":row["closed"],"snapshot":sha}
        for symbol, p in state["positions"].items():
            old=prior["positions"].get(symbol)
            if not old or old["opened"]!=p["opened"]:
                ident=(symbol,p["opened"])
                entry_events[ident]={"symbol":symbol,"side":p["side"],"risk":p["risk"],"entry":p["entry"],"opened":p["opened"],"snapshot":sha}
        health=state["health"]; watch=state.get("watch",{}).get("stats",{})
        plan=watch.get("planGapMs") or {}
        unbuffered=watch.get("unbufferedGapMs") or {}
        rows.append({"sha":sha,"updated":state["updated"],"revision":state.get("revision_sha"),
            "handoff":bool(state.get("handoff")),"assets":len(state.get("rows",{})),
            "http429":health.get("http429"),"requests":health.get("requests"),"scan_s":health.get("scan_seconds"),
            "plan_samples":plan.get("n",0),"plan_max_ms":plan.get("max"),
            "unbuffered_samples":unbuffered.get("n",0),"unbuffered_max_ms":unbuffered.get("max"),
            "start_delay_ms":watch.get("startDelayMs"),
            "risk":state["stats"].get("risk"),"balance":state["stats"].get("balance"),"closed":len(state["closed"])})
        prior=state
    post=[r for r in rows if r["revision"]==base_sha and not r["handoff"]]
    def measured(key): return [r[key] for r in post if _finite(r[key])]
    def summary(key):
        a=measured(key)
        return {"n":len(a),"median":statistics.median(a),"max":max(a)} if a else {"n":0,"median":None,"max":None}
    return {"base_revision":base_sha,"first_snapshot":states[0][0],"last_snapshot":states[-1][0],
        "ledger":base["ledger"],"baseline_closed":len(base["closed"]),"baseline_closed_hash":_digest(base["closed"]),
        "snapshots":len(states),"current_revision_nonhandoff":len(post),"rows":rows,
        "observations":{"scan_s":summary("scan_s"),"start_delay_ms":summary("start_delay_ms"),"plan_max_ms":summary("plan_max_ms"),
          "unbuffered_max_ms":summary("unbuffered_max_ms"),"plan_sample_sum":sum(r["plan_samples"] for r in post),
          "unbuffered_sample_sum":sum(r["unbuffered_samples"] for r in post),"all_7_assets":all(r["assets"]==7 for r in post) if post else None,
          "http429_total":sum(r["http429"] for r in post) if all(_finite(r["http429"]) for r in post) and post else None,
          "stored_risk_max":max(measured("risk"),default=None)},
        "new_observed_positions":list(entry_events.values()),"new_native_closures":list(close_events.values()),
        "final_stats":prior["stats"],"final_revision":prior["revision_sha"],"final_closed":len(prior["closed"]),
        "fast_execution_acceptance":"NOT_PROVEN: watch observations and preview are not executed entry receipts"}

def collect(revisions):
    previous = None
    for sha in revisions:
        if len(sha)!=40 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("full immutable SHA required")
        if previous is not None:
            parent=subprocess.check_output(["git","rev-parse",sha+"^1"],text=True).strip()
            if parent != previous:
                raise ValueError(f"noncontiguous first-parent chain: {sha}")
        yield sha,json.loads(subprocess.check_output(["git","show",sha+":zenalgo_state.json"]))
        previous=sha

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--revision",required=True);p.add_argument("snapshots",nargs="+")
    a=p.parse_args()
    print(json.dumps(audit(list(collect(a.snapshots)),a.revision),indent=2,allow_nan=False))
