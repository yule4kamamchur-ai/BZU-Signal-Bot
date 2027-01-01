"""Independent admission-only defensive gates, with bounded native receipts.

No new market requests and no portfolio/lifecycle mutation. Consumers must call
evaluate for the actually selected side before accepting a new PAPER position.
The three switches default ON in this candidate; explicit OFF restores the
underlying native decision for the corresponding gate.
"""
import math
import os
import zenalgo_config as C

BTC_FLAG = "BLOCK_SHORT_BTC_UP"
OI_FLAG = "BLOCK_SHORT_LONG_CLOSE"
DELTA_FLAG = "REQUIRE_CONFIRMED_M1_DELTA"
FLAG_NAMES = (BTC_FLAG, OI_FLAG, DELTA_FLAG)
OFF_VALUES = ("0", "false", "off", "no")


def flags():
    """Only explicit OFF disables a defensive gate; malformed flags stay ON."""
    return {name: os.getenv(name, "1" if getattr(C, name, True) else "0").strip().lower() not in OFF_VALUES
            for name in FLAG_NAMES}


def _number(x):
    try:
        return type(x) in (float, int) and math.isfinite(x)
    except (OverflowError, TypeError, ValueError):
        return False


def _positive(x):
    return _number(x) and x > 0


def _integer(x):
    return type(x) is int


def _dict(x):
    return x if isinstance(x, dict) else {}


def _near(a, b, *, absolute=1e-9):
    return _number(a) and _number(b) and math.isclose(a, b, rel_tol=1e-10, abs_tol=absolute)


def _unknown(reason):
    return {"status": "UNKNOWN", "reason": reason}


def _direction(ret):
    return int(ret > C.MACRO_FLAT) - int(ret < -C.MACRO_FLAT)


def build_btc_receipt(btc_bars, cycle_now):
    """Verify the existing macro's complete, consecutive closed BTC H1 window."""
    if not _positive(cycle_now):
        return _unknown("BTC_CLOCK")
    count, step = C.MACRO_LOOKBACK + 1, C.BAR_SECONDS
    end = int(cycle_now // step * step)
    try:
        rows = list(btc_bars)[-count:]
        if len(rows) != count:
            return _unknown("BTC_WINDOW_INCOMPLETE")
        if any(not _integer(b.t) or b.t != end - (count - i) * step
                or not _positive(b.c) for i, b in enumerate(rows)):
            return _unknown("BTC_WINDOW_GAP_OR_STALE")
        start, last = rows[0].c, rows[-1].c
        ret = last / start - 1
        if not _number(ret):
            return _unknown("BTC_RETURN_INVALID")
        return dict(status="VERIFIED", source="NATIVE_BTC_H1", cycle_now=cycle_now,
                    first_asof=rows[0].t + step, last_asof=end, bars=count,
                    first_close=start, last_close=last, btc_return=ret,
                    direction=_direction(ret))
    except (TypeError, AttributeError, ValueError, OverflowError, ZeroDivisionError):
        return _unknown("BTC_WINDOW_INVALID")


def _valid_quote(q):
    return all(_positive(q.get(k)) for k in ("price", "oi", "asof", "received")) and q["asof"] <= q["received"]


def _point(q):
    return {k: q[k] for k in ("price", "oi", "asof", "received")}


def build_oi_receipt(prior, previous_quote, current_quote, cycle_now):
    """Bind independent price/OI signs to the adjacent native quote pair.

    The previous quote must match the exact prior state used by aligned_oi.
    Native display tag (which mixes a flow vote) is not authoritative.
    """
    prev, q, p = _dict(previous_quote), _dict(current_quote), _dict(prior)
    if not (_positive(cycle_now) and _positive(p.get("ts"))
            and 0 < cycle_now - p["ts"] <= C.MAX_OI_GAP):
        return _unknown("OI_PRIOR_CLOCK")
    if not (_valid_quote(prev) and _valid_quote(q)
            and p.get("price") == prev["price"] and p.get("oi") == prev["oi"]):
        return _unknown("OI_QUOTE_PAIR_MISSING")
    if not (prev["received"] < q["received"] and
            0 < q["asof"] - prev["asof"] <= C.MAX_OI_GAP):
        return _unknown("OI_QUOTE_INTERVAL")
    return dict(status="OBSERVED_NATIVE_QUOTE_PAIR", cycle_now=cycle_now,
                previous_cycle=p["ts"], previous=_point(prev), current=_point(q))


def _btc(d, decision, at):
    rec = _dict(d.get("defensive_btc"))
    if rec.get("status") != "VERIFIED":
        return _unknown(rec.get("reason", "BTC_PROOF_MISSING"))
    if rec.get("source") != "NATIVE_BTC_H1":
        return _unknown("BTC_PROOF_SOURCE")
    c, end = rec.get("cycle_now"), rec.get("last_asof")
    if not (_positive(c) and c <= decision <= at and _positive(end)
            and end == int(c // C.BAR_SECONDS * C.BAR_SECONDS)
            and end == int(at // C.BAR_SECONDS * C.BAR_SECONDS)
            and rec.get("first_asof") == end - C.MACRO_LOOKBACK * C.BAR_SECONDS
            and type(rec.get("bars")) is int and rec["bars"] == C.MACRO_LOOKBACK+1):
        return _unknown("BTC_PROOF_CLOCK")
    start, last = rec.get("first_close"), rec.get("last_close")
    if not (_positive(start) and _positive(last)):
        return _unknown("BTC_PROOF_PRICE")
    ret = last / start - 1
    if not _number(ret):
        return _unknown("BTC_RETURN_INVALID")
    direction = _direction(ret)
    macro = _dict(d.get("macro"))
    native = macro.get("btc")
    if not (type(native) is int and native == direction
            and type(rec.get("direction")) is int and rec["direction"] == direction
            and _near(rec.get("btc_return"), ret) and _near(macro.get("btc_return"), ret)):
        return _unknown("BTC_PROOF_MISMATCH")
    return dict(status="VERIFIED", direction=("UP" if direction > 0 else
                "DOWN" if direction < 0 else "NEUTRAL"), source=rec["source"],
                asof=end, btc_return=ret)


def _oi(d, decision, at):
    rec, oi = _dict(d.get("defensive_oi")), _dict(d.get("oi"))
    if oi.get("valid") is not True:
        return _unknown("OI_NATIVE_INVALID")
    if rec.get("status") != "OBSERVED_NATIVE_QUOTE_PAIR":
        return _unknown(rec.get("reason", "OI_PROOF_MISSING"))
    prev, q = _dict(rec.get("previous")), _dict(rec.get("current"))
    prior = {**prev, "ts": rec.get("previous_cycle")}
    rebuilt = build_oi_receipt(prior, prev, q, rec.get("cycle_now"))
    if rebuilt.get("status") != "OBSERVED_NATIVE_QUOTE_PAIR":
        return _unknown(rebuilt.get("reason", "OI_PROOF_INVALID"))
    if not (rec["cycle_now"] <= decision <= at
            and prev["asof"] <= prev["received"] <= q["received"] <= decision
            and 0 <= decision - q["asof"] <= C.MAX_QUOTE_AGE
            and 0 <= at - q["asof"] <= C.MAX_QUOTE_AGE):
        return _unknown("OI_PROOF_CLOCK")
    native_q = _dict(d.get("quote"))
    if (any(native_q.get(k) != q[k] for k in ("price", "oi", "asof", "received")) or
            oi.get("previous_oi") != prev["oi"] or oi.get("price") != q["price"]
            or oi.get("oi") != q["oi"]):
        return _unknown("OI_PROOF_MISMATCH")
    move = 100 * (q["price"]/prev["price"]-1)
    change = 100 * (q["oi"]/prev["oi"]-1)
    if not (_near(oi.get("price_pct"), move) and _near(oi.get("oi_pct"), change)):
        return _unknown("OI_PROOF_MISMATCH")
    if abs(move)<=C.PRICE_FLAT or abs(change)<=C.OI_FLAT:
        quadrant="NEUTRAL"
    elif change < 0:
        quadrant="LONG_CLOSE" if move<0 else "SHORT_CLOSE"
    else:
        quadrant="LONG_ENTER" if move>0 else "SHORT_ENTER"
    return dict(status="OBSERVED", quadrant=quadrant, price_pct=move, oi_pct=change,
                quote_asof=q["asof"], previous_quote_asof=prev["asof"],
                source="NATIVE_QUOTE_PAIR_NOT_SEPARATE_OI_CLOCK")


def _delta(d, decision, at):
    suite = _dict(d.get("suite"))
    t = _dict(suite.get("tape"))
    m1 = _dict(_dict(suite.get("mtf")).get("M1"))
    if t.get("disputed") or t.get("conflict") or t.get("reason") in ("CONFLICT_ID", "SOURCE_DISAGREEMENT"):
        return _unknown("DELTA_CONFLICT")
    if (t.get("source") != "DEALS" or t.get("valid") is not True or
        t.get("via") not in ("REST","WS") or t.get("reason") is not None):
        return _unknown(t.get("reason") or "DELTA_NOT_NATIVE_STRICT")
    trigger = d.get("trigger_bar")
    if not (_integer(trigger) and trigger > 0 and trigger%60 == 0
            and type(t.get("at")) is int and t["at"] == trigger + 60
            and m1.get("valid") is True and m1.get("asof") == t["at"]
            and t["at"] <= decision <= at <= t["at"] + C.SIGNAL_AGE):
        return _unknown("DELTA_MINUTE_CLOCK")
    known, received = t.get("known_ms"), t.get("flow_received_ms")
    if not (_positive(known) and _positive(received)
            and trigger*1000 <= received <= known <= decision*1000
            and t["at"]*1000 <= known
            and (t["via"] != "REST" or received >= t["at"]*1000)):
        return _unknown("DELTA_SOURCE_CLOCK")
    for k in ("first_observed_ms", "first_verified_ms", "revised_ms"):
        if k in t and (not _positive(t[k]) or t[k] > known):
            return _unknown("DELTA_SOURCE_CLOCK")
    n, cov = t.get("trades"), t.get("coverage")
    if not (_integer(n) and n >= C.TAPE_MIN_TRADES):
        return _unknown("LOW_COUNT")
    if not (_number(cov) and C.TAPE_COVERAGE <= cov <= 1/C.TAPE_COVERAGE):
        return _unknown("COVERAGE")
    b, s, delta = t.get("buy"), t.get("sell"), t.get("delta")
    ohlcv = t.get("ohlcv")
    if not isinstance(ohlcv, (list, tuple)) or len(ohlcv)!=5:
        return _unknown("DELTA_VOLUME_PROOF")
    vol = ohlcv[4]
    if not (_number(b) and _number(s) and b >= 0 and s >= 0 and _positive(vol)
            and _near(cov, (b+s)/vol) and _near(delta,b-s)
            and abs(delta)>abs(vol-b-s)+1e-10*vol):
        return _unknown("DELTA_VOLUME_PROOF")
    # Do not infer or substitute using the entry_flow proxy or sign. A confirmed
    # measured minute is a source-quality gate, not a direction-vote rewrite.
    return dict(status="CONFIRMED", source="DEALS", via=t["via"], at=t["at"],
                known_ms=known, flow_received_ms=received, delta=delta,
                trades=n, coverage=cov)


def evaluate(d, side, at, enabled=None):
    """Non-mutating ordered gate receipt for one candidate's actual side."""
    switches = flags() if enabled is None else {
        name: enabled.get(name, True) is not False for name in FLAG_NAMES}
    d = _dict(d)
    dt = _dict(d.get("data_quality")).get("decision_timestamp")
    valid_clock = _positive(dt) and _positive(at) and dt <= at
    def run(name, fn):
        return (dict(status="DISABLED") if not switches[name] else
                fn(d, dt, at) if valid_clock else _unknown("DECISION_CLOCK"))
    btc = run(BTC_FLAG, _btc)
    oi = run(OI_FLAG, _oi)
    delta = run(DELTA_FLAG, _delta)
    reasons=[]
    if type(side) is int and side==-1:
        if btc.get("direction") == "UP":
            reasons.append("SHORT_BTC_UP")
        if oi.get("quadrant") == "LONG_CLOSE":
            reasons.append("SHORT_LONG_CLOSE")
    if switches[DELTA_FLAG] and delta["status"]!="CONFIRMED":
        reasons.append("M1_DELTA_UNCONFIRMED")
    return dict(flags=switches, side=side, reasons=reasons, btc=btc, oi=oi, delta=delta)
