"""Time-aligned observations. HA is isolated from prices used for PAPER fills."""
from zenalgo_delta import Bar,split
from zenalgo_frames import roll
import zenalgo_config as C
from statistics import mean,pstdev
import math

def heikin(rows):
    out=[]
    for b in rows:
        c=(b.o+b.h+b.l+b.c)/4
        o=(out[-1].o+out[-1].c)/2 if out else (b.o+b.c)/2
        out.append(Bar(b.t,o,max(o,b.h,c),min(o,b.l,c),c,b.v))
    return out

def intervals(m,h):
    d=roll(h,86400,3600)
    return dict(M1=m,M3=roll(m,180),M5=roll(m,300),M15=roll(m,900),M30=roll(m,1800),
                H1=h,H4=roll(h,14400,3600),D1=d,W1=roll(d,604800,86400,offset=-259200))

def by_frame(m,h,now):
    out={}
    for key,seq in intervals(m,h).items():
        step=int(key[1:])*dict(M=60,H=3600,D=86400,W=604800)[key[0]]
        closed=[b for b in seq if b.t+step<=now]
        if not closed:continue
        b=closed[-1];tail=closed[-C.DELTA_LENGTH:]
        valid=now-b.t-step<step and all(y.t-x.t==step for x,y in zip(tail,tail[1:]))
        def side(x):return int(x.c>x.o)-int(x.c<x.o)
        out[key]=dict(asof=b.t+step,valid=valid,bars=len(closed),ohlc=side(b),ha=side(heikin(closed)[-1]),
                      proxy_delta=sum(a-z for a,z,_ in map(split,tail)) if valid and len(tail)==C.DELTA_LENGTH else None)
    return out

def observed_flow(deals,bar,contract):
    # Never infer missing aggressor trades from price movement.
    unique={}
    for x in deals:
        try:
            t,side,qty,ident=int(x["t"]),int(x["T"]),float(x["v"])*contract,str(x["i"]) if x.get("i") is not None else ""
            if not (bar.t*1000<=t<(bar.t+60)*1000 and ident and side in (1,2)
                    and math.isfinite(qty) and qty>0):continue
            if ident in unique and unique[ident]!=(side,qty,t,x.get('p')):return None
            unique[ident]=(side,qty,t,x.get('p'))
        except (TypeError,KeyError,ValueError,OverflowError):continue
    buy=sum(q for s,q,_,_ in unique.values() if s==1)
    sell=sum(q for s,q,_,_ in unique.values() if s==2)
    coverage=(buy+sell)/bar.v if bar.v else 0
    valid=len(unique)>=C.TAPE_MIN_TRADES and C.TAPE_COVERAGE<=coverage<=1/C.TAPE_COVERAGE
    return dict(at=bar.t+60,trades=len(unique),buy=buy,sell=sell,coverage=coverage,
                delta=buy-sell if valid else None,valid=valid)

def reconcile(rest, ws, bar, contract):
    """Compare two independent views of a minute, never sum overlapping prints."""
    if rest is None or (ws and ws.get('conflict')):
        return dict(at=bar.t+60,valid=False,delta=None,reason='CONFLICT_ID',via='REST' if rest is None else 'WS')
    options=[dict(rest,via='REST')]
    if ws and bar.v>0:
        try:
            buy,sell,n=ws['buy']*contract,ws['sell']*contract,ws['n']
            coverage=(buy+sell)/bar.v
            if (type(n) is int and n>0 and min(buy,sell)>=0 and
                all(math.isfinite(x) for x in (buy,sell,coverage))):
                valid=n>=C.TAPE_MIN_TRADES and C.TAPE_COVERAGE<=coverage<=1/C.TAPE_COVERAGE
                options.append(dict(at=bar.t+60,trades=n,buy=buy,sell=sell,coverage=coverage,
                    delta=buy-sell if valid else None,valid=valid,via='WS'))
        except (KeyError,ValueError,TypeError,OverflowError):
            pass
    best=max(options,key=lambda x:(x['valid'],-abs(1-x['coverage']),x['trades']))
    # A total-volume match cannot certify incompatible aggressor splits.
    if len(options)==2 and all(math.isclose(x['buy']+x['sell'],bar.v,rel_tol=1e-10) for x in options):
        if not math.isclose(options[0]['buy'],options[1]['buy'],rel_tol=1e-10,abs_tol=1e-10*bar.v):
            best['disputed']=True
    reason=None
    if all(x['valid'] for x in options) and len(options)==2 and options[0]['delta']*options[1]['delta']<0:
        reason='SOURCE_DISAGREEMENT'
    elif best.get('disputed') and best['valid']:
        reason='SOURCE_DISAGREEMENT'
    elif not best['valid']:
        reason='LOW_COUNT' if best['trades']<C.TAPE_MIN_TRADES else 'COVERAGE'
    elif abs(best['delta'])<=abs(bar.v-best['buy']-best['sell'])+1e-10*bar.v:
        reason='AMBIGUOUS'
    if reason:best.update(valid=False,delta=None)
    return dict(best,reason=reason)


def enrich(state,k,d,f,h,q,feed):
    if not d.get("suite"):return
    suite=d["suite"];modules=suite["modules"];e=d["engine"];m=f['m1']
    suite["mtf"]=by_frame(m,h,feed.now)
    history=state.setdefault("measurements",{}).setdefault(k,[])
    raw=feed.cache.get('https://api.mexc.com/api/v1/contract/deals/'+k+'?limit=1000',[])
    if (not raw and C.USE_TAPE and not feed.limited and
            (not history or history[-1]['at']!=m[-1].t+60) and
            not any('/deals/' in u and k in u for u in feed.cache)):
        try:raw=feed.get("deals/"+k,limit=1000)
        except (OSError,KeyError,TypeError,ValueError):
            feed.fallback.append(k+":tape")
    hist={x['at']:x for x in history}
    flow={}
    for b in m[-3:]:
        ws=next((w for w in state.get('watch',{}).get('tape',[])
                 if w['src']=='perp' and w['at']==b.t and w['k']==k),None)
        rec=reconcile(observed_flow(raw or [],b,q["contract"]),ws,b,q['contract'])
        old=hist.get(rec['at'],{})
        if old.get('reason') in ('CONFLICT_ID','SOURCE_DISAGREEMENT'):continue
        if (bar_exact:=old.get('ohlcv')==[b.o,b.h,b.l,b.c,b.v]) and b.v>0 and all(
                math.isclose(x.get('buy',0)+x.get('sell',0),b.v,rel_tol=1e-10) for x in (old,rec)):
            if abs(old['buy']-rec['buy'])>1e-10*b.v:old['disputed']=True
        if rec.get('disputed'):old['disputed']=True
        if old.get('disputed') and (rec['valid'] or old.get('valid')) and rec.get('reason')!='CONFLICT_ID':
            rec.update(valid=False,delta=None,reason='SOURCE_DISAGREEMENT')
        if old.get('valid') and rec['valid'] and old.get('delta')*rec['delta']<0:
            rec.update(reason='SOURCE_DISAGREEMENT',valid=False,delta=None)
        if old.get('valid') and bar_exact and (
                rec['reason'] in ('LOW_COUNT','COVERAGE') or
                rec['valid'] and abs(1-old['coverage'])<abs(1-rec['coverage'])):continue
        for field in ('trades','buy','sell','coverage'):
            old.pop(field,None)
        old.update(rec,ohlcv=[b.o,b.h,b.l,b.c,b.v])
        hist[rec['at']]=old
    current=hist.setdefault(m[-1].t+60,dict(at=m[-1].t+60,valid=False,delta=None))
    current.update(oi=q["oi"],quote_time=feed.now,exchange_time=q.get("asof"),received=q.get('received'),bid=q["bid"],ask=q["ask"],spread=q["ask"]-q["bid"],
                   funding=q.get("funding_rate"),basis=e["flow"]["basis"],volume=m[-1].v,
                   proxy=e['flow']['delta'],stable=e['stable'])
    history[:]=[hist[t] for t in sorted(hist)[-C.OBSERVATIONS:]]
    prev=total=None;curves=[];run=0
    for r in history:
        if r.get('disputed') and r.get('valid'):
            r.update(valid=False,delta=None,reason='SOURCE_DISAGREEMENT')
        if not r['valid']:
            total=None;run=0;curves=[];continue
        if prev!=r['at']-60 or total is None:total=0.;run=0;curves=[]
        total+=r['delta'];prev=r['at'];run+=1;curves.append([prev,total])
    flow=dict(current,cvd=total,minutes=run,source='DEALS' if current['valid'] else 'OHLCV_PROXY')
    spot=next((i for i in state.get('watch',{}).get('tape',[]) if i['k']==k and
               i['src']=='spot' and i['at']==m[-1].t),None)
    cash=f.get('spot',{}).get(m[-1].t)
    if spot and not spot.get('conflict') and cash and cash.v:
        ratio=(spot['buy']+spot['sell'])/cash.v
        flow["spot_coverage"]=ratio
        if spot['n']>=C.TAPE_MIN_TRADES and C.TAPE_COVERAGE<=ratio<=1/C.TAPE_COVERAGE:
            flow["spot_delta"]=spot['buy']-spot['sell']
            flow["spot_ratio_actual"]=flow["spot_delta"]/(spot['buy']+spot['sell'])
            current.update(spot_ratio_actual=flow["spot_ratio_actual"],spot_delta=flow["spot_delta"])
    suite["tape"]=flow
    suite["curves"]["CVD"]=curves
    modules["Delta"]["metrics"].update(aggressor=current.get('delta'),cvd=total,coverage=current.get("coverage"))
    modules["Advanced Open Interest"]["metrics"]["history_samples"]=sum('oi' in i for i in history)
    # Never substitute the proxy into an actual-flow z-score.
    zs={}
    for field in ('delta','volume','oi','basis','stable'):
        sample=[r[field] for r in history[:-1] if r.get(field) is not None][-C.BASIS_WINDOW:]
        v=current.get(field)
        sd=pstdev(sample) if len(sample)>=C.MIN_BASIS_SAMPLES else None
        zs[field]=(v-mean(sample))/sd if sd and v is not None else None
    modules["Five Elements"]["metrics"]["z"]=zs
    # The collection clock can lag the scheduled candle cutoff by several seconds.
    # Never plot a new observation at an earlier close in historical charts.
    def available(x):
        return math.ceil(max(x['quote_time'],x.get('exchange_time') or 0,x.get('received') or 0))
    suite['curves']['OI']=[[available(x),x['oi']] for x in history if 'oi' in x and available(x)<=feed.now]
    suite['curves']['Basis']=[[x['at'],100*x['basis']] for x in history if x.get("basis") is not None]
    current['z']=e['flow']['z']
    suite['curves']['Squeeze']=[[x['at'],x['z']] for x in history if x.get('z') is not None]
    for name,mod in modules.items():
        mod['asof']=feed.now
        mod['quality']='MISSING' if not mod['available'] else 'PARTIAL' if mod['partial'] else 'ADAPTED'
    modules["Avenger"]["metrics"].update(avg=d["trend"]["avg"],poc=f["profile"]["POC"])
    modules["Haze"]["metrics"]["strong"]=bool(modules["Haze"]["side"] and
        all((d["price"]-x)*modules["Haze"]["side"]>0 for x in modules["Haze"]["metrics"]["cloud"]))
    modules['Zen']['metrics'].update(gravity=e['vein'],anchor=e['anchors']['D'],orbit=e['ranger'])

    from zenalgo_math import extended
    extended(d,f,history,flow)

def load_watch(root,state):
    import json
    path=root/'.watch'
    old=state.pop('watch',None)
    # Retain timestamps across runner changes, never proposals, ticks or trades.
    last=state.get('observer_resume',{})
    if isinstance(old,dict) and isinstance(old.get('stats'),dict):
        last=old['stats'].get('lastVerified') or last
    state['observer_resume']={k:r for k,r in last.items() if
        isinstance(r,dict) and k in state.get('positions',{}) and
        state['positions'][k]['opened']==r.get('opened') and
        type(r.get('at'))==int and 0<r['at']<=state['updated']*1000}
    if not path.exists():return
    try:
        data=json.loads(path.read_text())
        if data.get('parent')==state["updated"] and isinstance(data.get("tape"),list):
            state['watch']=data
    except (ValueError,TypeError,OSError,AttributeError):pass
