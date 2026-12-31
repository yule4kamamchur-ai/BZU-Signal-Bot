"""Final PAPER checks. No independent account writer or order API."""
import math
import time, json, subprocess
from pathlib import Path
import zenalgo_config as C
from zenalgo_engine import size
from zenalgo_systems import zone_side_ok,in_zone_range
from zenalgo_route_retry import newer_alternatives


def measured_pressure(flow,tape,delta):
    """Replace just the perpetual part. Spot is still the original candle estimate."""
    volume=delta.get('volume14')
    total=delta.get('actual14')
    err=delta.get('unmatched14')
    last=tape.get('delta')
    if (not flow or not tape.get('valid') or tape.get('disputed') or
            delta.get('contiguous',0)<C.DELTA_LENGTH or
            not all(type(v) in (int,float) and math.isfinite(v) for v in (volume,total,err,last))
            or volume<=0 or err<0 or abs(total)<=err+volume*1e-10 or not last):return
    divisor=2 if flow['spot'] else 1
    blend=flow['flow']+(total-flow['cumulative'])/(volume*divisor)
    return dict(last=last,total=total,blend=blend,spot_proxy=flow['spot'],
                uncertain=abs(blend)<=err/(volume*divisor)+1e-10)


def pressure_block(core,system,s):
    # Every native route requires pressure. Only Sniper also uses Detector.
    # This can reject a contradiction, never create a route or upgrade a fallback.
    vote=core.get('measured')
    if core['basis']!='DEALS_14_OI' or not vote:return None
    if vote['last']*s<=0 and (vote['uncertain'] or vote['blend']*s<=0):
        return 'FLOW_PRESSURE'
    if system=='Sniper Entry' and vote['total']*s<=0:return 'FLOW_DETECTOR'


def flow_review(d):
    """Use both measured votes together. A tape score can never promote a blocked route."""
    tape=d['suite']['tape']
    data=d['suite']['modules']['Engine']['metrics']['research_v2']
    scores={s:data[s].get('tape_score') for s in ('1','-1')}
    verified=(tape.get('valid') and not tape.get('disputed') and tape['at']==d['trigger_bar']+60 and
              d['data_quality']['quality']=='OK' and d['oi']['valid'] and
              all(type(x) in (int,float) and 0<=x<=100 for x in scores.values()))
    if not verified:scores={s:x['score'] for s,x in d['engine']['sides'].items()}
    delta=d['suite']['modules'].get('Delta',{}).get('metrics',{}).get('research_v2',{})
    if verified:reason=None
    elif d['data_quality']['quality']!='OK':reason='DATA'
    elif tape.get('disputed'):reason='SOURCE_DISAGREEMENT'
    elif not tape.get('valid'):reason=tape.get('reason') or 'NO_TAPE'
    elif tape['at']!=d['trigger_bar']+60:reason='STALE'
    elif not d['oi']['valid']:reason='NO_OI'
    elif delta.get('actual14') is None:reason='SHORT_CHAIN'
    elif abs(delta['actual14'])<=delta.get('unmatched14',0):reason='AMBIGUOUS'
    else:reason='NO_VOTE'
    measured=measured_pressure(d['engine'].get('flow'),tape,delta) if verified else None
    return dict(measured=measured,basis='DEALS_14_OI' if verified else 'OHLCV_PROXY',scores=scores,
                fallback_reason=reason,minutes=delta.get('contiguous',0),
                passed={s:v>=C.READY_SCORE and v-scores[str(-int(s))]>=C.DIRECTION_GAP
                        for s,v in scores.items()})


def sequence(a,plan,d,at):
    """Revalidate a saved proof at decision time, not just at observation time."""
    if not a or a.get('provisional') or not a.get('watch_ready') or a.get('review_blocks'):return False
    if not (a['created_at']<=a['updated_at']<=at<a['expires_at'] and
            a['last_bar']==d['trigger_bar'] and a['updated_at']==d['data_quality']['decision_timestamp']
            and a['current_state'] in ('STRONG','READY') and a.get('sequence_confirmed')):return False
    if (a['strategy_id'],a['signal_family'],a['direction'])!=(plan['system'],plan['family'],plan['side']):return False
    z=plan['zone'];old=a['zone']
    if old['name']!=z['name'] or max(abs(old[x]-z[x]) for x in ('lo','hi'))>a['buffer']:return False
    tape=d['suite']['tape']
    votes=d['suite']['modules']['Engine']['metrics']['research_v2'][str(a['direction'])]
    if (a.get('flow_close')!=d['trigger_bar']+60 or tape.get('at')!=a['flow_close']
            or not tape.get('valid') or tape.get('disputed') or not d['oi']['valid']
            or votes.get('tape_oi_vote') is not True or d['data_quality']['quality']!='OK'
            or not (tape.get('delta') or 0)*a['direction']>0):return False
    marks=a['confirmation_timestamps']
    if not all(x in marks for x in ('touch','reaction','flow','oi')):return False
    return (max(a['created_at'],at-300)<=marks['touch']<=marks['reaction']<=min(marks['flow'],marks['oi'])
            and max(marks['flow'],marks['oi'])<=at and marks['flow']==a.get('verified_flow_at')==a['updated_at'])


def public_book(k):
    try:
        data=subprocess.run(['node',str(Path(__file__).with_name('zenalgo_quote.cjs')),k],
            timeout=5,capture_output=True,check=True)
        return json.loads(data.stdout)
    except (OSError,ValueError,subprocess.SubprocessError):
        return None


def continuous_book(path,k,q,now,after):
    """A cache hit must be newer than the signal and retain both original clocks."""
    try:
        if path.stat().st_size>16384:return
        r=json.loads(path.read_text())[k]
        if r['symbol']!=k or r['via'] not in ('push.depth.full','push.ticker'):return
        stamp,received=r['timestamp'],r['received']
        if type(stamp)!=int or type(received)!=int:return
        bid,ask=r['bid1'],r['ask1']
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (bid,ask)):return
        if (0<bid<=ask and max(q['asof'],after)<=stamp/1000<=received/1000<=now and
                now*1000-stamp<=min(500,C.WATCH_MAX_AGE_MS)):
            return dict(q,asof=stamp/1000,received=received/1000,bid=bid,ask=ask,
                        price=(bid+ask)/2,via='continuous/'+r['via'])
    except (OSError,KeyError,TypeError,ValueError,OverflowError,RecursionError):
        return None


def refresh(feed,k,q,clock=time.time,reader=public_book,*,after=0):
    """Use the hot socket first and retain both existing fallbacks."""
    if getattr(feed,'book_path',None):
        book=continuous_book(feed.book_path,k,q,clock(),after)
        if book:return book
    def validate(row):
        now=clock()
        if not row or row['symbol']!=k:return None
        bid,ask=map(float,(row['bid1'],row['ask1']))
        ts=float(row['timestamp'])/1000
        received=row['received']/1000 if 'received' in row else now
        if not (math.isfinite(ask) and 0<bid<=ask and max(q['asof'],after)<=ts<=received<=now and
                (now-ts)*1000<=C.WATCH_MAX_AGE_MS):return None
        return dict(q,bid=bid,ask=ask,price=(bid+ask)/2,asof=ts,received=received,
                    via=row.get('via','REST'))
    try:
        book=validate(reader(k))
        if book:return book
    except (OSError,KeyError,TypeError,ValueError,OverflowError):
        pass
    try:
        # A delayed on-demand socket may have missed a newer continuous book.
        if getattr(feed,'book_path',None):
            book=continuous_book(feed.book_path,k,q,clock(),after)
            if book:return book
        limited=getattr(feed,'limited',0)
        if isinstance(limited,int) and limited:return None
        feed.cache.pop('https://api.mexc.com/api/v1/contract/ticker',None)
        return validate(next((r for r in feed.get('ticker') if r['symbol']==k),None))
    except (OSError,KeyError,TypeError,ValueError,OverflowError):
        return None


def within_drift(mid,executable,bar_close,atr):
    return (all(type(x) in (float,int) and math.isfinite(x) and x>0
                for x in (mid,executable,bar_close,atr)) and
            max(abs(x-bar_close) for x in (mid,executable))<=C.MAX_SIGNAL_DRIFT*atr)


def final_plan(state,k,d,q,free,at,bar_close,atr):
    """Native plans only, original preference order. Never alter structural SL or TP."""
    if not q or not (0<q['bid']<=q['ask'] and math.isfinite(q['ask']) and q['price']>0 and
                     math.isfinite(q['price']) and 0<=at-q['asof']<=C.WATCH_MAX_AGE_MS/1000 and
                     d['data_quality']['decision_timestamp']<=q['asof']<=q['received']<=at):
        return None,'BBO_UNAVAILABLE'
    s=d['side']
    if not d['core']['passed'][str(s)]:return None,'FLOW_READINESS'
    if d['status']!='READY' or d['data_quality']['quality']!='OK':return None,'DATA_QUALITY'
    px=q['ask'] if s>0 else q['bid']
    if not within_drift(q['price'],px,bar_close,atr):return None,'DRIFT'
    book=state.get('scenarios',{}).get(k,{})
    checks=[]
    d['plan_checks']=checks
    newer=newer_alternatives(d,state['used'].get(k),d['trigger_bar'])
    for original in [d]+(newer if newer is not None else d.get('alternatives',[])):
        plan=dict(original)
        z=plan['zone']
        check=dict(system=plan['system'],family=plan['family'],side=plan['side'],zone=z,
                   quote_age_ms=round(1000*(at-q['asof'])),checked_at=at,
                   distance_atr=max(0,z['lo']-px,px-z['hi'])/atr)
        from zenalgo_receipts import participation,comparisons
        check.update(bid=q['bid'],ask=q['ask'],exchange=q['asof'],received=q['received'],
                     participation=participation(d,plan['side']))
        receipt=check['participation']
        engine=d['suite']['modules']['Engine']['metrics']['research_v2']
        vote=engine.get(str(plan['side']),{}).get('tape_oi_vote')
        receipt['comparisons']=comparisons(plan['side'],d.get('entry_flow',{}).get('mtf',{}),receipt,vote)
        checks.append(check)
        if plan['side']!=s or state['used'].get(k)==plan['setup_bar']:
            check['reason']='USED';continue
        if not all(zone_side_ok(x,plan['zone'],s) for x in (px,q['price'])):
            check['reason']='ZONE_SIDE';continue
        conflict=pressure_block(d['core'],plan['system'],s)
        if conflict:
            check['reason']=conflict;continue
        a=book.get(f"{plan['system']}/{plan['family']}/{s}")
        certified=sequence(a,plan,d,at)
        if a and a.get('watch_ready') and not certified:
            check['reason']='SEQUENCE_EXPIRED';continue
        # Match inspect_plan: a long would exit on bid, a short on ask.
        # The entry quote can still look valid when the spread spans the level.
        exit_px=q['bid'] if s>0 else q['ask']
        if a and any(s*(x-a['invalidation_level'])<=0 for x in (px,q['price'],exit_px)):
            check['reason']='INVALIDATED';continue
        # The native trigger used this M5 radius at scan time. Recheck it
        # for each candidate using both the new midpoint and executable side.
        if not in_zone_range(plan['zone'],C.NEAR_ATR*atr,px,q['price']):
            check['reason']='DISTANCE';continue
        if certified and not in_zone_range(a['zone'],a['buffer'],px):
            check['reason']='DISTANCE';continue
        p=size(plan,q,free)
        if not p:
            check['reason']=plan['reject']
            if plan['reject']=='SIZE':check['size_receipt']=plan['size_receipt']
            continue
        proof=dict(at=at,via=q.get('via'),exchange=q['asof'],received=q['received'],bid=q['bid'],ask=q['ask'],
                   price=q['price'],age_ms=round(1000*(at-q['asof'])),basis=d['core']['basis'],
                   score=d['core']['scores'][str(s)],sequence=a['setup_id'] if certified else None)
        if newer is not None:proof['used_route_retry']=True
        proof['fallback_reason']=d['core'].get('fallback_reason')
        if d['core'].get('measured'):proof['measured']=dict(d['core']['measured'])
        proof['flow_minutes']=d['core'].get('minutes')
        proof['setup_bar']=plan['setup_bar']
        proof['zone_distance_atr']=max(0,plan['zone']['lo']-px,px-plan['zone']['hi'])/atr
        proof['execution_lag_ms']=round(1000*(at-d['trigger_bar']-60))
        proof['decision_to_fill_ms']=round(1000*(at-d['data_quality']['decision_timestamp']))
        proof['participation']=check['participation']
        proof['net_rr']=p['net_rr']
        proof['cost_r']=p['cost_r']
        proof['risk']=p['risk']
        if certified:
            proof['marks']=dict(a['confirmation_timestamps'])
            if plan['system']=='Five Elements':
                from zenalgo_five import review
                proof['five']=review(a,d,plan,at)
        d.update(original)
        d['plan_checks']=checks
        d.update(cost_r=p['cost_r'],net_rr=p['net_rr'],execution_review=proof)
        return p,None
    return None,checks[-1]['reason']
