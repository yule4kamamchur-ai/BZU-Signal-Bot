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

def trade_integer(value):
    if type(value) is int:return value
    if isinstance(value,str) and value.isascii() and value.isdecimal():return int(value)
    raise ValueError('invalid integer in trade')


def unique_prints(deals,bar,contract,seconds):
    # Never infer missing aggressor trades from price movement.
    unique={}
    for x in deals:
        try:
            if type(x["i"]) not in (int,str) or isinstance(x["v"],bool):continue
            t,side=trade_integer(x["t"]),trade_integer(x["T"])
            qty,ident=float(x["v"])*contract,str(x["i"]).strip()
            if not (bar.t*1000<=t<(bar.t+seconds)*1000 and ident and side in (1,2)
                    and math.isfinite(qty) and qty>0):continue
            if ident in unique and unique[ident]!=(side,qty,t,x.get('p')):return None
            unique[ident]=(side,qty,t,x.get('p'))
        except (TypeError,KeyError,ValueError,OverflowError):continue
    return unique


def observed_flow(deals,bar,contract):
    unique=unique_prints(deals,bar,contract,60)
    if unique is None:return None
    buy=sum(q for s,q,_,_ in unique.values() if s==1)
    sell=sum(q for s,q,_,_ in unique.values() if s==2)
    coverage=(buy+sell)/bar.v if bar.v else 0
    valid=len(unique)>=C.TAPE_MIN_TRADES and C.TAPE_COVERAGE<=coverage<=1/C.TAPE_COVERAGE
    return dict(at=bar.t+60,trades=len(unique),buy=buy,sell=sell,coverage=coverage,
                delta=buy-sell if valid else None,valid=valid)

def reconcile(rest, ws, bar, contract, rolling=None):
    """Compare independent views of a minute, never sum overlapping prints."""
    if rest is None or any(x and x.get('conflict') for x in (ws,rolling)):
        return dict(at=bar.t+60,valid=False,delta=None,reason='CONFLICT_ID',via='REST' if rest is None else 'WS')
    options=[dict(rest,via='REST')]
    for source,ws in [('cycle',ws),('continuous',rolling)]:
        if not ws or bar.v<=0:continue
        try:
            if not all(type(ws[k]) in (int,float) for k in ('buy','sell')):continue
            buy,sell,n=ws['buy']*contract,ws['sell']*contract,ws['n']
            coverage=(buy+sell)/bar.v
            if (type(n) is int and n>0 and min(buy,sell)>=0 and
                all(math.isfinite(x) for x in (buy,sell,coverage))):
                valid=n>=C.TAPE_MIN_TRADES and C.TAPE_COVERAGE<=coverage<=1/C.TAPE_COVERAGE
                options.append(dict(at=bar.t+60,trades=n,buy=buy,sell=sell,coverage=coverage,
                    delta=buy-sell if valid else None,valid=valid,via='WS',stream=source,flow_received_ms=ws.get("lastReceived")))
        except (KeyError,ValueError,TypeError,OverflowError):
            pass
    best=max(options,key=lambda x:(x['valid'],-abs(1-x['coverage']),x['trades']))
    # A total-volume match cannot certify incompatible aggressor splits.
    complete=[x for x in options if math.isclose(x['buy']+x['sell'],bar.v,rel_tol=1e-10)]
    if complete and any(abs(x['buy']-complete[0]['buy'])>1e-10*bar.v for x in complete):
        best['disputed']=True
    reason=None
    signs={x['delta']>0 for x in options if x['valid'] and x['delta']}
    if len(signs)>1:
        reason='SOURCE_DISAGREEMENT'
    elif best.get('disputed') and best['valid']:
        reason='SOURCE_DISAGREEMENT'
    elif not best['valid']:
        reason='LOW_COUNT' if best['trades']<C.TAPE_MIN_TRADES else 'COVERAGE'
    elif abs(best['delta'])<=abs(bar.v-best['buy']-best['sell'])+1e-10*bar.v:
        reason='AMBIGUOUS'
    if reason:best.update(valid=False,delta=None)
    return dict(best,reason=reason)


def read_tape(root,now):
    import json
    try:
        path=root/'.tape'
        if path.stat().st_size>100000:return {}
        data=json.loads(path.read_text())
        if not 0<=now*1000-data['now']<=5000:return {}
        result={}
        for row in data['rows']:
            key=(row['k'],row['at'])
            if key in result or key[0] not in C.SYMBOLS or type(key[1])!=int or key[1]%60:return {}
            if (key[1]+60)*1000<=data['now']:result[key]=row
        return result
    except (KeyError,TypeError,ValueError,OSError):return {}


def recheck_volume(old,bar,contract,now):
    """One scheduled M1 refresh. No request, scaling, pooling or backdated vote."""
    if not (old.get('reason') in ('LOW_COUNT','COVERAGE') and not old.get('disputed')
            and old.get('via') in ('REST','WS') and old.get('contract_size')==contract
            and 0<now-old.get('checked_volume_at',now)<=C.CYCLE_SECONDS+15
            and old.get('flow_received_ms') and old['flow_received_ms']<=now*1000
            and old['ohlcv'][:4]==[bar.o,bar.h,bar.l,bar.c] and old['ohlcv'][4]!=bar.v
            and bar.v>0 and old['trades']>0 and min(old['buy'],old['sell'])>=0
            and math.isclose(old['buy']+old['sell'],bar.v,rel_tol=1e-10)):
        return
    r={k:old[k] for k in ('at','trades','buy','sell','flow_received_ms')}
    r['coverage']=(r['buy']+r['sell'])/bar.v
    r['valid']=r['trades']>=C.TAPE_MIN_TRADES and C.TAPE_COVERAGE<=r['coverage']<=1/C.TAPE_COVERAGE
    r['delta']=r['buy']-r['sell'] if r['valid'] else None
    checked=reconcile(r,None,bar,contract)
    checked.update(via=old['via'],stream=old.get('stream'),recovered_at=now)
    return checked


def update_history(hist,m,raw,ws_rows,k,contract,now,rolling=None,rest_ms=None,observed_ms=None):
    # A REST page may span many quiet minutes. Bucket it once. Never apply
    # an overlapping WS total as extra volume or infer missing aggressors.
    from zenalgo_flow_clock import enabled,retain
    record_economic=enabled()
    pages={};seen={};disputed=set()
    window=m[-C.DELTA_LENGTH:]
    if not window:return []
    for trade in raw or ():
        try:minute=trade_integer(trade['t'])//60000*60
        except (TypeError,KeyError,OverflowError,ValueError):continue
        if not window[0].t<=minute<=m[-1].t:continue
        ident=trade.get('i')
        if type(ident) in (int,str) and str(ident).strip():
            other=seen.setdefault(str(ident).strip(),minute)
            if other!=minute:disputed.update((other,minute))
        pages.setdefault(minute,[]).append(trade)
    restored=[]
    for b in window:
        old=hist.get(b.t+60,{})
        # Snapshot primary source before the native clock/provenance is revised.
        prior=dict(old) if record_economic else None
        if b.t+60>now:continue
        previous=old.get('valid')
        older=b.t<m[-1].t-120
        extra=(rolling or {}).get((k,b.t))
        ws=next((w for w in ws_rows
                 if w['src']=='perp' and w['at']==b.t and w['k']==k),None)
        if older and not ws and not extra and not pages.get(b.t) and (not old or old.get('ohlcv')==[b.o,b.h,b.l,b.c,b.v]):continue
        rest=None if b.t in disputed else observed_flow(pages.get(b.t,()),b,contract)
        if rest and rest['trades']:rest['flow_received_ms']=rest_ms
        rec=reconcile(rest,ws,b,contract,extra)
        if old.get('reason') in ('CONFLICT_ID','SOURCE_DISAGREEMENT'):continue
        if not rec.get('trades') and rec.get('reason')=='LOW_COUNT' and not (ws or extra or pages.get(b.t)):
            rec=recheck_volume(old,b,contract,now) or rec
        if (bar_exact:=old.get('ohlcv')==[b.o,b.h,b.l,b.c,b.v]) and b.v>0 and all(
                math.isclose(x.get('buy',0)+x.get('sell',0),b.v,rel_tol=1e-10) for x in (old,rec)):
            if abs(old['buy']-rec['buy'])>1e-10*b.v:old['disputed']=True
        if rec.get('disputed'):old['disputed']=True
        if old.get('disputed') and rec.get('reason')!='CONFLICT_ID':
            rec.update(valid=False,delta=None,reason='SOURCE_DISAGREEMENT')
        if old.get('valid') and rec['valid'] and old.get('delta')*rec['delta']<0:
            rec.update(reason='SOURCE_DISAGREEMENT',valid=False,delta=None)
        # A shorter rolling page must not erase a complete thin receipt.
        if (bar_exact and old.get('reason')=='LOW_COUNT' and not old.get('disputed')
                and rec.get('reason') in ('LOW_COUNT','COVERAGE') and
                abs(1-old.get('coverage',0))<abs(1-rec.get('coverage',0))):continue
        if older and not rec['valid'] and rec.get('reason') not in ('CONFLICT_ID','SOURCE_DISAGREEMENT','AMBIGUOUS'):
            # Backfill a complete thin receipt for aggregate analysis only.
            exact_thin=(rec['reason']=='LOW_COUNT' and rec.get('trades',0)>0 and
                        not rec.get('disputed') and math.isclose(rec['coverage'],1,rel_tol=1e-10))
            if (bar_exact or not old) and not (exact_thin and not previous):continue
        if old.get('valid') and bar_exact and (
                rec['reason'] in ('LOW_COUNT','COVERAGE') or
                rec['valid'] and abs(1-old['coverage'])<abs(1-rec['coverage'])):continue
        if (bar_exact and old.get('via')==rec.get('via') and old.get('stream')==rec.get('stream')
                and old.get('flow_received_ms') and all(old.get(k)==rec.get(k) for k in
                ('trades','buy','sell','reason','valid'))):
            rec['flow_received_ms']=old['flow_received_ms']
        # Record availability of the combined measurement, not only the last trade.
        # Older ledger rows acquire no invented first-seen time at migration.
        observed=max(now*1000,observed_ms or 0,rec.get('flow_received_ms') or 0)
        changed=not bar_exact or any(old.get(key)!=rec.get(key) for key in
                    ('trades','buy','sell','valid','reason','via','stream','delta'))
        if b.t+60 not in hist:old['first_observed_ms']=observed
        if changed or 'known_ms' not in old:
            if old.get('known_ms') is not None:
                old['revised_ms']=observed
            old['known_ms']=observed
            if rec['valid'] and 'first_observed_ms' in old:
                old.setdefault('first_verified_ms',observed)
        for field in ('trades','buy','sell','coverage','stream','flow_received_ms'):
            old.pop(field,None)
        if rec.get('trades') and rec.get('reason') in ('LOW_COUNT','COVERAGE') and old.get('ohlcv')!=[b.o,b.h,b.l,b.c,b.v]:
            old['checked_volume_at']=now
            old['contract_size']=contract
        old.update(rec,ohlcv=[b.o,b.h,b.l,b.c,b.v])
        if record_economic:
            proof=retain(prior,old)
            if proof is None:old.pop('economic_receipt',None)
            else:old['economic_receipt']=proof
        if older and rec['valid'] and not previous and b.t+60<=now:
            old['recovered_at']=now
            restored.append(rec['at'])
        hist[rec['at']]=old
    return restored


def enrich(state,k,d,f,h,q,feed):
    if not d.get("suite"):return
    suite=d["suite"];modules=suite["modules"];e=d["engine"];m=f['m1']
    suite["mtf"]=by_frame(m,h,feed.now)
    history=state.setdefault("measurements",{}).setdefault(k,[])
    url='https://api.mexc.com/api/v1/contract/deals/'+k+'?limit=1000'
    raw=feed.cache.get(url,[])
    if (not raw and C.USE_TAPE and not feed.limited and
            (not history or history[-1]['at']!=m[-1].t+60) and
            not any('/deals/' in u and k in u for u in feed.cache)):
        try:raw=feed.get("deals/"+k,limit=1000)
        except (OSError,KeyError,TypeError,ValueError):
            feed.fallback.append(k+":tape")
    # A scan spans several seconds. Re-read the local aggregate once per
    # symbol, preserving any conflict seen before a reconnect or rotation.
    rolling=getattr(feed,'rolling',None)
    if getattr(feed,'tape_root',None) is not None:
        import time
        latest=read_tape(feed.tape_root,time.time())
        rolling=dict(rolling or {})
        for key,row in latest.items():
            if key[0]!=k:continue
            prev=rolling.get(key)
            if prev and prev.get('conflict'):continue
            if prev and not row.get('conflict'):
                if row.get('n',0)<prev.get('n',0):continue
                if row.get('n')==prev.get('n') and any(row.get(i)!=prev.get(i) for i in ('buy','sell')):
                    row=dict(row,conflict=True)
            rolling[key]=row
    hist={x['at']:x for x in history}
    import time
    stamp=time.time_ns()//1000000 if getattr(feed,'tape_root',None) is not None else feed.now*1000
    restored=update_history(hist,m,raw,state.get('watch',{}).get('tape',[]),k,q['contract'],feed.now,rolling,
                            getattr(feed,'receipts_ms',{}).get(url),stamp)
    current=hist.setdefault(m[-1].t+60,dict(at=m[-1].t+60,valid=False,delta=None))
    current.update(oi=q["oi"],quote_time=feed.now,exchange_time=q.get("asof"),received=q.get('received'),bid=q["bid"],ask=q["ask"],spread=q["ask"]-q["bid"],
                   funding=q.get("funding_rate"),basis=e["flow"]["basis"],volume=m[-1].v,
                   proxy=e['flow']['delta'],stable=e['stable'])
    from zenalgo_market_receipts import (oi_enabled,exact_oi_interval,spot_enabled,
                                          clear_current_spot,verified_spot)
    exact_oi=oi_enabled(); revalidate_spot=spot_enabled()
    if exact_oi:
        current['ticker_price']=q['price']
    else:
        # Prevent a same-minute repeat while OFF from carrying an older
        # opt-in price beside newly overwritten ticker clocks.
        current.pop('ticker_price',None)
    if revalidate_spot:clear_current_spot(current)
    else:
        for field in ('spot_receipt','spot_buy','spot_sell','spot_coverage'):
            current.pop(field,None) # additive metadata only; legacy ratio/delta untouched
    history[:]=[hist[t] for t in sorted(hist)[-C.OBSERVATIONS:]]
    if exact_oi:
        suite['oi_trade_alignment']=exact_oi_interval(history,m,raw,q['contract'],
                            getattr(feed,'receipts_ms',{}).get(url),stamp)
    from zenalgo_oi_receipt_history import attach as attach_oi_receipts
    attach_oi_receipts(state,k,suite,m,history,q,feed,stamp)
    prev=total=None;curves=[];run=0
    for r in history:
        if r.get('disputed') and r.get('valid'):
            r.update(valid=False,delta=None,reason='SOURCE_DISAGREEMENT')
        if not r['valid']:
            total=None;run=0;curves=[];continue
        if prev!=r['at']-60 or total is None:total=0.;run=0;curves=[]
        total+=r['delta'];prev=r['at'];run+=1;curves.append([prev,total])
    flow=dict(current,recovered=restored,cvd=total,minutes=run,source='DEALS' if current['valid'] else 'OHLCV_PROXY')
    if revalidate_spot:
        matched=[i for i in state.get('watch',{}).get('tape',[]) if isinstance(i,dict) and
                 i.get('k')==k and i.get('src')=='spot' and i.get('at')==m[-1].t]
        spot=matched[0] if len(matched)==1 else None
    else:
        spot=next((i for i in state.get('watch',{}).get('tape',[]) if i['k']==k and
                   i['src']=='spot' and i['at']==m[-1].t),None)
    cash=f.get('spot',{}).get(m[-1].t)
    if revalidate_spot:
        proof=verified_spot(spot,cash,m[-1].t,stamp)
        if proof is not None:
            flow.update(proof)
            current.update(spot_ratio_actual=proof['spot_ratio_actual'],
                           spot_delta=proof['spot_delta'],spot_receipt=proof['spot_receipt'])
    elif spot and not spot.get('conflict') and cash and cash.v:
        ratio=(spot['buy']+spot['sell'])/cash.v
        flow["spot_coverage"]=ratio
        if spot['n']>=C.TAPE_MIN_TRADES and C.TAPE_COVERAGE<=ratio<=1/C.TAPE_COVERAGE:
            flow.update(spot_buy=spot['buy'],spot_sell=spot['sell'])
            flow["spot_delta"]=spot['buy']-spot['sell']
            flow["spot_ratio_actual"]=flow["spot_delta"]/(spot['buy']+spot['sell'])
            current.update(spot_ratio_actual=flow["spot_ratio_actual"],spot_delta=flow["spot_delta"])
    recent=history[-C.DELTA_LENGTH:]
    flow['continuous_minutes']=sum(r.get('stream')=='continuous' and r.get('valid') is True
                                   for r in recent if 0<=current['at']-r['at']<C.DELTA_LENGTH*60)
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
    # Keep direct, buffered and funding-pending observation clocks distinct.
    # No quote, proposal or trade is carried across a missing observer file.
    # Optional CORE10 telemetry; OFF preserves the previous state shape.
    import os
    if os.environ.get('MOON_FAST_CONTINUITY_ENABLED')=='1':
        prior_stats=old.get('stats',{}) if isinstance(old,dict) else {}
        if not isinstance(prior_stats,dict):prior_stats={}
        for key,source in (('observer_resume_direct','lastDirect'),
                           ('observer_resume_observed','lastObserved')):
            saved={}
            for clock in (state.get(key,{}),prior_stats.get(source,{})):
                if not isinstance(clock,dict):continue
                for k,r in clock.items():
                    position=state.get('positions',{}).get(k)
                    opened=position.get('opened') if position else None
                    if (not isinstance(r,dict) or type(opened)!=int or opened<=0 or
                            opened!=r.get('opened') or type(r.get('opened'))!=int or
                            type(r.get('at'))!=int or not opened*1000<r['at']<=state['updated']*1000 or
                            r['at']<=saved.get(k,{}).get('at',0)):continue
                    saved[k]=dict(opened=position['opened'],at=r['at'])
            state[key]=saved
    if not path.exists():return
    try:
        data=json.loads(path.read_text())
        if data.get('parent')==state["updated"] and isinstance(data.get("tape"),list):
            state['watch']=data
    except (ValueError,TypeError,OSError,AttributeError):pass
