"""Frozen native out-of-time route evidence and price-boundary screen.

No trade simulation or venue calls. Snapshot markets are point observations,
not a continuous fill tape. OHLC tails are chart evidence (no volume); a
boundary outcome is conditional on imagined entry, never backtest P&L.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha1, sha256
import json, math
from pathlib import Path
import re

import zenalgo_config as C
from zenalgo_suite import SYSTEMS

PREVIOUS_END = "0de0fc8ac15da8fd9a605ed551b787b251520e86"
END = "bf4480a6fd336e455efd3cde96cb7c6a7bec357b"
REV = "bf38f7f30ff300ca7ca8b94afc5bc5b7fb5704d9"
HORIZON = 15*60
OBSERVATION_GRACE = 210 # scanner period (120) plus existing 90s allowance
BBO_MAX_AGE = 2
HEX = re.compile(r"[0-9a-f]{40}\Z")


def finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def read_manifest(root, manifest, start=PREVIOUS_END, end=END):
    rows = []
    seen = set()
    raw = manifest.read_bytes()
    for line in raw.decode("ascii").splitlines():
        commit, blob = line.split()
        if not HEX.fullmatch(commit) or not HEX.fullmatch(blob) or commit in seen:
            raise ValueError("invalid/duplicate identity")
        seen.add(commit)
        content = (root/(commit+".json")).read_bytes()
        if sha1(f"blob {len(content)}\0".encode()+content).hexdigest()!=blob:
            raise ValueError(("blob mismatch", commit))
        state = json.loads(content)
        if state["mode"]!="PAPER" or state["ledger"]!=C.LEDGER or set(state["rows"])!=set(C.SYMBOLS) or type(state["updated"]) is not int:
            raise ValueError(("source scope", commit))
        rows.append((commit,state))
    if not rows or rows[0][0]!=start or rows[-1][0]!=end:
        raise ValueError("wrong frozen boundaries")
    if any(b[1]["updated"]-a[1]["updated"]!=120 for a,b in zip(rows,rows[1:])):
        raise ValueError("gap/nonchronological scan")
    return rows, sha256(raw).hexdigest()


def clock(row):
    quality=row.get("data_quality") or {}
    t=quality.get("decision_timestamp")
    trigger=row.get("trigger_bar")
    if quality.get("quality")!="OK" or quality.get("is_closed") is not True:
        return None
    if not finite(trigger) or not finite(t) or trigger+60>t:
        return None
    return t


def fresh_point(row):
    t=clock(row)
    q=row.get("quote") or {}
    a,r,bid,ask=(q.get(k) for k in ("asof","received","bid","ask"))
    if t is None or not all(finite(x) for x in (a,r,bid,ask)):
        return None
    if not 0<a<=r<=t or not 0<bid<=ask or t-a>BBO_MAX_AGE:
        return None
    return a,r,t,bid,ask


def candle_ok(raw):
    if not isinstance(raw,list) or len(raw)!=5:
        return False
    t,o,h,l,c=raw
    return type(t) is int and t%60==0 and all(finite(x) for x in (o,h,l,c)) and 0<l<=min(o,c)<=max(o,c)<=h


def collect_bars(states):
    """Observed chart bars with immutable timestamps; no late lookahead fill."""
    observed=defaultdict(list)
    for _,st in states:
        for symbol,row in st["rows"].items():
            t=clock(row)
            if t is None: continue
            for raw in row.get("suite",{}).get("visual",{}).get("tail",{}).get("M1",[]):
                if candle_ok(raw) and raw[0]+60<=t:
                    observed[(symbol,raw[0])].append((t,tuple(raw[1:])))
    return observed


def first_boundary(geometry, observed, data_end):
    """Conditional chart-only first boundary after decision, fixed 15m window.

    Decision minute is partial: a touched boundary there is ambiguous. Require
    every complete minute plus one partial decision bar. Use only observations
    recorded by a predeclared horizon+grace deadline. Conflicting prices are
    unknown, and both levels in one candle are ambiguous (SL lower bound).
    """
    symbol,side,t,entry,sl,tp=geometry
    if not all(finite(x) and x>0 for x in (t,entry,sl,tp)) or side not in (-1,1):
        return "INVALID_GEOMETRY"
    if side*(entry-sl)<=0 or side*(tp-entry)<=0:
        return "INVALID_GEOMETRY"
    partial=int(t//60)*60
    start=partial+60
    end=start+HORIZON
    deadline=end+OBSERVATION_GRACE
    if data_end<deadline:
        return "RIGHT_CENSORED"
    def find(bar):
        # A future M1 close must be observed, not appear in the decision row.
        values={vals for seen,vals in observed.get((symbol,bar),())
                if max(t,bar+60)<=seen<=deadline}
        if len(values)!=1:return None
        return next(iter(values))
    bars=[find(k) for k in range(partial,end,60)]
    if any(b is None for b in bars):return "MISSING_OR_CONFLICTING_OHLC"
    def touch(b):
        _,h,l,_=b
        return (l<=sl,h>=tp) if side==1 else (h>=sl,l<=tp)
    if any(touch(bars[0])):return "DECISION_MINUTE_AMBIGUOUS"
    for b in bars[1:]:
        stop,target=touch(b)
        if stop and target:return "BOTH_SAME_BAR_AMBIGUOUS"
        if stop:return "SL_BOUNDARY_FIRST"
        if target:return "TP_BOUNDARY_FIRST"
    return "NEITHER_BOUNDARY"


def receipt_key(x):
    return (x["symbol"],x["trigger"],x["system"],x["family"],x["side"])


def metric(rows):
    vals=[p["net"] for p in rows]
    gains=[v for v in vals if v>0]
    losses=[v for v in vals if v<0]
    curve=peak=dd=0
    for v in vals:
        curve+=v;peak=max(curve,peak);dd=max(dd,peak-curve)
    return dict(n=len(vals),wins=len(gains),losses=len(losses),net=sum(vals) if vals else None,
                wr=len(gains)/len(vals) if vals else None,
                pf=sum(gains)/-sum(losses) if losses else None,
                ev=sum(vals)/len(vals) if vals else None,
                closed_only_mdd=dd if vals else None)



def ledger_id(p):
    return (p["symbol"],p["side"],p["opened"])


def ledger_prefix(previous, selected):
    """Reject deletions/rewrites, duplicate closes and closed-open identity."""
    old=previous["closed"]
    for state in (previous, *(s for _,s in selected)):
        closed=state["closed"];ids=[ledger_id(p) for p in closed]
        active=[ledger_id(p) for p in state["positions"].values()]
        if old!=closed[:len(old)]:
            raise ValueError("historical ledger mutation")
        if len(set(ids))!=len(ids) or len(set(active))!=len(active) or set(ids)&set(active):
            raise ValueError("duplicate terminal/open position identity")
        old=closed


def run(states, manifest_sha256, revision=REV):
    selected=[]; excluded=Counter()
    for commit,s in states[1:]:
        if s["revision_sha"]==revision and not s.get("handoff"):
            selected.append((commit,s))
        else:excluded[str(s.get("revision_sha"))+("/handoff" if s.get("handoff") else "")]+=1
    if not selected:raise ValueError("no frozen eligible revision")
    # No pre-credit state is used as an opportunity. Observe existing positions
    # in the preceding state only to distinguish carryover positions/closures.
    origin_i=next(i for i,(h,s) in enumerate(states) if h==selected[0][0])
    previous=states[origin_i-1][1]
    if selected!=states[origin_i:]:
        raise ValueError("interleaved revision/handoff in holdout")
    ledger_prefix(previous,selected)
    latest=selected[-1][1]
    base_counts=previous["execution_audit"]["counts"]
    end_counts=latest["execution_audit"]["counts"]
    by=defaultdict(Counter); reasons=defaultdict(Counter); choices=set(); plans={}; geoms={}; payloads=[]
    market_points=Counter(); positions=Counter(); identity_ambiguity=0
    for commit,s in selected:
        at=s["updated"]
        positions[len(s["positions"])]+=1
        audit=[x for x in s["execution_audit"]["recent"] if x["at"]==at]
        stage_by=defaultdict(list)
        for x in audit:
            key=receipt_key(x)
            stage_by[key].append(x)
            if x["system"] not in SYSTEMS:raise ValueError("unknown route")
            c=by[x["system"]]
            c["detected_receipts"]+=1
            reasons[x["system"]][x["reason"] or x["stage"]]+=1
            if x["stage"]=="EXECUTED":c["executed_receipts"]+=1
            else:c["rejected_receipts"]+=1
        for symbol,row in s["rows"].items():
            t=clock(row);point=fresh_point(row)
            market_points["rows"]+=1
            market_points["clocked"]+=int(t is not None)
            market_points["bbo_age_le_2s"]+=int(point is not None)
            trigger=row["trigger_bar"]; suite=row["suite"]
            for side,side_data in row["engine"]["sides"].items():
                for name,family,z in side_data["choices"]:
                    key=(symbol,trigger,name,family,int(side))
                    choices.add(key)
                    by[name]["native_route_observations"]+=1
            for c in suite["candidates"]:
                name=c["system"];counter=by[name]
                key=(symbol,c["trigger_bar"],name,c["family"],c["side"])
                counter["candidate_observations"]+=1
                if key in plans:
                    # First route decision keeps its original evidence; an
                    # economic disagreement must not be replaced by latest.
                    if plans[key]["geometry"] != [c.get(k) for k in ("entry","sl","tp")]:
                        raise ValueError(("conflicting same event geometry",key))
                    continue
                matches=stage_by.get(key,[])
                if len(matches)!=1:
                    identity_ambiguity+=1
                reason=(matches[0]["reason"] or matches[0]["stage"]) if len(matches)==1 else "UNKNOWN_RECEIPT"
                geometry=[c.get(k) for k in ("entry","sl","tp")]
                good=not c.get("reject") and finite(c.get("risk_usdt")) and c["risk_usdt"]>0
                payload=dict(system=name,symbol=symbol,trigger=c["trigger_bar"],family=c["family"],side=c["side"],
                             cycle=at,decision=t,geometry=geometry,initial_economic_ok=good,
                             strict_bbo_point=point is not None,reason=reason,source_commit=commit,
                             setup=(c.get("confirmation") or {}).get("setup"))
                plans[key]=payload;counter["unique_candidate_events"]+=1
                if good:counter["initial_economic_ok"]+=1
                if t is not None:counter["causal_closed_bar"]+=1
                if point is not None:counter["fresh_bbo_point"]+=1
                if all(finite(v) for v in geometry) and t is not None and good:
                    ident=(symbol,c["side"],c["trigger_bar"],*geometry)
                    slot=geoms.setdefault(ident,dict(geometry=(symbol,c["side"],t,*geometry),routes=[],reasons=[]))
                    slot["routes"].append(name);slot["reasons"].append(reason)
                payloads.append(payload)
    # Validate source-native cumulative audit counts vs the scoped receipt
    # records, preventing silent truncation or replacement at a current cut.
    for route in SYSTEMS:
        b=base_counts.get(route,{});e=end_counts.get(route,{})
        actual={k:e.get(k,0)-b.get(k,0) for k in ("detected","confirmed","executed","rejected")}
        observed=by[route]
        if actual["detected"]!=observed["detected_receipts"] or actual["executed"]!=observed["executed_receipts"] or actual["rejected"]!=observed["rejected_receipts"] or actual["confirmed"]!=observed["candidate_observations"]:
            raise ValueError(("execution audit mismatch",route,actual,dict(observed)))
        observed["source_delta_confirmed"]=actual["confirmed"]
        count=Counter(e.get("reasons",{}));count.subtract(b.get("reasons",{}))
        if {k:v for k,v in count.items() if v} != {k:v for k,v in reasons[route].items() if k!="EXECUTED"}:
            raise ValueError(("terminal reason mismatch",route))
    # Route duplicates must not multiply one chart path. Only initially viable
    # geometry; only frozen revision's future observations.
    observed_bars=collect_bars(selected)
    end_clock=min(max((clock(s["rows"][k]) or 0) for _,s in selected) for k in C.SYMBOLS)
    conditional=Counter();paths=[]
    for ident,v in geoms.items():
        state=first_boundary(v["geometry"],observed_bars,end_clock)
        conditional[state]+=1
        paths.append(dict(path=list(ident),decision=v["geometry"][2],routes=sorted(set(v["routes"])),reasons=sorted(set(v["reasons"])),status=state))
    # Actual outcomes: entry is observed from exact native position, not inferred
    # from a candidate. Net outcomes from immutable final ledger only. Censor all
    # still-open entries and keep pre-cohort carryover separate.
    existing={(p["symbol"],p["side"],p["opened"]) for p in previous["positions"].values()}
    entries={}
    for sha,s in selected:
        for p in s["positions"].values():
            ident=(p["symbol"],p["side"],p["opened"])
            if ident not in existing and ident not in entries:
                if p.get("entry_cycle",p["opened"])!=s["updated"]:
                    raise ValueError(("missing first entry cycle",ident))
                entries[ident]=dict(symbol=p["symbol"],side=p["side"],opened=p["opened"],system=p["signal"]["system"],family=p["signal"]["family"],source_commit=sha)
    old_closed=previous["closed"]
    if old_closed!=latest["closed"][:len(old_closed)]:raise ValueError("historical ledger mutation")
    added=latest["closed"][len(old_closed):]
    native_new=[];carry=[]
    for p in added:
        ident=(p["symbol"],p["side"],p["opened"])
        if ident in entries:native_new.append(p);entries[ident]["closed"]=p["closed"]
        elif ident in existing:carry.append(p)
        else:raise ValueError(("unattributed close",ident))
    out={}
    for route in SYSTEMS:
        c=by[route]
        c["unique_native_route_events"]=sum(1 for x in choices if x[2]==route)
        n=[p for p in entries.values() if p["system"]==route]
        out[route]=dict(counts=dict(c),terminal_reasons=dict(reasons[route]),actual_entries=len(n),
                        actual_right_censored=sum("closed" not in p for p in n),
                        actual_closed=metric([p for p in native_new if p["signal"]["system"]==route]))
    return dict(source_revision=revision,manifest_sha256=manifest_sha256,previous_cutoff=states[0][0],
        first=selected[0][0],last=selected[-1][0],start_utc=iso(selected[0][1]["updated"]),end_utc=iso(latest["updated"]),
        eligible_cycles=len(selected),excluded_cycles=dict(excluded),candidate_receipt_ambiguity=identity_ambiguity,
        market_points=dict(market_points),positions_after=dict(positions),routes=out,
        unique_geometry_paths=len(geoms),chart_only_boundary_screen=dict(conditional),path_details=paths,
        observed_route_candidates=payloads,actual_entries=list(entries.values()),actual_post_revision_closed=metric(native_new),
        carryover_closed=metric(carry),carryover=[dict(symbol=p["symbol"],side=p["side"],system=p["signal"]["system"],opened=p["opened"],closed=p["closed"],net=p["net"],reason=p["reason"]) for p in carry],
        native_full_historical_backtest="INSUFFICIENT_DATA",scope="Frozen post-PR61 observation only. No independent strategy tuning, raw tape continuity, executable order book or funding history. Chart-only conditional boundary screen is NOT P&L/WR/PF/fills and cannot support trading change.")


if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("manifest",type=Path)
    x=p.parse_args()
    states,digest=read_manifest(x.root,x.manifest)
    print(json.dumps(run(states,digest),indent=1,allow_nan=False))
