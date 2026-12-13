"""Bounded, causal family ranking and flow confidence. PAPER challengers only.
The hand-specified scores are hypotheses, not calibrated probabilities.
"""
from __future__ import annotations
import math
from mexc_alpha_selection_v161 import select,entry_context,clip
from mexc_adaptive_alpha_v163 import momentum_evidence
from mexc_regime_v164 import regime_features,economic_geometry
from mexc_microstructure_v164 import fresh
from mexc_equity_v165 import limits
import mexc_core_v165 as core

# Same entry/exit policy in COST3, COST5 and COST5_FLEX; only sizing changes.
CONFIGS={'EQ3_CONTROL':(3.,False,'CONTROL'),'EQ3_FAMILY':(3.,False,'FAMILY'),
         'EQ3_COST':(3.,False,'COST'),'EQ5_COST':(5.,False,'COST'),
         'EQ5_FLEX':(5.,True,'COST'),'EQ3_FLOW':(3.,False,'FLOW')}
CONFIGS.update({k:(5. if k.startswith('EQ5') else 3.,False,'CORE_RESEARCH') for k in core.MODES})
CANDLE_PROFILES=tuple(k for k in CONFIGS if k!='EQ3_FLOW')
LIVE_PROFILES=('EQ3_CONTROL','EQ3_COST','EQ5_COST','EQ5_FLEX','EQ3_FLOW')

def budget(book,profile):
    pct,flex,_=CONFIGS[profile];return limits(book,pct=pct,flex=flex,resize=True)

def family_prior(history,now):
    """Shrink causal independent, reliable PAPER outcomes to zero. No global ban."""
    sums={};weights={};seen=set()
    for h in sorted(history,key=lambda h:h.get('closed_ts',0),reverse=True):
        if h.get('quality')!='OBSERVED_M1' or not isinstance(h.get('closed_ts'),int) or h['closed_ts']>=now or now-h['closed_ts']>21*86400000:continue
        key=h.get('signal_event_key') or h.get('trade_id')
        if not key or key in seen:continue
        try:r=float(h['net_r'])
        except (KeyError,ValueError,TypeError):continue
        if not math.isfinite(r):continue
        seen.add(key);f=h.get('family');w=2**(-(now-h['closed_ts'])/(7*86400000));weights[f]=weights.get(f,0.)+w;sums[f]=sums.get(f,0.)+w*clip(r,-2.,3.)
    return {f:sums[f]/(12.+weights[f]) for f in weights}

def flow_confidence(snapshot,now):
    s=fresh(snapshot,now)
    try:
        n=int(s['trade_count']);span=float(s['trade_window_ms']);imb=float(s['trade_imbalance'])
        if n<5 or not 0<=span<=30000 or not math.isfinite(imb) or abs(imb)>1:return 0.,None
        # No extrapolation to the entire two-minute interval. Sparse/burst-only data get low weight.
        return min(1.,n/30.)*min(1.,span/10000.)*max(0.,1.-(now-s['trade_ts'])/30000.),imb
    except (KeyError,TypeError,ValueError,OverflowError):return 0.,None

def choose(base,candidates,history,consumed,now,profile,*,m1,m5,atr_fn,contract,available_risk,flow=None,m15=None,h1=None,spec=None):
    if profile in core.MODES:
        return core.choose(base,candidates,history,consumed,now,profile,m1=m1,m5=m5,atr_fn=atr_fn,contract=contract,available_risk=available_risk,m15=m15,h1=h1,spec=spec)
    _,_,policy=CONFIGS[profile]
    kw=dict(m1=m1,m5=m5,atr_fn=atr_fn,contract=contract,available_risk=available_risk)
    if policy=='CONTROL':return select(base,candidates,history,consumed,now,'EXECUTION',**kw)
    if not candidates:return base
    f=regime_features(m1,now,float(base['tick']));priors=family_prior(history,now);confidence,imb=flow_confidence(flow,now) if policy=='FLOW' else (0.,None)
    def adjust(c,rank,reasons):
        if reasons:return rank,reasons
        family=c['family'];side=c['side'];aligned=f['side']==side;price=float(base['price']);g=economic_geometry(c,f)
        # Explicit modest family prior from development research; adapt only using this book's closed outcomes.
        rank+=.10*clip(priors.get(family,0.),-1.,1.)
        if family in ('FAILED_BREAKOUT','TREND_PULLBACK'):
            ctx=entry_context(c,m1,m5,now,price,atr_fn)
            rank+=.10+.10*(ctx['quality']-.5)
            if family=='FAILED_BREAKOUT':
                rank+=.06 if f['state'] in ('RANGE','TRANSITION') else 0.
                if ctx['level_lost']:rank-=.15
            else:
                rank+=.06 if f['state']=='TREND' and aligned else 0.
                rank-=.05*ctx['exhaustion']
        if policy in ('COST','FLOW'):
            rank-=.18*clip(g['cost_r'],0.,.75)
            if g['historical_reach_net_r'] is not None:rank+=.12*clip(g['historical_reach_net_r']-.8,-1.,1.)
            if family=='MOMENTUM':
                m=momentum_evidence(c,m1,m5,now,price,atr_fn)
                # Local invalidation already used by v16.4; no new higher-timeframe gate.
                if m['lost'] or m['reversed_impulse']:reasons.append('V165_LOCAL_BREAK_INVALIDATED')
                else:
                    rank+=.14*(m['quality']-.5)-.14*int(m['fading'] or m['late'])-.06*m['exhaustion']
                    if f['state']=='TRANSITION' and aligned and m['fresh']:rank+=.06
                    if f['state']=='RANGE':rank-=.08
            if imb is not None:rank+=.08*confidence*side*imb
        c['v165_economic']=g;c['v165_family_prior']=priors.get(family,0.);c['v165_flow_confidence']=confidence
        return rank,reasons
    # Keep existing research-only families and alternative retests in Shadow in this ablation.
    best=select(base,candidates,history,consumed,now,'EXECUTION',policy_adjust=adjust,**kw)
    if best.get('status')=='READY':
        best['alpha_profile']='V165_'+profile
        if policy in ('COST','FLOW') and best.get('family')=='MOMENTUM':best['alpha_exit_policy']='V163_M1_LOCK' if f['state']=='RANGE' else 'V163_M1_SWING'
    return best
