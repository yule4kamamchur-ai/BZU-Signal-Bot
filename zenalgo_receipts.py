"""Decision-time observations. Diagnostics cannot authorize or veto trades."""
import math
import zenalgo_config as C
from zenalgo_engine import grid


def oi_state(move,change):
    """Price/OI quadrants independent of the separate aggressor confirmation."""
    if not all(type(v) in (float,int) and math.isfinite(v) for v in (move,change)):
        return 'UNKNOWN'
    if abs(move)<=C.PRICE_FLAT or abs(change)<=C.OI_FLAT:return 'NEUTRAL'
    if change<0:return 'LONG_CLOSE' if move<0 else 'SHORT_CLOSE'
    return 'LONG_ENTER' if move>0 else 'SHORT_ENTER'


def participation(d,side):
    oi=d.get('oi',{})
    tag=oi_state(oi.get('price_pct'),oi.get('oi_pct')) if oi.get('valid') else 'UNKNOWN'
    new='LONG_ENTER' if side>0 else 'SHORT_ENTER'
    unwind='SHORT_CLOSE' if side>0 else 'LONG_CLOSE'
    role=('OPENING' if tag==new else 'CLOSING' if tag==unwind else
          tag if tag in ('UNKNOWN','NEUTRAL') else 'OPPOSED')
    suite=d.get('suite',{})
    t=suite.get('tape',{})
    real=(t.get('valid') and not t.get('disputed') and t.get('at')==d['trigger_bar']+60)
    m1=side*t['delta'] if real else None
    w=suite.get('windows',{}).get('14',{})
    agg=w.get('delta') if w.get('end')==d['trigger_bar']+60 and not w.get('reason') else None
    return dict(price_oi=tag,role=role,m1_signed=m1,aggregate_signed=side*agg if agg is not None else None,
                opening_with_flow=role=='OPENING' and m1 is not None and m1>0)


def size_receipt(q,free,entry,loss,contracts,target):
    """Reuse the exact executable price, rounded contract count and net stop loss."""
    unit=loss*q['contract']
    cost=entry*(1/min(C.LEVERAGE,q['max_lev'])+q['fee'])*q['contract']
    minimum=grid(max(q['min_qty'],C.RISK_MIN/unit),q['step'],True)
    available=grid(free/cost,q['step'])
    cap=grid(min(q['max_qty'],min(target,C.RISK_MAX,C.RISK_CAP)/unit),q['step'])
    cause=('LIMIT' if cap<minimum else 'FREE_MARGIN' if available<minimum else 'ROUNDING')
    return dict(cause=cause,free=free,entry=entry,loss_per_contract=unit,contracts=contracts,
                minimum=minimum,required=minimum*cost,shortfall=max(0,minimum*cost-free))
