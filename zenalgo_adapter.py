"""Read-only BZU dashboard projection. Never used as input to the ledger."""
import math
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from zenalgo_engine import exit_value


def paper_summary(s):
    """Same-snapshot ledger decomposition. No config reads or state writes."""
    import math
    from zenalgo_defensive import FLAG_NAMES
    closed = s['closed']
    active = list(s['positions'].values())
    stats = s['stats']

    def total(values):
        if all(type(v) in (float, int) and math.isfinite(v) for v in values):
            return math.fsum(values)

    realized = total([p.get('net') for p in closed])
    open_net = total([p.get('unrealized') for p in active])
    if (stats.get('trades') != len(closed) or realized is None or open_net is None
            or total([stats.get('pnl')]) is None
            or not math.isclose(realized + open_net, stats['pnl'], abs_tol=1e-8)):
        realized = open_net = None
    # Only actual terminal evaluations carry the full flag vector.
    reviews = [d.get('defensive_admission') for d in s.get('rows', {}).values()]
    latest = max((v for v in reviews if v and v.get('evaluated_at')),
                 key=lambda v: v['evaluated_at'], default={})
    flags = latest.get('flags', {})
    return dict(realized=realized, open_net=open_net,
                booked_fees=total([p.get('entry_fee') for p in closed+active] +
                                  [p.get('exit_fee') for p in closed]),
                booked_funding=total([p.get('funding') for p in closed+active]),
                funding_uncertain=any(p.get('funding_recovery') for p in closed+active),
                last_flags=([flags[k] for k in FLAG_NAMES]
                            if all(type(flags.get(k)) is bool for k in FLAG_NAMES) else None))


def entry_reward(p):
    risk,rr=p.get("risk"),p.get("net_rr")
    if all(type(x) in (float,int) and 0<x<=1e150 for x in (risk,rr)):
        return risk*rr


def export(s):
    def kyiv(t):
        return datetime.fromtimestamp(t,ZoneInfo("Europe/Kyiv")).strftime("%d.%m.%Y %H:%M:%S")
    ts = s["updated"]*1000
    items, active, closed = [], [], []
    def project(p):
        q = s["rows"][p["symbol"]]["quote"]
        sizing = dict(position_usdt=p["entry"]*p["qty"], leverage=p["leverage"],
                      margin_usdt=p["margin"], risk_usdt=p["risk"],
                      reward_usdt=entry_reward(p) if "closed" in p and os.getenv("MOON_ENTRY_REWARD_ENABLED")=="1"
                      else exit_value(p,p["tp"],q)[2])
        return dict(symbol=p["symbol"],short=p["symbol"].split("_")[0],side=p["side"],
                    entry=p["entry"],stop=p["sl"],tp=p["tp"],target=p["tp"],
                    tick=q["tick"],opened_ts=p["opened"]*1000,phase="OPEN",sizing=sizing,
                    current_price=(q["bid"]+q["ask"])/2,fee_rate=p["fee_rate"],
                    pnl_usd=p["unrealized"],stop_reason=p["stop_reason"],
                    be_armed=p["stop_reason"]!="STOP")
    for k,d in s["rows"].items():
        item = dict(symbol=k,short=k.split("_")[0],label=k.replace("_"," / "),
                    cluster_ua="ZenAlgo",status=d["status"],reason=d.get("reason") or d.get("reject"),price=d["price"],
                    tick=d["quote"]["tick"],side=d.get("side") or 0,quote_valid=True)
        if k in s["positions"]:
            pos = project(s["positions"][k])
            active.append(pos)
            item.update(pos)
            item["rr"] = pos["sizing"]["reward_usdt"]/pos["sizing"]["risk_usdt"]
        items.append(item)
    for p in reversed(s["closed"]):
        closed.append(dict(project(p),pnl_usd=p["net"],current_price=p["exit"],closed_ts=p["closed"]*1000,net_usd=p["net"],
                           net_r=p["net"]/p["risk"],closed_kyiv=kyiv(p["closed"]),opened_kyiv=kyiv(p["opened"]),
                           close_origin="MANUAL" if p["reason"]=="MANUAL" else "BOT",setup_ua=p["signal"].get("system") or "ZenAlgo",exit=p["exit"],reason=p["reason"],exit_reason=p["reason"],phase="CLOSED"))
    index = dict(schema=1,main_profile="ZENALGO",revision=ts,updated_ts=ts,
                 last_attempt_ts=ts,active=active,closed=closed[:80])
    state = dict(index,notification_center=dict(schema=1,events=s.get("notifications",[])),health=dict(s["health"],expected_interval_sec=s["interval"]),instruments=items,main_status="OK",cm_slot=dict(active_positions=active),
                 closed_history=closed,zen={k:s[k] for k in
                 ("ledger","schema","mode","updated","rows","positions","stats","interval","expected","health")})
    state["zen"]["paper_summary"]=paper_summary(s)
    state["zen"]["system_stats"]=s.get("system_stats",{})
    for key in ("revision_sha","limits","watch","execution_audit","funnel_v3","flow_audit"):
        state["zen"][key]=s.get(key)
    state["zen"]["research"]={key:s.get("research",{}).get(key) for key in ("stats","recent","since")}
    state["zen"]["exits"]=[dict(symbol=p['symbol'],side=p['side'],opened=p['opened'],closed=p['closed'],
        exit=p['exit'],net=p['net'],reason=p['reason'],system=p['signal'].get('system'),
        family=p['signal'].get('family'),entry=p['entry'],sl=p['sl'],tp=p['tp']) for p in s['closed'][-80:]]
    from zenalgo_checks import LABELS
    state["zen"]["detectors"]=dict(s.get("detectors",{}),labels=LABELS)
    return state,index


def journal(s):
    events=s.setdefault("notifications",[])
    for p in [*s["positions"].values(),*s["closed"][-2:]]:
        side="LONG" if p["side"]>0 else "SHORT"
        if p.get("signal",{}).get("family"):
            side+=" · "+p["signal"]["system"]+" "+p["signal"]["family"]
        def append(kind,title,detail,t):
            key=f'{p["symbol"]}/{p["opened"]}/{kind}/{t}'
            events.append(dict(id=key,kind=kind,title=title,detail=side+" · "+detail,
                               short=title,symbol=p["symbol"],when=t*1000))
        if not p.get("announced"):
            append("entry","Відкрито угоду",f'Вхід {p["entry"]:g}',p["opened"])
            p["announced"]=True
        if p.get("last_sl",p["initial_sl"])!=p["sl"]:
            append("action","Profit Lock" if p["stop_reason"]=="PROFIT_LOCK_STOP" else "BE · Беззбиток",
                   f'SL {p["sl"]:g}',p.get("closed",s["updated"]))
        p["last_sl"]=p["sl"]
        if "closed" in p and not p.get("reported"):
            labels={"MANUAL":"Вручну","TAKE_PROFIT":"Тейк-профіт","STOP":"Стоп",
                    "BE_STOP":"Беззбиток","PROFIT_LOCK_STOP":"Profit Lock"}
            append("win" if p["net"]>0 else "loss" if p["net"]<0 else "neutral",
                   "Закрито · "+labels[p["reason"]],f'{p["net"]:+.3f} USDT',p["closed"])
            p["reported"]=True
    events[:]=sorted(events,key=lambda e:e["when"])[-80:]
