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
SUMMARY = "86dbf861042e7839571c639e602f3319a2c33ab7"
COHORT = "310da50fc23efcc046c4bff019e5272e396a90c8"
REWARD = "WORKTREE"
LATEST = "6b092ec652864c87e5cafc6312c288faec8bf82d"
PRE_LINK = "2167ebda2f89ea4cd2f20e6eb26d344b4cda1155"
POST_LINK = "7fa2d4a9683bdb5939d7186df21051b94c59904e"
HISTORY = (
    "2b8c79cd700b1f71172cbc38a05938c105506dd9",
    "ec1cc136324ac7305f313e228c42a9480530acf0",
    "e6c4ceeebb59a976fcd52974f730b78556c98a01",
    "208f6804baa009e0f72e046770c9cd70f0d5c62d",
    PRE_LINK, POST_LINK, LATEST,
)
REFS = (BASE,SUMMARY,COHORT,*HISTORY)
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
    tree = ast.parse((ROOT/path).read_text() if ref==REWARD else blob(ref, path), filename=path)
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
    c,d = (dict(ns) for _ in range(2))
    names_only(BASE, "zenalgo_adapter.py", {"export"}, c)
    names_only(REWARD, "zenalgo_adapter.py", {"entry_reward","export"}, d)
    labels = types.ModuleType("zenalgo_checks")
    names_only(BASE, "zenalgo_checks.py", {"LABELS"}, labels.__dict__)
    return ns, c["export"], d["export"], labels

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

def canon_id(p):
    return p["symbol"], p["side"], p["opened"]*1000, p["closed"]*1000

def public_id(p):
    return p["symbol"], p["side"], p["opened_ts"], p["closed_ts"]

def unique(rows, key):
    out={key(p):p for p in rows}
    require(len(out)==len(rows),"duplicate closed identity")
    return out

def close(a,b):
    return isinstance(a,(int,float)) and isinstance(b,(int,float)) and math.isclose(
        a,b,rel_tol=1e-10,abs_tol=1e-9
    )

def canonical_fields(p):
    return tuple(p[k] for k in ("entry","exit","net","risk","net_rr","qty","sl","tp",
                                 "entry_fee","exit_fee","funding","reason"))

def public_economics(canonical, public):
    require(set(canonical)==set(public),"canonical/public identity set")
    for k,p in canonical.items():
        q=public[k]
        require(q["net_usd"]==p["net"] and q["entry"]==p["entry"] and
                q["exit"]==p["exit"] and q["reason"]==p["reason"],
                "actual net or terminal economics drift")
        net=p["side"]*p["qty"]*(p["exit"]-p["entry"])-p["entry_fee"]-p["exit_fee"]-p["funding"]
        require(close(net,p["net"]), "canonical net formula")

def dashboard_regressions(old_export, new_export, labels):
    latest=read_state(LATEST)
    terminal=unique(latest["closed"],canon_id)
    require(len(terminal)==52,"frozen latest closure count changed")
    actual_rewards={}; corrected={}; affected=set(); pre=None; post=None
    latest_pub=unique(read_state(LATEST,"multi_scanner_state.json")["closed_history"],public_id)
    original_labels=sys.modules.get("zenalgo_checks")
    sys.modules["zenalgo_checks"]=labels
    try:
        for ref in HISTORY:
            s=read_state(ref)
            original=deepcopy(s)
            expected=unique(s["closed"],canon_id)
            stored=unique(read_state(ref,"multi_scanner_state.json")["closed_history"],public_id)
            public_economics(expected,stored)
            require(set(expected)<=set(terminal),"history not subset of frozen final")
            for k,p in expected.items():
                require(canonical_fields(p)==canonical_fields(terminal[k]),"canonical historical revision")
                actual_rewards[k]=stored[k]["sizing"]["reward_usdt"]
                require(math.isfinite(actual_rewards[k]),"unavailable stored planned reward")
                if actual_rewards[k]!=latest_pub[k]["sizing"]["reward_usdt"]:
                    affected.add(k)
            # Original entry point reproduces the immutable public reward, and
            # the candidate OFF branch is identical to that entry point.
            with isolated_flags(MOON_ENTRY_REWARD_ENABLED="0"):
                base=old_export(s)[0]
                off=new_export(s)[0]
            require(base==off,"candidate OFF not equivalent")
            base_rows=unique(base["closed_history"],public_id)
            public_economics(expected,base_rows)
            for k,p in base_rows.items():
                require(close(p["sizing"]["reward_usdt"],stored[k]["sizing"]["reward_usdt"]),
                        "legacy projection did not reproduce immutable snapshot")
            with isolated_flags(MOON_ENTRY_REWARD_ENABLED="1"):
                on=new_export(s)[0]
            on_rows=unique(on["closed_history"],public_id)
            public_economics(expected,on_rows)
            require(on["active"]==base["active"],"open projection changed")
            for k,p in expected.items():
                val=on_rows[k]["sizing"]["reward_usdt"]
                require(close(val,p["risk"]*p["net_rr"]) and on_rows[k]["sizing"]["reward_basis"]=="ENTRY_PLAN","wrong planned entry reward or basis")
                if k in corrected:
                    require(corrected[k]==val,"planned reward stale across snapshots")
                corrected[k]=val
            require(s==original,"canonical ledger mutated by export")
            if ref==PRE_LINK:
                pre=stored
            if ref==POST_LINK:
                post=stored
        require(pre is not None and post is not None,"required drift cuts absent")
        original_five={k for k in pre.keys()&post.keys()
                       if k[0]=="LINK_USDT" and pre[k]["sizing"]["reward_usdt"]!=post[k]["sizing"]["reward_usdt"]}
        require(len(original_five)==5,"five original LINK drift witnesses")
        require(Counter(k[0] for k in affected)==Counter({
            "SUI_USDT":10,"LINK_USDT":5,"APT_USDT":4,"ORDI_USDT":2,"NEAR_USDT":2}),
                "23 historical drift witnesses")
        require(len(corrected)==52,"all closed plans invariant")
        # All 52 actual entry-economic inputs, irrespective of symbol, also
        # have a counterfactual future-quote change in memory (display only).
        perturb=deepcopy(latest)
        for row in perturb["rows"].values():
            row["quote"]["ask"] += row["quote"]["tick"]*10
        before=deepcopy(perturb)
        with isolated_flags(MOON_ENTRY_REWARD_ENABLED="1"):
            rows=unique(new_export(perturb)[0]["closed_history"], public_id)
        require(all(rows[k]["sizing"]["reward_usdt"]==corrected[k] for k in corrected),
                "future quote leaked into closed plan")
        public_economics(terminal,rows)
        require(perturb==before,"input mutation after quote perturbation")
        # Missing historical entry proof must remain unknown rather than be
        # repaired using a later quote.
        missing=deepcopy(latest)
        del missing["closed"][0]["net_rr"]
        with isolated_flags(MOON_ENTRY_REWARD_ENABLED="1"):
            row=unique(new_export(missing)[0]["closed_history"],public_id)[canon_id(missing["closed"][0])]
        require(row["sizing"]["reward_usdt"] is None and row["sizing"]["reward_basis"]=="UNKNOWN_ENTRY_PLAN","missing entry proof invented")
        require(row["net_usd"]==missing["closed"][0]["net"],"actual net changed")
    finally:
        if original_labels is None:
            sys.modules.pop("zenalgo_checks",None)
        else:
            sys.modules["zenalgo_checks"]=original_labels
    print("R16-10: 5 original LINK + 23 distinct historical witnesses; 52/52 closed plans invariant; ledger unchanged.")

def composed_dashboard(ns, candidate, labels):
    # Compose only independently reviewed read-only projection additions in
    # memory, not the original branches or active writer. The actual PR69
    # paper_summary implementation and PR79 attach API are source-pinned.
    defensive=types.ModuleType("zenalgo_defensive")
    defensive.FLAG_NAMES=ns["FLAG_NAMES"]
    old_modules={key:sys.modules.get(key) for key in ("zenalgo_defensive","zenalgo_checks")}
    sys.modules["zenalgo_defensive"]=defensive
    sys.modules["zenalgo_checks"]=labels
    try:
        summary_ns=dict(ns)
        names_only(SUMMARY,"zenalgo_adapter.py",{"paper_summary","export"},summary_ns)
        cohort_ns=dict(ns,FLAG_NAMES=ns["FLAG_NAMES"])
        names_only(COHORT,"zenalgo_paper_cohort.py",{"START","LEDGER","number","vector","classify","project","attach"},cohort_ns)
        composed_ns=dict(ns,paper_summary=summary_ns["paper_summary"])
        src=(ROOT/"zenalgo_adapter.py").read_text()
        marker='    state["zen"]["system_stats"]='
        require(src.count(marker)==1,"PR69 projection anchor conflict")
        src=src.replace(marker,'    state["zen"]["paper_summary"]=paper_summary(s)\n'+marker)
        tree=ast.parse(src)
        tree.body=[n for n in tree.body if getattr(n,"name",None) in {"entry_reward","export"}]
        exec(compile(tree,"composed projection","exec"),composed_ns)
        s=read_state(LATEST)
        canonical=unique(s["closed"],canon_id)
        before=deepcopy(s)
        flags=dict(zip(ns["FLAG_NAMES"],[True,False,True]))
        with isolated_flags(MOON_ENTRY_REWARD_ENABLED="0"):
            off=composed_ns["export"](s)[0]
            original=summary_ns["export"](s)[0]
        require(off==original,"composed PR69 reward OFF parity")
        with isolated_flags(MOON_ENTRY_REWARD_ENABLED="1"):
            standalone=candidate(s)[0]
            merged=composed_ns["export"](s)[0]
        cohort_ns["attach"](merged,s,flags)
        require(merged["zen"]["paper_summary"]==original["zen"]["paper_summary"],"PR69 summary changed")
        require(merged["zen"]["paper_cohort"]==cohort_ns["project"](s,flags),"PR79 cohort changed")
        require(merged["closed_history"]==standalone["closed_history"],"PR69/79 reward changed")
        require(merged["active"]==standalone["active"],"open projection changed")
        public_economics(canonical,unique(merged["closed_history"],public_id))
        require(s==before,"composed adapters changed ledger")
        print("PR69/79 read-only composition: 52/52 canonical Net and planned reward, summary/cohort and OFF parity preserved.")
    finally:
        for key,value in old_modules.items():
            if value is None:sys.modules.pop(key,None)
            else:sys.modules[key]=value

def browser_composition():
    # Replay independent UI hunks from exact source refs via a strict common
    # base-to-head difference. Neither feature branch is copied into this PR.
    js=(ROOT/"multi_scanner.js").read_text()
    html=(ROOT/"index.html").read_text()
    summary_js=blob(SUMMARY,"multi_scanner.js")
    cohort_js=blob(COHORT,"multi_scanner.js")
    summary_html=blob(SUMMARY,"index.html")
    cohort_html=blob(COHORT,"index.html")
    def between(src,start,end):
        i=src.index(start)
        return src[i:src.index(end,i)]
    def insert(src,anchor,content):
        require(src.count(anchor)==1,"UI composition anchor conflict")
        return src.replace(anchor,content+anchor,1)
    js=insert(js,"  function renderMeta(",between(summary_js,"  function paperLines(","  function renderMeta("))
    js=insert(js,"    const clock=$('ms-updated');",between(summary_js,"    const lines=paperLines(s);","    const clock=$('ms-updated');"))
    js=insert(js,"    clock.title=snapshotSource",between(cohort_js,"    const cohort=$('moon-cohort');","    clock.title=snapshotSource"))
    js=insert(js,"  function renderChartFor(",between(cohort_js,"  function cohortLines(","  function renderChartFor("))
    html=insert(html,'<section id="multi-scanner-section"',between(summary_html,'<details class="moon-pnl">','<section id="multi-scanner-section"'))
    html=insert(html,'<section id="ms-daily-summary"',between(cohort_html,'<details id="moon-cohort"','<section id="ms-daily-summary"'))
    html=html.replace('live_terminal.css?v=moon28','live_terminal.css?v=moon29').replace('<div><dt>Чистий PnL</dt>','<div><dt>PnL разом</dt>')
    require(html.count("multi_scanner.js?v=moon34")==1 and
            'id="moon-split"' in html and 'id="moon-cohort"' in html,"cache/panel composition failed")
    subprocess.run(["node","--check"],input=js,text=True,check=True)
    script=r"""
const vm=require('node:vm'),assert=require('node:assert/strict');
const fs=require('node:fs'),src=fs.readFileSync(0,'utf8');
function fn(name,end){return vm.runInNewContext('('+src.slice(src.indexOf('function '+name+'('),src.indexOf('function '+end+'('))+')')}
const plan=fn('plannedRewardLabel','renderHistoryModal');
assert.equal(plan({sizing:{reward_basis:'ENTRY_PLAN',reward_usdt:5.18}}),'План TP на вході: +5.18 USDT');
assert.equal(plan({sizing:{reward_basis:'UNKNOWN_ENTRY_PLAN',reward_usdt:null}}),'План TP на вході: —');
assert.equal(plan({sizing:{reward_usdt:5.18}}),null);
const summary=fn('paperLines','renderMeta');
assert.match(summary({stats:{trades:52},paper_summary:{realized:-4,open_net:2,last_flags:[true,false,true]}})[2],/ON.*OFF.*ON/);
const cohort=fn('cohortLines','renderChartFor');
const model={updated:1798820695,paper_cohort:{start:1798796455,scan:1798820695,closed:3,opened:1,net:-6.7139,flags:[true,false,false],other:0,unknown:0}};
assert.match(cohort(model)[0],/Закрито 3.*-6\.7139/);
assert.equal(cohort({}),null);
console.log('PR69/79 composed JS valid; moon34 cache, planned/actual label, summary/cohort projections compatible.');
"""
    subprocess.run(["node","-e",script],input=js,text=True,check=True)

def main():
    ns, old_export, new_export, labels = load_exact()
    dashboard_regressions(old_export,new_export,labels)
    composed_dashboard(ns,new_export,labels)
    browser_composition()
    print("Exact immutable reward regression PASS. No exchange request, no production state mutation.")

if __name__=="__main__":
    if sys.argv[1:]==["--refs"]:
        print("\n".join(REFS))
    elif len(sys.argv)==1:
        main()
    else:
        raise SystemExit("usage: regression_day02_reward.py [--refs]")
