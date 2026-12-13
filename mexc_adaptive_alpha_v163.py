"""v16.3 research-only entry and M1 profit-protection policies.
No new global direction/timeframe restrictions. All features use closed bars.
The control uses the existing execution policy, without any of these adjustments.
"""
from __future__ import annotations
import math
from mexc_geometry import directional_round
from mexc_opportunity import cost_r
from mexc_alpha_selection_v161 import select, entry_context, clip

PROFILES = ('CONTROL','ADAPTIVE_RETEST','MOMENTUM_2','MOMENTUM_M1_SWING',
            'MOMENTUM_M1_LOCK','ECONOMIC_RANK','ADAPTIVE_ALPHA','ALPHA_CROSS_PRIOR','RETEST_SWING')
RETEST_PROFILES = {'ADAPTIVE_RETEST','ADAPTIVE_ALPHA','ALPHA_CROSS_PRIOR','RETEST_SWING'}
ENTRY_PROFILES = {'MOMENTUM_2','ADAPTIVE_ALPHA','ALPHA_CROSS_PRIOR'}
ECONOMIC_PROFILES = {'ECONOMIC_RANK','ADAPTIVE_ALPHA','ALPHA_CROSS_PRIOR'}
EXIT_PROFILES = {'MOMENTUM_M1_SWING':'V163_M1_SWING', 'MOMENTUM_M1_LOCK':'V163_M1_LOCK',
                 'ADAPTIVE_ALPHA':'V163_M1_SWING','ALPHA_CROSS_PRIOR':'V163_M1_SWING','RETEST_SWING':'V163_M1_SWING'}


def momentum_evidence(c,m1,m5,now,price,atr_fn):
    """Revalidate the original breakout at the decision time, not at the trigger alone.
    A fresh closed M1/M5 trigger needs no extra confirmation candle. A clearly
    invalidated level cannot be rescued by a passive limit at that same level.
    """
    side=int(c['side']); tick=float(c['tick']); level=c.get('retest_level')
    known=int(c.get('signal_known_ts') or now)
    m1=[b for b in m1 if b.ts+60000<=now]
    m5=[b for b in m5 if b.ts+300000<=now]
    ctx=entry_context(c,m1,m5,now,price,atr_fn)
    rows=m1 if c['trigger_tf']=='M1' else m5
    seq=[b for b in rows if b.ts<=int(c.get('trigger_ts') or known-60000)]
    scale=max(tick,atr_fn(seq[:-1]) if len(seq)>2 else float(c['risk']))
    post=[b for b in m1 if b.ts>=known]
    lost=False; reversed_impulse=False
    if level is not None:
        level=float(level)
        lost=side*(price-level)<-max(tick,.15*scale) and bool(post) and side*(post[-1].close-level)<-max(tick,.15*scale)
        if post:
            a1=max(tick,atr_fn(m1[:-1])); last=post[-1]
            reversed_impulse=side*(last.close-last.open)<-.7*a1 and side*(last.close-level)<.05*scale and side*(price-level)<.10*scale
    # Distinguish established continuation with fading participation from a fresh expansion.
    # Fixed, predeclared research thresholds; not a learned probability.
    extension= max(0.,float(c.get('leg_atr') or ctx['leg_atr']))
    fading=extension>2.5 and (ctx['wick']>.30 or (bool(post) and ctx['reaction_atr']<-.35))
    late=ctx['extension_atr']>.45 and bool(post) and ctx['reaction_atr']<0
    return {**ctx,'lost':lost,'reversed_impulse':reversed_impulse,'fading':fading,'late':late,
            'post_bars':len(post),'fresh':c.get('impulse_phase')=='FRESH_EXPANSION'}


def choose(base,candidates,history,consumed,now,profile,*,m1,m5,atr_fn,contract,available_risk):
    if profile not in PROFILES:raise ValueError(profile)
    if profile=='CONTROL':
        return select(base,candidates,history,consumed,now,'EXECUTION',m1=m1,m5=m5,atr_fn=atr_fn,contract=contract,available_risk=available_risk)
    allowed=[]
    for raw in candidates:
        c=dict(raw); reasons=list(c.get('rejection_codes') or [])
        c['raw_rank_score']=float(raw['rank_score'])
        if profile in RETEST_PROFILES and c.get('family')=='BREAKOUT_RETEST' and c.get('research_variant') in ('RETEST_12','MEMORY_RETEST'):
            # Only remove the experimental marker. Never erase data, geometry,
            # invalidation, context or consumption restrictions.
            c['experiment_variant']=c.pop('research_variant');reasons=[r for r in reasons if r!='RESEARCH_ONLY']
        c['rejection_codes']=reasons;c['status']='WATCH' if reasons else 'READY'
        allowed.append(c)
    def adjust(c,rank,reasons):
        if reasons:return rank,reasons
        if profile in ENTRY_PROFILES and c['family']=='MOMENTUM':
            f=momentum_evidence(c,m1,m5,now,float(base['price']),atr_fn);c['v163_momentum']=f
            if f['lost'] or f['reversed_impulse']:
                reasons.append('V163_LOCAL_BREAK_INVALIDATED')
            elif f['fading'] or f['late']:
                # Re-evaluate these routes on future scans. Other setups and directions remain available.
                # Passive route stays eligible only when the local break remains valid.
                if c['order_type']=='MARKET':reasons.append('V163_LATE_MOMENTUM_MARKET')
                else:rank-=.08
            else:
                rank+=.12*(f['quality']-.5)-.06*f['exhaustion']
        if profile in RETEST_PROFILES and c['family']=='BREAKOUT_RETEST':
            f=entry_context(c,m1,m5,now,float(base['price']),atr_fn)
            # Compare quality symmetrically across all 4/12/memory routes.
            # Do not require that 12 candles elapse; a valid early route stays available.
            rank+=.12*(f['quality']-.5)-.04*f['exhaustion']
        if profile in ECONOMIC_PROFILES:
            # The rolling expected R is already net. Don't subtract fees twice.
            # In uncertainty, favor lower cost burden as a bounded tie-break.
            cr=cost_r(c,float(c['entry']),partial=False)
            rank-=.20*clip(cr,0.,.4)
        return rank,reasons
    best=select(base,allowed,history,consumed,now,'EXECUTION',m1=m1,m5=m5,atr_fn=atr_fn,contract=contract,available_risk=available_risk,policy_adjust=adjust)
    if best.get('status')=='READY':
        best['alpha_profile']='V163_'+profile
        if best.get('family')=='MOMENTUM' and profile in EXIT_PROFILES:
            best['alpha_exit_policy']=EXIT_PROFILES[profile]
    return best


def protect_m1(active,bar,stop,peak,end,tick,step):
    """Optional research exit. Called only AFTER checking old stop/target.
    Uses fully observed contiguous post-fill M1 bars; stop never moves backwards,
    is rounded to tick, and is effective from this close onward. No H1 coupling.
    """
    policy=active.get('alpha_exit_policy')
    if policy not in ('V163_M1_SWING','V163_M1_LOCK') or active.get('family')!='MOMENTUM' or step!=60000:
        return stop
    opened=active.get('opened_ts')
    if opened is None or end-step<opened:return stop
    o,h,l,c=map(float,bar);side=int(active['side']);entry=float(active['entry']);risk=float(active['risk'])
    if not all(math.isfinite(x) for x in (o,h,l,c,stop,peak,tick,entry,risk)) or risk<=0 or tick<=0:return stop
    bars=active.setdefault('v163_m1_trail',[])
    if bars and bars[-1]['end']+step!=end:bars.clear()
    bars.append({'end':end,'h':h,'l':l,'c':c});del bars[:-3]
    if peak<1.0:return stop
    # Lock branch: after +1R, protect estimated break-even; after +1.75R,
    # preserve a portion of the tail. Never set a stop above/below current close.
    net_be=entry+side*risk*(cost_r(active,entry,partial=False)+.03)
    candidate=None
    if policy=='V163_M1_LOCK':
        # Round the BE floor toward profit; a conservative trailing candidate
        # rounded toward risk must not prevent the intended initial BE lock.
        floor=directional_round(net_be,tick,side)
        tail=directional_round(entry+side*risk*(peak-1.0),tick,-side)
        candidate=floor if side*(floor-tail)>0 else tail
    elif len(bars)==3:
        a,b,d=bars
        confirmed=(b['l']<min(a['l'],d['l']) and d['c']>b['h']) if side==1 else (b['h']>max(a['h'],d['h']) and d['c']<b['l'])
        if confirmed:
            scale=sum(x['h']-x['l'] for x in bars)/3
            candidate=(b['l'] if side==1 else b['h'])-side*max(2*tick,.25*scale)
    if candidate is None:return stop
    candidate=directional_round(candidate,tick,-side)
    if candidate<=0 or side*(candidate-net_be)<-1e-10 or side*(c-candidate)<max(2*tick,.15*risk) or side*(candidate-stop)<tick*.5:return stop
    active.update(be_armed=True,stop_effective_ts=end,trail_reason=policy,
                  action_alert={'code':policy,'level':'success','ts':end,'title_ua':'M1: захист прибутку (research)','detail_ua':str(candidate)})
    return candidate
