"""Audit existing immutable PAPER receipts only. No market contact or writes."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
from zenalgo_config import LEDGER,SYMBOLS
from zenalgo_indicator_diagnostics import five_factor_sources

LIVE_BASE="3eb89f2e0954e7eb163ae27aed4096df79e953e8"


def audit(folder,manifest):
    states=[];seen=set()
    for line in manifest.read_text().splitlines():
        sha,blob=line.split()
        if sha in seen:raise ValueError("duplicate commit")
        seen.add(sha)
        data=(folder/(sha+".json")).read_bytes()
        if hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()!=blob:
            raise ValueError(("blob mismatch",sha))
        s=json.loads(data)
        if s["revision_sha"]!=LIVE_BASE or s["mode"]!="PAPER" or s["ledger"]!=LEDGER or set(s["rows"])!=set(SYMBOLS):
            raise ValueError(("wrong runtime scope",sha))
        states.append((sha,s))
    states.sort(key=lambda item:item[1]["updated"])
    if not states or any(b[1]["updated"]<=a[1]["updated"] for a,b in zip(states,states[1:])):
        raise ValueError("empty or repeated decision cycle")
    counts=Counter();gaps=defaultdict(list);setups=set();price_setups=set()
    for sha,s in states:
        for k,d in s["rows"].items():
            decision=d["data_quality"]["decision_timestamp"]
            r=five_factor_sources(d,s["measurements"][k],decision)
            counts["rows"]+=1;counts["status/"+r["status"]]+=1
            if r["status"]!="OBSERVED_NOT_ADMISSION":
                continue
            counts["native_cov/"+str(r["native_non_null_z"])]+=1
            counts["clock_count/"+str(r["clocked_factor_count"])]+=1
            verified=r["source"]["delta"]["status"]=="EXACT_STRICT_WINDOWS_CLOCKED"
            if r["native_non_null_z"]==5 and not verified:
                counts["native_cov5_without_strict_delta_clock"]+=1
            for name,v in r["source"].items():
                counts[name+"/"+v["status"]]+=1
            for name,v in r["z_provenance"].items():
                counts["z_exact/"+str(v["same_native_distribution"])]+=1
                if v["prior_observations"]>=24:counts["z_n24/"+name]+=1
                if v["clock_proven_observations"]>=24:counts["z_clock_n24/"+name]+=1
                if v["clock_only_z"] is not None:counts["z_clock_nonnull/"+name]+=1
                gaps[name].append(v["skipped_nominal_minutes"])
            counts["spot/"+r["spot_components"]["status"]]+=1
            if d["core"]["basis"]=="DEALS_14_OI":
                counts["native_core"]+=1
                if not verified:counts["native_core_unproven_delta"]+=1
            for a in s.get("scenarios",{}).get(k,{}).values():
                review=a.get("five")
                if not review or review.get("at")!=decision or a.get("last_bar")!=d["trigger_bar"]:
                    continue
                counts["five_review_observations"]+=1
                setups.add(a["setup_id"])
                counts["five_next/"+review["next"]]+=1
                counts["five_observed/"+str(review["observed"])]+=1
                counts["five_provisional_observations"]+=bool(a.get("provisional"))
                if review["next"]=="PRICE_REVIEW":price_setups.add(a["setup_id"])
                counts["five_all_factors_true"]+=all(v is True for v in review["factors"].values())
                for name,v in review["factors"].items():
                    counts[f"factor_vote/{name}/{v}"]+=1
    return dict(runtime_base=LIVE_BASE,cycles=len(states),first_sha=states[0][0],
        last_sha=states[-1][0],first=states[0][1]["updated"],last=states[-1][1]["updated"],
        manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
        counts=dict(counts),z_skipped_nominal_minutes={k:[min(v),max(v)] for k,v in gaps.items()},
        unique_five_setups=len(setups),unique_price_review_setups=len(price_setups),
        new_exchange_GET=0,evidence_kind="IMMUTABLE_ASOF_OBSERVATIONS_NOT_FILLS")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("folder",type=Path);p.add_argument("manifest",type=Path)
    a=p.parse_args()
    print(json.dumps(audit(a.folder,a.manifest),sort_keys=True,allow_nan=False,indent=2))
