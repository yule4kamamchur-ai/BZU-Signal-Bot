"""Only simulated fills. All order sizes are in MEXC contracts and base units."""
from statistics import mean
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import zenalgo_config as C
from zenalgo_trend import trend
from zenalgo_delta import delta
from zenalgo_profile import controls, interaction
from zenalgo_vwap import vwap
from zenalgo_oi import classify
from zenalgo_channel import channel, swings
from zenalgo_fvg import gaps


def atr(bars):
    return mean(max(b.h,a.c)-min(b.l,a.c)
                for a,b in zip(bars[-C.ATR_LENGTH-1:-1],bars[-C.ATR_LENGTH:]))


def context(regime, macro, oi, price, vein, side):
    if oi not in (("LONG_ENTER","SHORT_CLOSE") if side>0 else ("SHORT_ENTER","LONG_CLOSE")):
        return False
    aligned = "BULL" in regime if side>0 else "BEAR" in regime
    opposed = macro=="BTC_DOWN_ALT_DOWN" if side>0 else macro in ("BTC_UP_ALT_UP","ALT_STRONG")
    if oi.endswith("CLOSE") and not aligned:
        return False
    return (aligned or regime=="NEUTRAL") and not opposed and (price-vein)*side >= 0


def levels(profile, vw, ch, fvgs, side):
    zones, targets = [], []
    def zone(name,lo,hi=None,fresh=False):
        zones.append(dict(name=name,lo=lo,hi=lo if hi is None else hi,fresh=fresh))
    for name,x in vw["anchors"].items():
        zone(name+" VWAP",x)
    zone("Golden Vein",vw["vein"])
    zone("Daily Open",vw["daily_open"])
    for x in vw["monday"]:
        zone("Monday Range",x)
    for item in profile["naked"]+vw["history"]:
        zone(item["name"],item["price"],fresh=item["touch_count"]==0)
        if item["name"].startswith("n"):
            targets.append(item["price"])
    for lo,hi,s in fvgs:
        if s==side:
            zone("FVG",lo,hi)
    if ch:
        for name in ("LOC","VAH","VAL"):
            zone(name,ch[name])
        targets.append(ch["VAH" if side>0 else "VAL"])
    for unit in "DWM":
        prev = profile[unit]["prev"]
        if prev:
            targets.extend(prev[k] for k in ("POC","VAH","VAL"))
    for p in [profile[k]["developing"] for k in "DWM"]+[ch]:
        if p and p["Ditch"]:
            zone("Ditch",*p["Ditch"])
            targets.extend(p["Ditch"])
    targets.extend(vw["bands"])
    targets.extend(profile["daily_range"].values())
    return zones,targets


def decision(bars, data, previous, price, frames=None):
    if frames is not None:
        from zenalgo_systems import evaluate
        return evaluate(bars,data,frames)
    tr,flow,ch = data["trend"],data["flow"],data["channel"]
    vw,profile = data["vwap"],data["profile"]
    a,b = bars[-2:]
    side = 1 if data["oi"]["tag"] in ("LONG_ENTER","SHORT_CLOSE") else -1
    if not context(tr["regime"],data["macro"]["tag"],data["oi"]["tag"],price,vw["vein"],side):
        return dict(status="CHOP_NEUTRAL",context_reason="OI_NEUTRAL" if data["oi"]["tag"]=="NEUTRAL" else "CONTEXT")
    zones,targets = levels(profile,vw,ch,data["fvg"],side)
    radius = C.NEAR_ATR*data["atr"]
    def distance(z):
        return max(0,z["lo"]-price,price-z["hi"])
    nearby = [z for z in zones if distance(z)<=radius and
              b.l<=z["hi"]+radius and b.h>=z["lo"]-radius]
    if not nearby:
        return dict(status="WAIT_AREA",side=side,zone=min(zones,key=distance,default=None))
    def reacted(z):
        return (z["fresh"] and b.l<=z["lo"]<=b.h and (b.c-z["lo"])*side>0 and
                flow["cumulative"]*side>0 and flow["vector"].endswith("UP" if side>0 else "DOWN"))
    z = min(nearby,key=lambda z:(not reacted(z),not z["fresh"],distance(z)))
    plan = dict(status="WAIT_CONFIRM",side=side,zone=z)
    def reclaim(old,now):
        return (a.c-old)*side<=0 and (b.c-now)*side>0
    if reclaim(tr["prev_avg"],tr["avg"]):
        proof = "AVG"
    elif any(reclaim(previous["anchors"][k],x) for k,x in vw["anchors"].items()):
        proof = "VWAP"
    elif ch and ("LOC_RECLAIM_UP" if side>0 else "LOC_RECLAIM_DOWN") in ch["events"]:
        proof = "LOC"
    elif ch and ch["breakout"]=="CONFIRMED" and ch["side"]==side:
        proof = "CHANNEL"
    elif reacted(z):
        proof = "FRESH_VECTOR"
    else:
        return plan
    anchor = z["lo" if side>0 else "hi"]
    pivots = [x for _,x,k in swings(bars) if k.endswith("L" if side>0 else "H")
              and side*(price-x)>0]
    if ch and z["name"] in ("LOC","VAH","VAL"):
        anchor = ch["VAL" if side>0 else "VAH"]
    elif pivots and z["lo"]==z["hi"]:
        anchor = pivots[-1]
    stop = anchor-side*data["atr"]*C.ATR_BUFFER
    ahead = [x for x in targets if side*(x-price)>0]
    if not ahead or side*(price-stop)<=0:
        return dict(plan,reason="NO_STRUCTURE")
    return dict(plan,status="READY",proof=proof,sl=stop,tp=min(ahead,key=lambda x:abs(x-price)))


def analyze(bars, quote, prior, macro, cache, spot=None, tape=(), frames=None):
    flow = delta(bars,tape,spot)
    oi = classify(quote["price"],quote["oi"],prior,flow) if frames is None else None
    data = dict(trend=trend(bars),macro=macro,flow=flow,oi=oi,atr=atr(bars),
                channel=channel(bars),fvg=gaps(bars),vwap=vwap(bars, frames),
                profile=controls(bars,cache),price=quote["price"],bar=bars[-1].t)
    if frames is not None:
        from zenalgo_systems import aligned_oi
        data["oi"]=aligned_oi(quote,prior,frames)
        data["quote_tick"]=quote["tick"]
    previous = None if frames else vwap(bars[:-1])
    if data["vwap"].get("status") == "UNKNOWN" or (previous or {}).get("status") == "UNKNOWN":
        # No executable geometry, synthetic profile levels or readiness votes.
        for unit, value in data["vwap"]["anchors"].items():
            if value is None:
                data["profile"][unit]["developing"] = {}
        data["profile"].update(naked=[], daily_pct=None, daily_range={})
        return dict(data, status="WAIT_CONFIRM", reason="VWAP_UNKNOWN", events={})
    data.update(decision(bars,data,previous,quote["price"],frames))
    data["events"] = {u:{k:interaction(x,bars[-2].c,bars[-1]) for k,x in
                         data["profile"][u]["prev"].items() if isinstance(x,(float,int))}
                      for u in "WM" if data["profile"][u]["prev"]}
    return data


def grid(value, step, up=False):
    x,y = Decimal(str(value)),Decimal(str(step))
    return float((x/y).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR)*y)


def size(plan, q, free):
    s = plan["side"]
    tick, fee = q["tick"],q["fee"]
    spread = (q["ask"]-q["bid"])/2
    mid = (q["ask"]+q["bid"])/2
    entry = grid((mid+s*spread)*(1+s*C.SLIPPAGE),tick,s>0)
    stop = grid(plan["sl"],tick,s<0)
    target = grid(plan["tp"],tick,s<0)
    def exit_at(price):
        return grid((price-s*spread)*(1-s*C.SLIPPAGE),tick,s<0)
    stop_fill = exit_at(stop)
    loss = (entry-stop_fill)*s+fee*(entry+stop_fill)
    cost = loss-(mid-stop)*s
    leverage = min(C.LEVERAGE, q["max_lev"])
    if loss>0:
        plan["cost_r"] = cost/loss
    if (not q.get("enabled",True) or free<=0 or leverage<=0 or loss<=0 or (mid-stop)*s<=0 or
            cost/loss>C.MAX_COST_R or s*(exit_at(target)-entry)<=fee*(entry+exit_at(target))):
        plan["reject"] = ("SYMBOL" if not q.get("enabled",True) else "MARGIN" if free<=0 or leverage<=0
                          else "SL" if loss<=0 or (mid-stop)*s<=0 else "COST_R" if cost/loss>C.MAX_COST_R else "NET_TP")
        return None
    reward = s*(exit_at(target)-entry)-fee*(entry+exit_at(target))
    plan["net_rr"]=reward/loss
    if plan["net_rr"]<C.MIN_NET_RR:
        plan["reject"]="NET_RR"
        return None
    units = min(plan.get("risk_target",C.RISK_TARGET)/loss, C.RISK_MAX/loss, C.RISK_CAP/loss,
                free/(entry/leverage+entry*fee))
    contracts = grid(min(units/q["contract"],q["max_qty"]),q["step"])
    qty = contracts*q["contract"]
    risk = qty*loss
    if contracts<q["min_qty"] or not C.RISK_MIN<=risk<=C.RISK_CAP:
        from zenalgo_receipts import size_receipt
        plan['size_receipt']=size_receipt(q,free,entry,loss,contracts,plan.get('risk_target',C.RISK_TARGET))
        plan["reject"]="SIZE"
        return None
    return dict(side=s,net_rr=plan["net_rr"],contracts=contracts,qty=qty,entry=entry,sl=stop,initial_sl=stop,
                tp=target,risk=risk,margin=qty*entry/leverage,leverage=leverage,
                cost_r=cost/loss,entry_fee=fee*entry*qty,spread_cost=spread*qty,
                slippage_cost=(s*(entry-mid)-spread)*qty,fee_rate=fee,
                funding=0.,stop_reason="STOP",unrealized=0.,funding_events=[])


def exit_value(p, price, q):
    s = p["side"]
    half = (q["ask"]-q["bid"])/2
    fill = grid((price-s*half)*(1-s*C.SLIPPAGE),q["tick"],s<0)
    fee = fill*p["qty"]*q["fee"]
    pnl = s*(fill-p["entry"])*p["qty"]-fee-p["entry_fee"]-p["funding"]
    return fill,fee,pnl


def manage(p, q, bar, trail=None, manual=False, protect=True):
    """SL wins ties. Stop upgrades apply only after observing the current bar."""
    s = p["side"]
    low,high = (bar.l,bar.h) if s>0 else (bar.h,bar.l)
    price,reason = bar.c,None
    if s*(low-p["sl"])<=0:
        price = min(bar.o,p["sl"]) if s>0 else max(bar.o,p["sl"])
        reason = p["stop_reason"]
    elif s*(high-p["tp"])>=0:
        price,reason = p["tp"],"TAKE_PROFIT"
    elif manual:
        reason = "MANUAL"
    fill,fee,net = exit_value(p,price,q)
    if reason:
        half = (q["ask"]-q["bid"])/2
        p["spread_cost"] += half*p["qty"]
        p["slippage_cost"] += (s*(price-fill)-half)*p["qty"]
        # Only the executed terminal price is known. The remaining bar can be post-exit.
        gross=s*(fill-p['entry'])*p['qty']
        p.update(mae=min(p.get('mae',0.),gross),mfe=max(p.get('mfe',0.),gross),
                 excursion_basis='OBSERVED_INCLUDING_EXIT')
        p.update(exit=fill,exit_fee=fee,net=net,reason=reason,closed=bar.t)
        return reason
    p["unrealized"] = net
    if not protect:
        return
    if net>=C.BE_R*p["risk"] or p["stop_reason"]!="STOP":
        needed = (p["entry"]+s*(p["entry_fee"]+p["funding"])/p["qty"])/(1-s*q["fee"])
        needed = grid(needed,q["tick"],s>0)
        be = grid(needed/(1-s*C.SLIPPAGE)+s*(q["ask"]-q["bid"])/2,q["tick"],s>0)
        if s*(be-p["sl"])>0 and s*(price-be)>0:
            p.update(sl=be,stop_reason="BE_STOP")
        if trail is not None:
            lock = grid(trail,q["tick"],s<0)
            if s*(lock-p["sl"])>0 and s*(price-lock)>0 and s*(lock-be)>0:
                p.update(sl=lock,stop_reason="PROFIT_LOCK_STOP")
