"""Alpha challenger policies. No H1 policy changes, no real execution.
All values available at the decision timestamp. Profiles are isolated research books.
"""
from __future__ import annotations
import math
from mexc_opportunity import objective,cost_r
from mexc_evidence import active_estimate
from mexc_portfolio_intelligence import size as contract_size

PROFILES=('CONTROL','META_OFF','ENTRY_CONTEXT','NET_USD','FAMILY_EXIT','EXECUTION','COMBINED','COMBINED_META_OFF','ROUTE_EDGE','ROUTE_EDGE_SELECT')
CONTEXT={'ENTRY_CONTEXT','COMBINED','COMBINED_META_OFF'}
USD={'NET_USD','COMBINED','COMBINED_META_OFF'}
EXITS={'FAMILY_EXIT','COMBINED','COMBINED_META_OFF'}
EXEC={'EXECUTION','COMBINED','COMBINED_META_OFF','ROUTE_EDGE','ROUTE_EDGE_SELECT'}
ROUTE_PROFILES={'ROUTE_EDGE','ROUTE_EDGE_SELECT'}
NO_META={'META_OFF','COMBINED_META_OFF'}
FAMILY_EXITS={
 'LIQUIDITY_SWEEP':'FAST_REVIEW','TREND_PULLBACK':'STRUCTURAL','BREAKOUT_RETEST':'STRUCTURAL',
 'MOMENTUM':'FAST_REVIEW','FAILED_BREAKOUT':'STRUCTURAL','EXHAUSTION':'STRUCTURAL',
 'EARLY_STRUCTURE_SHIFT':'STRUCTURAL','COUNTERTREND_WAVE':'SHADOW_STRUCTURAL','STRUCTURE_CONTINUATION':'SHADOW_STRUCTURAL'}

def clip(x,lo,hi):return max(lo,min(hi,x))

def entry_context(c,m1,m5,now,price,atr_fn):
    """Signed M1 reaction, rejection wick, extension, level acceptance and freshness.
    No need for H1 alignment or future candle. Both directions symmetric.
    """
    m1=[b for b in m1 if b.ts+60000<=now];m5=[b for b in m5 if b.ts+300000<=now]
    side=int(c['side']);tf=c['trigger_tf'];trigger=c.get('trigger_ts');base=m1 if tf=='M1' else m5
    seq=[b for b in base if trigger is not None and b.ts<=trigger];a=max(float(c['tick']),atr_fn(seq[:-1]) if len(seq)>2 else float(c['risk']));a1=max(float(c['tick']),atr_fn(m1[:-1]) if len(m1)>2 else a)
    last=seq[-1] if seq else None;level=c.get('retest_level');ref=float(c.get('reference') or c['entry']);q=m1[-3:]
    strength=0.;wick=0.;body=0.;leg=0.
    if last:
        w=max(last.high-last.low,float(c['tick'])); strength=clip(side*(last.close-(last.high+last.low)/2)/w+.5,0,1)
        wick=(last.high-max(last.open,last.close))/w if side==1 else (min(last.open,last.close)-last.low)/w
        body=side*(last.close-last.open)/a
        if len(seq)>=7:leg=side*(seq[-2].close-seq[-7].close)/a
    reaction=side*(q[-1].close-q[0].open)/a1 if q else 0.
    post=[b for b in m1 if b.ts>=c.get('signal_known_ts',now)]
    retrace=max(0.,side*(ref-price))/a1
    adverse=side*(q[-1].close-q[-1].open)/a1 if q else 0.
    extension=max(0.,side*(price-ref))/a
    level_lost=bool(level is not None and post and side*(price-level)<-.15*a and side*(post[-1].close-level)<-.15*a)
    exhaustion=clip(max(0.,leg-2.2)/2.5+.7*wick+max(0.,-reaction)*.2+max(0.,-adverse)*.15,0,1.5)
    acceptance=clip((side*(price-level)/a+.15)/.6,0,1) if level is not None else .5
    quality=clip(.45*strength+.25*clip(reaction/2+.5,0,1)+.30*acceptance-.30*exhaustion-.15*clip(extension,0,1),0,1)
    return {'quality':quality,'exhaustion':exhaustion,'level_lost':level_lost,'reaction_atr':reaction,'extension_atr':extension,'retrace_atr':retrace,'body_atr':body,'leg_atr':leg,'wick':wick}

def execution_size(pick,memory,budget,reserved):
    """Downward contract rounding, same total risk/notional caps as control."""
    pick.pop('alpha_execution_reason',None)
    if budget is None:
        pick['alpha_execution_reason']='INVALID_INPUT_OR_BUDGET';return None
    used_r,used_n=reserved(memory);old=float((pick.get('sizing') or {}).get('position_usdt') or 0);e=float(pick['entry']);st=float(pick['stop']);d=abs(e-st)
    if budget.get('resize_request') and e>0 and d>0:
        old=min(budget['notional_usd'],budget['risk_usd']*max(0.,min(1.,float(pick.get('risk_multiplier',1.))))*e/d)
    if not all(math.isfinite(x) and x>0 for x in (old,e,d)) or not all(math.isfinite(x) for x in (used_r,used_n)):
        pick['alpha_execution_reason']='INVALID_INPUT_OR_BUDGET';return None
    meta=pick.get('meta') or {};fraction=1/3+ (min(1/6,max(0.,float(meta.get('expected_r_estimate') or 0)*.25)) if meta.get('effective_n',0)>=8 else 0.)
    if pick.get('alpha_profile') in ('COMBINED','COMBINED_META_OFF','ROUTE_EDGE','ROUTE_EDGE_SELECT'):
        fraction=min(.5,max(1/3,fraction));old*=float(pick.get('alpha_risk_weight',1.))
    if budget.get('flex_allocation'):fraction=1.
    cap_r=min(budget['risk_usd']*fraction,budget['risk_usd']-used_r)
    if str(pick.get('alpha_profile','')).startswith('ST_M15_'):
        cap_r=min(cap_r,budget['risk_usd']*clip(float(pick.get('risk_multiplier',1.)),0.,1.))
    cap_n=min(old,budget['notional_usd']*fraction,budget['notional_usd']-used_n)
    # Match the existing conservative reservation formula on both sides.
    cost_pct=(float(pick.get('fee_rate',0))+float(pick.get('slippage_rate',0)))*(2+d/e)+float(pick.get('spread_cost_rate',0))*(1+d/e)
    exact_cost=cost_r(pick,st,partial=False)*d/e
    cost_pct=max(cost_pct,exact_cost)
    z,reason=contract_size(e,st,cap_r,cap_n,cost_pct*e/(e+st),pick.get('contract_spec'),require_contract=True)
    if z is None:
        pick['alpha_execution_reason']=reason;return None
    return {**(pick.get('sizing') or {}),**({'deposit_usdt':budget['deposit_usdt'],'risk_pct':budget['risk_pct'],'max_leverage':budget['max_leverage']} if budget.get('risk_policy')=='EQUITY_CAPPED' else {}),'position_usdt':z['notional'],'risk_usd':z['risk_usd'],'effective_leverage':round(z['notional']/budget['deposit_usdt'],4),'target_profit_usd':z['qty']*abs(float(pick['tp'])-e),'portfolio_reserved_risk_usd':z['reserve_usd'],'contracts':z['contracts'],'contract_size':z['contract_size'],'contract_step':z['contract_step'],'portfolio_capped':True}

def select(base,candidates,history,consumed,now,profile,*,m1,m5,atr_fn,contract=None,available_risk=None,route_evidence=None,policy_adjust=None):
    if profile not in PROFILES:raise ValueError('Unknown alpha profile')
    last=max((h.get('closed_ts',0) for h in history if h.get('symbol')==base['symbol']),default=0);out=[]
    a5=atr_fn(m5);phase=base.get('market_state',{}).get('phase');price=float(base['price'])
    for raw in candidates:
        c=dict(raw);reasons=list(c.get('rejection_codes') or [])
        if c.get('signal_id') in consumed or c.get('signal_event_key') in consumed:reasons.append('SIGNAL_CONSUMED')
        if c.get('signal_known_ts',now)<=last:reasons.append('SIGNAL_BEFORE_LAST_EXIT')
        # Alternate passive route was originally generated only for a READY market thesis.
        alt='альтернативний ретест LIMIT' in str(c.get('reason_ua',''))
        if alt and ('SIGNAL_CONSUMED' in reasons or 'SIGNAL_BEFORE_LAST_EXIT' in reasons):continue
        meta=active_estimate(history if profile not in NO_META else [],{**c,'symbol':base['symbol']},now);c['meta']=meta
        raw_rank=objective(meta,c['score'],c['net_rr'],c['order_type'],c['rvol'],phase,c['side'])
        if alt:raw_rank-=.04+c['side']*((base['ask'] if c['side']==1 else base['bid'])-c['entry'])/max(a5,c['tick'])*.04
        rank=round(raw_rank,4 if alt else 3)
        if profile in CONTEXT and c['family'] in ('MOMENTUM','BREAKOUT_RETEST'):
            f=entry_context(c,m1,m5,now,price,atr_fn);c['alpha_context']=f
            if f['level_lost']:reasons.append('ALPHA_LOCAL_LEVEL_LOST')
            rank+=.24*(f['quality']-.5)-.12*f['exhaustion']
            c['alpha_risk_weight']=clip(.65+.55*f['quality']-.15*f['exhaustion'],.45,1.)
        if profile in ROUTE_PROFILES:
            if route_evidence is None:raise ValueError('Missing resolved route evidence')
            evidence=route_evidence.estimate(c,base['symbol'],now);c['alpha_route_evidence']=evidence
            ev=evidence['expected_r'];rank=.75*ev+.25*meta['expected_r_estimate']+.5*(raw_rank-meta['expected_r_estimate'])
            if profile=='ROUTE_EDGE_SELECT' and evidence['effective_route_n']>=12 and ev<-.10:
                reasons.append('NEGATIVE_ROUTE_EVIDENCE_RESEARCH')
            c['alpha_risk_weight']=clip(1.+ev,.5,1.)
        if profile in EXITS and FAMILY_EXITS.get(c['family'])=='FAST_REVIEW':
            c.update(c.get('shadow_exit_policy') or {});c['alpha_exit_policy']='FAST_REVIEW'
        if profile in EXEC:
            c['alpha_execution']=True;c['alpha_limit_strict']=True;c['contract_spec']=contract
        if profile in USD:
            # A prior is not calibrated probability. Expected net R already includes fees;
            # use estimated executable risk to express the rank in USDT, and a modest cost
            # efficiency adjustment when data are scarce. Do not add a hard edge gate.
            rr=float(c.get('risk') or 0);r_usd=float((c.get('sizing') or {}).get('risk_usd') or 0.)
            r_usd=min(r_usd,1.5 if profile in EXEC else 1.,available_risk if available_risk is not None else math.inf)
            if rr>0:r_usd=min(r_usd,max(0.,float((c.get('sizing') or {}).get('position_usdt') or 0)*rr/float(c['entry'])))
            costs=cost_r(c,c['entry'],partial=False) if rr>0 else 1.
            rank=(rank-.15*min(1.,costs))*r_usd
        if policy_adjust is not None:
            rank,reasons=policy_adjust(c,rank,reasons)
        c['rank_score']=rank;c['rejection_codes']=list(dict.fromkeys(reasons));c['status']='WATCH' if reasons else 'READY'
        if profile!='CONTROL' and profile!='META_OFF':c['alpha_profile']=profile
        if c.get('status')=='READY':c['status_ua']='ЛІМІТКА ГОТОВА' if c['order_type']=='LIMIT' else f"ВХІД ЗАРАЗ ({c['trigger_tf']})"
        else:c['status_ua']='СПОСТЕРЕЖЕННЯ'
        out.append(c)
    if not out:return base
    out.sort(key=lambda c:(c['status']=='READY',c['rank_score'],c['net_rr_estimate']),reverse=True)
    best={**base,**out[0],'candidate_count':len(out),'be_trigger':None};best['tp1']=best.get('tp1') if best.get('tp1_enabled') else None
    return best


def prepare_live_execution(item):
    """Only new entries get execution guard. Never modifies an existing active position."""
    if item.get('status')=='READY':
        item.update(alpha_execution=True,alpha_limit_strict=True,alpha_profile='EXECUTION')
    return item
