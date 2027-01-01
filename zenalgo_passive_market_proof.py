"""Optional Five Elements source receipts from the already-fetched raw cache.

Market.get() records the original decoded response clock. Existing Five source
diagnostics have no access to it. Prove the exact consumed futures/spot/USDC
closed rows without issuing a request, re-stamping a cache hit, or deriving a
clock from another source. No entry vote or z-score is changed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from statistics import mean, pstdev
from urllib.parse import urlencode
import zenalgo_config as C
from zenalgo_passive_clocks import finite_numeric, clock, wire_integer

FLAG = "MOON_PASSIVE_DATA_PROOF_ENABLED"
FUTURES = "https://api.mexc.com/api/v1/contract/"
SPOT = "https://api.mexc.com/api/v3/klines"


def futures_url(symbol, end):
    return FUTURES + "kline/" + symbol + "?" + urlencode(
        dict(interval="Min1", start=end - C.MINUTE_HISTORY * 60, end=end - 1))


def spot_url(symbol, end):
    return SPOT + "?" + urlencode(dict(symbol=symbol.replace("_", ""), interval="1m",
                                       endTime=end * 1000 - 1,
                                       limit=C.BASIS_WINDOW + 1 + C.BASIS_FETCH_BUFFER))


def _number(x):
    if type(x) not in (int, float, str):
        raise ValueError("bad numeric")
    n = float(x)
    if not math.isfinite(n):
        raise ValueError("nonfinite")
    return n


def _row(t, values, multiplier):
    if len(values) != 5:
        raise ValueError("wrong OHLCV arity")
    o, h, l, c, v = map(_number, values)
    v *= multiplier
    if not finite_numeric(v) or not 0 < l <= min(o, c) <= max(o, c) <= h or v < 0:
        raise ValueError("bad OHLCV")
    return [t, o, h, l, c, v]


def _cached_rows(feed, url, end, cutoff, *, spot, wanted, multiplier=1):
    cache, receipts = getattr(feed, "cache", None), getattr(feed, "receipts_ms", None)
    if not isinstance(cache, dict) or not isinstance(receipts, dict):
        return None
    received, payload = receipts.get(url), cache.get(url)
    if not clock(received) or not end * 1000 <= received <= cutoff:
        return None
    try:
        if spot:
            if not isinstance(payload, list):
                return None
            iterator = ((wire_integer(r[0]), r[1:6]) for r in payload)
        else:
            if not isinstance(payload, dict) or not all(isinstance(payload.get(k), list) for k in ("time","open","high","low","close","vol")):
                return None
            arrays = [payload[k] for k in ("time","open","high","low","close","vol")]
            if len({len(a) for a in arrays}) != 1:
                return None
            iterator = ((wire_integer(t), values) for t,*values in zip(*arrays))
        rows = {}
        for timestamp, values in iterator:
            # A provider timestamp must be on its exact closed minute grid;
            # int truncation or rounding would invent a witness.
            if timestamp is None or timestamp % (60000 if spot else 60):
                return None
            t = timestamp // 1000 if spot else timestamp
            if t not in wanted:
                continue
            if t in rows:
                return None
            rows[t] = _row(t, values, multiplier)
        if set(rows) != set(wanted):
            return None
        selected = [rows[t] for t in sorted(rows)]
        # Store only selected bounded economic values and their fingerprint;
        # never write the entire raw payload into the scanner state.
        return dict(received_ms=received, endpoint=url, rows=selected,
                    sha256=hashlib.sha256(json.dumps(selected, separators=(",",":"),allow_nan=False).encode()).hexdigest())
    except (ValueError, TypeError, IndexError, KeyError, OverflowError):
        return None


def _bar_row(b):
    return [b.t,b.o,b.h,b.l,b.c,b.v]


def _equal(a,b):
    # Both paths multiply the same original floats in the same units. A
    # different economic payload must not inherit the old source clock.
    return finite_numeric(a) and finite_numeric(b) and a == b


def _missing(reason):
    return dict(status=reason, actual_known_ms=None)


def market_receipts(feed, symbol, frame, d, cut_ms):
    """Prove current market-factor observations; leave all native votes intact."""
    out = {k: _missing("RAW_SOURCE_CLOCK_OR_PAYLOAD_UNAVAILABLE") for k in ("volume","basis","stable")}
    if (symbol not in C.SYMBOLS or not clock(cut_ms)
            or type(d.get("trigger_bar")) is not int
            or (end := d["trigger_bar"] + 60) % 60 or end <= 0
            or not end * 1000 <= cut_ms
            or getattr(feed, "now", 0) // 60 * 60 != end
            or frame.get("now") != getattr(feed, "now", None)):
        return out
    contract = frame.get("contract")
    if not finite_numeric(contract) or contract <= 0:
        return out
    tail = frame.get("m1", [])[-C.SPIKE_LOOKBACK-1:]
    wanted = list(range(end-(C.SPIKE_LOOKBACK+1)*60,end,60))
    if len(tail) != len(wanted) or [b.t for b in tail] != wanted:
        return out
    native = d["engine"]["flow"]
    futures = _cached_rows(feed,futures_url(symbol,end),end,cut_ms,spot=False,wanted=wanted,multiplier=contract)
    if futures is not None and futures["rows"] != [_bar_row(b) for b in tail]:
        futures = None
    if futures is not None:
        prior=mean(r[5] for r in futures["rows"][:-1])
        current=futures["rows"][-1]
        ratio=current[5]/prior if prior>0 else None
        if _equal(ratio,native.get("volume")):
            out["volume"]=dict(status="CLOCKED_EXACT_CLOSED_FUTURES_WINDOW",actual_known_ms=futures["received_ms"],
                nominal_close=end,value=current[5],ratio=ratio,ohlcv=current[1:],n=len(wanted),
                source=futures_url(symbol,end),sha256=futures["sha256"])
        spot = _cached_rows(feed,spot_url(symbol,end),end,cut_ms,spot=True,wanted=[end-60])
        b=frame.get("spot",{}).get(end-60)
        if b is not None and spot is not None and spot["rows"][0] == _bar_row(b):
            basis=current[4]/b.c-1
            if _equal(basis,native.get("basis")):
                out["basis"]=dict(status="CLOCKED_MATCHED_CLOSED_PERP_SPOT",nominal_close=end,
                    actual_known_ms=max(futures["received_ms"],spot["received_ms"]),
                    source=[futures_url(symbol,end),spot_url(symbol,end)],
                    source_receipts_ms=[futures["received_ms"],spot["received_ms"]],
                    sha256=[futures["sha256"],spot["sha256"]],value=basis,perp_close=current[4],spot_close=b.c)
    stable = _cached_rows(feed,spot_url("USDC_USDT",end),end,cut_ms,spot=True,wanted=[end-60])
    if stable is not None:
        value=stable["rows"][0][4]
        if _equal(value,frame.get("stable")) and _equal(value,d["engine"].get("stable")):
            out["stable"]=dict(status="CLOCKED_USDC_USDT_PROXY_NOT_FIAT",nominal_close=end,value=value,
                actual_known_ms=stable["received_ms"],source=spot_url("USDC_USDT",end),sha256=stable["sha256"])
    return out


def _recorded_clock(row, field, cutoff, symbol):
    proof = row.get("five_market_receipt",{}).get(field,{})
    if not isinstance(proof,dict):
        return False
    at,known=row.get("at"),proof.get("actual_known_ms")
    if type(at) is not int or proof.get("nominal_close") != at or not clock(known) or not at*1000<=known<=cutoff:
        return False
    expected=dict(volume="CLOCKED_EXACT_CLOSED_FUTURES_WINDOW",
                  basis="CLOCKED_MATCHED_CLOSED_PERP_SPOT",
                  stable="CLOCKED_USDC_USDT_PROXY_NOT_FIAT")
    if proof.get("status")!=expected[field] or not _equal(proof.get("value"),row.get(field)):
        return False
    def digest(x):
        return isinstance(x,str) and len(x)==64 and all(c in "0123456789abcdef" for c in x)
    try:
        if field=="volume":
            return (proof["source"]==futures_url(symbol,at) and digest(proof["sha256"]) and
                    proof["n"]==C.SPIKE_LOOKBACK+1 and proof["ohlcv"]==row["ohlcv"]
                    and proof["value"]==row["ohlcv"][4])
        if field=="basis":
            return (proof["source"]==[futures_url(symbol,at),spot_url(symbol,at)]
                    and len(proof["sha256"])==2 and all(digest(x) for x in proof["sha256"])
                    and len(proof["source_receipts_ms"])==2
                    and all(clock(x) and at*1000<=x<=known for x in proof["source_receipts_ms"])
                    and max(proof["source_receipts_ms"])==known
                    and proof["perp_close"]==row["ohlcv"][3] and proof["spot_close"]>0
                    and proof["value"]==proof["perp_close"]/proof["spot_close"]-1)
        return proof["source"]==spot_url("USDC_USDT",at) and digest(proof["sha256"])
    except (KeyError,TypeError,ValueError,IndexError,ZeroDivisionError):
        return False
