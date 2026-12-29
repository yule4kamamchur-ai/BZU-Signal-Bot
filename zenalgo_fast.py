"""Fast PAPER exits. The worker has no ledger write access and cannot open orders."""
import json,sys,time,math
from copy import deepcopy
from zenalgo_delta import Bar
from zenalgo_engine import manage
import zenalgo_config as C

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
        return dict(tick=tick,opened=p['opened'],previous=old,stop=p['sl'],
                    action=reason or p['stop_reason'],terminal=bool(reason))

def observe(state,lines,clock):
    if state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER:return
    parent=state['updated'];book=deepcopy(state['positions']);last={}
    for line in lines:
        try:
            k,tick=json.loads(line)
            at=clock()
            if k not in book or not quote(tick,at):continue
            p=book[k];t=tick[0]
            if not last.get(k,parent*1000)<t<=(parent+C.CYCLE_SECONDS)*1000:continue
            if t//3600000!=parent//3600 or p['checked']!=parent or t<=p['opened']*1000:continue
            last[k]=t
            d=state['rows'][k]
            trail=d['vwap']['anchors']['D']-p['side']*C.ATR_BUFFER*d['atr']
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

if __name__=='__main__':
    with open(sys.argv[1]) as src:state=json.load(src)
    for message in observe(state,sys.stdin,lambda:time.time_ns()//1000000):
        print(json.dumps(message,allow_nan=False),flush=True)
