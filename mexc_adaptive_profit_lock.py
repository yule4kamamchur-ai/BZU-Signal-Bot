"""Isolated adaptive Profit Lock threshold. Does not select entries or targets.
Only completed H1/M5 history as of the actual fill may influence the threshold.
The same residual 18h budget estimator as the APP experiment is reused here.
An inadequate or stale history retains the original 1.5R trigger.
"""
from __future__ import annotations
import math
import os
from statistics import median
from types import SimpleNamespace
from mexc_potential_v1684 import complete
from mexc_direction import contiguous

POLICY = 'V1712_ADAPTIVE_LOCK_1_15'
HOUR = 3600000
HORIZONS = (1, 4, 8, 18, 24)
MIN_HISTORY = 24 * 8
MIN_SAMPLES = 24


def enabled():
    return os.getenv('BZU_ADAPTIVE_PROFIT_LOCK', 'true').lower() in ('true','1','yes')


def quantile(xs,q):
    xs=sorted(xs)
    if not xs:return None
    i=(len(xs)-1)*q;lo=int(i);hi=min(lo+1,len(xs)-1)
    return xs[lo]+(xs[hi]-xs[lo])*(i-lo)


def _range(xs,ref):
    return (max(b.high for b in xs)-min(b.low for b in xs))/ref


def _used(xs,ref,s):
    return max(0., (ref-min(b.low for b in xs))/ref if s==1 else (max(b.high for b in xs)-ref)/ref)


class Potential:
    """One scan-local context per asset; all historical windows end by asof.

    At most 500 native H1 bars (about 20 days), with 4h-spaced historical
    anchors. Similar recent range and consumed-directional-range samples are
    used if enough exist; otherwise all samples. The 18h budget is the smaller
    of historical 70th percentile excursion and residual rolling 24h range
    budget, with a short 4h expansion allowance. These are hypotheses to test.
    """
    def __init__(self,series,now):
        self.now=now; self.samples=[]; self.range_q75=None;self.daily={};self.recent=[]
        self.summary={};self.available=False
        r=complete(series[3],HOUR,now)[-500:]
        if not r or not 0<=now-r[-1].ts-HOUR<HOUR:return
        i=len(r)-1
        while i>0 and r[i].ts-r[i-1].ts==HOUR:i-=1
        r=r[i:]
        if len(r)<MIN_HISTORY:return
        # Rolling 24h ranges (6h-spaced) and fully closed UTC daily ranges.
        rolling=[_range(r[i-23:i+1],r[i].close) for i in range(23,len(r)) if r[i].ts//HOUR%6==5]
        daily=[_range(r[i:i+24],r[i].open) for i in range(len(r)-23) if r[i].ts%(24*HOUR)==0]
        if len(rolling)<MIN_SAMPLES or len(daily)<6:return
        self.range_q75=quantile(rolling,.75)
        self.daily={'n_days':len(daily),'median_pct':100*median(daily),'p75_pct':100*quantile(daily,.75),'rolling24_p75_pct':100*self.range_q75}
        # Include fully closed M5 bars in the current uncompleted hour, never
        # include the open H1 bar or an OHLC high/lower before an entry.
        cutoff=now-24*HOUR
        self.recent=[b for b in r if b.ts+HOUR>cutoff]
        self.recent += [b for b in complete(series[1],300000,now) if b.ts>=r[-1].ts+HOUR]
        for i in range(23,len(r)-24):
            if (r[i].ts//HOUR)%4!=3:continue
            ref=r[i].close;past=r[i-23:i+1];future=r[i+1:i+25]
            if ref<=0 or not contiguous(past+future,HOUR,48):continue
            vol=_range(past,ref)
            if vol<=0:continue
            row={'range':vol,'used':{},'mfe':{},'path':{}}
            for s in (1,-1):
                row['used'][s]=_used(past,ref,s)
                path=[(max(0.,s*((b.high if s==1 else b.low)-ref)/ref),max(0.,-s*((b.low if s==1 else b.high)-ref)/ref)) for b in future]
                row['path'][s]=path
                row['mfe'][s]={h:max(v[0] for v in path[:h]) for h in HORIZONS}
            self.samples.append(row)
        self.available=len(self.samples)>=MIN_SAMPLES

    def forecast(self,entry,side):
        if not self.available or not math.isfinite(entry) or entry<=0 or side not in (1,-1):return None
        used=_used(self.recent,entry,side)
        current=_range(self.recent,entry)
        key=(float(entry),int(side))
        if key in self.summary:return self.summary[key]
        progress=used/max(self.range_q75,1e-12)
        matched=[r for r in self.samples if .6<=r['range']/max(current,1e-12)<=1.7 and abs(r['used'][side]/max(self.range_q75,1e-12)-progress)<=.50]
        samples=matched if len(matched)>=MIN_SAMPLES else self.samples
        horizons={str(h):{'median_pct':100*median([r['mfe'][side][h] for r in samples]),'p70_pct':100*quantile([r['mfe'][side][h] for r in samples],.70)} for h in HORIZONS}
        remaining=max(0.,self.range_q75-used)
        budget=min(horizons['18']['p70_pct']/100,max(remaining,horizons['4']['p70_pct']/100))
        v=dict(policy=POLICY,asof_ts=self.now,samples=len(samples),sample_spacing_hours=4,conditional=len(matched)>=MIN_SAMPLES,side=side,daily=self.daily,horizons=horizons,used_pct=100*used,remaining_pct=100*remaining,cap_pct=100*budget)
        self.summary[key]=(v,samples)
        return self.summary[key]

    def report(self,price):
        return {k:(self.forecast(price,s) or (None,None))[0] for k,s in (('LONG',1),('SHORT',-1))} if self.available else {'status':'INSUFFICIENT_H1_HISTORY','samples':len(self.samples)}



def trigger_r(active):
    if not enabled():
        return 1.5
    v=active.get('v1712_adaptive_lock')
    if not isinstance(v,dict) or v.get('policy')!=POLICY:
        return 1.5
    r=v.get('activation_r')
    return float(r) if isinstance(r,(int,float)) and not isinstance(r,bool) and math.isfinite(r) and 1.<=r<=1.5 else 1.5


def _bars(rows,step,asof):
    by={}
    for x in rows or []:
        try:
            t=int(x['t'])*1000
            o,h,l,c=(float(x[k]) for k in ('o','h','l','c'))
            if t%step or t+step>asof or not all(math.isfinite(v) for v in (o,h,l,c)) or not 0<l<=min(o,c)<=max(o,c)<=h:
                continue
            b=SimpleNamespace(ts=t,open=o,high=h,low=l,close=c)
            old=by.get(t)
            if old is not None and old!=b:
                return []  # conflicting duplicate: do not lower protection threshold
            by[t]=b
        except (TypeError,ValueError,KeyError,OverflowError):
            continue
    return [by[t] for t in sorted(by)]


def initialize(active,item,known):
    """Freeze one threshold per OPEN position, based on the actual fill time.
    No lookahead, no recalculation on later profit/loss, and no retroactive SL.
    A migrated unlocked position may acquire the threshold on its next full M1.
    Existing protected positions and carried V1713/V1715 positions stay intact.
    """
    if (not enabled() or active.get('v1712_adaptive_lock') or not active.get('v171_runner')
            or active.get('phase')!='OPEN' or active.get('v171_locked') or active.get('be_armed')
            or active.get('v1713_policy') or active.get('v1715_policy')):
        return
    try:
        asof=int(active['opened_ts']);e=float(active['entry']);d=float(active['risk']);side=int(active['side'])
        if not (0<asof<known and side in (-1,1) and math.isfinite(e) and math.isfinite(d) and e>0 and d>0):return
        v=dict(policy=POLICY,asof_ts=asof,known_ts=known,activation_r=1.5,status='INSUFFICIENT_HISTORY')
        src=item.get('_potential_series') or {}
        h=_bars(src.get('Min60') or item.get('_trend_h1'),HOUR,asof)
        m5=_bars(src.get('Min5') or item.get('candles_5m'),300000,asof)
        # Ensure the partial H1 window used by the estimator has no missing M5s.
        boundary=(asof//HOUR)*HOUR
        expected=(asof-boundary)//300000
        partial=[b for b in m5 if b.ts>=boundary]
        if len(partial)!=expected or any(b.ts!=boundary+i*300000 for i,b in enumerate(partial)):
            active['v1712_adaptive_lock']=v
            return
        ctx=Potential(([],m5,[],h,[]),asof)
        estimate=ctx.forecast(e,side)
        if estimate is not None:
            f,_=estimate
            budget_r=f['cap_pct']/100*e/d
            if math.isfinite(budget_r) and budget_r>=0:
                v.update(activation_r=max(1.,min(1.5,budget_r)),status='READY',samples=f['samples'],conditional=f['conditional'],cap_pct=f['cap_pct'],budget_r=budget_r)
        active['v1712_adaptive_lock']=v
    except (TypeError,ValueError,KeyError,OverflowError,ZeroDivisionError,AttributeError):
        # Failure cannot arm a smaller stop trigger.
        active['v1712_adaptive_lock']={'policy':POLICY,'activation_r':1.5,'known_ts':known,'status':'INVALID_HISTORY'}
