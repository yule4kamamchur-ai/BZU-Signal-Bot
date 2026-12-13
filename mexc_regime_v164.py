"""Causal candle regime and economic-potential challengers. PAPER only.
No fitted probabilities, no new hard direction/timeframe gate, no TP/SL widening.
"""
from __future__ import annotations
import math
from statistics import median
from mexc_alpha_selection_v161 import select,clip
from mexc_adaptive_alpha_v163 import choose as choose_v163, momentum_evidence
from mexc_opportunity import cost_r

PROFILES=('CONTROL','RETEST_SWING','ALPHA_CROSS_PRIOR','REGIME_ADAPTIVE','REGIME_FLOW')
CANDLE_PROFILES=PROFILES[:-1]
STEP=60000

def causal_bars(rows,now,n=60):
    rows=[b for b in rows if b.ts+STEP<=now][-n:]
    # Use only the contiguous suffix, never bridge a missing bar.
    j=len(rows)-1
    while j>0 and rows[j].ts-rows[j-1].ts==STEP:j-=1
    return rows[max(0,j):]

def regime_features(m1,now,tick):
    rows=causal_bars(m1,now,60)
    if len(rows)<48 or now-rows[-1].ts-STEP>120000:
        return {'state':'UNKNOWN','side':0,'efficiency':0.,'change':0.,'vol_ratio':1.,'scale':0.,'reach_up':None,'reach_down':None}
    # Robust prior scale excludes the last six bars; rapid drift is not used to normalize itself.
    scale=max(float(tick),median(b.high-b.low for b in rows[-48:-6]))
    closes=[b.close for b in rows];fast=closes[-1]-closes[-7];slow=(closes[-7]-closes[-25])/3
    path=sum(abs(y-x) for x,y in zip(closes[-25:-1],closes[-24:]));eff=abs(closes[-1]-closes[-25])/max(path,tick)
    change=(fast-slow)/scale;drift=fast/scale;vr=median(b.high-b.low for b in rows[-6:])/scale
    side=1 if drift>0 else -1 if drift<0 else 0
    if abs(change)>=2 and abs(drift)>=1.5 and (fast*slow<=0 or abs(slow)<scale*.5): state='TRANSITION'
    elif eff>=.45 and abs(drift)>=1.0 and fast*(closes[-1]-closes[-25])>0:state='TREND'
    elif abs(change)>=2 and fast*slow<0:state='TRANSITION'
    elif eff<=.25:state='RANGE'
    else:state='MIXED'
    # Descriptive directional excursion from past completed 12-minute windows.
    # Every window is already closed; normalized to its preceding close. Overlap
    # is intentional for a descriptive quantile, not an independent sample count.
    ups=[];downs=[]
    for i in range(1,len(rows)-11):
        p=rows[i-1].close;window=rows[i:i+12]
        ups.append(max(0.,max(b.high for b in window)-p));downs.append(max(0.,p-min(b.low for b in window)))
    def q75(xs):return sorted(xs)[int(.75*(len(xs)-1))]
    return {'state':state,'side':side,'efficiency':eff,'change':change,'vol_ratio':vr,'scale':scale,'reach_up':q75(ups),'reach_down':q75(downs)}

def economic_geometry(c,features):
    e,r,s,tp=map(float,(c['entry'],c['risk'],c['side'],c['tp']))
    if r<=0 or e<=0:raise ValueError('bad geometry')
    reach=features['reach_up' if s>0 else 'reach_down'];target=abs(tp-e)/r
    cr=cost_r(c,tp,partial=False)
    # Cost is an estimate under the configured model, not real execution.
    reachable=None if reach is None else min(target,reach/r)-cr
    return {'target_net_r':target-cr,'cost_r':cr,'historical_reach_net_r':reachable}

def choose(base,candidates,history,consumed,now,profile,*,m1,m5,atr_fn,contract,available_risk,flow=None):
    if profile in PROFILES[:3]:
        return choose_v163(base,candidates,history,consumed,now,profile,m1=m1,m5=m5,atr_fn=atr_fn,contract=contract,available_risk=available_risk)
    if profile not in PROFILES:raise ValueError(profile)
    if profile=='REGIME_FLOW':
        from mexc_microstructure_v164 import fresh
        flow=fresh(flow,now)
    if not candidates:return base
    f=regime_features(m1,now,float(base['tick']));allowed=[]
    for raw in candidates:
        c=dict(raw);reasons=list(c.get('rejection_codes') or [])
        if c.get('family')=='BREAKOUT_RETEST' and c.get('research_variant') in ('RETEST_12','MEMORY_RETEST'):
            c['experiment_variant']=c.pop('research_variant');reasons=[x for x in reasons if x!='RESEARCH_ONLY']
        c['rejection_codes']=reasons;c['status']='WATCH' if reasons else 'READY';allowed.append(c)
    def adjust(c,rank,reasons):
        if reasons:return rank,reasons
        side=c['side'];aligned=side==f['side'];family=c['family'];g=economic_geometry(c,f)
        c['v164_economic']=g;c['v164_regime']=f['state']
        # Bounded tie-breaking; do not confuse the observed reach with expected R.
        rank-=.12*clip(g['cost_r'],0.,.5)
        if g['historical_reach_net_r'] is not None:rank+=.09*clip(g['historical_reach_net_r']-.75,-1.,1.)
        if family=='MOMENTUM':
            m=momentum_evidence(c,m1,m5,now,float(base['price']),atr_fn)
            if m['lost'] or m['reversed_impulse']:reasons.append('V164_LOCAL_BREAK_INVALIDATED')
            else:
                rank+=.12*(m['quality']-.5)-.10*int(m['fading'] or m['late'])
                if f['state']=='TRANSITION' and aligned and m['fresh']:rank+=.08
                elif f['state']=='RANGE':rank-=.08
        elif family in ('BREAKOUT_RETEST','TREND_PULLBACK') and f['state']=='TREND' and aligned:rank+=.06
        elif family in ('FAILED_BREAKOUT','LIQUIDITY_SWEEP','EXHAUSTION') and f['state']=='RANGE':rank+=.06
        elif family=='EARLY_STRUCTURE_SHIFT' and f['state']=='TRANSITION' and aligned:rank+=.08
        if profile=='REGIME_FLOW' and flow and flow.get('trade_imbalance') is not None:
            # Snapshot only; sample-count confidence, no fabricated full-interval OFI.
            w=min(1.,flow['trade_count']/30.)
            rank+=.08*w*side*flow['trade_imbalance']
            c['v164_flow_used']=True
        return rank,reasons
    best=select(base,allowed,history,consumed,now,'EXECUTION',m1=m1,m5=m5,atr_fn=atr_fn,contract=contract,available_risk=available_risk,policy_adjust=adjust)
    if best.get('status')=='READY':
        best['alpha_profile']='V164_'+profile
        if best.get('family')=='MOMENTUM':best['alpha_exit_policy']='V163_M1_LOCK' if f['state']=='RANGE' else 'V163_M1_SWING'
    return best
