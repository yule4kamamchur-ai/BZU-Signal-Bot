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


def _prefix_digest(bars, vol, delta):
    # Bind both the exact OHLCV prefix and its two derived histograms.
    payload = [[[b.t,b.o,b.h,b.l,b.c,b.v] for b in bars],vol,delta]
    return sha256(json.dumps(payload,separators=(',',':')).encode()).hexdigest()


def _valid(cache, key, bars):
    n=cache.get("n")
    if (type(n) is not int or not 0<n<=len(bars) or cache.get("key")!=key
            or type(cache.get("end")) is not int or cache["end"]!=bars[n-1].t):
        return False
    for field in ("vol","delta"):
        values=cache.get(field)
        if (not isinstance(values,list) or len(values)!=C.BINS or
                any(type(v) not in (int,float) or abs(v)>1e308 or not math.isfinite(v)
                    or (field=="vol" and v<0) for v in values)):
            return False
    return cache.get("prefix_v1")==_prefix_digest(bars[:n],cache["vol"],cache["delta"])


class Profile:
    """Append only with stable bounds. Rebin the bounded window otherwise."""
    def __init__(self, bars, cache=None):
        bars = bars[-C.MAX_REBUILD_BARS:]
        low, high = min(b.l for b in bars), max(b.h for b in bars)
        key = [bars[0].t,low,high,C.BINS]
        verify = cache is not None and os.getenv('MOON_PROFILE_PREFIX_CHECK_ENABLED') == '1'
        if verify:
            if not isinstance(cache,dict):
                cache={}
            if not _valid(cache,key,bars):
                cache.clear()
            n=cache.get("n",0)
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
            cache.update(key=key,n=len(bars),end=bars[-1].t,vol=self.vol,delta=self.delta)
            if verify:
                cache['prefix_v1'] = _prefix_digest(bars,self.vol,self.delta)
            else:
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
    if os.getenv("MOON_PROFILE_PREFIX_CHECK_ENABLED")=="1" and not isinstance(cache,dict):
        cache={}
    out, naked = {}, []
    for unit in "DWM":
        groups = periods(bars,unit)
        if os.getenv("MOON_PROFILE_PREFIX_CHECK_ENABLED")=="1" and not isinstance(cache.get(unit),dict):
            cache[unit]={}
        current = Profile(groups[-1],cache.setdefault(unit,{})).levels()
        prev = None
        first = utc(groups[0][0])
        full = (first.hour,first.minute)==(0,0) and (
            unit=="D" or (unit=="W" and first.weekday()==0) or (unit=="M" and first.day==1))
        for group in groups[0 if full else 1:-1][-C.NAKED_DAYS:]:
            levels = Profile(group).levels()
            later = [b for b in bars if b.t > group[-1].t]
            distances=list(touch_distances(later))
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
    return out
