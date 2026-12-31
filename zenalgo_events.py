"""PAPER evidence only. No eligibility or financial overrides."""
from collections import deque
from math import ceil
from zenalgo_config import SUITE_WAVE_EXTREME,CHANNEL_TILT,DELTA_LENGTH,SUITE_SERIES_LENGTH,READY_SCORE,DIRECTION_GAP
from zenalgo_delta import vector


def money_flow(bars,n=DELTA_LENGTH):
    """Classic MFI on closed M5. Undefined when neither side traded."""
    values=[];window=deque();prev=None
    last=None
    for b in bars:
        if last is not None and b.t!=last+300:
            window.clear()
            prev=None
            # Do not present a pre-gap observation as current.
            values=[[b.t+300,None]] if b.t<=last else []
        last=b.t
        typical=(b.h+b.l+b.c)/3
        if prev is not None:
            window.append(typical*b.v*((typical>prev)-(typical<prev)))
            if len(window)>n:window.popleft()
            if len(window)==n:
                total=sum(map(abs,window))
                values.append([b.t+300,100*sum(max(x,0) for x in window)/total if total else None])
        prev=typical
    return values


def residual(bars,g):
    hi=g['hi'];lo=g['lo'];s=g['side']
    later=[b for b in bars if b.t>=g['start']]
    if s>0:hi=min([hi]+[b.l for b in later])
    else:lo=max([lo]+[b.h for b in later])
    return dict(g,remaining_lo=lo,remaining_hi=hi,mitigation=1-max(0,hi-lo)/(g['hi']-g['lo']))


def oi_changes(history,at):
    by_time={}
    for r in history:
        time=r.get('exchange_time')
        if not time or not 0<time<=at or not (r.get('oi') or 0)>0:continue
        if max(r.get('quote_time') or 0,r.get('received') or 0)>at:continue
        if time in by_time and r['oi']!=by_time[time]['oi']:return {}
        by_time[time]=r
    rows=[by_time[t] for t in sorted(by_time)]
    if not rows:return {}
    cur=rows[-1];t=cur['exchange_time']
    if not 0<=at-t<=90:return {}
    result={}
    for seconds in (120,600,1800):
        prev=next((r for r in reversed(rows[:-1]) if t-r['exchange_time']>=seconds-10),None)
        if not prev or abs(t-prev['exchange_time']-seconds)>10:continue
        diff=cur['oi']-prev['oi']
        result[str(seconds)]=dict(change=diff,pct=100*diff/prev['oi'],elapsed=t-prev['exchange_time'])
    return result


def momentum(a,stamp,side,tilt,wave,cross,mars,rsi,mfi,old_mfi,window):
    """Parallel extreme origins prevent an older setup masking a newer one.
    Keep at most window+1 M5 observations. No authorization to trade.
    """
    if stamp<=a.get('last',-1):return
    if stamp-a.get('last',stamp)!=300 or tilt is None or abs(tilt)>CHANNEL_TILT or cross==-side:
        a.clear()
    paths=a.get('paths',[])
    a.clear()
    a['last']=stamp
    if tilt is None or abs(tilt)>CHANNEL_TILT:return
    paths=[p for p in paths if stamp-p['extreme']<=window*300 and
           not (mars==-side and 'mars' in p)]
    for p in paths:
        if cross==side:p.setdefault('cross',stamp)
        if 'cross' not in p:continue
        if mfi is not None and old_mfi is not None and (mfi-old_mfi)*side>0:
            p.setdefault('money',stamp)
        if 'money' in p and mars==side:p.setdefault('mars',stamp)
        if 'mars' in p and rsi==side:p.setdefault('timing',stamp)
    if wave*side<=-SUITE_WAVE_EXTREME:paths.append(dict(extreme=stamp))
    if paths:
        a['paths']=paths
        # Show the furthest completed stage. A second origin supporting the
        # same cross is not an independent timing signal.
        a.update(max(paths,key=lambda p:(len(p),-p.get('timing',stamp),p['extreme'])))


def squeeze_pair(curves):
    # Only compare paired decision observations, never interpolate a missing minute.
    from zenalgo_config import CYCLE_SECONDS
    a,b=curves['Basis Z'],curves['Delta Z']
    def diff(i):
        if min(len(a),len(b))<-i or a[i][0]!=b[i][0] or None in (a[i][1],b[i][1]):return
        return a[i][1]-b[i][1]
    cur=diff(-1);prev=diff(-2)
    cross=None
    if None not in (cur,prev) and 0<a[-1][0]-a[-2][0]<=CYCLE_SECONDS+30:
        cross=int(prev<=0<cur)-int(prev>=0>cur)
    return dict(spread=cur,cross=cross)


def journal(state,k,d,f,now):
    suite=d['suite'];mods=suite['modules'];bars=f['m5']
    from zenalgo_indicator_diagnostics import attach_five_sources
    attach_five_sources(d,state['measurements'][k],now,f)
    def metrics(name):return mods[name]['metrics']
    mfi=money_flow(bars)[-SUITE_SERIES_LENGTH:]
    suite['curves']['MFI']=mfi
    m=mfi[-1][1] if mfi else None
    prev=mfi[-2][1] if len(mfi)>1 else None
    metrics('Advanced RSI')['mfi']=m
    metrics('Advanced Open Interest')['horizons']=oi_changes(state['measurements'][k],now)
    wave=metrics('Waves')
    wave['mfi_change']=m-prev if m is not None and prev is not None else None
    # Append only values available at this decision. Never recreate earlier
    # Z-scores from a subsequently repaired historical minute.
    prior=state.get('rows',{}).get(k,{}).get('suite',{}).get('curves',{})
    stamp=ceil(now)
    for key,label in [('volume','Volume Z'),('delta','Delta Z'),('oi','Open interest Z'),
                      ('basis','Basis Z'),('stable','USDC Z')]:
        points=[x for x in prior.get(label,[]) if x[0]<stamp][-SUITE_SERIES_LENGTH+1:]
        value=metrics('Five Elements')['z'].get(key)
        suite['curves'][label]=points+[[stamp,value]]

    metrics('Squeeze')['z_pair']=squeeze_pair(suite['curves'])
    a=state.setdefault('momentum_events',{}).setdefault(k,{})
    stamp=bars[-1].t+300
    if stamp>now:return
    for side in (-1,1):
        for window in (1,2,3,5):
            seq=a.setdefault(f'{side}/{window}',{})
            momentum(seq,stamp,side,d['engine']['tilt'] if suite['channel'] else None,
                     wave['wave'],wave['cross'],metrics('Mars')['cross'],mods['Advanced RSI']['side'],m,prev,window)
    wave['sequence']=a
    for s in (-1,1):
        side=d['engine']['sides'][str(s)]
        missing=side['checks']['Momentum Scalp'][0]['missing']
        for window in (1,2,3,5):
            seq=a[f'{s}/{window}']
            seq['pending']=[i for i in missing if i not in ('cross','extreme')]
            seq['after_timing']=after_timing(seq,window,f['m1'][-1].t+60,missing)
            seq['sequence_ready']=any(not r['pending'] for r in seq['after_timing'])
            seq['common']=side['score']>=READY_SCORE and side['score']-d['engine']['sides'][str(-s)]['score']>=DIRECTION_GAP
    # Define a sweep against a level already present before this minute.
    old=state.get('rows',{}).get(k,{})
    b=f['m1'][-1];anchor=old.get('engine',{}).get('anchors',{}).get('D')
    if anchor and 0<=b.t-state.get('updated',0)<=300 and b.t//86400==state['updated']//86400:
        metrics('Bender')['vwap_sweep_research']=1 if b.l<anchor<=min(b.o,b.c) else -1 if b.h>anchor>=max(b.o,b.c) else 0
    events=[]
    for i in range(max(10,len(bars)-36),len(bars)-1):
        label=vector(bars[i-10:i+1])
        if label=='NEUTRAL':continue
        v=bars[i];s=1 if label.endswith('UP') else -1
        entry=min(v.o,v.c);top=max(v.o,v.c);away=False;tests=0
        for r in bars[i+1:]:
            if (r.c-entry if s>0 else top-r.c)<0:break
            if away and r.l<=top and r.h>=entry:tests+=1;away=False
            if (r.l>top if s>0 else r.h<entry):away=True
        else:
            events.append(dict(at=v.t+300,lo=entry,hi=top,kind=label,tests=tests))
    metrics('Avenger')['vectors']=events[-6:]


def after_timing(seq,window,close,missing):
    """Each completed M5 path can be checked only against a later M1 close.
    The window starts at the extreme. Never roll the deadline at a new poll.
    """
    stamp=seq.get('last')
    if stamp is None or stamp!=close//300*300:return []
    rows={}
    for p in seq.get('paths',[seq]):
        times=[p.get(i) for i in ('extreme','cross','money','mars','timing')]
        if any(type(t)!=int or t%300 for t in times):continue
        origin,cross,flow,mars,timing=times
        if not origin<cross<=flow<=mars<=timing<=stamp<origin+300*(window+1):continue
        if close<=timing:continue
        # A newer valid origin for the same timing is not a second signal.
        pending=[m for m in missing if m not in ('cross','extreme')]
        rows[timing]=dict(timing=timing,close=close,pending=pending,reacted='reverse' not in pending,
                          native=not missing)
    return list(rows.values())
