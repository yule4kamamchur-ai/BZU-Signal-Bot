"""Causal, local market structure entries. Separate policy identity from ST routes.
Engineering hypotheses for PAPER; no claim of calibrated predictive edge.
"""
from __future__ import annotations
import math
import mexc_entry_v1683 as legacy
import mexc_supertrend_v166 as st
from mexc_direction import closed_prefix, contiguous, scale, wave, signal_event_key
from mexc_potential_v1684 import complete

BOS='LOCAL_M5_BOS'
IGNITION='LOCAL_M1_IGNITION'
CONTINUATION='LOCAL_M5_CONTINUATION'
ROUTES=(BOS,IGNITION,CONTINUATION)
LABELS={BOS:'Локальний пробій M5',IGNITION:'Початок руху M1',CONTINUATION:'Продовження локального тренду M5'}


def local_context(five,fifteen,hour,now):
    f=complete(five,300000,now); a=scale(f[:-1]) or scale(f)
    w=wave(f,4,300000,floor=.85,efficiency_floor=.50) if f and 0<=now-f[-1].ts-300000<300000 else {'side':0,'move_atr':0.,'efficiency':0.}
    stctx=st.context(fifteen,hour,now)
    return dict(side=w['side'],move_atr=w['move_atr'],er=w['efficiency'],atr=a,
                state='TREND' if w['side'] else 'TRANSITION',st_side=stctx['side'] if stctx else 0,
                st_state=stctx['state'] if stctx else 'UNKNOWN')


def trigger(rows,side,step,tick,kind,atr_fn):
    n=6 if step==60000 else 4
    if not st.valid_bars(rows,step,max(16,n+2)):return None
    a=max(tick,atr_fn(rows[:-1]));b=rows[-1];pre=rows[-n-1:-1]
    if not math.isfinite(a) or a<=0:return None
    hi=max(x.high for x in pre);lo=min(x.low for x in pre)
    level=hi if side==1 else lo
    body=side*(b.close-b.open); excess=side*(b.close-level)
    min_ex=.12*a if kind==BOS else .08*a;min_bd=.48*a if kind==BOS else .40*a
    if not (min_ex<=excess<=1.0*a and min_bd<=body<=1.8*a and b.high-b.low<=2.5*a and side*(b.close-(b.high+b.low)/2)>=.15*a):return None
    vols=[getattr(x,'volume',0.) for x in rows[-12:-1] if getattr(x,'volume',0.)>0]
    if len(vols)>=5 and max(vols)>min(vols) and getattr(b,'volume',0.)<1.15*(sum(vols)/len(vols)):return None
    if kind==IGNITION and hi-lo>3.5*a:return None
    if kind in (BOS,CONTINUATION):
        w=wave(rows[:-1],4,step,floor=.85,efficiency_floor=.50)
        # One breakout event, classified as new shift or continuation, not cloned.
        if (kind==CONTINUATION)!=(w['side']==side):return None
    # Last local swing / compression boundary, not arbitrary dollar sizing.
    tail=pre+[b] if kind==IGNITION else rows[-3:]
    anchor=min(x.low for x in tail) if side==1 else max(x.high for x in tail)
    return dict(side=side,anchor=anchor,atr=a,ref=b.close,level=level,known=b.ts+step,bar_ts=b.ts,tf='M1' if step==60000 else 'M5')


def select(sc,base,consumed,now,*,m1,m5,m15,h1,spec):
    reasons=dict.fromkeys(ROUTES,'NO_LOCAL_BREAK');out=[]
    tick=float(base.get('tick') or 0);bid=float(base.get('bid') or 0);ask=float(base.get('ask') or 0)
    m=complete(m1,60000,now);f=complete(m5,300000,now);fifteen=complete(m15,900000,now);hour=complete(h1,3600000,now)
    ctx=local_context(f,fifteen,hour,now)
    if not (all(math.isfinite(v) for v in (tick,bid,ask)) and 0<tick and 0<bid<=ask and base.get('quote_valid') and base.get('analysis_fresh') and base.get('trend_tick_valid') and base.get('contract_spec') and 0<=now-base.get('quote_ts',0)<=60000 and st.valid_bars(m,60000,16) and 0<=now-m[-1].ts-60000<60000 and st.valid_bars(f,300000,16) and 0<=now-f[-1].ts-300000<300000):
        return [],dict.fromkeys(ROUTES,'DATA_UNAVAILABLE'),ctx
    seen=set()
    for route,rows,step,offsets in ((BOS,f,300000,(0,1)),(IGNITION,m,60000,(0,1,2)),(CONTINUATION,f,300000,(0,1))):
        for off in offsets:
            prefix=rows[:-off] if off else rows
            for s in (1,-1):
                t=trigger(prefix,s,step,tick,route,sc.atr)
                if not t:continue
                known=t['known'];a=t['atr'];q=ask if s==1 else bid;age=now-known
                def reason(code):
                    if reasons[route]!='READY':reasons[route]=code
                if not known<=base['quote_ts'] or not 0<=age<(180000 if step==60000 else 600000):reason('STALE_TRIGGER');continue
                if signal_event_key(base['symbol'],s,known) in consumed:reason('CONSUMED');continue
                later=[x for x in m if x.ts>=known]
                if [x.ts for x in later]!=list(range(known,now-now%60000,60000)):reason('DATA_GAP_AFTER_TRIGGER');continue
                if s*(q-t['anchor'])<=0 or any(s*((x.low if s==1 else x.high)-t['anchor'])<=0 for x in later):reason('INVALIDATED');continue
                # A break that has already closed back inside the base is not a trend entry.
                if s*(q-t['level']) < -max(tick,.12*a) or any(s*(x.close-t['level'])<-.25*a for x in later):reason('LOCAL_BREAK_FAILED');continue
                a1=max(tick,sc.atr(m[:-1]))
                if s*(m[-1].close-m[-1].open)<-.85*a1:reason('OPPOSITE_IMPULSE');continue
                # The local break supplies the directional thesis; HTF is context only.
                # An M1 break against a strong M5 leg needs to break a recent M5 extreme.
                old=local_context(f,fifteen,hour,known)
                if step==60000 and old['side']==-s:
                    past=closed_prefix(f,300000,known)[-3:]
                    edge=(max(x.high for x in past) if s==1 else min(x.low for x in past)) if past else t['level']
                    if s*(t['ref']-edge)<tick:reason('LOCAL_M5_OPPOSING');continue
                # Independent market and resting retest choices; no chasing.
                for limit in ((False,) if route==IGNITION else (False,True)):
                    k=(route,s,limit)
                    if k in seen:continue
                    if limit:
                        if not max(2*tick,.08*a)<=s*(q-t['level'])<=1.25*a or s*(q-t['ref'])>1.0*a:reason('RETEST_NOT_REACHABLE');continue
                    elif abs(q-t['ref'])>.65*a:reason('CHASE_OR_REVERSED');continue
                    gctx={'atr':max(tick,scale(closed_prefix(fifteen,900000,known)) or a),'state':old['state']}
                    c,r=legacy._geometry(sc,base,spec,gctx,t,[],[],legacy.STRUCTURE,q,limit,True)
                    if c is None:reason(r);continue
                    # Require real observed structure targets in the downstream target engine.
                    c.update(v1688_trigger={'atr':t['atr'],'level':t['level'],'known':t['known'],'tf':t['tf']},setup=route,setup_ua=LABELS[route],status_ua=LABELS[route],reason_ua=LABELS[route],
                             family='EARLY_STRUCTURE_SHIFT' if route!=CONTINUATION else 'STRUCTURE_CONTINUATION',
                             signal_id=f"{base['symbol']}:{s}:{route}:{t['bar_ts']}:{c['order_type']}",
                             v1684_deferred_target=True,target_kind='SMC_PLACEHOLDER',v1687_local=old,
                             trail_atr_m5=max(tick,scale(closed_prefix(f,300000,known)) or a))
                    if c['signal_id'] in consumed:reason('CONSUMED');continue
                    seen.add(k);out.append(c);reasons[route]='READY'
    return out,reasons,ctx