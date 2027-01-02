"""Bounded isolated evidence from existing ordinary MOON scan inputs.

No trading consumer, request, file writer, observer/server or public projection.
The entire namespace is optional, unreplayed and epistemically conservative:
an evicted or stale proof is UNKNOWN, never a vote or a synthetic zero.
"""
import base64
import hashlib
import json
import math
import os
from statistics import mean, pstdev

import zenalgo_config as C
from zenalgo_passive_clocks import clock, finite_numeric, economic_proof, payload, wire_ms, received_ms
from zenalgo_passive_oi import attach as collect_oi, digest as raw_digest, KEY as OI_KEY, OUTPUT as OI_OUTPUT
from zenalgo_passive_market_proof import market_receipts

FLAG = "MOON_PASSIVE_DATA_PROOF_ENABLED"
KEY = "moon_passive_data_proof_v1"
MAX_SYMBOL_BYTES = 36 * 1024
MAX_TOTAL_BYTES = 256 * 1024
FIELDS = ("volume", "delta", "oi", "basis", "stable")
MARKET = ("volume", "basis", "stable")
FIELD_CODE = dict(volume="v",delta="d",oi="o",basis="b",stable="s")


def enabled():
    return os.getenv(FLAG) == "1"


def encoded(obj):
    # The exact compact canonical state writer configuration, including Unicode.
    return json.dumps(obj, allow_nan=False, ensure_ascii=False,
                      separators=(",", ":"), sort_keys=True).encode()


def size(obj):
    try:
        return len(encoded(obj))
    except (TypeError, ValueError, OverflowError, UnicodeError, RecursionError):
        return MAX_TOTAL_BYTES + 1


def fingerprint(obj):
    return base64.urlsafe_b64encode(hashlib.sha256(encoded(obj)).digest()).decode().rstrip("=")


def unknown(reason):
    return dict(status="UNKNOWN", reason=reason,
                authority="DIAGNOSTIC_ONLY_NO_TRADING_VOTE")


def _prefix(history, end):
    if type(end) is not int or end <= 0 or end % 60 or not isinstance(history, list):
        return None
    if any(not isinstance(r, dict) or type(r.get("at")) is not int or
           r["at"] <= 0 or r["at"] % 60 for r in history):
        return None
    rows = [r for r in history if r["at"] <= end]
    if not rows or rows[-1]["at"] != end or any(a["at"] >= b["at"] for a,b in zip(rows,rows[1:])):
        return None
    return rows


def _point(row):
    ex = wire_ms(row.get("exchange_time")); rec = received_ms(row.get("received"))
    val = row.get("oi")
    if ex is None or rec is None or not ex <= rec or not finite_numeric(val) or val <= 0:
        return None
    return [row["at"], val, ex, rec]


def _native_body(field, row, prior, decision):
    """Recheck consumed native observations at their original decision."""
    if not finite_numeric(row.get(field)):
        return None
    if field == "volume":
        bar = row.get("ohlcv")
        return bar if isinstance(bar, list) and len(bar) == 5 and bar[4] == row[field] else None
    if field == "basis":
        bar = row.get("ohlcv")
        return [row[field], bar[3]] if isinstance(bar, list) and len(bar) == 5 else None
    if field == "stable":
        return [row[field]]
    if field == "delta":
        group = prior[-C.DELTA_LENGTH+1:] + [row]
        if len(group) != C.DELTA_LENGTH or any(b["at"]-a["at"] != 60 for a,b in zip(group,group[1:])):
            return None
        out = []
        for r in group:
            p = economic_proof(r)
            if (p is None or r.get("valid") is not True or r.get("reason") or r.get("disputed")
                    or not clock(p.get("known_ms")) or not clock(p.get("received_ms"))
                    or not r["at"]*1000 <= p["known_ms"] <= decision
                    or not p["received_ms"] <= p["known_ms"]):
                return None
            out.append([payload(r), p["known_ms"], p["received_ms"], p["via"]])
        return out
    if field == "oi":
        previous = next((r for r in reversed(prior) if finite_numeric(r.get("oi"))), None)
        a, b = _point(previous or {}), _point(row)
        if (a is None or b is None or not a[2] < b[2] <= b[3] <= decision
                or not a[3] <= b[3] or b[2]-a[2] > C.MAX_OI_GAP*1000):
            return None
        return [a,b]
    return None


def _same_quote(symbol, point, record):
    if not isinstance(record,dict) or not isinstance(record.get("proof"),dict):
        return False
    receipt=record["proof"]
    return (receipt.get("symbol")==symbol and receipt.get("scan")==record.get("scan") and
            receipt.get("source")=="MEXC_TICKER_RAW_CACHE" and
            receipt.get("oi_clock")=="TICKER_PAYLOAD_TIMESTAMP_ONLY" and
            receipt.get("sha256")==raw_digest({k:v for k,v in receipt.items() if k!="sha256"}) and
            point[1] == receipt.get("oi") and point[2] == receipt.get("exchange_ms") and
            clock(receipt.get("received_ms")) and point[2] <= receipt["received_ms"] <= point[3])


def _binding(symbol, field, row, decision, known, source_digest, native):
    return fingerprint([symbol, row["at"], decision, field, row[field],
                        known, source_digest, native])


def _current(symbol, d, frame, feed, rows, cut, quotes):
    row, prior = rows[-1], rows[:-1]
    market = market_receipts(feed,symbol,frame,d,cut)
    fields = {}
    for field in FIELDS:
        native = _native_body(field, row, prior, cut)
        if native is None:
            continue
        if field in MARKET:
            proof = market.get(field,{})
            known=proof.get("actual_known_ms")
            if proof.get("value") != row.get(field) or not clock(known):
                continue
            source = fingerprint(proof)
        elif field == "delta":
            tape = d["suite"]["tape"]
            if (tape.get("valid") is not True or tape.get("reason") or tape.get("disputed")
                    or tape.get("at") != row["at"] or tape.get("delta") != row["delta"]):
                continue
            known=max(x[1] for x in native)
            source=fingerprint(native)
        else:
            # Two raw ordinary ticker receipts only: a nominal quote pair, not
            # an independently clocked continuous OI path or exact aligned flow.
            if len(quotes)<2:
                continue
            a,b=quotes[-2:]
            if not _same_quote(symbol,native[0],a) or not _same_quote(symbol,native[1],b):
                continue
            known=b["proof"]["received_ms"]
            source=fingerprint([a["proof"],b["proof"]])
        if not clock(known) or not row["at"]*1000 <= known <= cut:
            continue
        # Keep both full 256-bit digests, packed without redundant JSON
        # punctuation. Millisecond offsets reconstruct exact original clocks.
        fields[FIELD_CODE[field]] = [cut-known,source+_binding(symbol,field,row,cut,known,source,native)]
    return [cut-row["at"]*1000, fields]


def _digest(x):
    return isinstance(x,str) and len(x)==43 and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in x)


def _verified(symbol, row, prior, field, rec, cutoff):
    if (not isinstance(rec,list) or len(rec)!=2 or type(rec[0]) is not int or
            rec[0]<0 or not isinstance(rec[1],dict)):
        return False
    decision=row["at"]*1000+rec[0]
    x=rec[1].get(FIELD_CODE[field])
    if (not isinstance(x,list) or len(x)!=2 or type(x[0]) is not int or
            x[0]<0 or not isinstance(x[1],str) or len(x[1])!=86):
        return False
    known=decision-x[0];source,bind=x[1][:43],x[1][43:]
    if not clock(decision) or not clock(known) or not row["at"]*1000 <= known <= decision <= cutoff or not _digest(source) or not _digest(bind):
        return False
    native=_native_body(field,row,prior,decision)
    return native is not None and bind==_binding(symbol,field,row,decision,known,source,native)


def _five(symbol,d,frame,feed,history,cut,quotes,old,budget=20*1024):
    rows = _prefix(history,d.get("trigger_bar",0)+60)
    if rows is None:
        return {},unknown("HISTORY_UNKNOWN")
    current=rows[-1]
    records={}
    if isinstance(old,dict):
        # Retain the current/30 most recent finite samples for each factor, not
        # a broad copy of native history. Sparse older samples may be evicted
        # by hard cap; completeness will then be false.
        wanted={r["at"] for f in FIELDS for r in [r for r in rows if finite_numeric(r.get(f))][-C.BASIS_WINDOW-1:]}
        for r in rows[:-1]:
            x=old.get(str(r["at"]))
            if r["at"] in wanted and isinstance(x,list) and size(x)<=1024:
                records[str(r["at"])]=x
    fresh=_current(symbol,d,frame,feed,rows,cut,quotes)
    if fresh[1]:
        records[str(current["at"])]=fresh
    # Hard proof-budget, deterministic newest-first eviction of whole records.
    while size(records)>budget:
        if not records:
            break
        del records[min(records,key=int)]
    proof={}
    for field in FIELDS:
        native=[(i,r) for i,r in enumerate(rows[:-1]) if finite_numeric(r.get(field))][-C.BASIS_WINDOW:]
        clocked=[r for i,r in native if _verified(symbol,r,rows[:i],field,records.get(str(r["at"])),cut)]
        current_bound=_verified(symbol,current,rows[:-1],field,records.get(str(current["at"])),cut)
        complete=bool(current_bound and len(native)>=C.MIN_BASIS_SAMPLES and len(clocked)==len(native))
        z=None
        if complete:
            vals=[r[field] for r in clocked]; sd=pstdev(vals)
            if sd:
                z=(current[field]-mean(vals))/sd
        reported=d["suite"]["modules"]["Five Elements"]["metrics"].get("z",{}).get(field)
        matches=bool(complete and finite_numeric(z) and finite_numeric(reported) and
                     math.isclose(z,reported,rel_tol=1e-10,abs_tol=1e-9))
        proof[field]=dict(native_n=len(native),bound_n=len(clocked),current_bound=current_bound,
                          complete=complete,verified_native_z=z if matches else None,matches_reported=matches)
    return records,dict(status="OBSERVED_NOT_ADMISSION",decision_ms=cut,nominal_close=current["at"],
                        authority="RECORDED_CAUSAL_DIAGNOSTIC_ONLY",
                        bound_current_count=sum(x["current_bound"] for x in proof.values()),
                        full_native_z_count=sum(x["matches_reported"] for x in proof.values()),
                        independent_exact_oi_flow="UNKNOWN",independent_five_sequence="UNKNOWN",
                        raw_historical_source_authentication="UNKNOWN",z_provenance=proof)


def attach(state,symbol,d,frame,feed,decision):
    """Fail passive, publish at most one bounded isolated record per symbol."""
    if not enabled() or symbol not in C.SYMBOLS:
        return False
    try:
        stored=state.get(KEY,{})
        root={k:v for k,v in stored.items() if k in C.SYMBOLS and
              isinstance(v,dict) and size(v)<=MAX_SYMBOL_BYTES} if isinstance(stored,dict) else {}
        old=root.get(symbol,{})
        cut=int(decision*1000)
        if not clock(cut):
            raise ValueError("decision clock")
        history=state.get("measurements",{}).get(symbol,[])
        if not d.get("suite") or not frame.get("m1") or not history:
            root[symbol]={"latest":unknown("SOURCE_UNAVAILABLE")}
        else:
            # The inherited raw-minute collector mutates only these local
            # disposable dictionaries. No trading row/suite is ever edited.
            holder={OI_KEY:{symbol:old.get("oi",{})}}
            output={}
            collect_oi(holder,symbol,output,frame["m1"],history,d["quote"],feed,cut)
            oi=holder[OI_KEY].get(symbol,{})
            raw=output.get(OI_OUTPUT,unknown("OI_UNKNOWN"))
            budget=max(0,min(20*1024,MAX_SYMBOL_BYTES-size(oi)-size(raw)-2048))
            records,five=_five(symbol,d,frame,feed,history,cut,oi.get("quotes",[]),old.get("five",{}),budget)
            root[symbol]=dict(oi=oi,five=records,latest=dict(oi=raw,five=five))
            if os.getenv('MOON_M1_ORIGIN_ENABLED')=='1' and five.get('decision_ms')==cut:
                try:
                    from zenalgo_m1_origin import add
                    reported=d['suite']['modules']['Five Elements']['metrics']['z'].get('delta')
                    add(symbol,root[symbol],old,_prefix(history,five['nominal_close']),
                        d['quote']['contract'],reported,cut,MAX_SYMBOL_BYTES)
                except Exception:
                    # Preserve the existing namespace even if optional evidence fails.
                    root[symbol].pop('m1_origin_v1',None)
            if size(root[symbol])>MAX_SYMBOL_BYTES:
                # Discard the complete new diagnostic snapshot, including any
                # summary depending on its dropped receipts. Native state is
                # untouched. Next ordinary scan starts fresh evidence.
                root[symbol]={"latest":unknown("DIAGNOSTIC_BYTE_CAP")}
        # A second independent global cap covers symbol-key/namespace overhead.
        if size({KEY:root})>MAX_TOTAL_BYTES:
            root={symbol:{"latest":unknown("DIAGNOSTIC_TOTAL_BYTE_CAP")}}
        state[KEY]=root
    except Exception:
        # No failed proof can stop the native cycle or present stale proof as
        # current. Only this explicitly owned diagnostic namespace can change.
        root=state.get(KEY,{})
        root={k:v for k,v in root.items() if k in C.SYMBOLS and isinstance(v,dict)
              and size(v)<=MAX_SYMBOL_BYTES} if isinstance(root,dict) else {}
        root[symbol]={"latest":unknown("DIAGNOSTIC_ERROR")}
        state[KEY]=root if size({KEY:root})<=MAX_TOTAL_BYTES else {symbol:{"latest":unknown("DIAGNOSTIC_TOTAL_BYTE_CAP")}}
    return True
