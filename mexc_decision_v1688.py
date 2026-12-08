"""Causal signal-conditioned evidence and explicitly exploratory PAPER admission.
No synthetic label, no probability from an empty sample, no live-order path.
"""
from __future__ import annotations
import math, os
from mexc_risk_v172 import REFERENCE_MAX_RISK
from mexc_direction import contiguous, scale
import mexc_early_v1687 as early
import mexc_potential_v1684 as potential

TARGET_KINDS = ('V1684_CONFIRMED_ZONE','CONFIRMED_LIQUIDITY','V1688_MEASURED_MOVE')

def enabled():
    # Research/offline callers keep the old policy unless explicitly requested.
    return os.getenv('BZU_V168_STRUCTURAL_PILOT','false').lower() in ('true','1','yes')


def event_index(sc,series,now,tick):
    """Index exact local detector occurrences on closed M1/M5 prefixes.
    Cache once per symbol/scan, independent of the chosen TP.
    """
    out={}
    for route,idx in ((early.BOS,1),(early.CONTINUATION,1),(early.IGNITION,0)):
        step=potential.STEPS[idx];rows=potential.complete(series[idx],step,now)
        for i in range(16,len(rows)-1):
            prefix=rows[max(0,i-25):i+1]
            for side in (1,-1):
                t=early.trigger(prefix,side,step,tick,route,sc.atr)
                if t:out.setdefault((route,side),[]).append((rows,step,i,t))
    return out


def conditioned(c,index,z,now):
    """Exact local trigger, next-bar-open MARKET proxy, normalized geometry.
    Nonoverlapping completed horizons; stop first in ambiguous OHLC. Timeouts
    count as losses in the conservative binary payoff. LIMIT requires separate
    fill evidence; do not pass off MARKET paths as LIMIT performance.
    """
    if c.get('order_type')!='MARKET' or c.get('v167_route') not in early.ROUTES:return None
    try:
        tf=c.get('v1688_trigger') or {};a=float(tf['atr']);entry=float(c['entry']);side=int(c['side']);risk=float(c['risk']);distance=side*(float(c['tp'])-entry)
        if not all(math.isfinite(v) and v>0 for v in (a,entry,risk,distance)):return None
    except (KeyError,ValueError,TypeError):return None
    # Fixed horizon by target size, not the best observed result.
    # Use M5 ATR where available to compare M1/M5 setups on a common clock.
    features=c.get('v1685_features') or {}; units=float(features.get('target_atr') or distance/a)
    horizon=60 if units<=3 else 240 if units<=8 else 1080
    hits=stops=timeouts=0;last_start=now;mfes=[];maes=[]
    for rows,step,i,t in reversed(index.get((c['v167_route'],side),[])):
        n=max(1,horizon*60000//step)
        future=rows[i+1:i+1+n]
        if len(future)!=n or not contiguous(rows[i:i+1+n],step,n+1) or future[-1].ts+step>last_start:continue
        if future[-1].ts+step>now or t['known']>=now:continue
        vol=t['atr'];ref=future[0].open
        # Exclude opening gaps beyond the same no-chase envelope as the detector.
        if not (.4<=vol/a<=2.5) or abs(ref-t['ref'])>.65*vol:continue
        sl=risk/a;tp=distance/a;fav=adv=0.;outcome='TIME'
        for b in future:
            f=side*((b.high if side==1 else b.low)-ref)/vol
            d=-side*((b.low if side==1 else b.high)-ref)/vol
            adv=max(adv,d)
            if d>=sl:outcome='SL';break
            fav=max(fav,f)
            if f>=tp:outcome='TP';break
        hits+=outcome=='TP';stops+=outcome=='SL';timeouts+=outcome=='TIME';mfes.append(fav);maes.append(adv);last_start=t['known']
    n=hits+stops+timeouts
    if not n:return None
    p=hits/n;gain=z['v168_net_tp_usd'];loss=z['portfolio_reserved_risk_usd']
    return dict(method='LOCAL_TRIGGER_FIRST_PASSAGE_PROXY',n=n,tp=hits,sl=stops,timeout=timeouts,horizon_min=horizon,p_observed=p,expected_usd=p*gain-(1-p)*loss,mean_mfe_atr=sum(mfes)/n,mean_mae_atr=sum(maes)/n,validated=False)


def structural_pilot(c,z,meta,conditioned_result):
    """No mandatory cold-start observations in PAPER. Rank uncertainty, not
    fake positive expectancy. Reject substantial negative exact-policy evidence.
    Already validated detector, fresh quote, actual size and one-risk constraints
    must still be checked by caller. No route in reconstructed research allowed.
    """
    if c.get('status')!='READY' or c.get('target_kind') not in TARGET_KINDS:return None
    if meta.get('n',0)>=12 and meta.get('effective_n',0)>=3 and meta.get('expected_r',0)<=0:return None
    loss=z['portfolio_reserved_risk_usd'];gain=z['v168_net_tp_usd']
    if not (0<loss<=REFERENCE_MAX_RISK+1e-8 and gain>=7-1e-8):return None
    features=c.get('v1685_features') or {};e=float(c['entry']);distance=int(c['side'])*(float(c['tp'])-e)
    # Use target distance (in M5 ATR) and barriers, NOT gross dollar upside.
    # If ATR features are absent use price distance, not an invented probability.
    units=float(features.get('target_atr') or 100*distance/e)
    if not math.isfinite(units) or units<=0:return None
    barrier=float(c.get('v1684_barrier_strength') or 0)
    if not math.isfinite(barrier) or barrier<0:return None
    burden=units+.25*barrier+.10*loss+(.5 if c.get('order_type')=='LIMIT' else 0.)
    burden+=max(0.,-float(meta.get('expected_r',0)))
    # Keep estimated probability/EV separate from ranking heuristic. A handful
    # of proxy outcomes does not prove positive expectancy.
    f=conditioned_result or {};evidence=f.get('expected_usd')
    return dict(method='PAPER_STRUCTURAL_EXPLORATION',validated=False,rank_score=-burden,conditioned=f or None,proxy_expected_usd=evidence,break_even_probability=loss/(loss+gain),target_kind=c['target_kind'])


def rank(c):
    meta=c.get('v167_expected') or {};pilot=meta.get('structural_pilot')
    if c.get('v171_runner'):
        b=meta.get('v175_btc_impulse') or {}
        if b.get('version')=='V175_BTC_IMPULSE_RELATIVE' and b.get('applied'):return (2,float(b['score']),-c['rr'])
        g=meta.get('v174_geometry_trend') or {}
        if g.get('version')=='V174_GEOMETRY_TREND' and g.get('applied'):return (2,float(g['score']),-c['rr'])
        q=meta.get('v172_quality') or {}
        if q.get('version')=='V173_DIRECTIONAL_EVIDENCE':return (3,float(q['score']),-c['rr'])
        return (2,float(meta.get('v171_rank',-100.)),-c['rr'])
    if pilot:
        f=pilot.get('conditioned') or {};score=pilot['rank_score']
        # Favor compatible signal-conditioned positive paths when available,
        # but do not block structurally valid new signals for sample scarcity.
        tier=1 if f.get('n',0)>=5 and f.get('expected_usd',0)>0 else 0
        return (tier,score, -c['rr'])
    return (2,float(meta.get('expected_usd') or 0),-c['rr'])


def option_rank(o):
    if o.get('eligible'):
        return tuple(o.get('decision_rank') or [2,o.get('expected_usd') or 0,-(o.get('rr') or 0)])
    return (-1,float(o.get('expected_usd') or 0),-(o.get('rr') or 0))
