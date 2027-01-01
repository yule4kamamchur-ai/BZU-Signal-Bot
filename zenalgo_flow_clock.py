"""Optional, exact economic proof clock; never changes native tape eligibility.

A later independent source can corroborate unchanged quantities. Its source
proof becomes known later while the economic measurement had already been
known. Store one bounded original witness, separately from the native receipt.
"""
import hashlib
import json
import math
import os
from zenalgo_receipts import exact_minute


def enabled():
    return os.environ.get('MOON_CAUSAL_ECONOMICS_DIAGNOSTICS') == '1'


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
    p = payload(row)
    native = source_proof(row, p)
    if native is None:
        return None
    old = row.get('economic_receipt')
    if not isinstance(old, dict):
        return native
    known, received = old.get('known_ms'), old.get('received_ms')
    anchor=old.get('anchor')
    if (not equivalent(anchor,p) or old.get('anchor_sha256')!=fingerprint(anchor) or
            old.get('sha256') != native['sha256'] or old.get('via') not in ('REST', 'WS') or
            old.get('strict') is not row['valid'] or not positive_clock(known) or
            not row['at'] * 1000 <= known <= native['known_ms'] or
            not chronology(row,known) or (received is not None and
             (not positive_clock(received) or received > known))):
        # A flag-OFF interval or malformed metadata cannot backdate proof.
        return native
    return old


def retain(previous, current):
    """Return at most one exact-economic witness for the *current* payload."""
    a, b = payload(previous), payload(current)
    fresh = source_proof(current, b)
    if fresh is None:
        return None
    early = economic_proof(previous)
    if (early is not None and equivalent(a,b) and equivalent(early['anchor'],b) and
            early['known_ms'] <= fresh['known_ms'] and chronology(current,early['known_ms'])):
        # The original source identity and clock are retained. The fingerprint
        # follows the equivalent current payload; native provenance is intact.
        # Always compare to the original anchor, not a chain of nearby rows:
        # small serial shifts cannot cumulatively retain a stale clock.
        return dict(early, sha256=fresh['sha256'])
    return fresh
