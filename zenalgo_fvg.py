import zenalgo_config as C
from zenalgo_delta import vector


def invalid(g, bar):
    lo, hi, side = g
    if side > 0:
        return bar.c < lo or bar.l <= hi-C.FVG_FILL*(hi-lo)
    return bar.c > hi or bar.h >= lo+C.FVG_FILL*(hi-lo)


def active_gaps(bars, require_vector=C.FVG_VECTOR):
    active = []
    for i in range(max(2, len(bars)-C.FVG_LOOKBACK), len(bars)):
        b, a = bars[i], bars[i-2]
        active = [g for g in active if not invalid(g[:3],b)]
        g = (a.h,b.l,1) if b.l>a.h else (b.h,a.l,-1) if b.h<a.l else None
        if g and (not require_vector or vector(bars[:i]).endswith("UP" if g[2]>0 else "DOWN")):
            active.append((*g,b.t))
    return active


def gaps(bars, require_vector=C.FVG_VECTOR):
    return [g[:3] for g in active_gaps(bars,require_vector)]
