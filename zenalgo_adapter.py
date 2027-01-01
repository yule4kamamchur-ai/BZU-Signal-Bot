"""Read-only BZU dashboard projection. Never used as input to the ledger."""
from datetime import datetime
from math import ceil
import zenalgo_config as C
from zenalgo_flow_clock import finite_numeric
from zoneinfo import ZoneInfo
from zenalgo_engine import exit_value


def export(s):
    def kyiv(t):
        return datetime.fromtimestamp(t,ZoneInfo("Europe/Kyiv")).strftime("%d.%m.%Y %H:%M:%S")
    ts = s["updated"]*1000
    items, active, closed = [], [], []
    management=s.get('fast_owner_management')
    management=(management if isinstance(management,dict) and management.get('scan_parent')==s['updated']
                and management.get('revision')==s.get('revision_sha') and type(management.get('at_ms')) is int
                and ts<=management['at_ms']<(s['updated']+C.CYCLE_SECONDS)*1000 else None)
    fast=s.get('fast_owner')
    fast=(fast if isinstance(fast,dict) and fast.get('scan_parent')==s['updated']
          and fast.get('revision')==s.get('revision_sha') and isinstance(fast.get('fills'),list) else {})
    # Scan clock is unchanged by a fast update. Expose a distinct monotonically
    # ordered source generation without pretending it is a newer analysis.
    limit=(s['updated']+C.CYCLE_SECONDS)*1000
    witnesses=[]
    for f in fast.get('fills',[]):
        if not isinstance(f,dict):continue
        p=s['positions'].get(f.get('symbol'))
        at=(p or {}).get('signal',{}).get('execution_review',{}).get('at')
        if (p and p.get('opened')==f.get('opened') and finite_numeric(at) and ts<=at*1000<limit):
            witnesses.append(round(at*1000))
        elif type(f.get('received')) is int and ts<=f['received']<limit:witnesses.append(f['received'])
    generation=max([ts]+([management['at_ms']] if management else [])+witnesses)
    # Native scan rows are the frozen strategy inputs. A fast owner must not
    # mutate those rows just to export a newer held mark.
    def current_owner_mark(p,q):
        if (not management and not fast) or s['positions'].get(p['symbol']) is not p:return q,{}
        k=p['symbol'];missing=(management or {}).get('missing',{})
        if k in missing:
            return q,dict(quote_valid=False,owner_mark_quality='UNKNOWN',owner_mark_reason=missing[k])
        item=(management or {}).get('positions',{}).get(k)
        if not isinstance(item,dict) or item.get('outcome')!='HELD' or item.get('opened')!=p.get('opened'):
            # A real newly admitted position may not be in the held batch.
            matching=next((f for f in fast.get('fills',[]) if isinstance(f,dict)
                      and f.get('symbol')==k and f.get('opened')==p.get('opened')),None)
            proof=p.get('signal',{}).get('execution_review',{})
            if matching and all(finite_numeric(proof.get(n)) for n in ('exchange','received','bid','ask','at')):
                exchange,received=matching.get('exchange'),matching.get('received')
                bid,ask=proof['bid'],proof['ask']
                if (type(exchange) is int and type(received) is int and ts<exchange<=received<=generation
                        and received<=proof['at']*1000<limit and ceil(proof['at'])==p.get('opened')
                        and abs(exchange-proof['exchange']*1000)<.001 and abs(received-proof['received']*1000)<.001
                        and 0<bid<=ask):
                    return dict(q,bid=bid,ask=ask),dict(quote_valid=True,owner_mark_quality='ENTRY_BBO',
                               owner_quote_exchange_ms=exchange,owner_quote_received_ms=received)
            if management is None and not matching:return q,{}
            return q,dict(quote_valid=False,owner_mark_quality='UNKNOWN',owner_mark_reason='NO_CURRENT_MARK')
        tick=item.get('tick')
        if (not isinstance(tick,list) or len(tick)!=4 or not all(finite_numeric(v) for v in tick)
                or type(tick[0]) is not int or type(tick[1]) is not int or not ts<tick[0]<=tick[1]<=management['at_ms'] or management['at_ms']-tick[0]>C.WATCH_MAX_AGE_MS
                or tick[0]<=1000*p['opened'] or item.get('checked')!=p.get('checked') or p.get('checked')!=tick[0]//1000 or not 0<tick[2]<=tick[3] or
                tick[0]!=p.get('owner_last_bbo_ms') or tick[1]!=p.get('owner_last_received_ms')):
            return q,dict(quote_valid=False,owner_mark_quality='UNKNOWN',owner_mark_reason='MARK_RECEIPT_MISMATCH')
        return dict(q,bid=tick[2],ask=tick[3]),dict(quote_valid=True,owner_mark_quality='BBO',
                   owner_quote_exchange_ms=tick[0],owner_quote_received_ms=tick[1])
    def project(p):
        original = s["rows"][p["symbol"]]["quote"]
        q,mark = current_owner_mark(p,original)
        sizing = dict(position_usdt=p["entry"]*p["qty"], leverage=p["leverage"],
                      margin_usdt=p["margin"], risk_usdt=p["risk"],
                      reward_usdt=exit_value(p,p["tp"],q)[2])
        return dict(symbol=p["symbol"],short=p["symbol"].split("_")[0],side=p["side"],
                    entry=p["entry"],stop=p["sl"],tp=p["tp"],target=p["tp"],
                    tick=q["tick"],opened_ts=p["opened"]*1000,phase="OPEN",sizing=sizing,
                    current_price=(q["bid"]+q["ask"])/2,fee_rate=p["fee_rate"],
                    pnl_usd=p["unrealized"],stop_reason=p["stop_reason"],
                    be_armed=p["stop_reason"]!="STOP",**mark)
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
    index = dict(schema=1,main_profile="ZENALGO",revision=generation,updated_ts=ts,
                 last_attempt_ts=generation,active=active,closed=closed[:80])
    state = dict(index,notification_center=dict(schema=1,events=s.get("notifications",[])),health=dict(s["health"],expected_interval_sec=s["interval"]),instruments=items,main_status="OK",cm_slot=dict(active_positions=active),
                 closed_history=closed,zen={k:s[k] for k in
                 ("ledger","schema","mode","updated","rows","positions","stats","interval","expected","health")})
    if management is not None:
        state["zen"]["fast_owner_management"]=management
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


def journal(s, *, owner_tick=False):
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
            changed=p.get("closed",s["updated"])
            if owner_tick and "closed" not in p:
                changed=p["owner_last_bbo_ms"]/1000
            append("action","Profit Lock" if p["stop_reason"]=="PROFIT_LOCK_STOP" else "BE · Беззбиток",
                   f'SL {p["sl"]:g}',changed)
        p["last_sl"]=p["sl"]
        if "closed" in p and not p.get("reported"):
            labels={"MANUAL":"Вручну","TAKE_PROFIT":"Тейк-профіт","STOP":"Стоп",
                    "BE_STOP":"Беззбиток","PROFIT_LOCK_STOP":"Profit Lock"}
            append("win" if p["net"]>0 else "loss" if p["net"]<0 else "neutral",
                   "Закрито · "+labels[p["reason"]],f'{p["net"]:+.3f} USDT',p["closed"])
            p["reported"]=True
    events[:]=sorted(events,key=lambda e:e["when"])[-80:]
