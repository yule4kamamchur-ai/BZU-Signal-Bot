from dataclasses import dataclass
from statistics import mean
from math import isfinite
import zenalgo_config as C


@dataclass(frozen=True)
class Bar:
    t: int
    o: float
    h: float
    l: float
    c: float
    v: float


def split(b, tape=()):
    """Volume in base units. Normalize a near-complete aggressor tape."""
    tape=[(side,q) for side,q in tape if type(side) is int and side in (1,2)
          and type(q) in (int,float) and isfinite(q) and q>0]
    buy = sum(q for side, q in tape if side == 1)
    sell = sum(q for side, q in tape if side == 2)
    total = buy + sell
    if (len(tape) >= C.TAPE_MIN_TRADES and total > 0 and
            C.TAPE_COVERAGE * b.v <= total <= b.v / C.TAPE_COVERAGE):
        up = b.v * buy / total
        return up, b.v - up, "DEALS"
    # Directional body and equal shares of both ambiguous shadows.
    ratio = (b.c - b.o) / (b.h - b.l) if b.h > b.l else 0.
    up = b.v * (1 + ratio) / 2
    return up, b.v - up, "CANDLE"


def smooth(values, n, kind="EMA"):
    if kind == "SMA":
        return mean(values[-n:])
    if kind != "EMA":
        raise ValueError(kind)
    y = values[0]
    for x in values[1:]:
        y += (x-y) * 2 / (n+1)
    return y


def vector(bars):
    b, prev = bars[-1], bars[-1-C.VECTOR_LOOKBACK:-1]
    if not prev or b.c == b.o or not b.v:
        return "NEUTRAL"
    avg = mean(x.v for x in prev)
    effort = max(x.v*(x.h-x.l) for x in prev)
    if b.v >= C.CLIMAX*avg or b.v*(b.h-b.l) > effort:
        tag = "CLIMAX"
    elif b.v >= C.ELEVATED*avg:
        tag = "ABOVE_AVG"
    else:
        return "NEUTRAL"
    return tag + ("_UP" if b.c > b.o else "_DOWN")


def delta(bars, tape=(), spot=None):
    up, down, source = split(bars[-1], tape)
    ds = [a-b for a,b,_ in map(split, bars[:-1])] + [up-down]
    ma = smooth(ds, C.DELTA_MA, C.DELTA_KIND)
    old = smooth(ds[:-1], C.DELTA_MA, C.DELTA_KIND)
    cross = 1 if ds[-2] <= old and ds[-1] > ma else (
        -1 if ds[-2] >= old and ds[-1] < ma else 0)
    peak = max(map(abs, ds[-C.SPIKE_LOOKBACK-1:-1]))
    return dict(buy_vol=up, sell_vol=down, delta=ds[-1], source=source,
                cumulative=sum(ds[-C.DELTA_LENGTH:]), ma=ma, cross=cross,
                spike=abs(ds[-1]) > 0 and abs(ds[-1]) >= C.SPIKE*peak,
                vector=vector(bars), spot_volume=spot, perp_volume=bars[-1].v,
                spot_ratio=spot/bars[-1].v if spot is not None and bars[-1].v else None)
