"""Read-only BZU dashboard projection. Never used as input to the ledger."""
from zenalgo_engine import exit_value


def export(s):
    ts = s["updated"]*1000
    items, active, closed = [], [], []
    def project(p):
        q = s["rows"][p["symbol"]]["quote"]
        sizing = dict(position_usdt=p["entry"]*p["qty"], leverage=p["leverage"],
                      margin_usdt=p["margin"], risk_usdt=p["risk"],
                      reward_usdt=exit_value(p,p["tp"],q)[2])
        return dict(symbol=p["symbol"],short=p["symbol"].split("_")[0],side=p["side"],
                    entry=p["entry"],stop=p["sl"],tp=p["tp"],target=p["tp"],
                    tick=q["tick"],opened_ts=p["opened"]*1000,phase="OPEN",sizing=sizing,
                    current_price=(q["bid"]+q["ask"])/2,fee_rate=p["fee_rate"],
                    pnl_usd=p["unrealized"],stop_reason=p["stop_reason"],
                    be_armed=p["stop_reason"]!="STOP")
    for k,d in s["rows"].items():
        item = dict(symbol=k,short=k.split("_")[0],label=k.replace("_"," / "),
                    cluster_ua="ZenAlgo",status=d["status"],price=d["price"],
                    tick=d["quote"]["tick"],side=d.get("side") or 0,quote_valid=True)
        if k in s["positions"]:
            pos = project(s["positions"][k])
            active.append(pos)
            item.update(pos)
            item["rr"] = pos["sizing"]["reward_usdt"]/pos["sizing"]["risk_usdt"]
        items.append(item)
    for p in reversed(s["closed"]):
        closed.append(dict(project(p),closed_ts=p["closed"]*1000,net_usd=p["net"],
                           exit=p["exit"],reason=p["reason"],exit_reason=p["reason"],phase="CLOSED"))
    index = dict(schema=1,main_profile="ZENALGO",revision=ts,updated_ts=ts,
                 last_attempt_ts=ts,active=active,closed=closed[:80])
    state = dict(index,health=dict(s["health"],expected_interval_sec=s["interval"]),instruments=items,main_status="OK",cm_slot=dict(active_positions=active),
                 closed_history=closed,zen={k:s[k] for k in
                 ("ledger","schema","mode","updated","rows","positions","stats","interval","expected","health")})
    return state,index
