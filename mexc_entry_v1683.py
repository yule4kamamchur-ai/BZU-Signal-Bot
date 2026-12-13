"""Causal alternative entry routes for the V168 PAPER account only.

Do not modify ST_M15_CONTROL. All thresholds are engineering hypotheses, not
fitted parameters. New routes have independent outcome and fill evidence.
"""
from __future__ import annotations
import math
import mexc_supertrend_v166 as st
from mexc_direction import closed_prefix, signal_event_key
from mexc_geometry import directional_round, pivots
from mexc_opportunity import rates, cost_r, MODEL_SCHEMA

SHORT = 'ST_M1_SHORT_PULLBACK'
STRUCTURE = 'ST_M5_STRUCTURE'
IGNITION = 'EARLY_TREND_M1'
RETEST = 'ST_LIMIT_RETEST'
ROUTES = (SHORT, STRUCTURE, IGNITION, RETEST)
LABELS = {SHORT:'SuperTrend: короткий відкат M1', STRUCTURE:'SuperTrend: структура M5',
          IGNITION:'Раннє зародження тренду M1', RETEST:'SuperTrend: LIMIT-ретест M1'}


def short_pullback(rows, side, tick, atr_fn):
    """One/two closed counter bars, after a directional leg, then recovery."""
    if not st.valid_bars(rows,60000,24):return None
    a=max(tick,atr_fn(rows[:-1])); b=rows[-1]; p=rows[-2]
    if not math.isfinite(a) or a<=0:return None
    for n in (1,2):
        pull=rows[-n-1:-1];leg=rows[-n-6:-n-1]
        extremum=max(x.high for x in leg) if side==1 else min(x.low for x in leg)
        anchor=min(x.low for x in pull+[b]) if side==1 else max(x.high for x in pull+[b])
        push=side*(leg[-1].close-leg[0].open)/a
        depth=side*(extremum-anchor)/a
        counter=any(side*(x.close-x.open)<=-.10*a for x in pull)
        recovery=(side*(b.close-b.open)>=.20*a and side*(b.close-p.close)>=.15*a and side*(b.close-(p.high+p.low)/2)>=0)
        if push>=.65 and side*(leg[-1].close-leg[-1].open)>=0 and .25<=depth<=2.5 and counter and recovery and side*(b.close-extremum)<=.35*a:
            return dict(side=side,anchor=anchor,atr=a,ref=b.close,level=(p.high+p.low)/2,known=b.ts+60000,bar_ts=b.ts,tf='M1',pullback_bars=n)
    return None


def m5_structure(rows,side,tick,atr_fn):
    """Closed M5 break of an existing local range; not an M1 pullback gate."""
    if not st.valid_bars(rows,300000,16):return None
    a=max(tick,atr_fn(rows[:-1])); b=rows[-1]; pre=rows[-5:-1]
    if not math.isfinite(a) or a<=0:return None
    level=max(x.high for x in pre) if side==1 else min(x.low for x in pre)
    if not (.08*a<=side*(b.close-level)<=.75*a and .40*a<=side*(b.close-b.open)<=1.8*a and b.high-b.low<=2.5*a):return None
    if side*(b.close-(b.high+b.low)/2)<.15*a:return None
    anchor=min(x.low for x in rows[-3:]) if side==1 else max(x.high for x in rows[-3:])
    return dict(side=side,anchor=anchor,atr=a,ref=b.close,level=level,known=b.ts+300000,bar_ts=b.ts,tf='M5')


def ignition(rows,m5,tick,atr_fn):
    """Fresh close outside a compact M1 base, with local M5 support.
    Does not require an M15 flip. Reject extended candles and opposing M5.
    """
    if not st.valid_bars(rows,60000,24) or not st.valid_bars(m5,300000,4):return None
    a=max(tick,atr_fn(rows[:-1]));a5=max(tick,atr_fn(m5[:-1]));b=rows[-1];pre=rows[-7:-1]
    if not all(math.isfinite(v) and v>0 for v in (a,a5)):return None
    hi=max(x.high for x in pre);lo=min(x.low for x in pre)
    if hi-lo>2.8*a or b.high-b.low>2.2*a:return None
    for s,level,anchor in ((1,hi,lo),(-1,lo,hi)):
        if not (.10*a<=s*(b.close-level)<=.65*a and .55*a<=s*(b.close-b.open)<=1.6*a and s*(b.close-(b.high+b.low)/2)>=.20*a):continue
        # M5 context may be neutral / transitioning but not strongly opposing.
        net=s*(m5[-1].close-m5[-3].close);last=s*(m5[-1].close-m5[-1].open)
        beyond=s*(b.close-(max(x.high for x in m5[-3:]) if s==1 else min(x.low for x in m5[-3:])))>=.05*a5
        if last<-.65*a5 or net<-.60*a5 or (net<.10*a5 and not beyond):continue
        return dict(side=s,anchor=anchor,atr=a,ref=b.close,level=level,known=b.ts+60000,bar_ts=b.ts,tf='M1')
    return None


def _geometry(sc,base,spec,ctx,trig,m15,h1,route,quote,limit,defer_target=False):
    s=trig['side'];tick=float(base['tick']);a=trig['atr'];anchor=trig['anchor']
    entry=directional_round(trig['level'] if limit else quote,tick,-s if limit else s)
    if entry<=0 or s*(entry-anchor)<=0:return None,'ENTRY_INVALID'
    # Same asset minimum, structural buffer and ATR floor as the control.
    # M5 structure also protects the larger local swing; no artificial widening.
    floor=max(float(spec['min_stop_pct'])*entry,1.35*a,.35*ctx['atr'],2*tick)
    dist=max(floor,s*(entry-anchor)+max(.25*a,2*tick))
    stop=directional_round(entry-s*dist,tick,-s);risk=s*(entry-stop)
    if stop<=0 or risk<=tick or risk/entry>float(spec['max_stop_pct']) or float(base['ask'])-float(base['bid'])>.20*risk:return None,'STOP_OR_SPREAD'
    # Do not project a target through the nearest prominent opposing pivot.
    # New entry routes use the first target, independently of control TP extensions.
    pad=max(tick,.08*ctx['atr'])
    # Input series already consist of closed bars at decision time.
    levels=[s*(p-entry) for p in pivots(m15[-96:],s,prominence=.65*ctx['atr'])+pivots(h1[-36:],s,prominence=ctx['atr']) if s*(p-entry)>pad]
    distance=min(2.5*risk,max(0.,min(levels)-pad)) if levels else 2.5*risk
    tp=directional_round(entry+s*distance,tick,-s)
    order='LIMIT' if limit else 'MARKET';costs=rates(base['symbol'],order)
    fee=(costs['entry_fee_rate']+costs['exit_fee_rate'])/2;slip=(costs['entry_slip_rate']+costs['exit_slip_rate'])/2
    c={**base,**costs,'entry':entry,'stop':stop,'tp':tp,'risk':risk,'fee_rate':fee,'slippage_rate':slip,'spread_cost_rate':st.EXTRA_SPREAD+(float(base['ask'])-float(base['bid']))/(2*entry)}
    rr=s*(tp-entry)/risk;net=rr-cost_r(c,tp,partial=False);loss=1+cost_r(c,stop,partial=False)
    if tp<=0 or rr<=0:return None,'NEAR_LIQUIDITY_OR_COST'
    if rr<1.8-1e-8 or net/loss<1.5:
        if not defer_target:return None,'NEAR_LIQUIDITY_OR_COST'
        c['v1684_deferred_target']=True
    known=trig['known'];event=signal_event_key(base['symbol'],s,known)
    c.update(status='READY',status_ua=LABELS[route],reason_ua=LABELS[route],side=s,side_ua='LONG' if s==1 else 'SHORT',setup=route,setup_ua=LABELS[route],family='TREND_PULLBACK' if route in (SHORT,RETEST) else 'STRUCTURE_CONTINUATION' if route==STRUCTURE else 'EARLY_STRUCTURE_SHIFT',regime=ctx['state'],order_type=order,model_schema=MODEL_SCHEMA,alpha_execution=True,alpha_limit_strict=True,signal_id=f"{base['symbol']}:{s}:{route}:{trig['bar_ts']}:{order}",signal_event_key=event,signal_known_ts=known,trigger_tf=trig['tf'],trigger_ts=trig['bar_ts'],trigger_offset=(base['quote_ts']-known)//60000,score=82,rank_score=0.,rr=rr,net_rr=net,net_rr_estimate=net,valid=True,rejection_codes=[],research_variant=None,geometry_reason=None,target_kind='CONFIRMED_LIQUIDITY' if levels and distance<2.5*risk else 'VOLATILITY_PROJECTION',risk_multiplier=1.,tp1_enabled=False,time_stop_enabled=False,idea_review_enabled=False,limit_ttl_min=6,maker_pullback=limit,reference=trig['ref'],retest_level=trig['level'],structural_stop=anchor,trail_atr_m5=max(tick,sc.atr(m15[-2:])),sizing=sc.compute_sizing(entry,stop,tp,deposit=100.,risk_pct=3.,max_leverage=5.))
    return c,'READY'


def select(sc,base,consumed,now,*,m1,m5,m15,h1,spec,defer_target=False):
    """Return one candidate per new route and independent diagnostics.
    Revalidate quote, all intervening M1 bars, anchor, trigger age and chase.
    """
    reasons={r:'NO_PATTERN' for r in ROUTES};out=[]
    tick=float(base.get('tick') or 0);quote_ts=base.get('quote_ts',0)
    if not (math.isfinite(tick) and tick>0 and base.get('quote_valid') and base.get('analysis_fresh') and base.get('trend_tick_valid') and base.get('contract_spec') and 0<=now-quote_ts<=60000):return [],dict.fromkeys(ROUTES,'DATA_UNAVAILABLE')
    bid,ask=float(base['bid']),float(base['ask'])
    m=closed_prefix(m1,60000,now);five=closed_prefix(m5,300000,now);fifteen=closed_prefix(m15,900000,now);hour=closed_prefix(h1,3600000,now)
    ctx=st.context(fifteen,hour,now)
    if not (0<bid<=ask and math.isfinite(ask) and ctx and st.valid_bars(m,60000,26) and 0<=now-m[-1].ts-60000<60000):return [],dict.fromkeys(ROUTES,'DATA_UNAVAILABLE')
    def validate(route,t,old,limit=False):
        s=t['side'];a=t['atr'];q=ask if s==1 else bid;known=t['known'];age=now-known
        if not 0<=age<(180000 if t['tf']=='M1' else 600000):return None,'STALE_TRIGGER'
        event=signal_event_key(base['symbol'],s,known)
        if event in consumed:return None,'CONSUMED'
        # Contiguous observation after the trigger. No intervening anchor break,
        # reversal or severe opposite impulse. M5 route needs no M1 pattern.
        later=[x for x in m if x.ts>=known]
        if [x.ts for x in later]!=list(range(known,now-now%60000,60000)):return None,'DATA_GAP_AFTER_TRIGGER'
        if s*(q-t['anchor'])<=0 or any(s*((x.low if s==1 else x.high)-t['anchor'])<=0 for x in later):return None,'INVALIDATED'
        a1=max(tick,sc.atr(m[:-1]))
        if s*(m[-1].close-m[-1].open)<-.85*a1:return None,'OPPOSITE_IMPULSE'
        if route!=IGNITION and (old['side']!=s or ctx['side']!=s or old['state']=='FLAT' or ctx['state']=='FLAT'):return None,'TREND_OR_REGIME_CHANGED'
        if limit:
            distance=s*(q-t['level']);displacement=s*(q-t['ref'])
            if not max(2*tick,.10*a)<=distance<=1.0*a or not -.35*a<=displacement<=.95*a:return None,'RETEST_NOT_REACHABLE'
        elif abs(q-t['ref'])>.65*a:return None,'CHASE_OR_REVERSED'
        c,reason=_geometry(sc,base,spec,old,t,fifteen,hour,route,q,limit,defer_target)
        if c and (c['signal_id'] in consumed):return None,'CONSUMED'
        # Do not place a pending limit if the market already traversed its target.
        if c and any(s*((x.high if s==1 else x.low)-c['tp'])>=0 for x in later):return None,'MOVE_SPENT'
        return c,reason
    # Examine M1 confirmations newest first; a 120s cycle can miss a bar.
    for offset in (0,1,2):
        p=m[:-offset] if offset else m;known=p[-1].ts+60000
        old=st.context(fifteen,hour,known)
        if not old:continue
        if SHORT not in {x['setup'] for x in out}:
            t=short_pullback(p,old['side'],tick,sc.atr)
            if t:
                c,r=validate(SHORT,t,old);reasons[SHORT]=r
                if c:out.append(c)
        if RETEST not in {x['setup'] for x in out}:
            t=short_pullback(p,old['side'],tick,sc.atr)
            if not t:
                v=st.micro_pullback(p,old['side'],tick,sc.atr)
                if v:t={**v,'side':old['side'],'level':(p[-2].high+p[-2].low)/2,'bar_ts':p[-1].ts,'tf':'M1'}
            if t:
                c,r=validate(RETEST,t,old,True);reasons[RETEST]=r
                if c:out.append(c)
        if IGNITION not in {x['setup'] for x in out}:
            t=ignition(p,closed_prefix(five,300000,known),tick,sc.atr)
            if t:
                c,r=validate(IGNITION,t,old);reasons[IGNITION]=r
                if c:out.append(c)
    # M5 alternative: local closed structure, without mandatory micro-pullback.
    if not st.valid_bars(five,300000,16):reasons[STRUCTURE]='DATA_UNAVAILABLE'
    if not st.valid_bars(five,300000,4):reasons[IGNITION]='DATA_UNAVAILABLE'
    for offset in (0,1):
        p=five[:-offset] if offset else five
        if not p:continue
        old=st.context(fifteen,hour,p[-1].ts+300000)
        if not old:continue
        t=m5_structure(p,old['side'],tick,sc.atr)
        if t:
            c,r=validate(STRUCTURE,t,old);reasons[STRUCTURE]=r
            if c:out.append(c);break
    return out,reasons
