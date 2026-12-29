"""Closed UTC candles, MEXC-only spot/basis and calendar VWAP anchors."""
from datetime import datetime, timezone
from dataclasses import replace
from itertools import groupby
from statistics import mean
from zenalgo_delta import Bar
from zenalgo_profile import Profile
from zenalgo_vwap import weighted
import zenalgo_config as C


def roll(bars, seconds, source=60, offset=0):
    out=[]
    for start,group in groupby(bars,lambda b:(b.t-offset)//seconds*seconds+offset):
        g=list(group)
        if len(g)*source==seconds and all(b.t==start+i*source for i,b in enumerate(g)):
            out.append(Bar(start,g[0].o,max(x.h for x in g),min(x.l for x in g),
                           g[-1].c,sum(x.v for x in g)))
    return out


def spot(feed,symbol):
    end=feed.now//60*60
    try:
        raw=feed.get("klines",symbol=symbol.replace("_",""),interval="1m",
                     endTime=end*1000-1,limit=C.BASIS_WINDOW+1+C.BASIS_FETCH_BUFFER)
        return {int(r[0])//1000:Bar(int(r[0])//1000,*map(float,r[1:6]))
                for r in raw if len(r)>=6 and int(r[0])//1000<end and float(r[4])>0}
    except (OSError,ValueError,TypeError,KeyError,IndexError):
        feed.fallback.append(symbol+":M1_spot")
        return {}


def calendar(feed,symbol,cache):
    day=feed.now//86400*86400
    if cache.get("day")==day:
        return cache["anchors"]
    try:
        bars=feed.bars(symbol,86400,740)
        d=datetime.fromtimestamp(day,timezone.utc)
        anchors={}
        for key,n in (("Q",3),("S",6),("Y",12)):
            start=d.replace(month=(d.month-1)//n*n+1,day=1)
            prev=start.replace(year=start.year-(start.month<=n),month=(start.month-1-n)%12+1)
            past=[b for b in bars if prev.timestamp()<=b.t<start.timestamp()]
            current=[b for b in bars if b.t>=start.timestamp()]
            if current and current[0].t==start.timestamp() and sum(b.v for b in current):
                anchors[key]=[weighted(current)[0],sum(b.v for b in current)]
            elif start.timestamp()==day:
                anchors[key]=[0,0]
            if past and past[0].t==prev.timestamp():
                anchors["prev_"+key]=Profile(past).levels()
        cache.update(day=day,anchors=anchors)
        return anchors
    except (OSError,KeyError,TypeError,ValueError,IndexError):
        feed.fallback.append(symbol+":calendar")
        return {}


def frames(feed,k,contract,cache):
    minutes=[replace(b,v=b.v*contract) for b in feed.bars(k,60,C.MINUTE_HISTORY)]
    cash=spot(feed,k)
    if not cash:
        feed.fallback.append(k+":perp_only")
    return dict(m1=minutes,m5=roll(minutes,300),m15=roll(minutes,900),
                spot=cash,calendar=calendar(feed,k,cache),contract=contract,now=feed.now)


def composite(h1,frames,vw):
    # The existing D/W/M map and a separate six-anchor regime reference.
    anchors=dict(vw["anchors"])
    today=[b for b in h1 if b.t>=frames["now"]//86400*86400]
    for name in ("Q","S","Y"):
        if name not in frames["calendar"]:
            continue
        v,vol=frames["calendar"][name]
        vol*=frames["contract"]
        num=v*vol+sum((b.h+b.l+b.c)*b.v/3 for b in today)
        den=vol+sum(b.v for b in today)
        if den:
            anchors[name]=num/den
    return anchors,mean(anchors.values())
