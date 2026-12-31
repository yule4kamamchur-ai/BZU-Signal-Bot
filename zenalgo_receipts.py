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


def exact_minute(t,end):
    """Measured volume for analysis only. Does not modify the entry vote."""
    if (t.get('at')!=end or t.get('disputed') or t.get('via') not in ('REST','WS')
            or not (t.get('valid') and not t.get('reason') or
                    t.get('reason')=='LOW_COUNT' and not t.get('valid'))):
        return None
    n=t.get('trades')
    if type(n)!=int or n<1 or (n>=C.TAPE_MIN_TRADES)!=bool(t.get('valid')):return None
    try:
        b,s,v=t['buy'],t['sell'],t['ohlcv'][4]
        if not all(type(x) in (int,float) and math.isfinite(x) for x in (b,s,v)):return None
        if min(b,s)<0 or v<=0 or not math.isclose(b+s,v,rel_tol=1e-10):return None
        if t.get('valid') and not math.isclose(t['delta'],b-s,abs_tol=1e-9):return None
        return b-s
    except (KeyError,TypeError,IndexError,OverflowError):
        return None


def flow_quality(t,end):
    """Independent completeness and eligibility. Never authorizes a trade."""
    result=dict(source=t.get('via'),stream=t.get('stream'),received_ms=t.get('flow_received_ms'),
                strict=False,exact=False,reason=t.get('reason'))
    if t.get('at')!=end or not t.get('trades'):level='MISSING'
    elif exact_minute(t,end) is not None:level='EXACT'
    elif t.get('valid'):level='STRICT'
    elif t.get('reason')=='LOW_COUNT' and abs(t.get('coverage',0)-1)<=1e-10:level='LOW_COUNT'
    else:level='PARTIAL'
    if t.get('disputed') or t.get('reason') in ('CONFLICT_ID','SOURCE_DISAGREEMENT'):
        level='CONFLICT'
    result.update(level=level,strict=bool(level in ('EXACT','STRICT') and t.get('valid')),
                  exact=level=='EXACT',count='LOW_COUNT' if 0<t.get('trades',0)<C.TAPE_MIN_TRADES else None)
    result['input']='DEALS' if result['strict'] else 'PROXY' if t.get('proxy') is not None else 'MISSING'
    return result


def comparisons(side,mtf,receipt,oi_vote=None):
    """None means insufficient evidence. Never pass a missing observation."""
    h=[mtf.get(k) for k in ('H1','H4')]
    role=receipt['role']
    dx=receipt['m1_signed']
    return dict(delta_oi=None if dx is None or oi_vote is None else dx>0 and oi_vote is True,
                short_trend=True if side>0 else None if None in h else h==[-1,-1],
                short_no_unwind=True if side>0 else None if role=='UNKNOWN' else role!='CLOSING',
                opening_flow=None if role=='UNKNOWN' or dx is None else receipt['opening_with_flow'])
