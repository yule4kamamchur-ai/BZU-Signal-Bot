"""Optional per-cycle immutable ticker evidence for passive consumers only."""
from copy import copy
import os
import zenalgo_config as C
from zenalgo_passive_clocks import TICKER_URL

FLAG = "MOON_PASSIVE_TICKER_SOURCE_PRESERVE_ENABLED"
PARENT = "MOON_PASSIVE_DATA_PROOF_ENABLED"
FIELDS = ("symbol", "timestamp", "lastPrice", "holdVol", "bid1", "ask1")


def capture(feed):
    """Bound to original raw scalars; retain duplicates as ambiguity."""
    if os.getenv(FLAG) != "1" or os.getenv(PARENT) != "1":
        return None
    try:
        page = getattr(feed, "cache", {}).get(TICKER_URL)
        received = getattr(feed, "receipts_ms", {}).get(TICKER_URL)
        if not isinstance(page, list) or type(received) is not int:
            return ((), None)
        rows = []
        for symbol in C.SYMBOLS:
            matched = [r for r in page if isinstance(r, dict) and r.get("symbol") == symbol][:2]
            for row in matched:
                values = tuple(row.get(k) for k in FIELDS)
                rows.append(tuple(v if type(v) in (int, float) or isinstance(v, str) and len(v) <= 128 else None
                                  for v in values))
        return (tuple(rows), received)
    except Exception:
        # Do not substitute a future raw page when original capture failed.
        return ((), None)


def view(feed, pin):
    """Copy only the view of raw cache clocks; never mutate trading feed."""
    if pin is None:
        return feed
    passive = copy(feed)
    passive.cache = dict(getattr(feed, "cache", {}))
    passive.receipts_ms = dict(getattr(feed, "receipts_ms", {}))
    rows, received = pin
    passive.cache[TICKER_URL] = [dict(zip(FIELDS, row)) for row in rows]
    passive.receipts_ms[TICKER_URL] = received
    return passive
