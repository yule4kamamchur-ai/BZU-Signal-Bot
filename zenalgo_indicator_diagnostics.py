"""Optional, non-gating MEXC diagnostics for CORE 9B.

Not a vendor ZenAlgo reproduction. No market requests, no route votes,
no rank/price/SL/TP/risk changes. Called only via explicit opt-in.
"""
import os
from math import isfinite
import zenalgo_config as C
from zenalgo_suite import ema, rsi, crossing

FLAG = "MOON_INDICATOR_WARMUP_DIAGNOSTICS"

def q_ema100(bars, now, step=300):
    """Local RSI/EMA100, using only warmed RSI and a contiguous closed suffix."""
    # Input order is part of the eligible receipt. Reject duplicates/unsorted
    # closed observations, but never let later ineligible rows rewrite history.
    closed = [b for b in bars if b.t + step <= now]
    if not closed:
        return dict(status="NO_CLOSED_BARS", points=[], cross=None)
    if any(b.t <= a.t for a,b in zip(closed,closed[1:])):
        return dict(status="INVALID_ORDER", points=[], cross=None)
    # No silent use of a stale suffix if the most recent bar is absent.
    if now - (closed[-1].t+step) >= step:
        return dict(status="STALE_END", points=[], cross=None)
    i = len(closed)-1
    while i and closed[i].t - closed[i-1].t == step:
        i -= 1
    contiguous = closed[i:]
    xs = [b.c for b in contiguous]
    if not all(isinstance(x,(float,int)) and not isinstance(x,bool) and isfinite(x) and x>0 for x in xs):
        return dict(status="INVALID_CLOSE", points=[], cross=None)
    required = C.SUITE_RSI_LENGTH + 100
    result = dict(status="WARMUP", candles=len(xs), required_candles=required,
                  warmed_rsi=max(0,len(xs)-C.SUITE_RSI_LENGTH),
                  points=[], cross=None, ema100=None, basis="LOCAL_RSI14_EMA100")
    if len(xs) < required:
        return result
    # Preserve native RSI arithmetic; discard pre-14-change synthetic values.
    # This is deliberately *not* a claim of Wilder/ZenAlgo parity.
    rs = rsi(xs,C.SUITE_RSI_LENGTH)[C.SUITE_RSI_LENGTH:]
    line = ema(rs,100)
    points = [[b.t+step,y] for b,y in zip(contiguous[C.SUITE_RSI_LENGTH+99:],line[99:])]
    result.update(status="AVAILABLE", points=points[-C.SUITE_SERIES_LENGTH:],
                  ema100=line[-1], cross=crossing(rs,line) if len(rs)>100 else None)
    return result

def ultimate_coverage(current):
    """Do not confuse impossible retention with missing or neutral flow."""
    out = {}
    for tf,step in (("M1",60),("M5",300),("M15",900),("H1",3600),("H4",14400)):
        row = current.get(tf)
        required = C.DELTA_LENGTH*step//60
        value = None if row is None else row.get("actual_ratio")
        if required > C.OBSERVATIONS:
            status = "RETENTION_LIMIT" if value is None else "INCONSISTENT_SCOPE"
        elif row is None:
            status = "CLOSED_WINDOW_UNAVAILABLE"
        else:
            status = ("AVAILABLE" if isinstance(value,(int,float)) and not isinstance(value,bool)
                      and isfinite(value) else "STRICT_TAPE_UNAVAILABLE")
        out[tf] = dict(status=status,required_m1=required,retained_max_m1=C.OBSERVATIONS,
                       actual_ratio=value if status=="AVAILABLE" else None,
                       proxy_ratio=None if row is None else row.get("proxy_ratio"))
    return out

def attach(d, f):
    """Passive diagnostic fields only. OFF by default; no mutation when OFF."""
    if os.environ.get(FLAG) != "1":
        return False
    mods = d["suite"]["modules"]
    q = mods["Q"]["metrics"]
    u = mods["Ultimate"]["metrics"]
    q["research_v3_warmup"] = q_ema100(f["m5"],f["now"])
    u["research_v3_coverage"] = ultimate_coverage(u.get("research_v2",{}))
    return True
