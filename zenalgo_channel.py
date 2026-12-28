from dataclasses import replace
import zenalgo_config as C
from zenalgo_profile import Profile


def swings(bars, mode=C.ANCHORS):
    if mode not in ("WICKS","BODIES"):
        raise ValueError(mode)
    points = []
    for high in (True,False):
        values = [(b.h if high else b.l) if mode=="WICKS" else
                  (max if high else min)(b.o,b.c) for b in bars]
        last = None
        for i in range(C.PIVOT,len(bars)-C.PIVOT):
            x = values[i]
            others = values[i-C.PIVOT:i]+values[i+1:i+C.PIVOT+1]
            if (high and x>max(others)) or (not high and x<min(others)):
                tag = ("H" if last is None or x>last else "L")+("H" if high else "L")
                points.append((i,x,tag))
                last = x
    return sorted(points)


def breakout(closes, bounds):
    pending, state, direction = None, "INSIDE", 0
    for close,(lo,hi) in zip(closes,bounds):
        side = int(close>hi)-int(close<lo)
        if not side:
            state = "CANCEL" if pending else "INSIDE"
            pending = None
        elif pending and side==direction and side*(close-pending)>0:
            state,pending = "CONFIRMED",None
        elif side != direction or pending is None:
            state,pending = "POTENTIAL",close
        else:
            state = "POTENTIAL"
        direction = side
    return state,direction


def channel(bars,mode=C.ANCHORS):
    # Freeze both anchors and the fitted distribution before either test close.
    fit = bars[:-2]
    pivots = swings(fit,mode)
    pairs = [[p for p in pivots if p[2].endswith(k)][-2:] for k in "HL"]
    valid = [pair for pair in pairs if len(pair)==2]
    if not valid:
        return None
    a,b = max(valid,key=lambda p:p[-1][0])
    slope = (b[1]-a[1])/(b[0]-a[0])
    def offset(i):
        return (i-a[0])*slope
    flat = [replace(x,o=x.o-offset(i),h=x.h-offset(i),l=x.l-offset(i),c=x.c-offset(i))
            for i,x in enumerate(fit) if i>=a[0]]
    levels = Profile(flat).levels(C.CHANNEL_VA)
    levels["LOC"] = levels.pop("POC")
    def project(i):
        return {k:([v+offset(i) for v in x] if isinstance(x,list) else
                   x+offset(i) if x is not None else None) for k,x in levels.items()}
    prev,now = project(len(fit)),project(len(fit)+1)
    first,last = bars[-2:]
    state,side = breakout([first.c,last.c],[(p["VAL"],p["VAH"]) for p in (prev,now)])
    events = []
    if last.c>now["VAH"]:
        events.append("CLOSE_ABOVE_VAH")
    if last.c<now["VAL"]:
        events.append("CLOSE_BELOW_VAL")
    if first.c<=prev["LOC"] and last.c>now["LOC"]:
        events.append("LOC_RECLAIM_UP")
    if first.c>=prev["LOC"] and last.c<now["LOC"]:
        events.append("LOC_RECLAIM_DOWN")
    if now["Ditch"] and last.l<=now["Ditch"][1] and last.h>=now["Ditch"][0]:
        events.append("DITCH_TOUCH")
    return dict(now, a=a,b=b,slope=slope,breakout=state,side=side,events=events)
