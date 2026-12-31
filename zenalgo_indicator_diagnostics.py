"""Optional, non-gating MEXC diagnostics for CORE 9B.

Not a vendor ZenAlgo reproduction. No market requests, no route votes,
no rank/price/SL/TP/risk changes. Called only via explicit opt-in.
"""
import os
from math import isfinite
from statistics import mean
import zenalgo_config as C
from zenalgo_suite import ema, rsi, crossing

FLAG = "MOON_INDICATOR_WARMUP_DIAGNOSTICS"
REFERENCE_FLAG = "MOON_INDICATOR_REFERENCE_DIAGNOSTICS"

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

def _finite_positive(x):
    return type(x) in (int, float) and isfinite(x) and x > 0

def _closed_suffix(bars, now, step):
    # Validate the eligible prefix, never future data. Retain only the
    # contiguous closed suffix after any gap; missing data is not zero.
    if not all(type(b.t) in (int, float) and isfinite(b.t) for b in bars):
        return [], "INVALID_TIMESTAMP"
    seq = [b for b in bars if b.t + step <= now]
    if not seq:
        return [], "NO_CLOSED_BARS"
    if any(b.t <= a.t for a,b in zip(seq,seq[1:])):
        return [], "INVALID_ORDER"
    if now - (seq[-1].t + step) >= step:
        return [], "STALE_END"
    i = len(seq) - 1
    while i and seq[i].t - seq[i-1].t == step:
        i -= 1
    seq = seq[i:]
    if not all(all(_finite_positive(v) for v in (b.o,b.h,b.l,b.c))
               and b.l <= min(b.o,b.c) <= max(b.o,b.c) <= b.h
               for b in seq):
        return [], "INVALID_OHLC"
    return seq, None

def _seeded_smooth(values, n, alpha):
    # First fully warmed value is the arithmetic mean of the first n
    # observations. Recurrence starts at observation n+1, no synthetic zeros.
    if len(values) < n:
        return []
    out = [mean(values[:n])]
    for value in values[n:]:
        out.append(out[-1] + alpha * (value - out[-1]))
    return out

def reference_wilder(bars, now, step=300):
    """Closed-bar local textbook reference, NOT vendor equivalence or a vote.

    n changes seed RSI/DMI; n DX observations seed ADX. Flat RSI=50 and
    zero-range DMI/DX=0 are explicitly chosen conventions. EMA is SMA-seeded
    on valid RSI only. Every first_nominal_close_at is a scheduled candle close, not a source-known or received timestamp.
    """
    seq, reason = _closed_suffix(bars, now, step)
    rn, an = C.SUITE_RSI_LENGTH, C.SUITE_ADX_LENGTH
    required = dict(rsi=rn+1, dmi=an+1, adx=2*an, q_ema100=rn+100)
    ready = {name: len(seq) >= count for name,count in required.items()}
    status = reason or ("AVAILABLE" if all(ready.values()) else
                        "PARTIAL_WARMUP" if any(ready.values()) else "WARMUP")
    result = dict(status=status, candles=len(seq),
                  coverage={name: reason or ("AVAILABLE" if ok else "WARMUP")
                            for name,ok in ready.items()},
                  close=seq[-1].t+step if seq else None, required_candles=required,
                  first_nominal_close_at={}, rsi=None, plus_di=None, minus_di=None,
                  adx=None, q_ema100=None, q_cross=None,
                  basis="LOCAL_SMA_SEEDED_WILDER_RSI_DMI_ADX_EMA",
                  vendor_parity="UNKNOWN")
    if reason:
        return result
    changes = [b.c-a.c for a,b in zip(seq,seq[1:])]
    gains = _seeded_smooth([max(0,x) for x in changes],rn,1/rn)
    losses = _seeded_smooth([max(0,-x) for x in changes],rn,1/rn)
    rs = [100*g/(g+l) if g+l else 50.0 for g,l in zip(gains,losses)]
    if rs:
        result["rsi"] = rs[-1]
        result["first_nominal_close_at"]["rsi"] = seq[rn].t+step
    if len(rs) >= 100:
        q = _seeded_smooth(rs,100,2/101)
        result["q_ema100"] = q[-1]
        result["first_nominal_close_at"]["q_ema100"] = seq[rn+99].t+step
        if len(q) > 1:
            result["q_cross"] = crossing(rs[-2:],q[-2:])
    tr, plus, minus = [], [], []
    for a,b in zip(seq,seq[1:]):
        u,v = b.h-a.h,a.l-b.l
        tr.append(max(b.h,a.c)-min(b.l,a.c))
        plus.append(u if u>max(v,0) else 0.0)
        minus.append(v if v>max(u,0) else 0.0)
    tr = _seeded_smooth(tr,an,1/an)
    plus = _seeded_smooth(plus,an,1/an)
    minus = _seeded_smooth(minus,an,1/an)
    p = [100*x/y if y else 0.0 for x,y in zip(plus,tr)]
    m = [100*x/y if y else 0.0 for x,y in zip(minus,tr)]
    if p:
        result.update(plus_di=p[-1],minus_di=m[-1])
        result["first_nominal_close_at"]["dmi"] = seq[an].t+step
    dx = [100*abs(a-b)/(a+b) if a+b else 0.0 for a,b in zip(p,m)]
    adx = _seeded_smooth(dx,an,1/an)
    if adx:
        result["adx"] = adx[-1]
        result["first_nominal_close_at"]["adx"] = seq[2*an-1].t+step
    return result


def attach(d, f):
    """Passive diagnostic fields only. OFF by default; no mutation when OFF."""
    warmup = os.environ.get(FLAG) == "1"
    reference = os.environ.get(REFERENCE_FLAG) == "1"
    if not (warmup or reference):
        return False
    mods = d["suite"]["modules"]
    if warmup:
        q = mods["Q"]["metrics"]
        u = mods["Ultimate"]["metrics"]
        q["research_v3_warmup"] = q_ema100(f["m5"],f["now"])
        u["research_v3_coverage"] = ultimate_coverage(u.get("research_v2",{}))
    if reference:
        # A single bounded receipt. Native module metrics, scores and curves
        # stay byte-identical outside this opt-in diagnostic field.
        mods["Advanced RSI"]["metrics"]["research_v4_reference"] = reference_wilder(f["m5"],f["now"])
    return True
