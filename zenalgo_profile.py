from datetime import datetime, timezone
from itertools import groupby
from hashlib import sha256
import json
import os
import math
import zenalgo_config as C
from zenalgo_delta import split


def utc(b):
    return datetime.fromtimestamp(b.t, timezone.utc)


def periods(bars, unit):
    def key(b):
        d = utc(b)
        return {"D":d.date(), "W":d.isocalendar()[:2], "M":(d.year,d.month)}[unit]
    return [list(g) for _,g in groupby(bars, key)]


def interaction(level, prev, bar):
    touch = bar.l <= level <= bar.h
    cross = prev <= level < bar.c or prev >= level > bar.c
    return {"TOUCH":touch, "CROSS":cross, "HIT":touch or cross}


def touch_distances(later):
    from collections import deque
    ranges = deque(maxlen=C.ATR_LENGTH)
    prev = None
    for b in later[:-1]:
        ranges.append(b.h-b.l if prev is None else max(prev,b.h)-min(prev,b.l))
        prev = b.c
        yield C.TOUCH_ATR*sum(ranges)/len(ranges)


def historical(name, price, later, distances=None):
    count, away = 0, C.TOUCH_SEPARATION
    if distances is None:distances=touch_distances(later)
    for b,threshold in zip(later,distances):
        if b.l <= price <= b.h:
            count += int(away >= C.TOUCH_SEPARATION)
            away = 0
        elif away >= C.TOUCH_SEPARATION:continue
        elif max(b.l-price,price-b.h) >= threshold:
            away += 1
        elif away < C.TOUCH_SEPARATION:
            away = 0
    hit = bool(later and later[-1].l <= price <= later[-1].h)
    return dict(name=name, price=price, touch_count=count, latest_touch=hit and away>=C.TOUCH_SEPARATION,
                state="TESTED" if count else "FRESH")


def ditch(vol, low, step):
    cutoff = max(vol)*C.DITCH_THRESHOLD
    spans = []
    start = None
    for i,x in enumerate(vol+[cutoff]):
        if x < cutoff and start is None:
            start = i
        elif x >= cutoff and start is not None:
            spans.append((start,i))
            start = None
    if spans:
        a,b = max(spans, key=lambda pair:pair[1]-pair[0])
        return [low+a*step, low+b*step]



def _finite_number(value):
    return (type(value) in (int, float) and abs(value)<=1e308
            and math.isfinite(value))


def _validate_cached_h1(bars):
    """Validate the derived-cache input before any mutation.

    Native Market.bars owns the completed-candle/as-of source boundary.
    This boundary check prevents malformed, duplicate or misordered H1
    data from being treated as a stable cached prefix or rebuilt profile.
    """
    if not bars:
        raise ValueError("empty cached H1 source")
    previous=None
    for b in bars:
        if (type(b.t) is not int or b.t<0 or b.t%3600 or
                (previous is not None and b.t!=previous+3600) or
                not all(_finite_number(v) for v in (b.o,b.h,b.l,b.c,b.v)) or
                not 0<b.l<=min(b.o,b.c)<=max(b.o,b.c)<=b.h or b.v<0):
            raise ValueError("invalid cached H1 chronology or OHLCV")
        previous=b.t


def _finite_histograms(vol, delta):
    return (all(isinstance(values,list) and len(values)==C.BINS and
                all(_finite_number(v) for v in values)
                for values in (vol,delta)) and
            all(v>=0 for v in vol) and math.isfinite(sum(float(v) for v in vol)) and
            math.isfinite(sum(abs(float(v)) for v in delta)))



def _finite_projection(value):
    """Check derived numeric leaves; None/text/Boolean are valid metadata."""
    if isinstance(value,dict):
        return all(_finite_projection(v) for v in value.values())
    if isinstance(value,(list,tuple)):
        return all(_finite_projection(v) for v in value)
    if type(value) in (int,float):
        return _finite_number(value)
    return value is None or isinstance(value,(str,bool))


def _checked_levels(profile, verify):
    if verify and not _finite_histograms(profile.vol,profile.delta):
        raise ValueError("nonfinite cached H1 histogram")
    levels=profile.levels()
    if verify and not _finite_projection(levels):
        raise ValueError("nonfinite cached H1 projection")
    return levels


def _prefix_digest(bars, vol, delta):
    # Bind both the exact OHLCV prefix and its two derived histograms.
    payload = [[[b.t,b.o,b.h,b.l,b.c,b.v] for b in bars],vol,delta]
    return sha256(json.dumps(payload,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _valid(cache, key, bars):
    n=cache.get("n")
    if (type(n) is not int or not 0<n<=len(bars) or cache.get("key")!=key
            or type(cache.get("end")) is not int or cache["end"]!=bars[n-1].t):
        return False
    if not _finite_histograms(cache.get("vol"),cache.get("delta")):
        return False
    return cache.get("prefix_v1")==_prefix_digest(bars[:n],cache["vol"],cache["delta"])


class Profile:
    """Append only with stable bounds. Rebin the bounded window otherwise."""
    def __init__(self, bars, cache=None):
        verify = cache is not None and os.getenv('MOON_PROFILE_PREFIX_CHECK_ENABLED') == '1'
        if verify:
            # Validate the complete supplied chronological window, not only
            # the bounded suffix used by the histogram.
            _validate_cached_h1(bars)
        bars = bars[-C.MAX_REBUILD_BARS:]
        low, high = min(b.l for b in bars), max(b.h for b in bars)
        key = [bars[0].t,low,high,C.BINS]
        if verify:
            if not isinstance(cache,dict):
                cache={}
            # Never erase a previous derived cache until the replacement is
            # fully calculated and its numeric fields are validated.
            valid=_valid(cache,key,bars)
            n=cache["n"] if valid else 0
        else:
            n = cache["n"] if cache and cache["key"] == key else 0
            if n and (len(bars)<n or bars[n-1].t != cache["end"]):
                n = 0
        self.incremental = bool(n)
        self.low, self.high = low,high
        self.step = (high-low)/C.BINS
        self.vol = cache["vol"][:] if n else [0.]*C.BINS
        self.delta = cache["delta"][:] if n else [0.]*C.BINS
        for b in bars[n:]:
            self.add(b)
        if cache is not None:
            if verify:
                # Validate the computed levels as well as the histograms
                # before publishing even a direct cached Profile rebuild.
                _checked_levels(self,True)
                replacement=dict(key=key,n=len(bars),end=bars[-1].t,
                                 vol=self.vol,delta=self.delta,
                                 prefix_v1=_prefix_digest(bars,self.vol,self.delta))
                if not valid:
                    cache.clear()
                cache.update(replacement)
            else:
                cache.update(key=key,n=len(bars),end=bars[-1].t,vol=self.vol,delta=self.delta)
                cache.pop('prefix_v1',None)

    def add(self,b):
        a,z,_ = split(b)
        def index(x):
            return min(C.BINS-1, max(0,int((x-self.low)/self.step))) if self.step else 0
        for i in range(index(b.l),index(b.h)+1):
            lo = self.low+i*self.step
            overlap = min(b.h,lo+self.step)-max(b.l,lo)
            share = max(0,overlap)/(b.h-b.l) if b.h>b.l else 1
            self.vol[i] += b.v*share
            self.delta[i] += (a-z)*share

    def levels(self,va=C.VA):
        v,d = self.vol,self.delta
        p = left = right = v.index(max(v))
        amount, target = v[p], sum(v)*va
        while amount < target and (left>0 or right<len(v)-1):
            if right==len(v)-1 or (left and v[left-1]>=v[right+1]):
                left -= 1
                amount += v[left]
            else:
                right += 1
                amount += v[right]
        def edge(i):
            return self.low+i*self.step
        def dpoc(x):
            return edge(d.index(x)+.5)
        return {"POC":edge(p+.5), "VAL":edge(left), "VAH":edge(right+1),
                "midpoint":(self.low+self.high)/2,
                "+DPOC":dpoc(max(d)) if max(d)>0 else None,
                "-DPOC":dpoc(min(d)) if min(d)<0 else None,
                "Ditch":ditch(v,self.low,self.step)}


def ladder(levels):
    lo,hi = levels["VAL"],levels["VAH"]
    return {f"{i*C.RANGE_STEP:g}":lo+i*C.RANGE_STEP*(hi-lo)
            for i in range(-C.EXTENSIONS,round(1/C.RANGE_STEP)+C.EXTENSIONS+1)}


def controls(bars, cache):
    verify=os.getenv("MOON_PROFILE_PREFIX_CHECK_ENABLED")=="1"
    if verify:
        _validate_cached_h1(bars)
        if not isinstance(cache,dict):
            cache={}
        # D/W/M are a single derived projection. Stage each period separately;
        # failed source/rebuild validation cannot partially replace old caches.
        target=cache.copy()
        for unit in "DWM":
            value=cache.get(unit)
            target[unit]=value.copy() if isinstance(value,dict) else {}
    else:
        target=cache
    out, naked = {}, []
    for unit in "DWM":
        groups = periods(bars,unit)
        current = _checked_levels(Profile(groups[-1],target.setdefault(unit,{})),verify)
        prev = None
        first = utc(groups[0][0])
        full = (first.hour,first.minute)==(0,0) and (
            unit=="D" or (unit=="W" and first.weekday()==0) or (unit=="M" and first.day==1))
        for group in groups[0 if full else 1:-1][-C.NAKED_DAYS:]:
            # Historical naked levels have no persistent period cache but
            # still enter the derived geometry; do not publish invalid sums.
            levels = _checked_levels(Profile(group),verify)
            later = [b for b in bars if b.t > group[-1].t]
            distances=list(touch_distances(later))
            if verify and not _finite_projection(distances):
                raise ValueError("nonfinite cached H1 touch distances")
            for k in ("POC","VAH","VAL"):
                item = historical("n"+k,levels[k],later,distances)
                item.update(unit=unit, start=group[0].t)
                naked.append(item)
            prev = dict(levels, extensions=ladder(levels))
        out[unit] = dict(developing=current, prev=prev)
    day = out["D"]["developing"]
    width = day["VAH"]-day["VAL"]
    out.update(naked=naked, daily_range=ladder(day),
               daily_pct=100*(bars[-1].c-day["VAL"])/width if width else None)
    if verify:
        if not _finite_projection(out):
            raise ValueError("nonfinite cached H1 projection")
        cache.update(target)
    return out
