"""Phase 2 challenger policies only. No live entry/exit changes."""
from mexc_geometry import directional_round
from mexc_execution_research_v162 import wave_stage
PROFILES=('CONTROL','EXTENDED_TP2','EXTENDED_TP3','EXTENDED_TP3_LATE_TRAIL','EXTENDED_LATE_TRAIL','CROSS_M5_BONUS','CROSS_PRIOR_RANK')

def exit_challenger(pick,profile,m1,m5,now):
    """Selected MARKET EXTENDED only. Preserve original entry rank and initial risk.
    Preserve the existing portfolio lifecycle, including the 18h expiry."""
    if not profile.startswith('EXTENDED_') or pick.get('status')!='READY' or pick.get('order_type')!='MARKET':return False
    if wave_stage(pick,m1,m5,now,pick['price'])!='EXTENDED':return False
    if profile in ('EXTENDED_TP2','EXTENDED_TP3','EXTENDED_TP3_LATE_TRAIL'):
        target=2. if profile=='EXTENDED_TP2' else 3.
        e,r,side,tick=(pick[k] for k in ('entry','risk','side','tick'))
        tp=directional_round(e+side*target*r,tick,-side)
        if tp<=0 or side*(tp-e)<=0:return False
        # Keep selection scores and tie-break RR unchanged until admission; TP changes only.
        pick.update(tp=tp,target_kind='EXPERIMENTAL_FIXED_R')
    if profile in ('EXTENDED_TP3_LATE_TRAIL','EXTENDED_LATE_TRAIL'):
        pick['trail_start_r']=max(2.,float(pick.get('trail_start_r',1.25)))
    pick['alpha_profile']=profile
    return True

def slot_order(candidates,group,profile):
    """Apply cross-asset bonus/prior rank only inside a free crypto slot.
    Return a new order, never mutate rank, candidates, budget or other group order.
    """
    conflict=(group=='CRYPTO' and len({x['symbol'] for x in candidates})>=2)
    mixed={x.get('trigger_tf') for x in candidates}=={'M1','M5'}
    def key(x):
        r=x.get('rank_score',x.get('score',0))
        if conflict and profile=='CROSS_M5_BONUS' and mixed and x.get('trigger_tf')=='M5':r+=.03
        elif conflict and profile=='CROSS_PRIOR_RANK':r=x.get('raw_rank_score',r)
        return (r,x.get('rr') or 0)
    return sorted(candidates,key=key,reverse=True)
