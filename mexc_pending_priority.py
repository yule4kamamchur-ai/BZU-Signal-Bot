"""Causal PAPER-only cancellation / replacement of an unfilled LIMIT.
No fill probability claim; preserve lifecycle, current risk and dedup.
"""
import math
from mexc_limit_review_v172 import _closed
from mexc_direction import contiguous, scale

M1=60_000
M5=300_000
QUALITY='ADMIN_CANCEL'  # excluded from historical fill/edge labels
STALE='LIMIT_PRICE_MOVED_AWAY'
MARKET='LIMIT_REPLACED_BY_MARKET'


def safe_pending(active,item,now):
    """Only AFTER chronological M1 advancement, never erase a possible fill."""
    try:
        if (active.get('phase')!='PENDING_LIMIT' or active.get('opened_ts') is not None or
            active.get('alpha_profile')!='V168_PROFIT_5_7' or active.get('data_gap') or
            active.get('quality') not in ('OBSERVED_M1','PARTIAL_ENTRY_BAR') or
            not item.get('analysis_fresh') or not item.get('quote_valid')):return False
        placed,cursor,qt,expiry=(active['placed_ts'],active['processed_until_ts'],item['quote_ts'],active['expires_ts'])
        side=int(active['side']);entry,tick,bid,ask,risk=map(float,(active['entry'],active['tick'],item['bid'],item['ask'],active['risk']))
        if not all(type(t) is int for t in (placed,cursor,qt,expiry,now)):return False
        if not (placed<=cursor<=qt<=now<expiry and now-qt<=M1 and cursor>=qt//M1*M1 and now-cursor<=2*M1):return False
        if side not in (-1,1) or not all(math.isfinite(x) and x>0 for x in (entry,tick,bid,ask,risk)) or bid>ask:return False
        # A price touching the old order is not a safely replaceable order,
        # even when strict fill requires one additional tick.
        return side*((ask if side==1 else bid)-entry)>tick*.5
    except (KeyError,ValueError,TypeError,OverflowError):return False


def departure(active,item,now):
    """Require persistent separation from the order on two closed post-placement M5s.
    Normalize by frozen initial risk AND pre-placement ATR; a wick/retest or
    temporary spike is not enough. No probability that price will never return.
    """
    if not safe_pending(active,item,now):return None
    placed=active['placed_ts'];qt=item['quote_ts'];side=int(active['side'])
    entry,tick,risk=map(float,(active['entry'],active['tick'],active['risk']))
    five=_closed((item.get('_potential_series') or {}).get('Min5') or item.get('candles_5m'),M5,qt,80)
    before=[b for b in five if b.ts+M5<=placed];after=[b for b in five if b.ts>=placed]
    if not contiguous(before,M5,7) or placed-before[-1].ts-M5>=M5 or len(after)<2:return None
    join=[b for b in five if b.ts>=before[-min(15,len(before))].ts]
    if not contiguous(join,M5,len(join)) or qt-five[-1].ts-M5>=M5:return None
    atr=scale(before)
    if not math.isfinite(atr) or atr<=0:return None
    # Use the side of the market that would execute the resting order.
    q=float(item['ask' if side==1 else 'bid']);distance=side*(q-entry)
    min_close=max(.60*risk,2*atr,4*tick);min_wick=max(.30*risk,atr,2*tick)
    last=after[-2:]
    if distance<min_close or any(side*(b.close-entry)<min_close for b in last):return None
    if any(side*((b.low if side==1 else b.high)-entry)<min_wick for b in last):return None
    # Any earlier fully post-placement touch makes the old fill ambiguous.
    if any(side*((b.low if side==1 else b.high)-entry)<=0 for b in after):return None
    return dict(reason=STALE,quote=q,distance_r=round(distance/risk,4),distance_atr=round(distance/atr,4),atr_m5=atr,evidence_ts=last[-1].ts+M5,asof_ts=now)


def cancel_record(active,now,reason,**details):
    return {**{k:active.get(k) for k in ('symbol','side','signal_id','signal_event_key','family','model_schema','v167_route','entry','risk','stop','tp','placed_ts','order_type','v168_tp_band','v168_barrier_class','v1684_policy')},'ts':now,'reason':reason,'quality':QUALITY,**details}
