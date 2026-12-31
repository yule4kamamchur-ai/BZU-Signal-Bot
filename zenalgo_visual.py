"""Closed-bar projections for the chart. No changes to signal inputs or positions."""
from statistics import mean,pstdev
import zenalgo_config as C
from zenalgo_channel import swings
from zenalgo_delta import split
from zenalgo_profile import utc
from zenalgo_frames import composite
from zenalgo_suite import rsi,ema
from zenalgo_fvg import active_gaps

def envelope(bars,ch):
    if not ch:return None
    start=ch['a'][0];last=len(bars)-1
    fit=bars[start:-2]
    if not fit:return None
    # Extrema of exactly the detrended sample used by Profile, projected to
    # the last closed M15. Neither test bar contributes to width or slope.
    def at_end(i,p):return p+(last-i)*ch['slope']
    upper=max(at_end(i,b.h) for i,b in enumerate(fit,start))
    lower=min(at_end(i,b.l) for i,b in enumerate(fit,start))
    return dict(upper=upper,lower=lower,start=bars[start].t,end=bars[-1].t,
                fit_end=fit[-1].t,known=fit[-1].t+900,second=bars[ch['b'][0]].t,
                step=900,asof=bars[-1].t+900)

def divergences(bars,vals):
    pivots=swings(bars);result=[]
    for kind,side in [('L',1),('H',-1)]:
        pts=[(i,v) for i,v,k in pivots if k.endswith(kind)]
        for (i,a),(j,b) in zip(pts,pts[1:]):
            move=side*(b-a);osc=side*(vals[j]-vals[i])
            if move*osc>=0:continue
            result.append([bars[i].t,a,bars[j].t,b,bars[j+C.PIVOT].t+300,side,move>0])
    return sorted(result,key=lambda x:x[4])[-5:]

def curves(h,f):
    # Rebuild only today's six-anchor series, since Q/S/Y caches are dated.
    out=[];day=f['now']//86400
    # Cache only the terms used by the chart. Preserve sum order and
    # recompute anchors on every scan, including after a candle correction.
    volume=[b.v for b in h]
    turnover=[(b.h+b.l+b.c)/3*b.v for b in h]
    for i in range(max(C.AVG,len(h)-72),len(h)+1):
        seq=h[:i];bar=seq[-1];t=bar.t+3600
        a={}; stamp=utc(bar)
        for k,n in [('D',stamp.hour+1),('W',stamp.weekday()*24+stamp.hour+1),('M',(stamp.day-1)*24+stamp.hour+1)]:
            start=max(0,i-n)
            v=sum(volume[start:i])
            if v:a[k]=sum(turnover[start:i])/v
        avg=mean(b.c for b in seq[-C.AVG:])
        row=[t,*[a.get(k) for k in 'DWM'],avg,None,None]
        if len(a)==3 and t//86400==day:
            anchors,v=composite(seq,dict(f,now=t),{'anchors':a})
            row[-2:]=v,pstdev(anchors.values())
        out.append(row)
    return out

def projection(d,f,prior):
    if not d.get('suite'):return
    s=d['suite'];m=s['modules'];bars=f['m5'];h=f['h1'];t=f['now']
    history=prior.get('suite',{}).get('visual',{}).get('samples',[])
    sample=[t,d['engine']['long'],d['engine']['short']]
    for name in ('Coin X','Dominator','Crypto Trend','Platinum','Zen','MoniThor','Seasonality Match'):
        mod=m[name];v=mod['metrics'];r=v.get('research_v2',{})
        value={'Coin X':v.get('relative_pct'),'Dominator':r.get('percentile'),
               'Crypto Trend':v.get('breadth'),'Platinum':r.get('score'),'Zen':r.get('distance_atr'),
               'MoniThor':r.get('oi_z'),'Seasonality Match':v.get('mean_pct')}[name]
        sample.append(value if mod['available'] else None)
    sample.extend([s['tape'].get('delta'),s['tape'].get('spot_delta'),s['tape'].get('volume')])
    rs=rsi([b.c for b in bars],C.SUITE_RSI_LENGTH);sm=ema(rs,C.SUITE_RSI_SMOOTH)
    # No oscillator point before the corresponding candle has closed.
    ds=[a-z for a,z,_ in map(split,bars)]
    length=C.SUITE_SERIES_LENGTH
    s['curves']['M5 volume']=[[b.t+300,b.v] for b in bars[-length:]]
    s['curves']['M5 proxy']=[[b.t+300,v] for b,v in zip(bars[-length:],ds[-length:])]
    s['curves']['M1 proxy14']=[[f['m1'][i].t+60,sum(a-z for a,z,_ in map(split,f['m1'][i-C.DELTA_LENGTH+1:i+1]))]
                            for i in range(max(C.DELTA_LENGTH-1,len(f['m1'])-180),len(f['m1']))]
    # Waves values are exported over a trailing window. Re-index only pivots in it.
    wave=s['curves']['Waves']
    divs={'Advanced RSI':divergences(bars,rs),'Mars':divergences(bars,sm),
          'Waves':divergences(bars[-len(wave):],[v for _,v in wave])}
    blocks=[dict(b,start=b['start']+600) for b in s['blocks']]
    from zenalgo_events import residual
    gaps=[residual(seq,dict(lo=lo,hi=hi,side=side,start=at+step)) for seq,step in ((f['m15'],900),(h,3600))
          for lo,hi,side,at in active_gaps(seq)]
    # Timeframe-specific tails repair gaps in older static Pages market files.
    tail={k:[[b.t,b.o,b.h,b.l,b.c] for b in seq[-n:]] for k,seq,n in
          [('M1',f['m1'],200),('M5',bars,96),('M15',f['m15'],96),('H4',f['h4'],60)]}
    s['visual']=dict(channel=envelope(f['m15'],s['channel']),anchors=curves(h,f),
                     samples=[x for x in history if x[0]<t][-119:]+[sample],
                     divergences=divs,blocks=blocks,gaps=gaps,tail=tail)
