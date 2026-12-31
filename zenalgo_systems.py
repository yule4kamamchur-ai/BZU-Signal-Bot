"""BZU's transparent PAPER adaptation. No external order or account access."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from statistics import mean,pstdev
import zenalgo_config as C
from zenalgo_frames import roll,composite
from zenalgo_delta import split,delta
from zenalgo_profile import Profile
from zenalgo_vwap import weighted
from zenalgo_fvg import gaps,active_gaps
from zenalgo_channel import swings,channel
from zenalgo_oi import classify


def sign(x):
    return (x>0)-(x<0)


def signed(b):
    buy,sell,_=split(b)
    return buy-sell


def aligned_oi(q,prior,f):
    # Approximation to the snapshot interval, never reuse a full H1 delta.
    start=(prior or {}).get("ts",0)
    window=[b for b in f["m1"] if b.t>=start//60*60 and b.t+60<=f["now"]]
    valid=bool(start and prior.get("oi") and q.get("oi") and 0<f["now"]-start<=C.MAX_OI_GAP
               and window and window[0].t==start//60*60 and window[-1].t+60==f["now"]//60*60
               and all(b.t-a.t==60 for a,b in zip(window,window[1:])))
    pairs=[split(b) for b in window] if valid else []
    buy,sell=sum(p[0] for p in pairs),sum(p[1] for p in pairs)
    return dict(classify(q["price"],q["oi"],prior if valid else None,
                         dict(delta=buy-sell,buy_vol=buy,sell_vol=sell)),
                valid=valid,bars=len(pairs))


def sessions(bars):
    out={}
    for name,zone,start,end in C.SESSION_WINDOWS:
        now=datetime.fromtimestamp(bars[-1].t,ZoneInfo(zone))
        if start<=now.hour<end:
            t=now.replace(hour=start,minute=0,second=0).timestamp()
            past=[b for b in bars[:-1] if t<=b.t]
            if past and past[0].t==t:
                lo,hi=min(b.l for b in past),max(b.h for b in past)
                out[name]=[lo+(hi-lo)*i/4 for i in range(5)]
    return out


def pressure(f):
    m=f["m1"]
    recent=m[-C.BASIS_WINDOW-1:]
    spot=f["spot"]
    baseline=[b.c/spot[b.t].c-1 for b in recent[:-1] if b.t in spot]
    current=m[-1].c/spot[m[-1].t].c-1 if m[-1].t in spot else None
    z=None
    # Missing a small number of matched minutes does not invalidate the
    # observed distribution. Require the latest exact pair and >=80% coverage.
    if current is not None and len(baseline)>=C.MIN_BASIS_SAMPLES:
        sd=pstdev(baseline)
        if sd:
            z=(current-mean(baseline))/sd

    a,b=m[-2:]
    wave=delta(m[-60:])
    cash=[spot[x.t] for x in m[-C.DELTA_LENGTH:] if x.t in spot]
    # Compare normalized pressure, never add unlike contract and spot units.
    def ratio(xs):
        return sum(map(signed,xs))/(sum(x.v for x in xs) or 1)
    flow=ratio(m[-C.DELTA_LENGTH:])
    blended=(flow+ratio(cash))/2 if len(cash)==C.DELTA_LENGTH else flow
    return dict(basis=current,z=z,basis_samples=len(baseline),spot=len(cash)==C.DELTA_LENGTH,flow=blended,
                volume=b.v/(mean(x.v for x in m[-C.SPIKE_LOOKBACK-1:-1]) or 1),
                delta=wave["delta"],cumulative=wave["cumulative"],vector=wave["vector"],
                spike=wave["spike"],wave=wave["delta"]-signed(a),cross=wave["cross"])


def regime(macro,h1,h4,vein,s):
    # ETH/BTC and basket breadth are rotation proxies; no external dominance feed.
    rotation=macro["ethbtc"]+macro["sol"]+macro["eth"]+macro["btc"]
    market={"BTC_DOWN_ALT_DOWN":-1,"BTC_UP_ALT_UP":1,"ALT_STRONG":1}.get(macro["tag"],0)
    breadth=macro["breadth"] if s>0 else macro["down_breadth"]
    votes=[market*s,sign(rotation)*s,sign(h4[-1].c-mean(x.c for x in h4[-C.AVG:]))*s,
           sign(h1[-1].c-vein)*s,int(breadth>=C.BREADTH)]
    score=sum(votes)
    return dict(score=score,allowed=score>C.REGIME_FLOOR,risk=C.RISK_TARGET if score>=C.REGIME_ALIGNED else C.DEFENSIVE_RISK,
                mode="ALIGNED" if score>=C.REGIME_ALIGNED else "DEFENSIVE" if score>C.REGIME_FLOOR else "BLOCK")


def elements(p,oi,stable,direction,structure,value,relative,s):
    tag=oi["tag"]
    support=("LONG_ENTER","SHORT_CLOSE") if s>0 else ("SHORT_ENTER","LONG_CLOSE")
    v=p["volume"]
    votes=dict(volume=v>=1,delta=p["delta"]*s>0 and p["cumulative"]*s>0,
               oi=tag in support,basis=p["basis"] is not None and abs(p["basis"])<=C.MAX_BASIS,
               stable=stable is not None and abs(stable-1)<=C.STABLE_LIMIT,
               trend=direction*s>0,structure=structure*s>0,value=value*s>0,
               relative=relative*s>0,vector=p["vector"].endswith("UP" if s>0 else "DOWN"))
    # Soft filters: stale OI, quiet M1 volume, basis or stablecoin noise lower the score
    # instead of hard-blocking all entries.
    veto=None
    score=sum(C.WEIGHTS[k] for k,x in votes.items() if x)
    return dict(score=score,votes=votes,veto=veto)


def zones(d,f,s):
    result=[]
    def add(name,lo,hi=None):
        result.append(dict(name=name,lo=lo,hi=lo if hi is None else hi,fresh=False))
    if os.environ.get('MOON_CAUSAL_FVG_REACTION')=='1':
        # A gap is available only after its third formation bar closes. The
        # formation bar itself cannot be the subsequent retest. Keep both
        # existing timeframe sources, prices, vector and fill predicates.
        for tf,key,seconds in (("M15","m15",900),("H1","h1",3600)):
            for lo,hi,side,t in active_gaps(f[key]):
                if side==s:
                    add(tf+" FVG",lo,hi)
                    result[-1]['known_at']=t+seconds
    else:
        for tf,gs in (("M15",gaps(f["m15"])),("H1",d["fvg"])):
            for lo,hi,side in gs:
                if side==s:
                    add(tf+" FVG",lo,hi)
    for name,x in d["vwap"]["anchors"].items():
        add(name+" VWAP",x)
    for k in ("POC","VAH","VAL"):
        add("M15 "+k,f["profile"][k])
        add("D d"+k,d["profile"]["D"]["developing"][k])
    for x in d["profile"]["naked"]+d["vwap"]["history"]:
        if x["touch_count"]==0:
            add(x["name"],x["price"])
            result[-1]["fresh"]=True
    if d["channel"]:
        for k in ("LOC","VAH","VAL"):
            add(k,d["channel"][k])
    add("Daily Open",d["daily_open"] if "daily_open" in d else d["vwap"]["daily_open"])
    suite=f.get("suite",{})
    for name,level in suite.get("modules",{}).get("Boxer",{}).get("metrics",{}).items():
        if isinstance(level,list):
            for x in level: add(name+" Boxer",x)
    for x in suite.get("blocks",[]):
        if x["side"]==s: result.append(x.copy())
    for k in ("POC","VAH","VAL"):
        if k in suite.get("swing",{}): add("Swing "+k,suite["swing"][k])
    for key,control in f["controls"].items():
        if control:
            for k in ("POC","VAH","VAL"):
                add(key+" Control "+k,control[k])
    for x in d["vwap"]["monday"]:
        add("Monday Range",x)
    return result


def in_zone_range(z,radius,*prices):
    return all(z['lo']-radius<=v<=z['hi']+radius for v in prices)


def reaction(z,a,b,s,r):
    edge=z["hi"] if s>0 else z["lo"]
    def touches(bar):
        return (('known_at' not in z or bar.t>=z['known_at']) and
                bar.l<=z["hi"]+r and bar.h>=z["lo"]-r)
    hit=touches(b) or touches(a)
    return hit and (b.c-edge)*s>=-r*0.25 and (b.c-b.o)*s>=0


def routes(x,trace=None):
    from zenalgo_checks import check
    out=[]
    t=x["trend"];flow=x["pressure"];quiet=not x["steep_against"]
    check(out,trace,"Five Elements","TV",x["break"],trend=t,breakout=x["break"],
          vector=x["vector"],pressure=flow)
    check(out,trace,"Five Elements","CV",x["reversal"],reverse=x["reversal"],
          pressure=flow,div=x["divergence"],slope=quiet)
    check(out,trace,"Avenger Flow","PBV",x["value"],trend=t,stack=x.get("stack",True),
          value=x["value"],pull=x["pullback"],pressure=flow,shift=x["shift"])
    check(out,trace,"Sniper Entry","PBV" if t else "CV",x["sniper"],sniper=x["sniper"],
          bias=t or x["divergence"],pressure=flow,detector=x["detector"],slope=quiet)
    check(out,trace,"Breakout Expansion","TV" if t else "CV",x["release"],
          release=x["release"],pressure=flow,wave=x["wave"],slope=quiet)
    return out


def triggers(d,f,p,s,trend,r,tilt,trace=None):
    m=f["m1"]
    a,b=m[-2:]
    five=f["m5"]
    prior=five[-C.COMPRESSION-1:-1]
    leg=five[-1]
    low,high=min(x.l for x in prior),max(x.h for x in prior)
    edge=high if s>0 else low
    def line(name,x):
        return dict(name=name,lo=x,hi=x,fresh=True)
    def near(z):
        return reaction(z,a,b,s,r) and in_zone_range(z,r,d["price"])
    points=sorted(zones(d,f,s),key=lambda z:abs(d["price"]-(z["lo"]+z["hi"])/2))
    hits=[z for z in points if near(z)]
    value=next((z for z in hits if "VWAP" in z["name"] or "FVG" in z["name"] or
                "POC" in z["name"] or "VA" in z["name"]),None)
    band=f["mid"]-s*f["sd"]
    reverse=next((z for z in hits if s*(z["lo" if s>0 else "hi"]-band)<=r),None)
    prior_extreme=min(m[-C.DELTA_LENGTH:-2],key=lambda x:s*(x.l if s>0 else x.h))
    extreme=lambda x:x.l if s>0 else x.h
    divergence=(s*(extreme(a)-extreme(prior_extreme))<=0 and s*(signed(a)-signed(prior_extreme))>0)
    pullback=(leg.c-five[-2].c)*s<0 or (a.c-m[-5].c)*s<0
    pressure=p["flow"]*s>0 or p["delta"]*s>0
    edge_zone=line("M5",edge)
    # Accept the impulse close or the first clean return, not every nearby bar.
    after=[t for t in m[:-1] if t.t>=leg.t+300]
    clean=all(s*(extreme(t)-edge)>r for t in after)
    impulse=leg.c*s>edge*s and prior[-1].c*s<=edge*s and (b.t==leg.t+240 or clean)
    breaking=impulse and near(edge_zone)
    # Observing a level never substitutes for reaction() in routes().
    watch_reverse=next((z for z in points if s*(z["lo" if s>0 else "hi"]-band)<=r
                        and z["lo"]-r<=d["price"]<=z["hi"]+r and zone_side_ok(d["price"],z,s)),None)
    level=next((z for z in hits if "VWAP" in z["name"] or z["name"] in ("LOC","VAH","VAL") or z["fresh"]),None)
    swing=next((z for z in hits if "Boxer" in z["name"] or "Control" in z["name"] or "Swing" in z["name"]),None)
    orderflow=next((z for z in hits if "Order Block" in z["name"] or "POC" in z["name"]),None)
    session=[y for xs in f["sessions"].values() for y in xs]
    sniper=None
    for z in hits:
        x=z["hi" if s>0 else "lo"]
        if not any(abs(y-x)<=r for name,xs in f["sessions"].items() if name in ("EU","US") for y in xs):
            continue
        reclaim=s*(a.c-x)<=0
        retest=s*(m[-3].c-x)<=0 and s*(a.c-x)>0 and s*(extreme(b)-x)<=r
        if reclaim or retest:
            sniper=z
            break
    controls=[f["profile"][k] for k in ("POC","VAH","VAL")]+session
    aligned=any(abs(x-edge)<=r for x in controls)
    basis_ok=(p["z"] is None or s*p["z"]>=C.BASIS_Z)
    release=(breaking and aligned and high-low<=C.COMPRESSION_WIDTH*f["atr"] and
             s*(leg.c-prior[-1].c)>=C.RELEASE_ROC*f["atr"] and basis_ok and
             p["volume"]>=C.EXPANSION_VOLUME)
    stack=sum((d["price"]-v)*s>=-r for v in d["vwap"]["anchors"].values())>=2
    features={"level":level,"swing":swing,"orderflow":orderflow,"stack":stack,"trend":trend,"value":value,"pullback":pullback,"pressure":pressure,
              "shift":divergence or p["cross"]==s or s*signed(a)<=0 or s*p["wave"]>0,
              "watch_break":edge_zone if impulse else None,"watch_reversal":watch_reverse,
              "break":edge_zone if breaking else None,"reversal":reverse,"divergence":divergence,
              "steep_against":tilt*s < -C.CHANNEL_TILT,
              "sniper":sniper,"detector":s*p["cumulative"]>0 and p["volume"]>=1,
              "vector":p["vector"].endswith("UP" if s>0 else "DOWN"),
              "release":edge_zone if release else None,"wave":p["wave"]*s>0 and not divergence}
    return routes(features,trace),points[0] if points else None,features


def setup_time(frame,zone):
    return frame['m5' if zone['name']=='M5' else 'm1'][-1].t


def zone_side_ok(price,z,side):
    return (price-z['lo' if side>0 else 'hi'])*side>=0


def missing_plan(d,z,side):
    if d.get('price') is not None and 'lo' in z and 'hi' in z and not zone_side_ok(d['price'],z,side):
        return 'ZONE_SIDE'
    return 'NO_STRUCTURE'


def geometry(d,f,z,s,route,*,audit=None):
    def reject(code):
        if audit is not None:audit['cause']=code
        return None
    # Chronological X -> A impulse, B correction. Only closed, confirmed pivots.
    px=d["price"]
    piv=swings(f["m15"])
    want="L" if s>0 else "H"
    b=z["lo" if s>0 else "hi"]
    pairs=[]
    impulse=False
    for i,a,kind in reversed(piv):
        if kind.endswith(want):
            continue
        earlier=[(j,x) for j,x,k in piv if j<i and k.endswith(want) and s*(a-x)>0]
        if not earlier:
            continue
        impulse=True
        j,x=earlier[-1]
        if s*(b-x)>0 and s*(a-b)>0:
            pairs.append((x,a,f["m15"][j].t,f["m15"][i].t))
            break
    if z.get("name")=="M5" or route=="Breakout Expansion":
        leg=f["m5"][-C.COMPRESSION-1:-1]
        x=min(t.l for t in leg) if s>0 else max(t.h for t in leg)
        a=f["m5"][-1].h if s>0 else f["m5"][-1].l
        xt=(min(leg,key=lambda t:t.l) if s>0 else max(leg,key=lambda t:t.h)).t
        at=f["m5"][-1].t
    elif pairs:
        x,a,xt,at=pairs[0]
    else:
        return reject('ZONE_OUTSIDE_IMPULSE' if impulse else 'NO_PIVOT_PAIR')
    if s*(a-x)<=0:
        return reject('INVALID_IMPULSE')
    grid=[a-(a-x)*v for v in C.GRID]
    projections=[b+(a-x)*v for v in C.ABC]
    # A retest is invalid beyond the local swing or zone, whichever is farther.
    recent=f["m5"][-C.PIVOT:]
    anchor=min([b]+[t.l for t in recent]) if s>0 else max([b]+[t.h for t in recent])
    stop=anchor-s*C.ATR_BUFFER*f["atr"]
    min_stop=px*(1-s*C.MIN_STOP_PCT)
    if s*(px-stop)<s*(px-min_stop):
        stop=min_stop
    levels=[("ABC "+str(k),v) for k,v in zip(C.ABC,projections)]
    # Do not skip an opposing confirmed structural level to manufacture RR.
    if z.get("name")=="M5" or route=="Breakout Expansion":
        for key,control in f["controls"].items():
            if control:
                levels.extend((key+" "+k,control[k]) for k in ("POC","VAH","VAL"))
    levels.extend(("H1 swing",v) for _,v,k in swings(f["h1"])[-6:]
                  if not k.endswith(want))
    ahead=[(name,v) for name,v in levels if s*(v-px)>0]
    if not ahead:return reject('NO_FORWARD_TARGET')
    if s*(px-stop)<=0 or stop<=0:return reject('INVALID_STOP')
    risk_dist=abs(px-stop)
    min_reward=risk_dist*C.MIN_NET_RR
    qualified=[(n,v) for n,v in ahead if s*(v-px)>=min_reward]
    name,tp=min(qualified or ahead,key=lambda pair:abs(pair[1]-px))
    if tp<=0:return reject('INVALID_TARGET')
    return dict(sl=stop,tp=tp,target_source=name,abc=[x,a,b],grid=grid,
                grid_match=any(abs(b-v)<=C.NEAR_ATR*f["atr"] for v in grid),
                geometry=dict(points=[[xt,x,"X"],[at,a,"A"],[f["m1"][-1].t+60 if f.get("m1") else f["m5"][-1].t+300,b,"B"]],
                              targets=projections,grid=grid))



def evaluate(h1,d,f):
    from zenalgo_engine import atr
    m=f["m1"]
    if len(f["m15"])<C.DELTA_LENGTH or len(h1)<4*(C.AVG+1) or not sum(b.v for b in f["m1"][-C.DELTA_LENGTH:]):
        return dict(status="CHOP_NEUTRAL",reason="WARMUP")
    h4=roll(h1,14400,3600)
    h4avg=mean(b.c for b in h4[-C.AVG:])
    p=pressure(f)
    f["h4"]=h4
    f["h1"]=h1
    f["atr"]=max(atr(f["m5"]),d["quote_tick"])
    f["sessions"]=sessions(m)
    f["profile"]=Profile(f["m15"]).levels()
    f["controls"]={k:d["profile"][k]["prev"] for k in "DWM"}
    f["controls"].update({k:v for k,v in f["calendar"].items() if k.startswith("prev_")})
    today=[b for b in m if b.t//86400==m[-1].t//86400]
    mid,var=weighted(today if sum(b.v for b in today) else h1[-24:])
    f.update(mid=mid,sd=var**.5)
    anchors,vein=composite(h1,f,d["vwap"])
    local=channel(f["m15"])
    tilt=local["slope"]/f["atr"] if local else 0
    px=d["price"]
    direction=sign(px-d["trend"]["avg"])
    relative=h1[-1].c/h1[-C.MACRO_LOOKBACK-1].c-1-d["macro"]["btc_return"]
    from zenalgo_suite import compute,extra_routes,route_support,SYSTEMS
    # Record completed session intervals for chart rendering at actual timestamps.
    f["session_bounds"]={}
    for name,zone,start,end in C.SESSION_WINDOWS:
        if name in f["sessions"]:
            t=datetime.fromtimestamp(m[-1].t,ZoneInfo(zone))
            f["session_bounds"][name]=[int(t.replace(hour=start,minute=0,second=0).timestamp()),m[-1].t+60]
    suite=f["suite"]=compute(d,f,p,anchors,vein,relative,local)
    results={}
    for s in (1,-1):
        trend=direction==s and s*(h4[-1].c-h4avg)>0 and tilt*s>=-C.CHANNEL_TILT
        regime_view=regime(d["macro"],h1,h4,vein,s)
        factor=elements(p,d["oi"],f["stable"],direction,sign(tilt),sign(px-mid),relative,s)
        trace={}
        choices,zone,evidence=triggers(d,f,p,s,trend,C.NEAR_ATR*f["atr"],tilt,trace)
        choices+=extra_routes(evidence,suite,s,regime_view,trace)
        supports={name:route_support(suite,name,s) for name in SYSTEMS}
        results[s]=dict(**factor,regime=regime_view,zone=zone,evidence=evidence,choices=choices,supports=supports,checks=trace)
    win=max(results,key=lambda s:results[s]["score"])
    best=results[win]
    report=dict(long=results[1]["score"],short=results[-1]["score"],flow=p,
                sessions=f["sessions"],stable=f["stable"],anchors=anchors,vein=vein,
                h4_avg=h4avg,tilt=tilt,ranger=[mid-f["sd"],mid,mid+f["sd"]],
                sides={str(k):v for k,v in results.items()})
    report["tier"]="A" if best["score"]>=C.TIER_A else "B" if best["score"]>=C.TIER_B else "C"
    report["ready"]=False
    suite["modules"]["Engine"]["side"]=win if best["score"]>=C.READY_SCORE and best["score"]-results[-win]["score"]>=C.DIRECTION_GAP else 0
    suite["modules"]["Engine"]["metrics"]={"LONG":report["long"],"SHORT":report["short"]}
    suite["modules"]["Engine"]["side"]=win if not best["veto"] and best["regime"]["allowed"] and suite["modules"]["Engine"]["side"] else 0
    suite["modules"]["Five Elements"]["metrics"].update(LONG=report["long"],SHORT=report["short"])
    suite["routes"]={name:{"long":next((b for a,b,_ in results[1]["choices"] if a==name),None),
                            "short":next((b for a,b,_ in results[-1]["choices"] if a==name),None),
                            "support":best["supports"][name]} for name in SYSTEMS}
    # Preserve potential confirmed geometry even when a common guard blocks execution.
    plans=suite.setdefault("candidates",[])
    rejected=suite["geometry_rejections"]=[]
    for s,x in results.items():
        for route,family,z in x["choices"]:
            meta=dict(system=route,family=family,side=s,zone=z)
            if not zone_side_ok(px,z,s):
                edge=z['lo' if s>0 else 'hi']
                rejected.append(dict(meta,reason='ZONE_SIDE',cause='RECLAIM',edge=edge,
                                     distance=abs(px-edge)))
                continue
            audit={}
            g=geometry(d,f,z,s,route,audit=audit)
            if not g:
                rejected.append(dict(meta,reason='NO_STRUCTURE',**audit))
                continue
            plans.append(dict(meta,**g,entry=px,trigger_bar=m[-1].t,
                              support=x["supports"][route]["score"]))
    suite["candidates"].sort(key=lambda x:(x["side"]==win,x["support"],x["grid_match"]),reverse=True)
    base=dict(engine=report,suite=suite,trigger_bar=m[-1].t)

    if best["veto"]:
        return dict(base,status="CHOP_NEUTRAL",reason=best["veto"])
    if best["score"]<C.READY_SCORE or best["score"]-results[-win]["score"]<C.DIRECTION_GAP:
        return dict(base,status="CHOP_NEUTRAL",reason="READINESS")
    base.update(side=win,zone=best["zone"])
    if not best["regime"]["allowed"]:
        return dict(base,status="WAIT_CONFIRM",reason="REGIME")
    if abs(px-m[-1].c)>C.MAX_SIGNAL_DRIFT*f["atr"]:
        return dict(base,status="WAIT_CONFIRM",reason="DRIFT")
    report["ready"]=True
    if not best["choices"]:
        return dict(base,status="WAIT_CONFIRM" if best["evidence"]["value"] else "WAIT_AREA")
    candidates=[]
    for plan in suite["candidates"]:
        if plan["side"]==win:
            z,route,family=plan["zone"],plan["system"],plan["family"]
            g={k:plan[k] for k in ("sl","tp","target_source","abc","grid","grid_match","geometry")}
            candidates.append(dict(base,**g,zone=z,system=route,family=family,
                              setup_bar=setup_time(f,z),
                              proof=family,status="READY",risk_target=best["regime"]["risk"],support=best["supports"][route]["score"]))
    if not candidates:
        # A level that has not been reclaimed never reached the geometry check.
        if all(not zone_side_ok(px,z,win) for _,_,z in best["choices"]):
            base["zone"]=best["choices"][0][2]
            return dict(base,status="WAIT_CONFIRM",reason="ZONE_SIDE")
        return dict(base,status="WAIT_CONFIRM",reason="NO_STRUCTURE")
    # Prefer confluence with a Grid retracement. One candidate per instrument.
    ranked=sorted(candidates,key=lambda x:(x["support"],x["grid_match"],-abs(px-x["abc"][2])),reverse=True)
    # Compact alternatives let the execution layer test each plan with current free margin.
    winner=ranked[0]
    winner["alternatives"]=[{k:v for k,v in candidate.items() if k not in ("engine","suite")} for candidate in ranked[1:]]
    return winner
