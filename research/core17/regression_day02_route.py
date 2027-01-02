"""Read-only exact immutable PAPER case regressions. No native engine import or IO.
Run after fetching the pinned commit objects from this repository; --refs lists them.
Historical snapshots are read in memory, never copied into fixtures or CI logs.
"""
import ast
from collections import Counter, defaultdict
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import types
from zoneinfo import ZoneInfo

BASE = "3ba3992c30a78f50f454b471df32c8edd60d5a69"
ROUTE = "WORKTREE"
# Source identity and expected owner-defensive outcome/strict-count only.
# No ledger, raw trade tape, user identifiers or account records in fixtures.
DELTA_CASES = (
    ("bb869bea0aeba73ca8b8816dcf09023be9836936", 7),
    ("ce899083cb4763548551ff1e36e541851ff0f161", 4),
    ("d67754efd6d59f24797175f187620c0eec8dc027", 8),
    ("d55479f0120b07ee1e2f90f3429ffdd3aed7b596", 6),
)
BTC_CASES = (
    "4b217a50db565c1c7fcc02b68a5d95156377a0a0",
    "7dc37f0dd9776729517d4189a84cd215f1384d80",
)
REFS = (BASE, *(r for r, _ in DELTA_CASES), *BTC_CASES)
ROOT = Path(__file__).resolve().parents[2]

def require(condition, code):
    if not condition:
        raise AssertionError(code)  # no financial/raw snapshot payload in logs

def blob(ref, path):
    require(ref in REFS, "unpinned ref")
    return subprocess.check_output(
        ["git", "show", ref + ":" + path], cwd=ROOT, text=True
    )

def read_state(ref, path="zenalgo_state.json"):
    return json.loads(blob(ref, path))

def names_only(ref, path, names, namespace):
    # Only named pure functions/constants are evaluated from exact source pins,
    # not module top-level initialization or imports.
    tree = ast.parse((ROOT/path).read_text() if ref==ROUTE else blob(ref, path), filename=path)
    tree.body = [n for n in tree.body if getattr(n, "name", None) in names or
                 (isinstance(n, ast.Assign) and
                  any(isinstance(t, ast.Name) and t.id in names for t in n.targets))]
    ast.fix_missing_locations(tree)
    exec(compile(tree, ref[:8]+":"+path, "exec"), namespace)

def load_exact():
    config = types.SimpleNamespace()
    # Pinned pure declarations and validation only, no import/network functions.
    exec(compile(blob(BASE, "zenalgo_config.py"), "zenalgo_config declarations", "exec"),
         config.__dict__)
    ns = dict(C=config, json=json, os=os, math=math,
              sha256=sha256, datetime=datetime, ZoneInfo=ZoneInfo,
              Decimal=Decimal, ROUND_CEILING=ROUND_CEILING, ROUND_FLOOR=ROUND_FLOOR)
    names_only(BASE, "zenalgo_systems.py", {"zone_side_ok","missing_plan"}, ns)
    names_only(BASE, "zenalgo_engine.py", {"grid","exit_value"}, ns)
    names_only(BASE, "zenalgo_defensive.py", {
        "BTC_FLAG","OI_FLAG","DELTA_FLAG","FLAG_NAMES","OFF_VALUES","flags",
        "_number","_positive","_integer","_dict","_near","_unknown","_direction",
        "_valid_quote","_point","_btc","_oi","_delta","evaluate"
    }, ns)
    a,b = (dict(ns) for _ in range(2))
    names_only(BASE, "zenalgo_timeline.py", {"account"}, a)
    names_only(ROUTE, "zenalgo_timeline.py", {"account"}, b)
    return ns, a["account"], b["account"]

@contextmanager
def isolated_flags(**values):
    previous = {k:os.environ.get(k) for k in values}
    try:
        os.environ.update(values)
        yield
    finally:
        for k,v in previous.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

def close(a,b):
    return isinstance(a,(int,float)) and isinstance(b,(int,float)) and math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-9)

def route_projection(account, s, symbol, row, tracking):
    book={"positions":deepcopy(s["positions"]),
          "scenarios":deepcopy(s.get("scenarios",{})),
          "defensive_admissions_v1":deepcopy(s["defensive_admissions_v1"])}
    prior=deepcopy(book)
    with isolated_flags(MOON_ROUTE_RECEIPTS_ENABLED="1" if tracking else "0"):
        account(book,{symbol:row},s["updated"])
    require(book["positions"]==prior["positions"] and book["scenarios"]==prior["scenarios"] and
            book["defensive_admissions_v1"]==prior["defensive_admissions_v1"],
            "diagnostic changed owner records")
    if tracking:
        saved=deepcopy(book)
        with isolated_flags(MOON_ROUTE_RECEIPTS_ENABLED="1"):
            account(book,{symbol:row},s["updated"])
        require(book==saved,"double counted on restart/repeat")
    return book["execution_audit"]["recent"]

def raw_low_count_proof(s, symbol, row, count):
    # Authoritative gate uses the closed minute; raw minute key is the OPEN.
    tape=row["suite"]["tape"]
    trigger=row["trigger_bar"]
    raw=s["moon_passive_data_proof_v1"][symbol]["oi"]["minutes"][str(trigger)]
    measure=[m for m in s["measurements"][symbol] if m["at"]==trigger+60]
    require(len(measure)==1,"missing exact minute measurement")
    m=measure[0]
    require(raw["symbol"]==symbol and raw["minute"]==trigger and tape["at"]==trigger+60 and
            raw["native_strict"] is False and tape["valid"] is False and
            m["valid"] is False and m["reason"]=="LOW_COUNT","minute identity or native strict state")
    cut=int(row["data_quality"]["decision_timestamp"]*1000)
    require((trigger+60)*1000<=raw["deals_received_ms"]<=raw["native_known_ms"]<=raw["observed_ms"]<=cut and
            (trigger+60)*1000<=raw["m1_received_ms"]<=raw["observed_ms"] and
            raw["native_known_ms"]==tape["known_ms"]==m["known_ms"] and
            raw["deals_received_ms"]==tape["flow_received_ms"]==m["flow_received_ms"],
            "original causal receipt clocks")
    prints=raw["prints"]
    require(len(prints)==count==m["trades"] and len({p[0] for p in prints})==count and
            all(trigger*1000<=p[1]<(trigger+60)*1000 and p[2] in (1,2) and p[3]>0 and
                raw["ohlcv"][2]<=p[4]<=raw["ohlcv"][1] for p in prints),
            "exact original trade IDs, count or minute sequence")
    buy=math.fsum(p[3] for p in prints if p[2]==1)
    sell=math.fsum(p[3] for p in prints if p[2]==2)
    require(close(buy,m["buy"]) and close(sell,m["sell"]) and
            m["delta"] is None and tape["delta"] is None and
            close(buy+sell,raw["ohlcv"][4]) and close(m["coverage"],1),
            "original raw volume proof")
    encoded=json.dumps({k:v for k,v in raw.items() if k!="sha256"},
                       allow_nan=False,separators=(",",":"),sort_keys=True).encode()
    require(sha256(encoded).hexdigest()==raw["sha256"],"original receipt content digest")

def gate_regressions(ns, old_account, new_account):
    wrong_selected=wrong_nonselected=extra_plan_owner_ids=0
    for ref,count in (*DELTA_CASES,*((r,None) for r in BTC_CASES)):
        s=read_state(ref)
        original=deepcopy(s)
        reason="M1_DELTA_UNCONFIRMED" if count is not None else "SHORT_BTC_UP"
        owner=[(k,d) for k,d in s["rows"].items() if reason in
               d.get("defensive_admission",{}).get("reasons",[])]
        require(len(owner)==1,"frozen terminal owner identity")
        symbol,row=owner[0]
        admission=row["defensive_admission"]
        recomputed=ns["evaluate"](row,row["side"],admission["evaluated_at"],admission["flags"])
        require(recomputed=={k:v for k,v in admission.items() if k!="evaluated_at"},
                "original actual owner receipt differed")
        if count is not None:
            tape=row["suite"]["tape"]
            require(tape["trades"]==count and count<ns["C"].TAPE_MIN_TRADES and close(tape["coverage"],1) and
                    recomputed["delta"]=={"status":"UNKNOWN","reason":"LOW_COUNT"},
                    "LOW_COUNT evidence changed")
            raw_low_count_proof(s,symbol,row,count)
        before=route_projection(old_account,s,symbol,row,False)
        require(before==route_projection(new_account,s,symbol,row,False),"OFF parity")
        after=route_projection(new_account,s,symbol,row,True)
        ident=(row["system"],row["family"],row["side"])
        previous=[r for r in before if (r["system"],r["family"],r["side"])==ident]
        require(len(previous)==1,"ambiguous legacy selected identity")
        wrong_selected+=int(previous[0]["reason"]!=reason)
        wrong_nonselected+=sum(r["reason"]==reason for r in before if
                               (r["system"],r["family"],r["side"])!=ident)
        cid=sha256(json.dumps([symbol,row.get("trigger_bar",row["bar"]),*ident,row["zone"]],
                              sort_keys=True).encode()).hexdigest()[:24]
        selected=[r for r in after if r.get("candidate_id")==cid]
        require(len(selected)==1 and selected[0]["reason"]==reason and selected[0]["evaluated"] is True,
                "candidate did not preserve selected terminal owner reason")
        require(sum(r["reason"]==reason for r in after)==1,
                "owner terminal reason duplicated on non-selected routes")
        require(selected[0]["owner_kind"]=="DEFENSIVE" and selected[0]["owner_evaluation_id"] and
                selected[0]["owner_evaluation_id"]!=selected[0]["plan_check_id"],"terminal owner ID distinct from plan")
        def candidate_id(name,family,side,z):
            return sha256(json.dumps([symbol,row.get("trigger_bar",row["bar"]),name,family,side,z],
                                     sort_keys=True).encode()).hexdigest()[:24]
        for p in after:
            actual=[r for r in row.get("plan_checks",[]) if
                    candidate_id(r["system"],r["family"],r["side"],r["zone"])==p["candidate_id"]]
            require([r["reason"] for r in p["plan_checks"]]==[r.get("reason") for r in actual],"actual plan revisions preserved")
            if actual and p["candidate_id"]!=cid and actual[-1].get("reason"):
                require(p["reason"]==actual[-1]["reason"],"true alternate reason lost")
        extra_plan_owner_ids+=sum(r.get("owner_evaluation_id") is not None
                                  for r in after if r.get("candidate_id")!=cid)
        require(s==original,"source ledger mutated during audit")
    require(wrong_selected==2 and wrong_nonselected==4,"baseline observed attribution defects not reproduced")
    print("R16-06: four exact LOW_COUNT + two exact BTC veto owner receipts; candidate selected reasons 6/6, false nonselected gate labels 0.")
    require(extra_plan_owner_ids==0,"nonterminal plan falsely identified as owner")
    print("6/6 unique terminal owner IDs, zero false nonselected IDs, all actual plan revisions retained and OFF parity.")

def main():
    ns, old_account, new_account = load_exact()
    gate_regressions(ns,old_account,new_account)
    print("Exact immutable route regression PASS. No exchange request, no production state mutation.")

if __name__=="__main__":
    if sys.argv[1:]==["--refs"]:
        print("\n".join(REFS))
    elif len(sys.argv)==1:
        main()
    else:
        raise SystemExit("usage: regression_day02_route.py [--refs]")
