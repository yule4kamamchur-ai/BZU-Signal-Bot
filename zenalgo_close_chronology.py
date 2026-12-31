"""Optional new-closure chronology receipt; PAPER outcomes remain untouched.

`closed` is the historic simulator time label, not guaranteed fill-time truth.
A verified BBO tick is an observation, not a real exchange execution. M1 OHLC
only bounds a hypothetical crossing to the minute interval. A snapshot mark
is similarly not an exact fill. Remote publication is not knowable here.
"""
import math
import os
import zenalgo_config as C

FLAG = 'MOON_CLOSE_CHRONOLOGY_TELEMETRY'


def enabled():
    return os.getenv(FLAG) == '1'


def finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def chronology(p,basis,owner_detected_at,*,bar=None,bars_known_at=None,quote=None,event=None):
    """Build a bounded evidence receipt; any missing/contradictory clock UNKNOWN.

    Call only after the already-authorized simulator owner terminal transition.
    Does not change p. No inference of actual exchange fill time or publish time.
    """
    label=p.get('closed');opened=p.get('opened')
    receipt=dict(schema=1,basis='UNKNOWN',legacy_closed_label=label if finite(label) else None,
        owner_detected_at=owner_detected_at if finite(owner_detected_at) and owner_detected_at>0 else None,
        source_known_at=None,source_known_basis=None,quote_exchange_at=None,quote_received_at=None,
        bar_start=None,bar_end=None,actual_exchange_fill_at=None,remote_published_at=None,
        time_quality='UNKNOWN')
    if not all(finite(x) for x in (opened,label,owner_detected_at)) or not 0<opened<=label<=owner_detected_at:
        return receipt
    if basis=='VERIFIED_BBO':
        if not isinstance(event,dict) or event.get('terminal') is not True or event.get('opened')!=opened or event.get('action')!=p.get('reason'):
            return receipt
        tick=event.get('tick')
        if not isinstance(tick,(list,tuple)) or len(tick)!=4:return receipt
        exchange,received,bid,ask=tick
        if type(exchange)!=int or type(received)!=int or not finite(bid) or not finite(ask) or not 0<bid<=ask:
            return receipt
        exchange/=1000;received/=1000
        if not opened<exchange<=received<=owner_detected_at or (received-exchange)*1000>C.WATCH_MAX_AGE_MS+1e-6 or not math.isclose(label,exchange,abs_tol=1e-6,rel_tol=0):
            return receipt
        receipt.update(basis=basis,time_quality='VERIFIED_QUOTE_CLOCK',quote_exchange_at=exchange,
            quote_received_at=received,source_known_at=received,source_known_basis='COLLECTOR_RECEIPT')
    elif basis=='M1_INTERVAL':
        start=getattr(bar,'t',None)
        if not finite(start) or not finite(bars_known_at) or start%60 or start!=label:
            return receipt
        end=start+60
        if not opened<=start<end<=bars_known_at<=owner_detected_at:return receipt
        # Local host's completed bars() return is a source-known witness, not
        # a promise of earliest exchange availability or intraminute fill time.
        receipt.update(basis=basis,time_quality='BAR_INTERVAL',bar_start=start,bar_end=end,
            source_known_at=bars_known_at,source_known_basis='OWNER_BARS_RETURN')
    elif basis=='SNAPSHOT_BBO':
        # Unlike a worker's VERIFIED_BBO, this is the native owner's ticker
        # snapshot with executable-side proof, not a collector event.
        witness=p.get('snapshot_exit_receipt')
        q=quote if isinstance(quote,dict) else {}
        if not isinstance(witness,dict):return receipt
        exchange,received,bid,ask=(q.get(k) for k in ('asof','received','bid','ask'))
        side=p.get('side')
        if type(side)!=int or side not in (-1,1) or not all(finite(x) for x in (exchange,received,bid,ask,witness.get('observed_at'),p.get('sl'),p.get('tp'))):
            return receipt
        if not (opened<exchange<=received<=witness['observed_at']<=owner_detected_at and
                0<bid<=ask and math.isclose(label,exchange,abs_tol=1e-6,rel_tol=0) and
                witness['observed_at']-exchange<=C.MAX_QUOTE_AGE):
            return receipt
        px=bid if side>0 else ask
        trigger='STOP' if side*(px-p['sl'])<=0 else 'TARGET' if side*(px-p['tp'])>=0 else None
        expected=p.get('stop_reason') if trigger=='STOP' else 'TAKE_PROFIT' if trigger=='TARGET' else None
        if not trigger or expected!=p.get('reason') or not all(witness.get(k)==v for k,v in
                dict(exchange_at=exchange,received_at=received,bid=bid,ask=ask,
                     quote_side='BID' if side>0 else 'ASK',trigger=trigger,
                     executable_price=px,reason=expected).items()):
            return receipt
        receipt.update(basis=basis,time_quality='EXECUTABLE_SNAPSHOT_QUOTE_CLOCK',
            quote_exchange_at=exchange,quote_received_at=received,source_known_at=received,
            source_known_basis='OWNER_TICKER_RECEIPT')
    elif basis=='SNAPSHOT_MARK':
        receipt.update(basis=basis)
        # q is the existing owner's ticker mark. Quote timestamp provenance is
        # optional; retain UNKNOWN if absent instead of guessing from scan start.
        q=quote if isinstance(quote,dict) else {}
        exchange,received=q.get('asof'),q.get('received')
        if all(finite(x) for x in (exchange,received)) and opened<=exchange<=received<=owner_detected_at:
            receipt.update(time_quality='SNAPSHOT_QUOTE_CLOCK',quote_exchange_at=exchange,
                quote_received_at=received,source_known_at=received,source_known_basis='OWNER_TICKER_RECEIPT')
    return receipt


def record(p,basis,owner_detected_at,**kwargs):
    """Best-effort, append one receipt to a *new* terminal record only."""
    if not enabled() or 'close_chronology' in p:return
    try:
        p['close_chronology']=chronology(p,basis,owner_detected_at,**kwargs)
    except Exception:
        # Diagnostics may not abort a PAPER owner transition. Missing receipt
        # remains UNKNOWN. Never mutate an existing historical close.
        return
