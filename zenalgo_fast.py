"""Fast PAPER exits. The worker has no ledger write access and cannot open orders."""
import json,sys,time,math
from copy import deepcopy
from zenalgo_delta import Bar
from zenalgo_engine import manage
import zenalgo_config as C
from zenalgo_vwap import daily_trail
import zenalgo_defensive as defensive

def quote(tick,at):
    t,received,bid,ask=tick
    if type(at)!=int or type(t)!=int or type(received)!=int or not 0<=received-t<=C.WATCH_MAX_AGE_MS:return False
    if not received<=at<=t+C.WATCH_MAX_AGE_MS:return False
    return all(type(x) in (float,int) and math.isfinite(x) for x in (bid,ask)) and 0<bid<=ask

def apply(p,q,tick,trail):
    t,_,bid,ask=tick
    mid=(bid+ask)/2
    # manage() applies half the current spread, fee and adverse slippage once.
    # Both bid and ask must support a target. Stops use the executable side.
    side=p['side']
    x=bid if side>0 else ask
    px=mid
    if side*(x-p['sl'])<=0:
        # Pass the executable price with zero synthetic spread for a gapped stop.
        px=x
        spread=(ask-bid)/2
        bid=ask=x
        p['spread_cost']+=p['qty']*spread
    elif side*(x-p['tp'])<0 and side*(mid-p['tp'])>=0:
        return None
    old=p['sl']
    bar=Bar(t/1000,px,px,px,px,0)
    reason=manage(p,dict(q,bid=bid,ask=ask),bar,trail)
    if reason or old!=p['sl']:
        # The verified stop-upgrade BBO is an observed pre-exit price.
        # Keep it in excursion bounds even if the same minute later closes.
        if not reason:
            gross=side*(px-p['entry'])*p['qty']
            p.update(mae=min(p.get('mae',0.),gross),mfe=max(p.get('mfe',0.),gross))
        return dict(tick=tick,opened=p['opened'],previous=old,stop=p['sl'],
                    action=reason or p['stop_reason'],terminal=bool(reason))

def inspect_plan(state,k,a,tick,at):
    """Read-only BBO check. Decisions expire at the next scan, never place an order."""
    from zenalgo_engine import size
    from zenalgo_systems import zone_side_ok,in_zone_range
    d=state['rows'][k]
    if not quote(tick,at) or not state['updated']*1000<tick[0]<=at<(state['updated']+C.CYCLE_SECONDS)*1000:
        return 'STALE'
    if not a.get('watch_ready') or a.get('review_blocks') or at>=a['expires_at']*1000:
        return 'INACTIVE'
    if (a['updated_at']!=d['data_quality']['decision_timestamp'] or
        d['data_quality']['quality']!='OK' or a['last_bar']!=d['trigger_bar'] or
        a['updated_at']*1000>tick[0] or d['confirmation_source']!='DEALS'):
        return 'DATA'
    s=a['direction'];bid,ask=tick[2:]
    px=ask if s>0 else bid
    mid=(bid+ask)/2
    ref=a.get('review_price')
    zone=a['zone']
    if 'core' in d:
        from zenalgo_core import sequence,within_drift,pressure_block
        if not ref:return 'DATA'
        zone=ref['zone']
        plan=dict(system=a['strategy_id'],family=a['signal_family'],side=s,zone=zone)
        if not sequence(a,plan,d,at/1000):return 'SEQUENCE_EXPIRED'
        if s*(tick[2 if s>0 else 3]-a['invalidation_level'])<=0:return 'INVALIDATED'
        if not ref['native_ready']:return 'NATIVE'
        if d['core'].get('basis')!='DEALS_14_OI':return 'FLOW_UNVERIFIED'
        if not d['core']['passed'][str(s)]:return 'FLOW_READINESS'
        conflict=pressure_block(d['core'],a['strategy_id'],s)
        if conflict:return conflict
        if not within_drift(mid,px,ref['close'],ref['atr']):return 'DRIFT'
    if k in state['positions'] or len(state['positions'])>=C.SLOTS:return 'SLOTS'
    setup=ref['setup_bar'] if ref else a['last_bar']
    if state.get('used',{}).get(k)==setup:return 'USED'
    if not all(zone_side_ok(x,zone,s) for x in (px,mid)):return 'ZONE_SIDE'
    if ref and not in_zone_range(zone,C.NEAR_ATR*ref['atr'],px,mid):return 'DISTANCE'
    if not in_zone_range(a['zone'],a['buffer'],px):return 'DISTANCE'
    reg=d['engine']['sides'][str(s)]['regime']
    plan=dict(a['entry_plan'],side=s,risk_target=reg['risk'])
    sized=size(plan,dict(d['quote'],bid=bid,ask=ask,price=mid),state['stats']['free'])
    if not sized:return plan['reject']
    if sized['risk']+sum(x['risk'] for x in state['positions'].values())>C.RISK_CAP:return 'RISK_CAP'
    enabled=defensive.flags()
    if any(enabled.values()):
        proof=defensive.evaluate(d,s,at/1000,enabled=enabled)
        if proof['reasons']:return proof['reasons'][0]
    return 'PRICE_OK'


def preview(state,k,a,tick,at):
    """Run the owner's final choice on this quote without changing the PAPER book."""
    from zenalgo_core import final_plan,flow_review
    if state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER or state.get('handoff'):return
    d=state['rows'][k]
    if not d.get('core') or not d.get('system') or not d.get('quote'):return
    if d.get('status')!='READY' and not (d.get('status')=='WAIT_CONFIRM' and
            d.get('reason') in ('BBO_UNAVAILABLE','DRIFT','DISTANCE','ZONE_SIDE','NET_RR','COST_R','SIZE')):return
    if at>=(d['trigger_bar']+120)*1000 or tick[0]//3600000!=state['updated']//3600:return
    if inspect_plan(state,k,a,tick,at)!='PRICE_OK':return
    current=flow_review(d)
    if current!=d['core'] or not current.get('measured'):return
    row=dict(d,status='READY')
    t,received,bid,ask=tick
    q=dict(d['quote'],bid=bid,ask=ask,price=(bid+ask)/2,received=received/1000,asof=t/1000,via='BBO')
    ref=a['review_price']
    p,why=final_plan(state,k,row,q,state['stats']['free'],at/1000,ref['close'],ref['atr'])
    if why or not p or row['execution_review']['sequence']!=a['setup_id']:return
    if p['risk']+sum(x['risk'] for x in state['positions'].values())>C.RISK_CAP:return
    enabled=defensive.flags()
    if any(enabled.values()) and defensive.evaluate(row,p['side'],at/1000,enabled=enabled)['reasons']:return
    return dict(parent=state['updated'],setup=a['setup_id'],at=at,book=tick,
                model={i:p[i] for i in ('entry','sl','tp','qty','risk','net_rr','cost_r')})


def observe(state,lines,clock,*,monitor_hour=False):
    if state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER:return
    parent=state['updated'];book=deepcopy(state['positions']);last={};retired=set();proposed=set()
    for line in lines:
        try:
            k,tick=json.loads(line)
            at=clock()
            if k not in state['positions'] and quote(tick,at) and tick[0]>last.get(k,0):
                last[k]=tick[0]
                for a in state.get('scenarios',{}).get(k,{}).values():
                    if a.get('watch_ready') and a['setup_id'] not in retired:
                        check=inspect_plan(state,k,a,tick,at)
                        if check in ('INVALIDATED','SEQUENCE_EXPIRED','INACTIVE'):retired.add(a['setup_id'])
                        ack=dict(k=k,at=at,age=at-tick[0],setup=a['setup_id'],check=check)
                        if check=='INVALIDATED':ack['book']=tick
                        if check=='PRICE_OK' and a['setup_id'] not in proposed:
                            model=preview(state,k,a,tick,at)
                            if model:
                                ack['preview']=model
                                proposed.add(a['setup_id'])
                        yield ack
                continue
            if k not in book or not quote(tick,at):continue
            p=book[k];t=tick[0]
            if not last.get(k,parent*1000)<t<=(parent+C.CYCLE_SECONDS)*1000:continue
            if p['checked']!=parent or t<=p['opened']*1000:continue
            last[k]=t
            if t//3600000!=parent//3600:
                # Funding has not been reconciled. Observe the executable side
                # against the last known levels only. No proposals or stop moves.
                if monitor_hour and at<=(parent+C.CYCLE_SECONDS)*1000:
                    side=p['side'];x=tick[2 if side>0 else 3]
                    touch=('STOP' if side*(x-p['sl'])<=0 else
                           'TARGET' if side*(x-p['tp'])>=0 else 'INSIDE')
                    yield dict(k=k,at=at,age=at-t,pending_hour=touch,price=x,opened=p['opened'])
                continue
            d=state['rows'][k]
            trail=daily_trail(d,p['side'])
            event=apply(p,d['quote'],tick,trail)
            if event and event['terminal']:del book[k]
            yield dict(k=k,at=at,age=at-t,event=event)
        except (IndexError,TypeError,ValueError,KeyError):continue

def verified(state,k,now):
    """Recompute proposed changes under the original position identity and prices."""
    w=state.get('watch',{});parent=state['updated']
    if not isinstance(w,dict) or state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER or w.get('parent')!=parent:return []
    if not w.get('fast') or k not in state['positions']:return []
    try:
        proposals=[x for x in w['fast'] if x['k']==k]
        inputs=[json.dumps([k,x['event']['tick']]) for x in proposals]
        times=iter(x['at'] for x in proposals)
        if len(proposals)>C.WATCH_MAX_QUOTES or any(x['at']>now*1000 for x in proposals):return []
        if list(observe(state,inputs,lambda:next(times)))!=proposals:return []
        return [x['event'] for x in proposals]
    except (ValueError,KeyError,IndexError,TypeError,OverflowError):return []

def reconcile(p,q,events,trail,bar=None):
    # If a closed minute touched the old stop, the OHLC stop has priority.
    if bar and (bar.l<=p['sl'] if p['side']>0 else bar.h>=p['sl']):
        if not events or events[0]['action']!=p['stop_reason'] or not events[0]['terminal']:return False
    for event in events:
        if p['sl']!=event['previous'] or p['opened']!=event['opened']:break
        verify=deepcopy(p)
        if apply(verify,q,event['tick'],trail)!=event:break
        p.update(verify)
        p.setdefault('fast_events',[]).append(event)
        if event['terminal']:return True
    return False

def continuous(state,lines,clock,root):
    """Re-evaluate already observed BBOs using the new snapshot before live input.

    The original arrival and observation times are retained. Only changes that
    independently pass verified() and reconcile() reach the PAPER owner.
    """
    from zenalgo_bridge import read_window
    from itertools import chain
    history=read_window(state,root,clock())
    times=iter(at for _,at in history)
    def when():
        at=next(times,None)
        return clock() if at is None else at
    current=clock()
    for ack in observe(state,chain((line for line,_ in history),lines),when,monitor_hour=True):
        if ack['at']<current:
            yield dict(ack,replayed_at=current)
        else:
            yield ack


if __name__=='__main__':
    with open(sys.argv[1]) as src:state=json.load(src)
    def clock():return time.time_ns()//1000000
    stream=continuous(state,sys.stdin,clock,sys.argv[2]) if len(sys.argv)>2 else observe(state,sys.stdin,clock)
    for message in stream:
        print(json.dumps(message,allow_nan=False),flush=True)
