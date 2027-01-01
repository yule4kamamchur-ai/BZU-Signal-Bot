"""Optional, read-only co-timestamp market diagnostics from existing REST/WS data.

No trade decision consumes the delayed OI interval. The current nominal OI
model is an approximation; this computes a fully bounded historical slice
only after all its touched M1 candles have closed and been verified.
"""
import math
import os
import zenalgo_config as C
from zenalgo_receipts import exact_minute, oi_state
from zenalgo_flow_clock import finite_numeric,positive_clock


def oi_enabled():
    return os.environ.get('MOON_EXACT_OI_ALIGNMENT_DIAGNOSTICS')=='1'


def spot_enabled():
    return os.environ.get('MOON_SPOT_REVALIDATION_ENABLED')=='1'


def wire_ms(seconds):
    # Ticker exchange timestamp originates as integral milliseconds / 1000.
    if not positive_clock(seconds):return None
    value=seconds*1000
    if not math.isfinite(value) or value>2**53-1:return None
    rounded=round(value)
    return rounded if abs(value-rounded)<=max(1e-7,4*math.ulp(value)) else None


def received_ms(seconds):
    if not positive_clock(seconds):return None
    value=seconds*1000
    return math.ceil(value) if math.isfinite(value) and value<=2**53-1 else None


def quote(row,cut):
    exchange=wire_ms(row.get('exchange_time'))
    receipt=received_ms(row.get('received'))
    if not exchange or not receipt or not exchange<=receipt<=cut:return None
    if not all(positive_clock(row.get(k)) for k in ('oi','ticker_price')):return None
    if type(row.get('at')) is not int or row['at']<=0 or row['at']%60:return None
    return dict(exchange_ms=exchange,received_ms=receipt,oi=row['oi'],
                price=row['ticker_price'],nominal_close_ms=row['at']*1000)


def exact_oi_interval(history,bars,raw,contract,rest_ms,cut):
    def missing(reason,**extra):
        return dict(status='UNKNOWN',reason=reason,delta=None,tag=None,
                    authority='HISTORICAL_DIAGNOSTIC_ONLY',**extra)
    if not (positive_clock(cut) and positive_clock(rest_ms) and
            type(rest_ms) is int and rest_ms<=cut and positive_clock(contract) and bars):
        return missing('UNKNOWN_RECEIPT_CLOCK')
    end_closed=(bars[-1].t+60)*1000
    # Use the latest two adjacent actual quote observations whose complete
    # boundary minutes are closed. Do not search backward for a good sign.
    candidates=[];previous_nominal=None
    for row in history:
        if not any(k in row for k in ('oi','quote_time','exchange_time')):continue
        nominal=row.get('at')
        if (type(nominal) is not int or nominal<=0 or nominal%60 or
                previous_nominal is not None and nominal<=previous_nominal):
            return missing('QUOTE_ORDER')
        previous_nominal=nominal
        # Use prior nominal quote observations only; a malformed adjacent
        # quote is a rejection, never a reason to cherry-pick an older pair.
        if type(row.get('at')) is int and row['at']*1000<end_closed:
            candidates.append(row)
    if len(candidates)<2:return missing('NEED_TWO_MATURE_QUOTES')
    a,b=[quote(row,cut) for row in candidates[-2:]]
    if a is None or b is None:return missing('QUOTE_PROOF_MISSING')
    start,stop=a['exchange_ms'],b['exchange_ms']
    if not 0<stop-start<=C.MAX_OI_GAP*1000 or b['received_ms']<=a['received_ms']:
        return missing('QUOTE_GAP')
    first=start//60000*60
    last=stop//60000*60
    expected=set(range(first,last+1,60))
    full_end=(last+60)*1000
    if full_end>end_closed or rest_ms<full_end:return missing('BOUNDARY_NOT_CLOSED_WHEN_RECEIVED')
    lookup={}
    for bar in bars:
        if bar.t in expected:
            if bar.t in lookup:return missing('DUPLICATE_CANDLE')
            lookup[bar.t]=bar
    if set(lookup)!=expected:return missing('CANDLE_GAP')
    rows={}
    for row in history:
        at=row.get('at')
        if type(at) is int and at-60 in expected:
            if at in rows:return missing('DUPLICATE_MEASUREMENT')
            rows[at]=row
    pages={t:[] for t in expected}
    if not isinstance(raw,(list,tuple)):return missing('NO_REST_PAGE')
    # Exact evidence comes from ONE cached REST page, not overlapping WS totals.
    from zenalgo_data import trade_integer,unique_prints
    for event in raw:
        try:
            t=trade_integer(event['t'])
        except (TypeError,KeyError,ValueError,OverflowError):
            return missing('MALFORMED_REST_TIMESTAMP')
        minute=t//60000*60
        if minute not in expected:continue
        try:
            p=float(event['p']);qty=float(event['v']);side=trade_integer(event['T'])
            ident=event['i']
            if (type(ident) not in (int,str) or not str(ident).strip() or
                    isinstance(event['p'],bool) or isinstance(event['v'],bool) or
                    not positive_clock(p) or not positive_clock(qty) or side not in (1,2)):
                return missing('MALFORMED_REST_PRINT')
        except (KeyError,TypeError,ValueError,OverflowError):return missing('MALFORMED_REST_PRINT')
        pages[minute].append(event)
    used=set(); selected=[]; minute_count=[]
    for minute in sorted(expected):
        bar=lookup[minute];native=rows.get(minute+60,{})
        known=native.get('known_ms')
        if (not positive_clock(known) or not (minute+60)*1000<=known<=cut):
            return missing('MINUTE_CLOCK_UNKNOWN',minute=minute)
        if (native.get('valid') is not True or native.get('disputed') or
                exact_minute(native,minute+60) is None or
                native.get('ohlcv')!=[bar.o,bar.h,bar.l,bar.c,bar.v]):
            return missing('MINUTE_NOT_STRICT',minute=minute)
        prints=unique_prints(pages[minute],bar,contract,60)
        if prints is None:return missing('CONFLICT_ID',minute=minute)
        if used.intersection(prints):return missing('CONFLICT_ID',minute=minute)
        used.update(prints)
        buy=sum(q for s,q,_,_ in prints.values() if s==1)
        sell=sum(q for s,q,_,_ in prints.values() if s==2)
        if (len(prints)<C.TAPE_MIN_TRADES or len(prints)!=native.get('trades') or
                not math.isclose(buy+sell,bar.v,rel_tol=1e-10,abs_tol=0) or
                not math.isclose(buy,native['buy'],rel_tol=1e-10,abs_tol=0) or
                not math.isclose(sell,native['sell'],rel_tol=1e-10,abs_tol=0)):
            return missing('REST_NOT_EXACT_STRICT',minute=minute)
        # Millisecond ties with quote timestamps cannot be ordered: no inference.
        if any(t in (start,stop) for _,_,t,_ in prints.values()):
            return missing('BOUNDARY_TIE',minute=minute)
        minute_count.append(len(prints))
        selected.extend((s,q) for s,q,t,_ in prints.values() if start<t<stop)
    if len(selected)<C.TAPE_MIN_TRADES:return missing('INTERVAL_LOW_COUNT')
    buy=sum(q for s,q in selected if s==1)
    sell=sum(q for s,q in selected if s==2)
    if not all(finite_numeric(x) for x in (buy,sell,buy+sell)):return missing('INVALID_TOTAL')
    # This reflects the exact timestamped ticker values, not a claim that
    # holdVol's server-side internal update clock is independently known.
    move=100*(b['price']/a['price']-1)
    change=100*(b['oi']/a['oi']-1)
    if not all(finite_numeric(x) for x in (move,change)):return missing('INVALID_QUOTE_CHANGE')
    tag=oi_state(move,change)
    delta=buy-sell
    return dict(status='EXACT_HISTORICAL_INTERVAL',reason=None,authority='HISTORICAL_DIAGNOSTIC_ONLY',
                start=a,end=b,rest_received_ms=rest_ms,known_ms=cut,delay_ms=cut-stop,
                matched_m1=len(expected),minute_counts=minute_count,trades=len(selected),
                buy=buy,sell=sell,delta=delta,price_pct=move,oi_pct=change,tag=tag,
                price_flow_agrees=move*delta>0 if move else None,
                oi_clock='TICKER_PAYLOAD_TIMESTAMP_ONLY')


SPOT_FIELDS=('spot_ratio_actual','spot_delta','spot_buy','spot_sell','spot_coverage','spot_receipt')


def clear_current_spot(current):
    for key in SPOT_FIELDS:current.pop(key,None)


def verified_spot(spot,cash,expected,cut):
    # Revalidate the *current* observation. Never reuse stale same-minute
    # aliases if the watch file is absent, conflicting, or incomplete.
    if (not isinstance(spot,dict) or spot.get('conflict') or
            spot.get('src')!='spot' or spot.get('at')!=expected or
            cash is None or cash.t!=expected or not positive_clock(cash.v) or
            type(spot.get('n')) is not int or spot['n']<C.TAPE_MIN_TRADES):
        return None
    buy,sell=spot.get('buy'),spot.get('sell')
    receipt=spot.get('lastReceived')
    if (not all(finite_numeric(x) and x>=0 for x in (buy,sell)) or
            not positive_clock(buy+sell) or type(receipt) is not int or
            not positive_clock(cut) or not (expected+60)*1000<=cut or
            not expected*1000<=receipt<=cut):
        return None
    ratio=(buy+sell)/cash.v
    if not C.TAPE_COVERAGE<=ratio<=1/C.TAPE_COVERAGE:return None
    return dict(spot_buy=buy,spot_sell=sell,spot_coverage=ratio,spot_delta=buy-sell,
                spot_ratio_actual=(buy-sell)/(buy+sell),spot_receipt=dict(
                    received_ms=receipt,known_ms=cut,minute_close=expected+60,source='WS_SPOT',
                    quality='STRICT_COVERAGE_NOT_EXACT'))
