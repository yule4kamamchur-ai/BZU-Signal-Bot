"""R16-05. Pure, single-event, as-of PAPER comparator. All clocks in ms."""
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from math import isfinite


def dec(value):
    return Decimal(str(value))


def numeric(x):
    return type(x) in (int, float) and isfinite(x)


def clock(x):
    return type(x) is int and x > 0


def replay(p, event, quotes, funding, *, max_age_ms, trail=None):
    """Inputs are already normalized evidence. No orders, IO, mutations or fallback."""
    out = dict(status="UNKNOWN", symbol=p.get("symbol"), position_id=p.get("id"),
               mode=event.get("mode"), event_ms=event.get("event_ms"),
               cutoff_ms=event.get("cutoff_ms"), received_ms=event.get("received_ms"),
               slippage=.0002, intrabar_path="UNKNOWN")
    def fail(code):
        return dict(out, missing=code)
    at, received, cutoff = out["event_ms"], out["received_ms"], out["cutoff_ms"]
    if not (all(clock(x) for x in (at, received, cutoff, max_age_ms, p.get("asof_ms")))
            and p["asof_ms"] < at <= received <= cutoff and p.get("id")
            and p.get("symbol") and p["symbol"] == event.get("symbol")
            and out["mode"] in ("M1","FAST")):
        return fail("CLOCK_OR_IDENTITY")
    if out["mode"] == "M1" and (at % 60000 or p["asof_ms"] > at-60000):
        return fail("PARTIAL_MINUTE")
    if not all(numeric(event.get(k)) for k in "ohlc"):
        return fail("PRICE")
    o, h, l, c = map(dec, (event[k] for k in "ohlc"))
    if not (0 < l <= min(o,c) <= max(o,c) <= h) or (out["mode"] == "FAST" and l != h):
        return fail("PRICE")
    if (not all(numeric(p.get(k)) and p[k]>0 for k in ("qty","entry","risk","sl","tp"))
            or type(p.get("side")) is not int or p.get("side") not in (-1,1) or not numeric(p.get("entry_fee"))
            or p["entry_fee"]<0 or p.get("stop_reason") not in ("STOP","BE_STOP","PROFIT_LOCK_STOP")
            or p["side"]*(p["tp"]-p["sl"])<=0):
        return fail("POSITION")
    def bound(x):
        return (isinstance(x,dict) and x.get("symbol")==p["symbol"]
                and isinstance(x.get("source"),str)
                and x["source"].strip().upper() not in ("","UNKNOWN","NONE","NULL","N/A","PROXY")
                and clock(x.get("exchange_ms")) and clock(x.get("received_ms"))
                and x["exchange_ms"] <= x["received_ms"] <= at)
    valid = [q for q in quotes if bound(q) and at-q["exchange_ms"] <= max_age_ms]
    if not valid:
        return fail("BBO")
    best = max(q["exchange_ms"] for q in valid)
    latest = [q for q in valid if q["exchange_ms"]==best]
    q = min(latest, key=lambda q:q["received_ms"])
    keys = ("bid","ask","tick","fee","source")
    if (not all(numeric(q.get(k)) for k in keys[:-1]) or
            any(x.get(k)!=q[k] for x in latest for k in keys)
            or not (0<q["bid"]<=q["ask"] and q["tick"]>0 and 0<=q["fee"]<1)):
        return fail("CONFLICT_OR_INVALID_BBO")
    out.update(quote={k:q[k] for k in (*keys,"exchange_ms","received_ms")}, age_ms=at-best)
    # The signed cumulative cost must be attested for this position through the event.
    if not (bound(funding) and funding.get("position_id")==p["id"]
            and funding.get("through_ms")==at and funding["received_ms"]==at and numeric(funding.get("cost"))):
        return fail("FUNDING")
    out["funding"] = {k:funding[k] for k in ("through_ms","source","cost","exchange_ms","received_ms")}
    if trail is not None:
        if not (bound(trail) and numeric(trail.get("level")) and trail["level"]>0):
            return fail("TRAIL")
        out["trail"] = {k:trail[k] for k in ("level","source","exchange_ms","received_ms")}
    s = p["side"]
    entry, qty, sl, tp = (dec(p[k]) for k in ("entry","qty","sl","tp"))
    impact = (dec(q["ask"])-dec(q["bid"]))/2
    tick, rate, slip = dec(q["tick"]), dec(q["fee"]), dec(out["slippage"])
    costs = dec(p["entry_fee"])+dec(funding["cost"])
    def grid(x, side):
        return (x/tick).to_integral_value(rounding=ROUND_CEILING if side>0 else ROUND_FLOOR)*tick
    if out["mode"] == "FAST":
        x = dec(q["bid" if s>0 else "ask"])
        if best<=p["asof_ms"] or c!=(dec(q["ask"])+dec(q["bid"]))/2:
            return fail("TICK_IDENTITY")
        if s*(x-sl)<=0:
            o=h=l=c=x
            impact=0
        elif s*x<s*tp<=s*c:
            return dict(out, status="MODELLED", exit_reason=None, held="EXECUTABLE_SIDE")
    adverse, favorable = (l,h) if s>0 else (h,l)
    stop = s*(adverse-sl)<=0
    target = s*(favorable-tp)>=0
    raw = s*min(s*o,s*sl) if stop else tp if target else c
    fill = grid((raw-s*impact)*(1-s*slip),-s)
    if fill<=0:
        return fail("FILL")
    fee = qty*fill*rate
    net = qty*s*(fill-entry)-costs-fee
    out.update(status="MODELLED", stop_first_tie=stop and target, fee=float(fee),
               model_price=float(fill), model_net=float(net))
    if stop or target:
        return dict(out, exit_reason=p["stop_reason"] if stop else "TAKE_PROFIT")
    reason = p["stop_reason"]
    if net>=dec(p["risk"]) or reason!="STOP":
        required = grid((entry+s*costs/qty)/(1-s*rate),s)
        be = grid(required/(1-s*slip)+s*impact,s)
        if s*sl < s*be < s*c:
            sl, reason = be, "BE_STOP"
        if trail:
            lock = grid(dec(trail["level"]),-s)
            if max(s*sl,s*be) < s*lock < s*c:
                sl, reason = lock, "PROFIT_LOCK_STOP"
    return dict(out, exit_reason=None, next_stop=float(sl), next_reason=reason)
