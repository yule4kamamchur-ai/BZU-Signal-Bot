"""Research-only timestamps. Unknown provenance is not a native execution receipt."""
import math
import zenalgo_config as C

def finite(x):
    return type(x) in (int,float) and math.isfinite(x)

def timing(row, *, tape=None):
    """Return conservative whole-second decision time or reason for exclusion.

    The actual decision is never moved earlier to the nominal scan timestamp.
    Legacy frozen rows with no combined tape-availability timestamp remain
    explicitly labelled proxy; they do not establish first-known causality.
    """
    cycle,decision=row.get('cycle'),row.get('decision')
    q=row.get('q',{})
    asof,received=q.get('asof'),q.get('received')
    if not all(finite(v) and v>0 for v in (cycle,decision,asof,received)):
        return None,'UNKNOWN_AVAILABILITY'
    if not cycle<=decision or not asof<=received<=decision or decision-asof>C.MAX_QUOTE_AGE:
        return None,'QUOTE_TIME'
    if tape is None:return math.ceil(decision),'QUOTE_DECISION'
    close=tape.get('at')
    if close is not None and (not finite(close) or close<=0 or close>decision):
        return None,'UNKNOWN_AVAILABILITY'
    for field in ('known_ms','first_verified_ms','flow_received_ms'):
        stamp=tape.get(field)
        if stamp is not None:
            if not finite(stamp) or stamp<=0:return None,'UNKNOWN_AVAILABILITY'
            if stamp>decision*1000:return None,'FUTURE_TAPE'
            if field!='flow_received_ms' and (close is None or stamp<close*1000):
                return None,'UNKNOWN_AVAILABILITY'
    origin='TAPE_KNOWN' if finite(tape.get('known_ms')) else 'LEGACY_FROZEN_PROXY'
    return math.ceil(decision),origin
