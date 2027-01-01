"""Pure clocks and native economic witnesses for passive collection only."""
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
from zenalgo_receipts import exact_minute
MAX_JS_INTEGER=2**53-1
TICKER_URL='https://api.mexc.com/api/v1/contract/ticker'
def clock(value,*,zero=False):
    return type(value) is int and (0 if zero else 1)<=value<=MAX_JS_INTEGER


def wire_integer(value):
    """Do not silently truncate provider timestamps or accept bool."""
    if type(value) not in (int,str,float):return None
    try:
        x=Decimal(str(value))
        if not x.is_finite() or not 1<=x<=MAX_JS_INTEGER or x!=x.to_integral_value():return None
        n=int(x)
        return n if clock(n) else None
    except (ValueError,TypeError,OverflowError,InvalidOperation):return None


def finite_numeric(value):
    try:
        return type(value) in (int,float) and math.isfinite(value)
    except (OverflowError,TypeError):
        return False


def positive_clock(value):
    return finite_numeric(value) and value>0


def payload(row):
    # exact_minute independently requires a single proven source, count,
    # mutually consistent gross volumes, and correct strict/low-count status.
    t = row.get('at')
    if (type(t) is not int or t <= 0 or t % 60 or
            type(row.get('valid')) is not bool or exact_minute(row, t) is None):
        return None
    if not row['valid'] and row.get('delta') is not None:
        return None
    ohlcv = row.get('ohlcv')
    if not isinstance(ohlcv, (list, tuple)) or len(ohlcv) != 5:
        return None
    if not all(finite_numeric(v) for v in ohlcv):
        return None
    return [t, list(ohlcv), row['trades'], row['valid'], row.get('reason'),
            row['buy'], row['sell'], row.get('delta')]


def fingerprint(p):
    return hashlib.sha256(json.dumps(p, allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def number_equivalent(a, b):
    if a is None or b is None:
        return a is b
    if not all(finite_numeric(v) for v in (a,b)):return False
    # Floating addition / source grouping can differ by an ULP. Do not
    # conflate materially changed contract amounts through relative tolerances.
    return abs(a - b) <= 4 * max(math.ulp(a), math.ulp(b))


def equivalent(a, b):
    if (not isinstance(a,list) or not isinstance(b,list) or len(a)!=8 or len(b)!=8 or
            a[:5] != b[:5] or not all(number_equivalent(x,y) for x,y in zip(a[5:7],b[5:7]))):
        return False
    if a[7] is None or b[7] is None:return a[7] is b[7]
    if not all(finite_numeric(v) for v in (a[7],b[7])):return False
    # Delta subtracts two quantities; cancellation can amplify *relative*
    # ULPs of the difference while the actual absolute error remains bounded
    # by the operand ULPs, plus rounding of that subtraction.
    bound=4*sum(max(math.ulp(x),math.ulp(y)) for x,y in zip(a[5:],b[5:]))
    return abs(a[7]-b[7])<=bound


def chronology(row, known):
    # A known timestamp cannot precede first observation or, for strict proof,
    # first verification. Missing legacy timestamps are never fabricated.
    fields=['first_observed_ms']+(['first_verified_ms'] if row.get('valid') else [])
    return all(row.get(field) is None or
               positive_clock(row[field]) and row[field]<=known for field in fields)


def source_proof(row, p):
    known, received = row.get('known_ms'), row.get('flow_received_ms')
    if (p is None or not positive_clock(known) or known < row['at'] * 1000 or
            not chronology(row,known) or (received is not None and
             (not positive_clock(received) or received > known))):
        return None
    digest=fingerprint(p)
    return dict(known_ms=known, via=row['via'], stream=row.get('stream'),
                received_ms=received, strict=row['valid'], sha256=digest,
                anchor=p, anchor_sha256=digest)


def economic_proof(row):
    return source_proof(row, payload(row))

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
