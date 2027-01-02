"""MATH16 offline alternatives. No trading imports or environment switches."""
from math import fsum, isfinite, sqrt, ulp



def finite_number(x):
    if type(x) not in (int,float):
        return False
    try:
        return isfinite(x)
    except OverflowError:
        return False


def valid_bars(bars, seconds=None, cutoff=None):
    """Offline inputs only; source provenance remains the caller's duty."""
    if not bars:
        return False
    if seconds is None and len(bars)>1:
        if type(bars[0].t) is not int or type(bars[1].t) is not int:
            return False
        seconds=bars[1].t-bars[0].t
    if seconds is not None and (type(seconds) is not int or seconds<=0):
        return False
    if cutoff is not None and (seconds is None or not finite_number(cutoff)):
        return False
    prev=None
    for b in bars:
        if (type(b.t) is not int or b.t<0 or
                (prev is not None and b.t!=prev+seconds) or
                not all(finite_number(v) for v in (b.o,b.h,b.l,b.c,b.v)) or
                not 0<b.l<=min(b.o,b.c)<=max(b.o,b.c)<=b.h or b.v<0):
            return False
        prev=b.t
    return cutoff is None or bars[-1].t+seconds<=cutoff


def extrema(bars, radius=3):
    """Strict, fully confirmed wick pivots. Keep H/L simultaneous events."""
    if not valid_bars(bars) or type(radius) is not int or radius<1:
        return
    for i in range(radius, len(bars)-radius):
        for side in (-1, 1):
            def value(j):
                return bars[j].h if side < 0 else bars[j].l
            if all(side*(value(j)-value(i)) > 0
                   for j in range(i-radius, i+radius+1) if j != i):
                yield i, side, value(i)


def divergences(bars, values, *, seconds=None, cutoff=None):
    if len(values) != len(bars):
        raise ValueError("unaligned")
    if not valid_bars(bars,seconds,cutoff) or not all(map(finite_number,values)):
        return {"regular": None, "hidden": None}
    votes = {"regular": set(), "hidden": set()}
    pivots = list(extrema(bars))
    for s in (1, -1):
        pair = [(i, x) for i, side, x in pivots if side == s][-2:]
        if len(pair) < 2 or pair[-1][0] < len(bars)-9:
            continue
        (a, x), (b, y) = pair
        dx,dy=y-x,values[b]-values[a]
        if not finite_number(dx) or not finite_number(dy):
            return {"regular": None, "hidden": None}
        # Independent comparisons avoid a product underflow/overflow.
        if s*dx<0 and s*dy>0:
            votes["regular"].add(s)
        if s*dx>0 and s*dy<0:
            votes["hidden"].add(s)
    return {k: ("CONFLICT" if len(v) > 1 else next(iter(v), 0))
            for k, v in votes.items()}


def slope(bars, *, seconds=None, cutoff=None):
    """A tie has no identified anchor even when gradients happen to agree."""
    if not valid_bars(bars,seconds,cutoff):
        return None
    pivots = list(extrema(bars[:-2]))
    options = {}
    for s in (1, -1):
        pts = [(i, x) for i, side, x in pivots if side == s]
        if len(pts) >= 2:
            (a, x), (b, y) = pts[-2:]
            options.setdefault(b, []).append((y-x)/(b-a))
    if not options:
        return None
    best = options[max(options)]
    if not all(map(finite_number,best)):
        return None
    return best[0] if len(best) == 1 else "CONFLICT"


def price_side(price, level, tick):
    """Price units only. Flag unresolved precision if even one tick is too small."""
    if not all(map(finite_number,(price,level,tick))) or tick<=0:
        return None
    noise = 8*max(ulp(price), ulp(level))
    if noise >= tick/2 or not finite_number(price-level):
        return None
    return (price-level > noise)-(level-price > noise)


def smooth(xs, alpha):
    # Closed weights instead of updating the previous output.
    if not finite_number(alpha) or not 0<alpha<=1 or not all(map(finite_number,xs)):
        raise ValueError("nonfinite smoothing input")
    decay = 1-alpha
    result=[xs[0]+fsum((xs[j]-xs[0])*alpha*decay**(i-j) for j in range(1, i+1))
            for i in range(len(xs))]
    if not all(map(finite_number,result)):
        raise ValueError("nonfinite smoothing output")
    return result


def indicators(bars, seconds=300, *, cutoff=None):
    """Caller supplies completed bars only. 42 is a diagnostic floor, not convergence."""
    if len(bars)<42 or not valid_bars(bars,seconds,cutoff):
        return None
    try:
        result=_indicators(bars)
    except (OverflowError,ValueError,ZeroDivisionError):
        return None
    return result if all(v is None or finite_number(v) for v in result.values()) else None


def _indicators(bars):
    xs = [b.c for b in bars]
    changes = [0]+[b-a for a, b in zip(xs, xs[1:])]
    up = smooth([max(0, d) for d in changes], 1/14)
    total = smooth([abs(d) for d in changes], 1/14)
    rs = [100*u/t if t else 50 for u, t in zip(up, total)]
    avg = smooth(rs, 1/3)
    step = [0]+[abs(b-a) for a, b in zip(avg, avg[1:])]
    trail = avg[0]
    for x, w in zip(avg, smooth(smooth(step, 1/27), 1/27)):
        trail = min(x+4.236*w, max(x-4.236*w, trail))
    tp = [(b.h+b.l+b.c)/3 for b in bars]
    err = [x-y for x, y in zip(tp, smooth(tp, 2/11))]
    dev = smooth(list(map(abs, err)), 2/11)
    wave = smooth([x/(.015*d) if d else 0 for x, d in zip(err, dev)], 1/11)
    ranges = [max(b.h-b.l, abs(b.h-a.c), abs(b.l-a.c))
              for a, b in zip(bars[-15:], bars[-14:])]
    volume = fsum(b.v for b in bars[-14:])
    delta = fsum(b.v*(b.c-b.o)/(b.h-b.l) for b in bars[-14:] if b.h > b.l)
    return dict(ema=smooth(xs, 2/14)[-1]-smooth(xs, 2/57)[-1],
                rsi=rs[-1]-avg[-1], trail=avg[-1]-trail,
                waves=wave[-1]-smooth(wave, .4)[-1],
                momentum=avg[-1]-smooth(avg, 1/3)[-1],
                atr=fsum(ranges)/14, proxy=delta/volume if volume else None)


def zscore(x, prior):
    history = [a for a in prior[-30:] if a is not None]
    if len(history)<24 or not finite_number(x) or not all(map(finite_number,history)):
        return None
    try:
        mean=fsum(history)/len(history)
        sd=sqrt(fsum((v-mean)**2 for v in history)/len(history))
        score=(x-mean)/sd if sd else None
    except (OverflowError,ValueError,ZeroDivisionError):
        return None
    return score if finite_number(score) else None
