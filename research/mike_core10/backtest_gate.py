"""Read-only CORE10 data readiness; no trades, no market calls.

Archive bars and immutable aggregate snapshot observations are not native
execution replay. A passing event envelope is a *necessary* data/split gate,
not certification of profitability or a substitute for raw-source audit.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile

import zenalgo_config as C
from zenalgo_suite import SYSTEMS
from zenalgo_evidence import window

BASE = "3eb89f2e0954e7eb163ae27aed4096df79e953e8"
BAR = re.compile(r"([A-Z0-9]+_USDT)-(60|300)-(\d+)-(\d+)\.gz$")
DIGEST = re.compile(r"^[0-9a-f]{64}$")
REVISION = re.compile(r"^[0-9a-f]{40}$")


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def digest(path):
    with path.open("rb") as fd:
        return hashlib.file_digest(fd, "sha256").hexdigest()


def audit_price_archive(path, step):
    """Parse actual GZIP members and their declared [a,b) ranges."""
    samples = defaultdict(list)
    funding = {}
    with ZipFile(path) as z:
        for member in z.namelist():
            m = BAR.fullmatch(member)
            if m:
                k, seconds, start, stop = m.groups()
                if int(seconds) != step:
                    continue
                start, stop = int(start), int(stop)
                if stop <= start or start % step or stop % step:
                    raise ValueError(("partition boundary", member))
                raw = json.loads(gzip.decompress(z.read(member)))
                columns = [raw[x] for x in ("time","open","high","low","close","vol")]
                if len({len(x) for x in columns}) != 1:
                    raise ValueError(("length", member))
                for t,o,h,l,c,v in zip(*columns):
                    # API may return inclusive last boundary. Only count the
                    # declared half-open partition; later members own overlap.
                    if not start <= t < stop:
                        continue
                    if (type(t) is not int or t % step or not all(finite(x) for x in (o,h,l,c,v))
                        or not 0 < l <= min(o,c) <= max(o,c) <= h or v < 0):
                        raise ValueError(("invalid OHLCV", member, t))
                    samples[k].append(t)
            elif member.endswith("_USDT-funding.json"):
                k = member.split("-")[0]
                rates = json.loads(z.read(member))
                times = sorted(int(t) for t in rates)
                if len(set(times)) != len(times) or not all(finite(v) for v in rates.values()):
                    raise ValueError(("invalid funding", member))
                intervals = Counter(b-a for a,b in zip(times,times[1:]))
                funding[k] = dict(n=len(times),first=times[0] if times else None,
                                  last=times[-1] if times else None,interval_seconds=dict(intervals))
    out = {}
    if set(samples) != set(C.SYMBOLS):
        raise ValueError(("asset coverage",sorted(samples)))
    for k, ts in sorted(samples.items()):
        distinct = sorted(set(ts))
        if not distinct:
            raise ValueError(("empty",k))
        start,end = distinct[0],distinct[-1]+step
        out[k]=dict(rows=len(ts),unique=len(distinct),duplicates=len(ts)-len(distinct),
                    missing=(end-start)//step-len(distinct),start=start,end=end,
                    start_utc=iso(start),end_utc=iso(end))
    return dict(sha256=digest(path),step=step,rows=out,funding=funding,
                evidence_kind="OHLCV_CHART_ONLY")


def snapshot_gate(folder, manifest, base=BASE):
    """Check actual immutable Git blob IDs; only native same-revision snapshots."""
    states = []
    seen_sha = set()
    for line in manifest.read_text().splitlines():
        sha, blob = line.split()
        if sha in seen_sha:
            raise ValueError("duplicate manifest commit")
        seen_sha.add(sha)
        b = (folder/(sha+".json")).read_bytes()
        if hashlib.sha1(f"blob {len(b)}\0".encode()+b).hexdigest()!=blob:
            raise ValueError(("blob mismatch",sha))
        s=json.loads(b)
        if s["revision_sha"]!=base or s["mode"]!="PAPER" or s["ledger"]!=C.LEDGER:
            raise ValueError(("revision/mode/ledger mismatch",sha))
        states.append((sha,s))
    if not states:
        raise ValueError("empty manifest")
    if any(b[1]["updated"]<=a[1]["updated"] for a,b in zip(states,states[1:])):
        raise ValueError("manifest not strictly chronological")
    first,last=states[0][1]["updated"],states[-1][1]["updated"]
    counts=Counter()
    by_route={system:dict(all=set(),same_cut_tape_oi=set(),strict_core=set(),market_paths=set())
              for system in SYSTEMS}
    executions={}; closes={}
    observations={k:{"M1":defaultdict(set),"M5":defaultdict(set),
                     "aggregate_receipts":defaultdict(set),"bbo_oi_spec_times":set()}
                  for k in C.SYMBOLS}
    for sha,s in states:
        if set(s["rows"])!=set(C.SYMBOLS):
            raise ValueError(("snapshot universe mismatch",sha))
        for p in list(s["positions"].values())+s["closed"]:
            key=(p["symbol"],p["opened"],p["side"])
            if p["opened"]>=first:
                executions[key]=p
                if p.get("closed") is not None:closes[key]=p
            elif finite(p.get("closed")) and p["closed"]>=first:
                closes[key]=p
        for k,d in s["rows"].items():
            counts["asset_decision_rows"]+=1
            q,oi,suite=d["quote"],d["oi"],d["suite"]
            dq=d["data_quality"]
            t=dq["decision_timestamp"]
            end=d["trigger_bar"]+60
            stamp=all(finite(q.get(x)) and q[x]>0 for x in ("asof","received","bid","ask"))
            quote_ok=(stamp and q["asof"]<=q["received"]<=t and
                      q["ask"]>=q["bid"] and t-q["asof"]<=C.MAX_QUOTE_AGE)
            spec_fields=(all(finite(q.get(x)) and q[x]>0 for x in
                          ("tick","contract","step","min_qty","max_qty","max_lev")) and
                         finite(q.get("fee")) and q["fee"]>=0)
            counts["causal_bbo_point"]+=bool(quote_ok)
            counts["current_contract_spec_point"]+=bool(spec_fields)
            counts["usable_oi_point"]+=bool(oi["valid"] and finite(oi.get("oi")) and oi["oi"]>0)
            counts["m1_visual_tail"]+=bool(suite["visual"]["tail"].get("M1"))
            counts["m5_visual_tail"]+=bool(suite["visual"]["tail"].get("M5"))
            coverage=observations[k]
            if quote_ok and spec_fields:coverage["bbo_oi_spec_times"].add(q["asof"])
            for tf in ("M1","M5"):
                for stamp,*ohlc in suite["visual"]["tail"].get(tf,[]):
                    coverage[tf][stamp].add(tuple(ohlc))
            # These are aggregate receipts, not raw trade tape. Preserve every
            # first-known-as-of economic variant; never use latest-wins.
            for record in s["measurements"][k]:
                if (finite(record.get("at")) and record.get("ohlcv") and finite(record.get("known_ms"))
                        and record["at"]*1000<=record["known_ms"]<=t*1000):
                    coverage["aggregate_receipts"][record["at"]].add((
                        record.get("buy"),record.get("sell"),record.get("trades"),tuple(record["ohlcv"])))
            one=window(s["measurements"][k],end,1,cutoff_ms=math.floor(t*1000))
            fourteen=window(s["measurements"][k],end,14,cutoff_ms=math.floor(t*1000))
            counts["m1/"+str(one["reason"])]+=1
            counts["m14/"+str(fourteen["reason"])]+=1
            synchronized=(quote_ok and spec_fields and dq["quality"]=="OK" and
                          end<=t and oi["valid"] and finite(oi.get("oi")) and
                          q.get("oi")==oi["oi"] and oi["oi"]>0 and
                          not one["reason"] and not fourteen["reason"])
            core = d["core"]["basis"]=="DEALS_14_OI"
            counts["native_core_deals14_oi"]+=core
            counts["point_sync_tape14_oi"]+=bool(synchronized)
            counts["point_sync_plus_spot"]+=bool(synchronized and
                                                  finite(suite["tape"].get("spot_ratio_actual")))
            counts["point_sync_native_core"]+=bool(synchronized and core)
            for p in suite.get("candidates",[]):
                route=p["system"]
                if route not in by_route:raise ValueError(("unknown route",route))
                key=(k,p["side"],p["family"],p["trigger_bar"])
                counts["candidate_observations"]+=1
                by_route[route]["all"].add(key)
                if synchronized:
                    by_route[route]["same_cut_tape_oi"].add(key)
                    by_route[route]["market_paths"].add((k,p["side"],p["trigger_bar"]))
                    if core:by_route[route]["strict_core"].add(key)
    certainty={k:{field:len(values) for field,values in d.items()} for k,d in by_route.items()}
    path_union=set().union(*(d["market_paths"] for d in by_route.values()))
    def series_scope(values,step,bar_open):
        ts=sorted(values)
        if not ts:return dict(unique=0)
        start,end=(ts[0],ts[-1]+step) if bar_open else (ts[0]-step,ts[-1])
        return dict(unique=len(ts),start=start,end=end,start_utc=iso(start),end_utc=iso(end),
                    observed_multi_economics_intervals=sum(len(variants)>1 for variants in values.values()),
                    missing=(end-start)//step-len(ts))
    observation_scope={}
    for k,group in observations.items():
        qs=sorted(group["bbo_oi_spec_times"])
        observation_scope[k]=dict(
            m1_visual_ohlc=series_scope(group["M1"],60,True),
            m5_visual_ohlc=series_scope(group["M5"],300,True),
            minute_aggregate_receipts=series_scope(group["aggregate_receipts"],60,False),
            bbo_oi_spec_points=dict(n=len(qs),first=qs[0] if qs else None,last=qs[-1] if qs else None,
                max_gap_s=max((b-a for a,b in zip(qs,qs[1:])),default=None)))
    native_new_closes=[p for key,p in closes.items() if key in executions]
    carryover=[p for key,p in closes.items() if key not in executions]
    return dict(base=base,manifest_sha256=digest(manifest),cycles=len(states),
                first_sha=states[0][0],last_sha=states[-1][0],start=first,end=last,
                start_utc=iso(first),end_utc=iso(last),counts=dict(counts),
                route_event_upper_bounds=certainty,unique_point_sync_market_paths=len(path_union),
                per_symbol_observation_scope=observation_scope,
                new_entry_witnesses=len(executions),new_entry_closed=len(native_new_closes),
                carryover_closed=len(carryover),native_full_historical_execution_replay="INSUFFICIENT_DATA",
                metrics=dict(n=None,WR=None,PF=None,EV=None,MDD=None),
                missing_for_native_replay=[
                    "LONGITUDINAL_RAW_PERP_AND_SPOT_DEALS", "CONTINUOUS_BBO_AND_OI_TIMELINE",
                    "EFFECTIVE_DATED_CONTRACT_SPECS_FEES_FUNDING",
                    "FULL_PRICE_AND_EXECUTION_PATH_THROUGH_LABEL_END",
                    "INDEPENDENT_CHRONOLOGICAL_HOLDOUT_ON_FIXED_REVISION"],
                note="Point synchronization is only a necessary upper bound, not independent executable fills.")


# A future event must carry independent source-audited manifest hashes; this
# gate validates declared coverage/time contracts, not the bytes themselves.
RECEIPT_STREAMS={
    "m1_ohlcv": ("feature",C.MINUTE_HISTORY*60),
    "m5_ohlcv": ("feature",C.MINUTE_HISTORY*60),
    "h1_ohlcv": ("feature",C.HISTORY*3600),
    "perp_deals": ("feature",C.DELTA_LENGTH*60),
    "spot_deals": ("feature",C.SPOT_WINDOW*60),
    "oi_history": ("feature",C.BASIS_WINDOW*C.CYCLE_SECONDS),
    "cross_asset_context": ("feature",C.MACRO_LOOKBACK*3600),
    "spot_basis_stable": ("feature",C.BASIS_WINDOW*C.CYCLE_SECONDS),
    "portfolio_state": ("feature",0),
    "m1_ohlcv_path": ("label",0),
    "m5_ohlcv_path": ("label",0),
    "perp_deals_path": ("label",0),
    "bbo_execution": ("label",0),
    "contract_specs_fees": ("label",0),
    "funding_settlements": ("label",0),
}


def event_errors(event):
    """Eligibility envelope only; raw manifests independently audited first."""
    errors=[]
    if event.get("kind")!="NATIVE_EXECUTION_REPLAY":
        errors.append("PROXY_OR_UNCLASSIFIED")
    if event.get("terminal")!="CLOSED":
        errors.append("NOT_MATURE_CLOSURE")
    if event.get("route") not in SYSTEMS:
        errors.append("ROUTE")
    if not all(isinstance(event.get(x),str) and event[x] for x in ("event_id","path_id")):
        errors.append("IDENTITY")
    d,l,k=map(event.get,("decision","label_end","label_known"))
    if not all(finite(x) and x>0 for x in (d,l,k)) or not d<l<=k:
        return errors+["LABEL_CLOCK"]
    symbol,side,trigger=event.get("symbol"),event.get("side"),event.get("trigger_close")
    if (symbol not in C.SYMBOLS or type(side) is not int or side not in (-1,1) or
            type(trigger) is not int or not 0<trigger<=d or trigger%60 or
            event.get("path_id")!=f"{symbol}/{side}/{trigger}"):
        errors.append("MARKET_PATH_ID")
    if not REVISION.fullmatch(str(event.get("revision_sha",""))) or not DIGEST.fullmatch(str(event.get("source_manifest_sha256",""))):
        errors.append("EVENT_VERSION")
    receipts=event.get("receipts")
    if not isinstance(receipts,dict):
        return errors+["MISSING_RECEIPTS"]
    for name,(kind,lookback) in RECEIPT_STREAMS.items():
        r=receipts.get(name,{})
        if not isinstance(r,dict) or (r.get("status")!="VERIFIED_CONTIGUOUS" or
                not DIGEST.fullmatch(str(r.get("sha256",""))) or
                not all(finite(r.get(x)) and r[x]>=0 for x in ("start","end","known"))):
            errors.append("UNVERIFIED/"+name);continue
        a,b,known=r["start"],r["end"],r["known"]
        if kind=="feature":
            # Nominal close of most recently required fully closed source bar.
            granularity={"m1_ohlcv":60,"m5_ohlcv":300,"h1_ohlcv":3600,
                         "perp_deals":60,"spot_deals":60,"oi_history":1,
                         "cross_asset_context":3600,"spot_basis_stable":1,
                         "portfolio_state":1}[name]
            feature_end=math.floor(d/granularity)*granularity
            if not a<=feature_end-lookback:
                errors.append("COVERAGE/"+name)
            if not feature_end<=b<=known<=d or (granularity>1 and b!=feature_end):
                errors.append("CLOCK/"+name)
        else:
            if not a<=d<l<=b<=known<=k:
                errors.append("LABEL_COVERAGE/"+name)
    if not all(finite(event.get(x)) and event[x]>0 for x in ("entry_bbo_exchange","entry_bbo_received")) or not (
        event["entry_bbo_exchange"]<=event["entry_bbo_received"]<=d and
        d-event["entry_bbo_exchange"]<=C.MAX_QUOTE_AGE):
        errors.append("ENTRY_BBO_CLOCK")
    return errors


def walk_forward_gate(events,cuts,discovery_through,protocol,minimums=C.MIN_CALIBRATION_CLOSES):
    """Fixed time splits of final executable decision clocks; no P&L.

    Path counts are upper bounds, NOT independent draws or confidence.
    Remaining same-split overlaps, opposite sides and cross-asset dependence
    require pre-registered cluster/block uncertainty in the actual replay.
    """
    if len(cuts)!=4 or not all(finite(t) for t in cuts) or any(b<=a for a,b in zip(cuts,cuts[1:])):
        raise ValueError("four increasing fixed time boundaries required")
    if len(minimums)!=3 or not all(type(x) is int and x>0 for x in minimums):
        raise ValueError("three positive minimum samples required")
    if not finite(discovery_through) or discovery_through>=cuts[1]:
        raise ValueError("validation/test intervals already touched or discovery cutoff unknown")
    if not isinstance(protocol,dict) or not REVISION.fullmatch(str(protocol.get("strategy_revision",""))) or not (
            DIGEST.fullmatch(str(protocol.get("candidate_manifest_sha256",""))) and
            DIGEST.fullmatch(str(protocol.get("source_manifest_sha256","")))):
        raise ValueError("pre-registered code/candidate/source manifests required")
    locks=[protocol.get(x) for x in ("pre_registered_at","selection_locked_at","holdout_unsealed_at")]
    if not all(finite(x) and x>0 for x in locks) or not locks[0]<=locks[1]<=locks[2] or protocol.get("holdout_previously_used") is not False:
        raise ValueError("selection must be frozen before first holdout access")
    paths={r:[set(),set(),set()] for r in SYSTEMS}
    exclusions=Counter()
    # If the same event ID has conflicting evidence, exclude all variants.
    grouped=defaultdict(list)
    for e in events:
        if not isinstance(e,dict) or not all(isinstance(e.get(x),str) and e[x] for x in ("route","event_id")):
            exclusions["INVALID_EVENT_ID"]+=1;continue
        grouped[(e["route"],e["event_id"])].append(e)
    for group in grouped.values():
        if any(x!=group[0] for x in group[1:]):
            exclusions["CONFLICTING_EVENT_ID"]+=len(group);continue
        e=group[0];exclusions["DUPLICATE_EVENT_ID"]+=len(group)-1
        reasons=event_errors(e)
        if e.get("revision_sha")!=protocol["strategy_revision"] or e.get("source_manifest_sha256")!=protocol["source_manifest_sha256"]:
            reasons.append("UNFROZEN_EVENT_VERSION")
        if reasons:
            exclusions.update(reasons);continue
        i=next((i for i in range(3) if cuts[i]<=e["decision"]<cuts[i+1]),None)
        if i is None:exclusions["OUTSIDE_FIXED_INTERVAL"]+=1;continue
        if e["label_known"]>=cuts[i+1]:
            exclusions["PURGED_LABEL_OVERLAP"]+=1;continue
        # Variants of one market path count only once per route and interval.
        if e["path_id"] in paths[e["route"]][i]:exclusions["DUPLICATE_PATH"]+=1
        paths[e["route"]][i].add(e["path_id"])
    # A path appearing in multiple intervals through *any* route is not
    # independent: quarantine all copies, including cross-strategy leakage.
    combined=[set().union(*(groups[i] for groups in paths.values())) for i in range(3)]
    repeated=(combined[0]&combined[1])|(combined[0]&combined[2])|(combined[1]&combined[2])
    exclusions["CROSS_SPLIT_PATH"]+=len(repeated)
    for groups in paths.values():
        for group in groups:group.difference_update(repeated)
    counts={route:[len(x) for x in groups] for route,groups in paths.items()}
    eligible={r:all(n>=m for n,m in zip(v,minimums)) for r,v in counts.items()}
    combined_counts=[len(s-repeated) for s in combined]
    return dict(cuts=list(cuts),minimums=list(minimums),counts=counts,combined_path_counts=combined_counts,
                eligible_for_replay=eligible,all_routes_eligible=all(eligible.values()),
                exclusions=dict(exclusions),performance_metrics=None,
                count_semantics="UPPER_BOUND_NOT_INDEPENDENT_DRAWS",
                status="ELIGIBLE_FOR_INDEPENDENT_REPLAY" if all(eligible.values()) else "INSUFFICIENT_DATA")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir",type=Path,required=True)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--m1-zip",type=Path,required=True)
    parser.add_argument("--m5-zip",type=Path,required=True)
    a=parser.parse_args()
    result=dict(snapshots=snapshot_gate(a.snapshot_dir,a.manifest),
                m1_archive=audit_price_archive(a.m1_zip,60),m5_archive=audit_price_archive(a.m5_zip,300))
    print(json.dumps(result,allow_nan=False,sort_keys=True,indent=2))


if __name__=="__main__":main()
