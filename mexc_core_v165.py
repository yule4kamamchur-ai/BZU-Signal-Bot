"""Research-only structural cost floor, passive momentum and causal profit lock."""
from __future__ import annotations
import math
from mexc_geometry import geometry, directional_round
from mexc_opportunity import cost_r
from mexc_alpha_selection_v161 import select
from mexc_adaptive_alpha_v163 import momentum_evidence
CORE={'BREAKOUT_RETEST','TREND_PULLBACK','LIQUIDITY_SWEEP'}
MODES={'EQ3_FLOOR':{'floor'},'EQ3_LOCK':{'lock'},'EQ3_PASSIVE':{'passive'},'EQ3_EQUAL':{'equal'},'EQ3_CORE':{'floor','lock','passive','equal'},'EQ5_CORE':{'floor','lock','passive','equal'}}

def widen(c,spec,m15,h1):
    # Only valid original routes. Never move a stop inside invalidation or extend a known liquidity target.
    if spec is None or c.get('family') not in CORE or c.get('risk',0)<=0 or c['risk']/c['entry']>=.009 or not m15 or not h1:return c
    if spec['symbol'] in ('UKOIL_USDT','XPT_USDT'):return c
    g=geometry({**spec,'min_stop_pct':max(.009,float(spec['min_stop_pct']))},c,c['entry'],c['side'],c['tick'],c['atr_m5'],c['atr_m15'],m15,h1,c['fee_rate'],c['slippage_rate'],c.get('alignment_tier')=='ALIGNED',tp1_r=c.get('tp1_r',1.0))
    if not g['valid'] or g['risk']/c['entry']>.011+1e-12 or g['risk']<c['risk']:return c
    if c['side']*(c['stop']-g['stop'])<0:return c
    if c.get('target_kind')=='CONFIRMED_LIQUIDITY' and c['side']*(g['tp']-c['tp'])>0:g.update(tp=c['tp'],target_kind='CONFIRMED_LIQUIDITY')
    z={**c,**g,'trail_start_r':c['trail_start_r']};rr=z['side']*(z['tp']-z['entry'])/z['risk'];net=rr-cost_r(z,z['tp'],partial=False)
    if rr<g['min_rr']-1e-9 or net<1.15 or z['tp']<=0:return c
    z.update(rr=round(rr,2),net_rr=net,net_rr_estimate=net,v165_floor=True,v165_old_risk=c['risk'])
    return z

def choose(base,candidates,history,consumed,now,profile,*,m1,m5,atr_fn,contract,available_risk,flow=None,m15=None,h1=None,spec=None):
    flags=MODES[profile];out=[];m15=[b for b in (m15 or []) if b.ts+900000<=now];h1=[b for b in (h1 or []) if b.ts+3600000<=now]
    for raw in candidates:
        c=dict(raw);reasons=list(c.get('rejection_codes') or [])
        if not reasons and c.get('status')=='READY':
            if 'floor' in flags:c=widen(c,spec,m15,h1)
            if 'equal' in flags and c['family'] in CORE:c['risk_multiplier']=max(.7,float(c.get('risk_multiplier',1.)))
        out.append(c)
    passive=set()
    if 'passive' in flags:
        for c in out:
            if c.get('family')!='MOMENTUM' or c.get('rejection_codes') or c.get('status')!='READY' or c.get('order_type')!='LIMIT':continue
            f=momentum_evidence(c,m1,m5,now,float(base['price']),atr_fn)
            if not f['lost'] and not f['reversed_impulse']:passive.add(c['signal_id'])
    def adjust(c,rank,reasons):
        if reasons:return rank,reasons
        if 'passive' in flags and c['family']=='MOMENTUM':
            f=momentum_evidence(c,m1,m5,now,float(base['price']),atr_fn)
            if f['lost'] or f['reversed_impulse']:reasons.append('V165_CORE_LOCAL_BREAK_INVALIDATED')
            elif c['signal_id'] in passive and (f['fading'] or f['late']):
                if c['order_type']=='MARKET':reasons.append('V165_CORE_VALID_PASSIVE_ALTERNATIVE')
                else:c['limit_ttl_min']=min(8,float(c.get('limit_ttl_min',8)));rank+=.03
        return rank,reasons
    best=select(base,out,history,consumed,now,'EXECUTION',m1=m1,m5=m5,atr_fn=atr_fn,contract=contract,available_risk=available_risk,policy_adjust=adjust)
    if best.get('status')=='READY':
        best['alpha_profile']='V165_'+profile
        if 'lock' in flags and best.get('family') in CORE|{'MOMENTUM','FAILED_BREAKOUT'}:best['alpha_exit_policy']='V165_CORE_LOCK'
    return best

def protect(active,bar,stop,peak,end,tick,step):
    # Exact fee/spread-adjusted floor with known funding. Not guaranteed against gaps.
    if active.get('alpha_exit_policy')!='V165_CORE_LOCK' or step!=60000 or active.get('opened_ts') is None or end-step<active['opened_ts'] or peak<1.15 or active.get('tp1_hit'):return stop
    side=int(active['side']);e=float(active['entry']);risk=float(active['risk']);close=float(bar[3]);tp=float(active['tp'])
    in_rate=float(active.get('entry_fee_rate',active.get('fee_rate',0)))+float(active.get('entry_slip_rate',active.get('slippage_rate',0)))
    out_rate=float(active.get('exit_fee_rate',active.get('fee_rate',0)))+float(active.get('exit_slip_rate',active.get('slippage_rate',0)))+float(active.get('spread_cost_rate',0))
    fund=max(0.,float(active.get('funding_r',0.)))
    if not all(math.isfinite(x) for x in (e,risk,close,stop,peak,tick,tp,in_rate,out_rate,fund)) or risk<=0 or tick<=0 or side not in (-1,1) or not 0<=out_rate<1:return stop
    x=(side*e+in_rate*e+(.05+fund)*risk)/(side-out_rate);candidate=directional_round(x,tick,side)
    if candidate<=0 or side*(candidate-stop)<tick*.5 or side*(close-candidate)<max(2*tick,.15*risk) or side*(tp-candidate)<tick:return stop
    if side*(candidate-e)/risk-cost_r(active,candidate,partial=False)-fund<.05-1e-9:return stop
    active.update(be_armed=True,stop_effective_ts=end,trail_reason='V165_CORE_LOCK')
    return candidate
