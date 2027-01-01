"""Offline inventory of frozen MOON Git state and inherited ALFA point archives.

Usage: python -m research.mike_core12.market_data_audit <local-repo> --ref
5717aecb5e5d650cd827c965b135e95c824c6562 --output <json>. All blobs must
already be available locally. No exchange I/O; no lazy Git fetch.
"""
import argparse
from collections import Counter, defaultdict
import datetime as dt
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import statistics as st
import subprocess

SYMBOLS = tuple(x + "_USDT" for x in "SOL LINK LTC APT ORDI SUI NEAR".split())
STEPS = {"M1":60,"M5":300,"M15":900,"H1":3600,"H4":14400}
REF = "5717aecb5e5d650cd827c965b135e95c824c6562"
from research.core111.delta_calibration import classify_minute

DOCS = {
    "static_spot_archive": "https://www.mexc.com/api-docs/spot-v3/market-data-endpoints/download-historical-market-data",
    "spot_download_page": "https://www.mexc.co/zh-hans/market-data-download",
    "futures_ohlcv": "https://www.mexc.com/api-docs/futures/market-endpoints/get-candlestick-data",
    "futures_trades": "https://www.mexc.com/api-docs/futures/market-endpoints/get-recent-trades",
    "futures_bbo_oi": "https://www.mexc.com/api-docs/futures/market-endpoints/get-ticker-contract-market-data",
    "futures_depth": "https://www.mexc.com/api-docs/futures/market-endpoints/get-the-last-n-depth-snapshots",
    "futures_funding": "https://www.mexc.com/api-docs/futures/market-endpoints/get-funding-rate-history",
}

def utc(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()

def num(x):
    return type(x) in (int,float) and math.isfinite(x)

def git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args],timeout=60,
                                   env={**os.environ,"GIT_NO_LAZY_FETCH":"1"},
                                   stderr=subprocess.PIPE)

def git_blob_sha(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()

def hourly_selection(rows):
    # UTC latest ledger commit (cycle subject) each hour, with first/last fixed. Missing hours
    # have no synthetic observations. The first/last IDs anchor the sampling.
    hours={}
    for t,sha in sorted(rows):
        hours[t//3600]=(t,sha)
    return sorted(set(hours.values())|{min(rows),max(rows)}) if rows else []

def good_ohlc(v):
    return (isinstance(v,(list,tuple)) and len(v)>=4 and all(num(x) for x in v[:4])
            and 0<v[2]<=min(v[0],v[3])<=max(v[0],v[3])<=v[1])

def good_stamp(t,step,closed_cutoff):
    return type(t) is int and t>0 and t%step==0 and t+step<=closed_cutoff

def coverage(mapping, step, conflicts=()):
    # Mapping may include different tuples for the same time, so conflicts
    # have to be excluded entirely; no selecting the later correction.
    conflicts=set(mapping)&set(conflicts)
    clean=sorted(t for t in mapping if t not in conflicts)
    if not clean:
        return {"unique":0,"conflicts":len(conflicts),"span_missing":None,
                "longest_contiguous":0,"first_utc":None,"last_utc":None}
    run=longest=1; gaps=[]
    for a,b in zip(clean,clean[1:]):
        if b-a==step:
            run+=1;longest=max(longest,run)
        else:
            gaps.append(b-a);run=1
    return {"unique":len(clean),"conflicts":len(conflicts),
            "span_missing":(clean[-1]-clean[0])//step+1-len(clean),
            "longest_contiguous":longest,"first_utc":utc(clean[0]),"last_utc":utc(clean[-1]),
            "max_gap_seconds":max(gaps,default=step)}

def record(mapping,conflicts,t,values):
    values=tuple(values)
    if t in mapping and mapping[t]!=values:
        conflicts.add(t)
    else:
        mapping[t]=values

def add_visual(mapping, conflicts, values,step,cutoff,counter):
    for row in values if isinstance(values,list) else []:
        if not isinstance(row,list) or len(row)!=5 or not good_stamp(row[0],step,cutoff) or not good_ohlc(row[1:]):
            counter["visual_invalid"]+=1
            continue
        record(mapping,conflicts,row[0],row[1:])

def audit_native(repo,ref=REF):
    logs=git(repo,"log","--format=%H %ct %s",ref).decode().splitlines()
    rows=[]; subjects=Counter()
    for line in logs:
        sha,t,subject=line.split(" ",2);subjects[subject]+=1
        if subject=="ZenAlgo PAPER cycle [skip ci]":
            rows.append((int(t),sha))
    if not rows: raise ValueError("no native state cycle-subject commits")
    selected=hourly_selection(rows)
    fields={k:{"visual":{tf:{} for tf in STEPS},"visual_conflicts":{tf:set() for tf in STEPS},
               "m1v":{},"m1v_conflicts":set(),"m1v_clocked":{},"m1v_clocked_conflicts":set(),
               "delta":{},"delta_conflicts":set(),"corroborated":{},"corroborated_conflicts":set(),"strict":{},"strict_conflicts":set(),
               "spot_delta":{},"spot_conflicts":set(),"point_quotes":set(),"specs":set(),
               "measurement_quote":{},"measurement_quote_conflicts":set(),"measurement_funding_rates":{},"measurement_funding_conflicts":set(),
               "fund_rate_points":set(),"fund_events":set(),"counts":Counter()} for k in SYMBOLS}
    manifest=[];revisions=Counter();first_state=None;last_state=None
    for ts,sha in selected:
        item={"commit":sha,"commit_utc":utc(ts),"commit_unix_s":ts}
        try:
            blob=git(repo,"rev-parse",sha+":zenalgo_state.json").decode().strip()
            item["blob_sha1"]=blob
            raw=git(repo,"cat-file","blob",blob)
            if git_blob_sha(raw)!=blob:raise ValueError("Git blob hash mismatch")
            item.update(sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
            d=json.loads(raw)
            if d.get("mode")!="PAPER": raise ValueError("not native PAPER")
            if not num(d.get("updated")) or d["updated"]>ts+1:raise ValueError("state timestamp")
            state_ts=d["updated"];item["state_updated"]=state_ts
            item["revision_sha"]=d.get("revision_sha")
            revisions[str(item["revision_sha"])]+=1
            first_state=state_ts if first_state is None else min(first_state,state_ts)
            last_state=state_ts if last_state is None else max(last_state,state_ts)
            item["status"]="VERIFIED"
            item["handoff"] = d.get("handoff")
        except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as e:
            item.update(status="UNAVAILABLE",reason=str(e)[:180])
            manifest.append(item);continue
        manifest.append(item)
        for symbol in SYMBOLS:
            a=fields[symbol];cnt=a["counts"]
            row=d.get("rows",{}).get(symbol)
            if not isinstance(row,dict):
                cnt["symbol_missing"]+=1;continue
            cnt["snapshots"]+=1
            cutoff=row.get("data_quality",{}).get("decision_timestamp")
            if not num(cutoff) or cutoff>ts+1:
                cnt["decision_clock_missing"]+=1;cutoff=state_ts
            else:
                cnt["decision_clock_available"]+=1
            visual=row.get("suite",{}).get("visual",{}).get("tail",{})
            for tf,step in STEPS.items():
                values=row.get("chart",[]) if tf=="H1" else visual.get(tf,[])
                add_visual(a["visual"][tf],a["visual_conflicts"][tf],values,step,cutoff,cnt)
            q=row.get("quote",{})
            if isinstance(q,dict):
                b,ask,oi,ex,rec=q.get("bid"),q.get("ask"),q.get("oi"),q.get("asof"),q.get("received")
                if all(map(num,(b,ask,oi,ex,rec))) and 0<b<=ask and oi>=0 and 0<ex<=rec<=cutoff:
                    a["point_quotes"].add((ex,rec,b,ask,oi))
                    rate=q.get("funding_rate")
                    if num(rate):a["fund_rate_points"].add((ex,rate))
                spec=tuple(q.get(k) for k in ("tick","contract","step","min_qty","max_qty","max_lev","fee"))
                if all(map(num,spec)) and min(spec[:-1])>0 and spec[-1]>=0:
                    a["specs"].add(spec)
                    cnt["spec_observations"]+=1
            for m in d.get("measurements",{}).get(symbol,[]) if isinstance(d.get("measurements",{}),dict) else []:
                if not isinstance(m,dict):cnt["measurement_invalid"]+=1;continue
                at=m.get("at");v=m.get("ohlcv")
                if not type(at)is int or not good_stamp(at-60,60,cutoff) or not isinstance(v,list) or len(v)!=5 or not good_ohlc(v) or not num(v[4]) or v[4]<0:
                    cnt["measurement_invalid"]+=1;continue
                t=at-60
                record(a["m1v"],a["m1v_conflicts"],t,v)
                known=m.get("known_ms")
                # Report snapshot-confirmed market observations only if known
                # by the original row cutoff, never derive an absent clock.
                if not num(known) or not at*1000<=known<=cutoff*1000:
                    cnt["measurement_clock_unknown"]+=1;continue
                record(a["m1v_clocked"],a["m1v_clocked_conflicts"],t,v)
                # Point quote retained inside a measurement, not continuous BBO
                # and not a synchronised quote-to-quote print interval.
                ex,rec,b,ask,oi=(m.get(k) for k in ("exchange_time","received","bid","ask","oi"))
                if all(map(num,(ex,rec,b,ask,oi))) and 0<ex<=rec<=cutoff and 0<b<=ask and oi>=0:
                    record(a["measurement_quote"],a["measurement_quote_conflicts"],(ex,rec),(b,ask,oi))
                    rate=m.get("funding")
                    if num(rate):
                        record(a["measurement_funding_rates"],a["measurement_funding_conflicts"],(ex,rec),(rate,))
                buy,sell,trades=m.get("buy"),m.get("sell"),m.get("trades")
                if all(map(num,(buy,sell,trades))) and trades>0 and int(trades)==trades and min(buy,sell)>=0 and v[4]>0 and math.isclose(buy+sell,v[4],rel_tol=1e-9,abs_tol=1e-8):
                    # Existing aggregate observation, *not raw constituent IDs*.
                    record(a["delta"],a["delta_conflicts"],t,(buy-sell,buy,sell,trades))
                    quality=classify_minute(m,at,cutoff*1000)
                    cnt["recorded_flow_quality/"+quality["status"]]+=1
                    if quality["status"] in ("EXACT_STRICT","EXACT_THIN","EXACT_BALANCED"):
                        record(a["corroborated"],a["corroborated_conflicts"],t,(quality["delta"],buy,sell,trades))
                        if quality["status"]=="EXACT_STRICT":
                            record(a["strict"],a["strict_conflicts"],t,(quality["delta"],trades))
                spot=m.get("spot_delta")
                if num(spot):
                    record(a["spot_delta"],a["spot_conflicts"],t,(spot,))
            pos=d.get("positions",{})
            pos=([pos[symbol]] if isinstance(pos,dict) and isinstance(pos.get(symbol),dict) else []) + [p for p in d.get("closed",[]) if isinstance(p,dict) and p.get("symbol")==symbol]
            for p in pos:
                for f in p.get("funding_events",[]):
                    if isinstance(f,dict) and all(num(f.get(x)) for x in ("at","rate","cost")):
                        a["fund_events"].add((p.get("opened"),f["at"],f["rate"],f["cost"]))
    per={}
    for symbol,a in fields.items():
        compare=set(a["m1v"])&set(a["visual"]["M1"])
        conflict=set(t for t in compare if tuple(a["m1v"][t][:4])!=a["visual"]["M1"][t])
        per[symbol]={"counts":dict(a["counts"]),
                     "visual_ohlc":{tf:coverage(a["visual"][tf],step,a["visual_conflicts"][tf]) for tf,step in STEPS.items()},
                     "m1_ohlcv_snapshot":coverage(a["m1v"],60,a["m1v_conflicts"]),
                     "m1_ohlcv_clocked":coverage(a["m1v_clocked"],60,a["m1v_clocked_conflicts"]),
                     "m1_ohlc_cross_source_mismatch":len(conflict),
                     "reported_arithmetic_volume_matched":coverage(a["delta"],60,a["delta_conflicts"]|a["m1v_clocked_conflicts"]),
                     "recorded_source_and_volume_corroborated":coverage(a["corroborated"],60,a["delta_conflicts"]|a["corroborated_conflicts"]|a["m1v_clocked_conflicts"]),
                     "strict_recorded":coverage(a["strict"],60,a["strict_conflicts"]|a["delta_conflicts"]|a["corroborated_conflicts"]|a["m1v_clocked_conflicts"]),
                     "recorded_spot_delta":coverage(a["spot_delta"],60,a["spot_conflicts"]),
                     "row_bbo_oi_recorded_clock_points":len(a["point_quotes"]),
                     "valid_funding_rate_points":len(a["fund_rate_points"]),
                     "measurement_bbo_oi_recorded_clock_points":len(set(a["measurement_quote"])-a["measurement_quote_conflicts"]),
                     "clocked_measurement_bbo_oi_conflicts":len(a["measurement_quote_conflicts"]),
                     "clocked_measurement_funding_rate_points":len(set(a["measurement_funding_rates"])-a["measurement_funding_conflicts"]),
                     "contract_spec_distinct_tuples":[list(x) for x in sorted(a["specs"])],
                     "paper_position_funding_events":len(a["fund_events"]),
                     "raw_full_trade_ids":None,"raw_full_depth_history":None,
                     "independent_funding_schedule_history":None}
    gaps=[b[0]-a[0] for a,b in zip(sorted(rows),sorted(rows)[1:])]
    return {"ref":ref,"git_commit_count":len(logs),"cycle_subject_count":len(rows),"subject_counts":dict(subjects),
            "history_start_utc":utc(min(rows)[0]),"history_end_utc":utc(max(rows)[0]),
            "history_span_days":(max(rows)[0]-min(rows)[0])/86400,
            "max_commit_gap_seconds":max(gaps,default=0),"selected_count":len(selected),
            "verified_count":sum(x["status"]=="VERIFIED" for x in manifest),
            "oldest_state_utc":utc(first_state) if first_state else None,"latest_state_utc":utc(last_state) if last_state else None,
            "revisions":dict(revisions),"selected_handoff_flags":dict(Counter(str(x.get("handoff")) for x in manifest if x["status"]=="VERIFIED")),"manifest":manifest,"per_symbol":per,
            "scope":"Hourly selected Git ledger snapshots, not automatically ordinary scans; recorded clocks and arithmetic not independent original provider receipts; no raw venue feed or executable full history."}

def audit_legacy(root):
    per={k:{"timestamps":set(),"keys":{},"conflicts":set()} for k in SYMBOLS}
    manifest=[];outer=set();shape=Counter();count=raw_count=0
    for f in sorted((Path(root)/"research_archive").glob("microstructure_samples-*.json.gz")):
        raw=f.read_bytes();d=json.loads(gzip.decompress(raw))
        manifest.append({"file":f.name,"sha256":hashlib.sha256(raw).hexdigest(),"bytes":len(raw),"rows":len(d["rows"]),"stream":d["stream"],"start":d["start"]})
        for r in d["rows"]:
            t,rows=json.loads(r);count+=1;outer.add(t)
            for v in rows:
                raw_count+=1;shape[len(v)]+=1
                if not v or v[0] not in per:continue
                p=per[v[0]]
                p["timestamps"].add(t);key=tuple(v[1:])
                if t in p["keys"] and p["keys"][t]!=key:p["conflicts"].add(t)
                p["keys"].setdefault(t,key)
    result={}
    for k,p in per.items():
        times=sorted(p["timestamps"]);gaps=[(b-a)/1000 for a,b in zip(times,times[1:])]
        result[k]={"unique_points":len(times),"conflicting_points":len(p["conflicts"]),
                   "first_utc":utc(times[0]/1000) if times else None,"last_utc":utc(times[-1]/1000) if times else None,
                   "median_gap_s":st.median(gaps) if gaps else None,"max_gap_s":max(gaps) if gaps else None}
    return {"file_count":len(manifest),"manifest":manifest,"outer_rows":count,"outer_unique_timestamps":len(outer),
            "raw_symbol_rows":raw_count,"row_shapes":dict(shape),"per_symbol":result,
            "first_utc":utc(min(outer)/1000) if outer else None,"last_utc":utc(max(outer)/1000) if outer else None,
            "scope":"Inherited pre-MOON ALFA snapshots; do not infer fields by array position or treat as OHLCV/raw trades/MOON route outcomes."}

def main():
    p=argparse.ArgumentParser();p.add_argument("repo",type=Path);p.add_argument("--ref",default=REF);p.add_argument("--output",type=Path)
    a=p.parse_args()
    result={"official_sources":DOCS,"native":audit_native(a.repo,a.ref),"legacy":audit_legacy(a.repo),
            "multi_month_mexc_perp_executable":"NOT_AVAILABLE_IN_AUDITED_SOURCES",
            "mexc_static_free_download":"DOCUMENTED_SPOT_ONLY; no perpetual coverage verified",
            "strict_native_historical_pf":"UNKNOWN"}
    s=json.dumps(result,indent=2,sort_keys=True,allow_nan=False)+"\n"
    if a.output:a.output.write_text(s)
    else:print(s,end="")
if __name__=="__main__":main()
