#!/usr/bin/env python3
"""Read-only frozen MOON CORE9 indicator audit (Python 3.9+).
Usage: python3 -B core9_calibration.py path/to/zenalgo_state.json
Optional (only on frozen source): add --pr48 to import research.core81.checks from a1df023.
No network, write, forecast, or simulated execution.
"""
import argparse, hashlib, json, math, sys
from collections import Counter
from datetime import datetime, timezone
from statistics import fmean
EXPECTED_BLOB="406584135392cb4adbf5b123be94e38250efbf62"
PR48="a1df0231c0a3ea67261921c30edafb00285d320e"
P0="e36cbf707e3f763129a24cb88cfa55d947a65ed0"
def audit(s, *, check=None):
    rows=s["rows"]; total=Counter(); gaps=Counter(); seen=Counter(); actual=Counter()
    offsets=[]; ranks=[]; market=[]; sessions=[]; captured=Counter()
    eq1=eq2=0
    for symbol,row in rows.items():
        M=row["suite"]["modules"]; metrics={k:v["metrics"] for k,v in M.items()}; mr=lambda k:metrics[k].get("research_v2",{})
        eq1 += M["Coin X"]["side"]==M["Dominator"]["side"]
        eq2 += metrics["Q"]["rsi"]==metrics["Advanced RSI"]["ma"]==metrics["Mars"]["ma"]
        pp=row["oi"].get("price_pct"); oo=row["oi"].get("oi_pct")
        quad=(("LONG_ENTER" if pp>0 else "SHORT_ENTER") if oo>0 else ("SHORT_CLOSE" if pp>0 else "LONG_CLOSE")) if pp and oo and row["oi"]["valid"] else "UNKNOWN_OR_NEUTRAL"
        seen["oi_truth_table"] += quad==mr("Advanced Open Interest").get("price_oi_state")
        seen["m1_trade_tape"] += bool(row["suite"]["tape"].get("valid"))
        seen["strict_delta14"] += mr("Delta").get("actual14") is not None
        seen["five_z_complete"] += mr("Five Elements")["coverage"]==5
        seen["paired_Bender"] += mr("Bender").get("divergence") is not None
        seen["engine_tape_score"] += mr("Engine")["1"].get("tape_score") is not None
        for tf,f in mr("Ultimate").items():
            actual[tf]+=f.get("actual_ratio") is not None
        for name,stamps in row["suite"]["visual"].get("divergences",{}).items():
            for t1,p1,t2,p2,known,side,hidden in stamps:
                captured[name]+=1; offsets.append((known-t2,known<=s["updated"],t1<t2))
        chart=row["chart"]; day=s["updated"]//86400*86400; p=chart[-1][4]
        oi=next((b[1] for b in chart if b[0]==day),None)
        if oi and len(chart)>24 and chart[-25][0]+24*3600==chart[-1][0]:
            v=metrics["Dominator"]["returns"][symbol]
            sessions.append(dict(symbol=symbol,returned=v,close24=100*(p/chart[-25][4]-1),
                                 day_open_pct=100*(p/oi-1)))
        if check:
            verdict=check(metrics,row["suite"]["tape"],row["oi"])
            for k,v in verdict.items():
                total["PASS" if v is True else "FAIL" if v is False else "UNAVAILABLE"]+=1
                if v is None:gaps[k]+=1
    for p in s["closed"]:
        part=p["signal"].get("engine",{}).get("sides",{}).get(str(p["side"]),{})
        score=part.get("supports",{})
        if "Market Regime" not in score or "Momentum Scalp" not in score:continue
        a=score["Market Regime"]; e=a["evidence"]; m=score["Momentum Scalp"]["evidence"]
        if not {"Coin X","Dominator"}<=e.keys():continue
        old=a["score"]; new=(sum(e.values())-e["Dominator"])/(len(e)-1)
        ranks.append((e["Coin X"]==e["Dominator"],old!=new,m["Mars"]==m["Q"]==m["Advanced RSI"]))
        if p["signal"]["system"]=="Market Regime":
            other={r:score[r]["score"] for r,_,_ in part["choices"] if r!="Market Regime"}
            market.append(dict(symbol=p["symbol"],side=p["side"],old=old,new=new,other=other))
    return dict(cutoff_utc=datetime.fromtimestamp(s["updated"],timezone.utc).isoformat(),code=s["revision_sha"],
                assets=len(rows),closed=len(s["closed"]),counts=dict(seen),ultimate_actual=dict(actual),
                same_coin_dominator=eq1,same_rsi_line=eq2,entry_receipts=len(ranks),
                dup_entry=sum(x[0] for x in ranks),entry_support_score_changed=sum(x[1] for x in ranks),
                triple_side_same=sum(x[2] for x in ranks),market_selected=market,
                divs=dict(captured),n_div=len(offsets),known_confirmed=sum(o==(1200,True,True) for o in offsets),
                session_returns=sessions,internal_checks=dict(total) if check else None,
                internal_missing_by_name=dict(gaps) if check else None)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("state");ap.add_argument("--pr48",metavar="PINNED_CHECKOUT")
    a=ap.parse_args()
    raw=open(a.state,"rb").read(); git_blob=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    if git_blob!=EXPECTED_BLOB:raise SystemExit("wrong frozen state blob; refusing to mix periods")
    state=json.loads(raw)
    if state.get("revision_sha")!=P0:raise SystemExit("wrong live code revision")
    check=None
    if a.pr48:
        import subprocess
        if subprocess.check_output(["git","-C",a.pr48,"rev-parse","HEAD"],text=True).strip()!=PR48:
            raise SystemExit("wrong auditor revision")
        sys.path.insert(0,a.pr48)
        from research.core81 import checks
        check=checks
    print(json.dumps(audit(state,check=check),ensure_ascii=False,indent=2))
if __name__=="__main__":main()
