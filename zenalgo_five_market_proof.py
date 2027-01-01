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
from zenalgo_flow_clock import finite_numeric
from zenalgo_fast_source import clock, wire_integer

FLAG = "MOON_FIVE_MARKET_SOURCE_PROOF"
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


def attach(state, symbol, d, frame, feed, decision):
    """Default OFF, fail-safe. Persists three bounded per-minute receipts prospectively.

    Separate evidence from native research_v5_sources; do not alter the old
    proof statuses or claim independent OI/trade-flow coverage from market clocks.
    """
    if os.environ.get(FLAG)!="1":
        return False
    metrics=None
    current=None
    try:
        metrics=d["suite"]["modules"]["Five Elements"]["metrics"]
        history=state["measurements"][symbol]
        cutoff=int(decision*1000)
        end=d["trigger_bar"]+60
        from zenalgo_five_sequence import enabled as causal_sequence, prefix, rejected
        causal=causal_sequence()
        if causal:
            eligible,reason=prefix(history,end)
            if reason:
                rejected(metrics,history,end,reason);return True
            # Use the same eligible prefix even if a later archived row is present.
            history=eligible
        current=[r for r in history if r["at"]==end]
        if len(current)!=1:
            metrics["research_v6_market_sources"]={"status":"CURRENT_RECEIPT_MISSING_OR_DUPLICATE"}
            return True
        current=current[0]
        sources=market_receipts(feed,symbol,frame,d,cutoff)
        # Each new decision supersedes only its own same-minute proof, never
        # overwrites historical rows using a later fetched response.
        for k,v in list(sources.items()):
            if v["actual_known_ms"] is not None and not _equal(v["value"],current.get(k)):
                sources[k]=_missing("LEDGER_VALUE_MISMATCH")
        receipt={k:v for k,v in sources.items() if v["actual_known_ms"] is not None}
        from zenalgo_indicator_diagnostics import five_factor_sources
        previous=five_factor_sources(d,history,decision,frame)
        old=previous.get("source",{})
        proof_count = len(receipt)+sum(old.get(k,{}).get("actual_known_ms") is not None for k in ("delta","oi"))
        zprov={}
        prior=[r for r in history if r["at"]<end]
        for field in sources:
            native=[r for r in prior if finite_numeric(r.get(field))][-C.BASIS_WINDOW:]
            clocked=[r for r in native if _recorded_clock(r,field,cutoff,symbol)]
            z=None
            if field in receipt and len(clocked)>=C.MIN_BASIS_SAMPLES:
                vals=[r[field] for r in clocked]
                sd=pstdev(vals)
                if sd:
                    z=(current[field]-mean(vals))/sd
            zprov[field]=dict(native_n=len(native),clocked_n=len(clocked),clocked_subset_z=z,
                entire_native_distribution_clocked=(field in receipt and len(native)>=C.MIN_BASIS_SAMPLES and len(clocked)==len(native)))
        metrics["research_v6_market_sources"]=dict(status="OBSERVED_NOT_ADMISSION",authority="DIAGNOSTIC_ONLY",
            nominal_close=end,decision_ms=cutoff,market_sources=sources,market_current_clock_count=len(receipt),
            combined_current_factor_clock_count=proof_count,
            strict_delta_status=old.get("delta",{}).get("status","UNKNOWN"),
            nominal_oi_pair_status=old.get("oi",{}).get("status","UNKNOWN"),
            z_provenance=zprov,independent_exact_oi_flow="UNKNOWN",vendor_parity="UNKNOWN")
        if receipt:
            current["five_market_receipt"]=receipt
        else:
            current.pop("five_market_receipt",None)
        if causal:
            from zenalgo_five_sequence import attach as attach_sequence
            attach_sequence(symbol,metrics,history,cutoff,previous)
    except Exception:
        # No market diagnostics can abort analysis. Avoid emitting a partial
        # clock-proof if an unexpected malformed object slipped through.
        if isinstance(current,dict):
            current.pop("five_market_receipt",None)
            if os.environ.get("MOON_FIVE_CAUSAL_SEQUENCE")=="1":
                current.pop("five_sequence_receipt",None)
        if isinstance(metrics,dict):
            metrics["research_v6_market_sources"]={"status":"DIAGNOSTIC_ERROR"}
            if os.environ.get("MOON_FIVE_CAUSAL_SEQUENCE")=="1":
                metrics["research_v7_causal_sequence"]={"status":"DIAGNOSTIC_ERROR"}
    return True
