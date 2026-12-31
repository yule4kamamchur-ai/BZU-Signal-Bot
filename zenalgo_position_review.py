"""Versioned, advisory-only position health. No order, feed, or ledger writer.

Quote risk and a confirmed structural reversal are deliberately different
facts. A native snapshot can be several seconds old even when analysis is OK.
Never claim a stop execution from an advisory receipt.
"""
from copy import deepcopy
from math import isfinite,isclose
import zenalgo_config as C


def finite(*values):
    try:return all(type(v) in (float,int) and isfinite(v) for v in values)
    except (OverflowError,TypeError):return False


def price_review(p,d,now):
    q=d.get('quote') or {}
    t,r,bid,ask=(q.get(k) for k in ('asof','received','bid','ask'))
    opened=p.get('opened')
    out=dict(status='UNKNOWN',reason='QUOTE_MISSING',protection=p.get('stop_reason'),
             exchange_at=t if finite(t) else None,received_at=r if finite(r) else None,
             evaluated_at=now,execution=False)
    if not finite(t,r,bid,ask,now,opened):return out
    if not 0<bid<=ask or not 0<t<=r<=now:
        out['reason']='QUOTE_INVALID';return out
    if t<=opened:
        out['reason']='QUOTE_PRE_ENTRY';return out
    age=now-t
    out['age_ms']=round(age*1000)
    if age>C.MAX_QUOTE_AGE:
        out['reason']='QUOTE_STALE';return out
    s=p.get('side')
    entry,initial,sl,tp=(p.get(k) for k in ('entry','initial_sl','sl','tp'))
    if type(s)!=int or s not in (-1,1) or not finite(entry,initial,sl,tp) or min(entry,initial,sl,tp)<=0:
        out['reason']='POSITION_GEOMETRY_UNKNOWN';return out
    width=s*(entry-initial)
    if width<=0 or s*(tp-entry)<=0:
        out['reason']='POSITION_GEOMETRY_UNKNOWN';return out
    px=bid if s>0 else ask
    adverse=max(0.,s*(entry-px)/width)
    dist=s*(px-sl)
    stop_pct=100*dist/px
    protected=out['protection'] in ('BE_STOP','PROFIT_LOCK_STOP')
    # A stop already moved behind entry is not an initial loss-risk alarm.
    if dist<=0:status='PROTECTED_STOP_TOUCHED' if protected else 'STOP_TOUCHED'
    elif protected:status='PROTECTED_STOP_NEAR' if dist/width<=.15 or stop_pct<.15 else 'PROTECTED'
    elif adverse>=.85 or stop_pct<.15:status='CRITICAL_STOP'
    elif adverse>=.65:status='HIGH_STOP_RISK'
    elif adverse>=.35:status='WEAKENING_PRICE'
    else:status='NORMAL_PRICE'
    out.update(status=status,reason=None,executable_price=px,initial_stop_breached=s*(px-initial)<=0,
               adverse_initial_r=adverse,stop_distance_pct=stop_pct,stop=sl,
               quote_basis='BBO_2S' if age*1000<=C.WATCH_MAX_AGE_MS else 'BBO_SNAPSHOT',
               quote_side='BID' if s>0 else 'ASK',net_r=None)
    # Estimated liquidation of this PAPER position now, never a realized exit.
    try:
        from zenalgo_engine import exit_value
        if finite(p.get('risk'),p.get('qty'),p.get('entry_fee'),p.get('funding'),q.get('fee'),q.get('tick')) and p['risk']>0 and p['qty']>0 and q['tick']>0 and q['fee']>=0:
            net=exit_value(p,(bid+ask)/2,q)[2]
            if finite(net/p['risk']):out['net_r']=net/p['risk']
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):
        pass
    return out


def evidence_missing(p,d,now):
    missing=[]
    dq=d.get('data_quality') or {}
    if (dq.get('quality')!='OK' or not finite(dq.get('decision_timestamp')) or
            not 0<=now-dq['decision_timestamp']<=C.CYCLE_SECONDS):missing.append('STRUCTURE_DATA')
    suite=d.get('suite') or {}
    tape=suite.get('tape') or {}
    bar=d.get('trigger_bar')
    known,received,close=tape.get('known_ms'),tape.get('flow_received_ms'),tape.get('at')
    q=d.get('quote') or {}
    n,buy,sell,coverage,delta=(tape.get(k) for k in ('trades','buy','sell','coverage','delta'))
    strict=(tape.get('valid') is True and not tape.get('disputed') and not tape.get('reason')
            and tape.get('via') in ('REST','WS') and type(n)==int and n>=C.TAPE_MIN_TRADES
            and finite(buy,sell,coverage,delta) and min(buy,sell)>=0 and buy+sell>0
            and C.TAPE_COVERAGE<=coverage<=1/C.TAPE_COVERAGE and isclose(delta,buy-sell,rel_tol=1e-10,abs_tol=1e-9))
    if not strict:
        reason=tape.get('reason')
        # Fixed set of display codes; no arbitrary provider text written to state.
        allowed={'LOW_COUNT','COVERAGE','SOURCE_DISAGREEMENT','CONFLICT_ID','AMBIGUOUS'}
        missing.append('TAPE_'+reason if isinstance(reason,str) and reason in allowed else 'TAPE_UNVERIFIED')
    elif (not finite(bar,known,received,close,p.get('opened')) or close!=bar+60 or
          not p['opened']<=bar<close<=now or now-close>C.CYCLE_SECONDS or
          not finite(q.get('asof')) or not close<=q['asof']<=now or
          not bar*1000<=received<=known<=now*1000 or known<close*1000 or
          (tape.get('via')=='REST' and received<close*1000)):
        missing.append('TAPE_TIME')
    oi=d.get('oi') or {}
    if not oi.get('valid'):missing.append('OI_MISSING')
    else:
        # Native OI is a ticker-interval approximation, not exchange-certified
        # exact tape alignment. Require the same stored snapshot and do not
        # promote a vote from another quote.
        same=(finite(q.get('oi'),oi.get('oi'),oi.get('previous_oi'),q.get('price'),oi.get('price'),
                     tape.get('oi'),tape.get('exchange_time'),tape.get('received')) and
              q['oi']>0 and oi['previous_oi']>0 and q['price']>0 and
              (q['oi'],q['price'],q.get('asof'),q.get('received'))==
              (oi['oi'],oi['price'],tape['exchange_time'],tape['received']) and q['oi']==tape['oi'])
        if not same:missing.append('OI_SNAPSHOT_MISMATCH')
        votes=suite.get('modules',{}).get('Engine',{}).get('metrics',{}).get('research_v2',{})
        own=votes.get(str(p.get('side')),{}).get('tape_oi_vote')
        if type(own)!=bool:missing.append('OI_VOTE_MISSING')
    return missing


def update(p,d,now,legacy):
    """Reuse native indicators only with causal proof; all new fields advisory."""
    if not finite(now) or (finite(p.get('reviewed_at')) and now<p['reviewed_at']):return
    price=price_review(p,d,now)
    missing=evidence_missing(p,d,now)
    if price['status']=='UNKNOWN':missing.insert(0,price['reason'])
    thesis=p.get('entry_thesis') or {}
    initial=thesis.get('entry_invalidation')
    if initial is not None and initial!=p.get('initial_sl'):
        missing.append('THESIS_GEOMETRY_CONFLICT')
    z=thesis.get('entry_zone') or {}
    edge=z.get('lo' if p.get('side')==1 else 'hi')
    price['zone_breached']=None
    if finite(edge,price.get('executable_price')) and p.get('side') in (1,-1):
        price['zone_breached']=p['side']*(price['executable_price']-edge)<0
    health='UNKNOWN';reasons=list(missing);basis='INSUFFICIENT_EVIDENCE'
    # Initial invalidation is a price fact, not contingent on Delta/OI.
    if price.get('initial_stop_breached') is True:
        health='INVALIDATED';reasons.insert(0,'INVALIDATION');basis='EXECUTABLE_INITIAL_SL'
        p.pop('review',None)
    elif not missing:
        # Only change the review's price, not any scan input or native order plan.
        shadow=deepcopy(p)
        try:
            legacy(shadow,dict(d,price=price['executable_price']),now)
            health=shadow['health'];reasons=list(shadow['health_reasons'])
            basis='CONFIRMED_STRUCTURE_FLOW' if health=='INVALIDATED' else 'NATIVE_INDICATOR_REVIEW'
            if 'review' in shadow:p['review']=shadow['review']
            else:p.pop('review',None)
        except (KeyError,TypeError,ValueError,IndexError,OverflowError):
            missing.append('STRUCTURE_DATA');reasons=list(missing);p.pop('review',None)
    else:p.pop('review',None)
    history=p.setdefault('health_history',[])
    if not history or history[-1][1]!=health:
        history.append([now,health,list(reasons)]);del history[:-100]
    p.update(health=health,health_group='HEALTHY' if health in ('STRONG','VALID') else health,
             health_reasons=reasons,reviewed_at=now,position_review=dict(schema=2,
                price=price,missing=missing,basis=basis,oi_basis='NATIVE_TICKER_INTERVAL_APPROX',automatic_exit=False))


def snapshot_protection(p,q,bar,owner_now,*,manual=False):
    """Optional native owner point guard. None means retain legacy behavior.

    Closed-bar SL-first replay and verified fast events have already run. This
    is only the final snapshot point, never an observer or an early-exit model.
    Retain existing mark accounting on a no-trigger snapshot.
    """
    from zenalgo_engine import manage,exit_value
    from zenalgo_delta import Bar
    if manual:return None
    t,r,bid,ask=(q.get(k) for k in ('asof','received','bid','ask'))
    reviewed=p.get('reviewed_at',0)
    if not finite(reviewed):return None
    floor=max(p.get('opened',0),p.get('checked',0),reviewed,bar.t//60*60)
    events=p.get('fast_events') or []
    if events:
        try:
            event=events[-1]['tick'][0]
            if not finite(event):return None
            floor=max(floor,event/1000)
        except (KeyError,IndexError,TypeError):return None
    if not finite(t,r,bid,ask,owner_now,floor) or not (0<bid<=ask and 0<floor<=t<=r<=owner_now and
            t>p.get('opened',0) and (not events or t>event/1000) and
            owner_now-t<=C.MAX_QUOTE_AGE and t//3600==bar.t//3600):
        return None
    s=p['side'];px=bid if s>0 else ask
    trigger='STOP' if s*(px-p['sl'])<=0 else 'TARGET' if s*(px-p['tp'])>=0 else None
    if trigger is None:
        # The native last-price mark remains exactly as before; it cannot
        # manufacture an executable stop or TP touch in this branch.
        p['unrealized']=exit_value(p,bar.c,q)[2]
        return False
    if trigger=='STOP':
        # Same executable-side gap convention as zenalgo_fast.apply. Charge
        # spread attribution once, do not deduct half spread a second time.
        p['spread_cost']+=(ask-bid)/2*p['qty']
        point=Bar(t,px,px,px,px,0)
        reason=manage(p,dict(q,bid=px,ask=px),point,protect=False)
    else:
        # Preserve native conservative target fill, never improve the TP.
        point=Bar(t,px,px,px,px,0)
        reason=manage(p,q,point,protect=False)
    if not reason:
        raise AssertionError('verified point did not trigger native protection')
    p['snapshot_exit_receipt']=dict(exchange_at=t,received_at=r,observed_at=owner_now,
        quote_side='BID' if s>0 else 'ASK',bid=bid,ask=ask,trigger=trigger,
        executable_price=px,reason=reason)
    return True


def refresh_fast_price(p,q,now):
    """New executable price receipt only. No fabricated fresh structure/OI."""
    if not finite(now):return
    price=price_review(p,dict(quote=q),now)
    z=(p.get('entry_thesis') or {}).get('entry_zone') or {}
    edge=z.get('lo' if p.get('side')==1 else 'hi')
    price['zone_breached']=None
    if finite(edge,price.get('executable_price')) and p.get('side') in (1,-1):
        price['zone_breached']=p['side']*(price['executable_price']-edge)<0
    old=p.get('position_review') or {}
    if finite((old.get('price') or {}).get('exchange_at')) and finite(price.get('exchange_at')) and old['price']['exchange_at']>=price['exchange_at']:
        return
    missing=['FAST_INDICATORS_NOT_REFRESHED']
    if price['status']=='UNKNOWN':missing.insert(0,price['reason'])
    p['position_review']=dict(schema=2,price=price,missing=missing,basis='PRICE_ONLY_FAST_BBO',
        structure_reviewed_at=p.get('reviewed_at'),oi_basis='NOT_REFRESHED',automatic_exit=False)
