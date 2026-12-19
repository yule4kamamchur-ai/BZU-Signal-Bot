"""Causal OHLCV structure proxies, not knowledge of institutional orders.
M5/M15/H1/H4 zones, independent of SuperTrend. PAPER only.
"""
from __future__ import annotations
import math
import os

def two_step_enabled():
    return os.getenv('BZU_SMC_TWO_STEP_LIMIT','true').lower() in ('true','1','yes')
from mexc_direction import contiguous, scale, signal_event_key
from mexc_geometry import directional_round
from mexc_opportunity import rates, cost_r
from mexc_potential_v1684 import complete

ROUTES=('SMC_ORDER_BLOCK','SMC_FVG','SMC_ACCUMULATION','SMC_SWEEP_MSS')
LABELS=dict(zip(ROUTES,('Order block / BOS','FVG / imbalance','Accumulation / distribution','Liquidity sweep / MSS')))
STEPS=(300000,900000,3600000,14400000)


def structure_map(series,now,tick):
    """Closed-bar zones. A displacement must break a preceding range for OB;
    a three-bar gap is an imbalance proxy, not direct order-flow information.
    Keep only zones whose distal edge has not been breached after creation.
    """
    out=[]
    for step,source in zip(STEPS,series[1:]):
        rows=complete(source,step,now)[-180:]
        for i in range(16,len(rows)):
            pre=rows[i-12:i];b=rows[i];a=scale(rows[max(0,i-15):i]);post=rows[i+1:]
            if not a or not contiguous(rows[i-12:i+1],step,13):continue
            hi=max(x.high for x in pre[-6:]);lo=min(x.low for x in pre[-6:]);known=b.ts+step
            # Require complete observation since formation; no fabricated bars.
            if post and not contiguous([b]+post,step,len(post)+1):continue
            for s in (1,-1):
                def add(kind,low,high):
                    if high-low<tick or low<=0:return
                    if any((x.low<low-tick if s==1 else x.high>high+tick) for x in post):return
                    hits=sum(x.low<=high and x.high>=low for x in post)
                    out.append(dict(kind=kind,side=s,low=low,high=high,known=known,step=step,touches=hits,atr=a))
                edge=hi if s==1 else lo
                bos=s*(b.close-edge)>=.08*a and s*(b.close-b.open)>=.65*a and s*(b.close-(b.high+b.low)/2)>=.15*a
                if bos:
                    opposite=next((x for x in reversed(pre[-5:]) if s*(x.close-x.open)<0),None)
                    if opposite:add('ORDER_BLOCK',opposite.low,opposite.high)
                    # A completed compression followed by displacement; side is a breakout hypothesis.
                    if hi-lo<=3*a:add('ACCUMULATION',lo,hi)
                x,y=rows[i-2:i]
                f_lo,f_hi=(x.high,b.low) if s==1 else (b.high,x.low)
                if f_hi-f_lo>=max(2*tick,.12*a) and s*(y.close-y.open)>=.65*a and s*(b.close-x.close)>.5*a:
                    add('FVG',f_lo,f_hi)
                # Sweep of recent swing liquidity then close back inside and through the prior bar extreme (local shift proxy).
                wick=b.low if s==1 else b.high;level=lo if s==1 else hi
                if s*(level-wick)>=.12*a and s*(b.close-level)>=.12*a and s*(b.close-b.open)>=.4*a and s*(b.close-(pre[-1].high if s==1 else pre[-1].low))>tick:
                    low,high=(wick,min(b.open,b.close)) if s==1 else (max(b.open,b.close),wick)
                    add('SWEEP_MSS',low,high)
    # Keep recent live zones and bound the number per type/scale/direction.
    counts={};kept=[]
    for z in sorted(out,key=lambda z:z['known'],reverse=True):
        key=(z['kind'],z['step'],z['side']);n=counts.get(key,0)
        if n>=5:continue
        counts[key]=n+1;kept.append(z)
    return kept


def select(sc,base,series,spec,now,consumed,zones,local=None):
    """Independent entries: market only after local rejection, otherwise a
    resting retest at a reachable, unmitigated structural zone.
    No required M1 pullback or M15/H1 agreement. Never chase a displacement.
    """
    reasons=dict.fromkeys(ROUTES,'SMC_NO_LIVE_ZONE');out=[]
    m=complete(series[0],60000,now);five=complete(series[1],300000,now)
    tick=float(base['tick']);bid=float(base['bid']);ask=float(base['ask'])
    if not (base.get('quote_valid') and base.get('analysis_fresh') and base.get('trend_tick_valid') and base.get('contract_spec') and 0<=now-base.get('quote_ts',0)<=60000 and 0<tick and 0<bid<=ask and contiguous(m,60000,15) and contiguous(five,300000,15) and 0<=now-m[-1].ts-60000<60000):return [],dict.fromkeys(ROUTES,'DATA_UNAVAILABLE')
    a1=scale(m[:-1]);a5=scale(five)
    if not a1 or not a5:return [],dict.fromkeys(ROUTES,'DATA_UNAVAILABLE')
    b=m[-1];known=b.ts+60000
    # Preserve both directions when distinct zones provide independently valid ideas.
    ranked=[]
    for z in zones:
        s=z['side'];route='SMC_'+z['kind'];q=ask if s==1 else bid;lo,hi=z['low'],z['high'];prox=hi if s==1 else lo;distal=lo if s==1 else hi
        if now-z['known']>min(48*3600000,12*z['step']):continue
        if s*(q-distal)<=tick:continue
        # Do not reuse a zone invalidated during its current higher-TF candle.
        recent=[x for x in m if x.ts>=z['known']]
        if any(s*((x.low if s==1 else x.high)-distal)<-tick for x in recent):continue
        if s*(b.close-b.open)<-.8*a1:reasons[route]='OPPOSITE_IMPULSE';continue
        def reacts(bar,atr):
            return (bar.ts>=z['known'] and bar.low<=hi+tick and bar.high>=lo-tick and s*(bar.close-bar.open)>=.20*atr and s*(bar.close-(lo+hi)/2)>=0 and abs(q-bar.close)<=.65*atr and s*(q-prox)<=.65*atr)
        reaction1=reacts(b,a1)
        b5=five[-1];known5=b5.ts+300000
        later=[x for x in m if x.ts>=known5]
        reaction5=(0<=now-known5<600000 and [x.ts for x in later]==list(range(known5,now-now%60000,60000)) and reacts(b5,a5))
        reaction=reaction1 or reaction5
        confirm=known if reaction1 or not reaction5 else known5
        trigger=b if reaction1 or not reaction5 else b5
        tf='M1' if reaction1 or not reaction5 else 'M5'
        prior_post=[x for x in five[-4:] if x.ts>=z['known'] and x.ts<trigger.ts]
        ref_atr=max(a5,float(z.get('atr') or 0.))
        overextended=(
            z['kind'] in ('ACCUMULATION','ORDER_BLOCK')
            and reaction
            and len(prior_post)>=2
            and max(s*((x.high if s==1 else x.low)-prox) for x in prior_post)>1.35*ref_atr
        )
        if overextended:
            reaction=False
        mid=directional_round((lo+hi)/2,tick,-s)
        passive_level=mid if (overextended or z['kind']=='FVG') else prox
        if z['kind']=='FVG' and local is not None and (z['step'] not in (900000,3600000) or (local.get('er') and float(local.get('er') or 0)<.45)) and not reaction:
            reasons[route]='SMC_FVG_CHOP_FILTER';continue
        passive=(overextended or (z['touches']==0 and not any(x.low<=hi and x.high>=lo for x in recent))) and max(2*tick,.08*a5)<=s*(q-passive_level)<=1.25*a5
        # A passive old zone against an established local leg is a watch idea;
        # an observed reversal/reaction may still qualify. No HTF direction veto.
        if passive and not reaction and local and local.get('side')==-s:
            reasons[route]='SMC_COUNTER_LOCAL_WAIT_REACTION';continue
        if not reaction and not passive:
            reasons[route]='SMC_IMPULSE_EXHAUSTED' if overextended else 'SMC_WAIT_RETEST';continue
        order='MARKET' if reaction else 'LIMIT';prox_e=directional_round(q if reaction else passive_level,tick,s if reaction else -s)
        anchor=distal;floor=max(float(spec['min_stop_pct'])*prox_e,2*tick,.8*a5)
        stop=directional_round(prox_e-s*max(floor,s*(prox_e-anchor)+max(2*tick,.15*a5)),tick,-s);prox_d=s*(prox_e-stop)
        if prox_e<=0 or stop<=0 or prox_d<=0 or prox_d/prox_e>float(spec['max_stop_pct']) or ask-bid>.20*prox_d:reasons[route]='STOP_OR_SPREAD';continue
        # v17.7 two-step LIMIT (distal -> prox) for ACCUMULATION / ORDER_BLOCK only; FVG untouched.
        two_step=False;distal_e=directional_round(distal,tick,-s)
        if (two_step_enabled() and order=='LIMIT' and not overextended
                and z['kind'] in ('ACCUMULATION','ORDER_BLOCK')
                and distal_e>0 and s*(q-distal_e)>=2*tick
                and s*(prox_e-distal_e)>=tick and s*(distal_e-stop)>=max(2*tick,float(spec['min_stop_pct'])*distal_e)
                and ask-bid<=.20*s*(distal_e-stop)):
            e=distal_e;d=s*(distal_e-stop);two_step=True
        else:
            e=prox_e;d=prox_d
        # Provisional geometry is NOT a permitted target. Actual TP must be an observed level.
        tp=directional_round(e+s*2.5*d,tick,-s)
        if tp<=0:continue
        ident=f"{base['symbol']}:{s}:{route}:{z['step']}:{z['known']}:{order}"
        event=signal_event_key(base['symbol'],s,confirm if reaction else z['known'])
        if ident in consumed or event in consumed:reasons[route]='CONSUMED';continue
        fees=rates(base['symbol'],order);rr=s*(tp-e)/d
        c={**base,**fees,'side':s,'entry':e,'stop':stop,'risk':d,'tp':tp,'tick':tick,'order_type':order,'fee_rate':(fees['entry_fee_rate']+fees['exit_fee_rate'])/2,'slippage_rate':(fees['entry_slip_rate']+fees['exit_slip_rate'])/2,'spread_cost_rate':.0004+(ask-bid)/(2*e),'status':'READY','side_ua':'LONG' if s==1 else 'SHORT','status_ua':LABELS[route],'reason_ua':LABELS[route],'research_variant':None,'setup':route,'setup_ua':LABELS[route],'family':'LIQUIDITY_SWEEP' if z['kind']=='SWEEP_MSS' else 'BREAKOUT_RETEST','regime':'TRANSITION','signal_id':ident,'signal_event_key':event,'signal_known_ts':confirm,'trigger_tf':tf,'trigger_ts':trigger.ts,'rr':rr,'score':82,'valid':True,'rejection_codes':[],'structural_stop':anchor,'reference':q,'retest_level':passive_level,'alpha_limit_strict':True,'limit_ttl_min':6,'maker_pullback':not reaction,'trail_atr_m5':a5,'risk_multiplier':1.,'v1684_deferred_target':True,'v1686_zone':z,'target_kind':'SMC_PLACEHOLDER',**({'v177_two_step_limit':True,'v177_limit_stage':'DISTAL','v177_distal_entry':distal_e,'v177_prox_entry':prox_e,'v177_prox_risk':prox_d} if two_step else {})}
        c['net_rr']=c['net_rr_estimate']=rr-cost_r(c,tp,partial=False)
        ranked.append((not reaction,abs(q-prox)/a5,-z['step'],-z['known'],c))
    seen=set()
    for *_,c in sorted(ranked,key=lambda v:v[:4]):
        key=(c['setup'],c['side'])
        if key in seen:continue
        seen.add(key);out.append(c);reasons[c['setup']]='READY'
    return out,reasons


def analogue_edge(forecast,z,meta,features):
    """Conservative PAPER-only alternative to isolated policy cold start.
    Choose horizon by ATR distance BEFORE looking at outcomes, use one horizon,
    count all non-TP paths as losses; never call a smoothed rate actual evidence.
    Wilson 90% one-sided lower bound; no admission on zero hits or negative prior.
    """
    if not features or (meta.get('n',0)>=3 and meta.get('effective_n',0)>=.5 and meta.get('expected_r',0)<=0):return None
    dist=features.get('target_atr',0)
    if not math.isfinite(dist) or dist<=0:return None
    horizon='60' if dist<=3 else '240' if dist<=8 else '1080'
    f=forecast.get(horizon)
    if not f:return None
    n=f['n'];hits=f['tp'];loss=z['portfolio_reserved_risk_usd'];gain=z['v168_net_tp_usd']
    if n<8 or hits<2 or not 0<hits<=n or not 0<loss<=5 or gain<7:return None
    q=hits/n;v=1.281551565545
    lower=(q+v*v/(2*n)-v*math.sqrt(q*(1-q)/n+v*v/(4*n*n)))/(1+v*v/n)
    conditional=lower*gain-(1-lower)*loss
    if conditional<=0:return None
    return dict(horizon_min=int(horizon),n=n,hits=hits,p_lower=lower,expected_usd=meta['p_fill']*conditional,expected_r=conditional/max(z['risk_usd'],1e-12),method='PAPER_ANALOGUE_LOWER_BOUND')