"""Independent candidate records. No access to the execution ledger for writes."""
import os
from collections import Counter
from statistics import mean
import zenalgo_config as C
from zenalgo_vwap import daily_trail
from zenalgo_engine import manage, size, exit_value
from zenalgo_suite import SYSTEMS
from zenalgo_systems import missing_plan

def lifecycle(d,k,now):
    suite=d.get("suite",{})
    issued=[]
    for side,x in d.get("engine",{}).get("sides",{}).items():
        s=int(side)
        for name,family,z in x["choices"]:
            c=next((a for a in suite.get("candidates",[]) if a["side"]==s and
                    a["system"]==name and a["family"]==family and a["zone"]==z),None)
            reason=missing_plan(d,z,s) if not c else c.get('reject')
            stage="LOCATION" if reason=="ZONE_SIDE" else "GEOMETRY" if not c else "ECONOMICS" if reason else "RISK"
            if name=="Orderflow":
                tape=suite.get("tape",{})
                if not tape.get("valid"):
                    stage,reason="MARKET_DATA","NO_TAPE"
                elif s*tape["delta"]<=0:
                    stage,reason="CONFIRMATION","FLOW_CONFLICT"
            trigger=d.get("trigger_bar",d["bar"])
            idea=dict(symbol=k,system=name,family=family,side=s,zone=z,trigger=trigger,
                      at=now,stage=stage,reason=reason,regime=x["regime"]["mode"],
                      session="+".join(d["engine"]["sessions"]) or "OTHER",
                      status="DATA_UNAVAILABLE" if stage=="MARKET_DATA" else "BLOCKED" if reason else "ELIGIBLE")
            if c:
                idea.update({i:c.get(i) for i in ("entry","sl","tp","net_rr","risk_usdt","reward_usdt","geometry","support")})
            idea["id"]="/".join(map(str,(k,name,family,s,trigger)))
            issued.append(idea)
    return issued

def mark_excursions(p,b):
    s=p["side"];value=lambda x:(x-p["entry"])*s*p["qty"]
    p["mae"]=min(p.get("mae",0.),value(b.l),value(b.h))
    p["mfe"]=max(p.get("mfe",0.),value(b.l),value(b.h))

def summary(trades):
    xs=sorted(trades,key=lambda p:p["closed"])
    nets=[p["net"] for p in xs];win=sum(x for x in nets if x>0);loss=-sum(x for x in nets if x<0)
    eq=peak=mdd=pos=neg=best=worst=0
    for v in nets:
        eq+=v;peak=max(eq,peak);mdd=max(mdd,peak-eq)
        pos=pos+1 if v>0 else 0;neg=neg+1 if v<0 else 0
        best=max(best,pos);worst=max(worst,neg)
    def avg(key):return mean(p[key] for p in xs if p.get(key)!=None) if any(p.get(key)!=None for p in xs) else None
    fees=sum(p.get("entry_fee",0)+p.get("exit_fee",0) for p in xs)
    impact=sum(p.get("spread_cost",0)+p.get("slippage_cost",0) for p in xs)
    funding=sum(p.get("funding",0) for p in xs)
    wins=[v for v in nets if v>0];losses=[v for v in nets if v<0]
    return dict(average_win=mean(wins) if wins else None,average_loss=mean(losses) if losses else None,
                trades=len(xs),net=eq,wr=100*sum(x>0 for x in nets)/len(xs) if xs else None,
                pf=win/loss if loss else "∞" if win else None,expectancy=mean(nets) if xs else None,
                avg_r=mean(p['net']/p['risk'] for p in xs) if xs and all(p.get('risk') for p in xs) else None,
                realized_mdd=mdd,mae=avg("mae"),mfe=avg("mfe"),fees=fees,impact=impact,
                funding=funding,costs=fees+impact+funding,gross=eq+fees+impact+funding,
                duration=mean(p["closed"]-p["opened"] for p in xs) if xs and all("opened" in p for p in xs) else None,
                best_streak=best,worst_streak=worst,exits=dict(Counter(p.get("reason","UNKNOWN") for p in xs)))

def research(state,rows,candles,feed):
    # Separate simulated books per route. One position per system and instrument.
    audit=state.setdefault("research",dict(open={},closed=[],recent=[],counts={},since=feed.now))
    book=audit["open"];seen=audit.setdefault("seen",{})
    for key,p in list(book.items()):
        k=p["symbol"];d=rows[k];bars=candles[k];q=d["quote"]
        start=max((p["opened"]+59)//60*60,p["checked"]//60*60)
        history=[b for b in bars if b.t>=start]
        if not history or history[0].t!=start or history[-1].t+60!=feed.now//60*60:
            if start<feed.now//60*60:
                audit["counts"][p["signal"]["system"]]["incomplete"]+=1
                del book[key]
            continue
        # Funding must be known before carrying a research trade across settlement.
        if p["checked"]//3600!=feed.now//3600:
            # A revised idea must never add a funding request, even after rollback.
            if p.get("revision_only"):
                audit["counts"][p["signal"]["system"]]["incomplete"]+=1
                del book[key]
                continue
            try:charges=feed.settlements(k,p["checked"])
            except (ValueError,OSError,KeyError,TypeError):
                audit["counts"][p["signal"]["system"]]["incomplete"]+=1
                del book[key];continue
        else:charges=[]
        for b in history:
            while charges and charges[0][0]<=b.t:
                p["funding"]+=charges.pop(0)[1]*b.o*p["side"]*p["qty"]
            trail=daily_trail(d,p['side']) if b is history[-1] else None
            if manage(p,q,b,trail):
                p["closed"]=b.t+60
                audit["closed"].append(book.pop(key))
                break
            mark_excursions(p,b)
        # A settlement exactly on the new hour can follow the last closed
        # candle. Do not lose it by advancing the settlement cursor.
        if key in book:
            for _,rate in charges:
                p["funding"]+=rate*history[-1].c*p["side"]*p["qty"]
        p["checked"]=feed.now
    for k,d in rows.items():
        ideas=lifecycle(d,k,feed.now)
        for a in ideas:
            name=a["system"];key=k+"/"+name
            if a["id"] in seen:continue
            if os.getenv("MOON_RESEARCH_REVISIONS_ENABLED")=="1":
                trigger=a["trigger"]
                if type(trigger) is not int or not trigger+60<=feed.now<=trigger+60+C.SIGNAL_AGE:
                    continue
                if a.get("reason"):
                    attempt=a["id"]+"/invalid"
                    if attempt in seen:
                        continue
                    seen[attempt]=feed.now
                    a["revision"]="INVALID"
                else:
                    a["revision"]="REVISED" if a["id"]+"/invalid" in seen else "FIRST"
                    seen[a["id"]]=feed.now
            else:
                if a["id"]+"/invalid" in seen:
                    continue
                seen[a["id"]]=feed.now
            count=audit["counts"].setdefault(name,dict(detected=0,confirmed=0,opened=0,rejected=0,incomplete=0,reasons={}))
            count["detected"]+=1
            if a["stage"] not in ("MARKET_DATA","CONFIRMATION"):count["confirmed"]+=1
            if not a["reason"] and key in book:a.update(reason="DUPLICATE",stage="RISK",status="BLOCKED")
            if not a["reason"]:
                q=d["quote"];p=size(dict(a),q,C.START)
                if p:
                    p.update(symbol=k,opened=feed.now,checked=feed.now,
                             signal={i:a[i] for i in ("system","family","id","session","regime")})
                    if a.get("revision")=="REVISED":
                        p["revision_only"]=True
                    book[key]=p;count["opened"]+=1
                else:a.update(reason="SIZE",stage="RISK",status="BLOCKED")
            if a["reason"]:
                count["rejected"]+=1;reasons=count["reasons"]
                reasons[a["reason"]]=reasons.get(a["reason"],0)+1
            audit["recent"].append(a)
    audit["recent"]=audit["recent"][-C.RESEARCH_HISTORY:]
    audit["seen"]={k:t for k,t in seen.items() if t>=feed.now-C.SIGNAL_AGE}
    audit["stats"]={name:dict(summary([p for p in audit["closed"] if p["signal"]["system"]==name]),
                                 **audit["counts"].get(name,{})) for name in SYSTEMS}

def dimensions(closed):
    keys=dict(asset=lambda p:p.get("symbol"),side=lambda p:{1:"LONG",-1:"SHORT"}.get(p.get("side")),
              regime=lambda p:p.get("signal",{}).get("regime"),session=lambda p:p.get("signal",{}).get("session"))
    return {name:{str(x or "—"):summary([p for p in closed if fn(p)==x]) for x in set(map(fn,closed))} for name,fn in keys.items()}
