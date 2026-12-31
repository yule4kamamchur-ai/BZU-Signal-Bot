"""Optional, non-gating MEXC diagnostics for CORE 9B.

Not a vendor ZenAlgo reproduction. No market requests, no route votes,
no rank/price/SL/TP/risk changes. Called only via explicit opt-in.
"""
import os
from math import isfinite
from statistics import mean
import zenalgo_config as C
from zenalgo_suite import ema, rsi, crossing

FLAG = "MOON_INDICATOR_WARMUP_DIAGNOSTICS"
REFERENCE_FLAG = "MOON_INDICATOR_REFERENCE_DIAGNOSTICS"

def q_ema100(bars, now, step=300):
    """Local RSI/EMA100, using only warmed RSI and a contiguous closed suffix."""
    # Input order is part of the eligible receipt. Reject duplicates/unsorted
    # closed observations, but never let later ineligible rows rewrite history.
    closed = [b for b in bars if b.t + step <= now]
    if not closed:
        return dict(status="NO_CLOSED_BARS", points=[], cross=None)
    if any(b.t <= a.t for a,b in zip(closed,closed[1:])):
        return dict(status="INVALID_ORDER", points=[], cross=None)
    # No silent use of a stale suffix if the most recent bar is absent.
    if now - (closed[-1].t+step) >= step:
        return dict(status="STALE_END", points=[], cross=None)
    i = len(closed)-1
    while i and closed[i].t - closed[i-1].t == step:
        i -= 1
    contiguous = closed[i:]
    xs = [b.c for b in contiguous]
    if not all(isinstance(x,(float,int)) and not isinstance(x,bool) and isfinite(x) and x>0 for x in xs):
        return dict(status="INVALID_CLOSE", points=[], cross=None)
    required = C.SUITE_RSI_LENGTH + 100
    result = dict(status="WARMUP", candles=len(xs), required_candles=required,
                  warmed_rsi=max(0,len(xs)-C.SUITE_RSI_LENGTH),
                  points=[], cross=None, ema100=None, basis="LOCAL_RSI14_EMA100")
    if len(xs) < required:
        return result
    # Preserve native RSI arithmetic; discard pre-14-change synthetic values.
    # This is deliberately *not* a claim of Wilder/ZenAlgo parity.
    rs = rsi(xs,C.SUITE_RSI_LENGTH)[C.SUITE_RSI_LENGTH:]
    line = ema(rs,100)
    points = [[b.t+step,y] for b,y in zip(contiguous[C.SUITE_RSI_LENGTH+99:],line[99:])]
    result.update(status="AVAILABLE", points=points[-C.SUITE_SERIES_LENGTH:],
                  ema100=line[-1], cross=crossing(rs,line) if len(rs)>100 else None)
    return result

def ultimate_coverage(current):
    """Do not confuse impossible retention with missing or neutral flow."""
    out = {}
    for tf,step in (("M1",60),("M5",300),("M15",900),("H1",3600),("H4",14400)):
        row = current.get(tf)
        required = C.DELTA_LENGTH*step//60
        value = None if row is None else row.get("actual_ratio")
        if required > C.OBSERVATIONS:
            status = "RETENTION_LIMIT" if value is None else "INCONSISTENT_SCOPE"
        elif row is None:
            status = "CLOSED_WINDOW_UNAVAILABLE"
        else:
            status = ("AVAILABLE" if isinstance(value,(int,float)) and not isinstance(value,bool)
                      and isfinite(value) else "STRICT_TAPE_UNAVAILABLE")
        out[tf] = dict(status=status,required_m1=required,retained_max_m1=C.OBSERVATIONS,
                       actual_ratio=value if status=="AVAILABLE" else None,
                       proxy_ratio=None if row is None else row.get("proxy_ratio"))
    return out

def _finite_positive(x):
    return type(x) in (int, float) and isfinite(x) and x > 0

def _closed_suffix(bars, now, step):
    # Validate the eligible prefix, never future data. Retain only the
    # contiguous closed suffix after any gap; missing data is not zero.
    if not all(type(b.t) in (int, float) and isfinite(b.t) for b in bars):
        return [], "INVALID_TIMESTAMP"
    seq = [b for b in bars if b.t + step <= now]
    if not seq:
        return [], "NO_CLOSED_BARS"
    if any(b.t <= a.t for a,b in zip(seq,seq[1:])):
        return [], "INVALID_ORDER"
    if now - (seq[-1].t + step) >= step:
        return [], "STALE_END"
    i = len(seq) - 1
    while i and seq[i].t - seq[i-1].t == step:
        i -= 1
    seq = seq[i:]
    if not all(all(_finite_positive(v) for v in (b.o,b.h,b.l,b.c))
               and b.l <= min(b.o,b.c) <= max(b.o,b.c) <= b.h
               for b in seq):
        return [], "INVALID_OHLC"
    return seq, None

def _seeded_smooth(values, n, alpha):
    # First fully warmed value is the arithmetic mean of the first n
    # observations. Recurrence starts at observation n+1, no synthetic zeros.
    if len(values) < n:
        return []
    out = [mean(values[:n])]
    for value in values[n:]:
        out.append(out[-1] + alpha * (value - out[-1]))
    return out

def reference_wilder(bars, now, step=300):
    """Closed-bar local textbook reference, NOT vendor equivalence or a vote.

    n changes seed RSI/DMI; n DX observations seed ADX. Flat RSI=50 and
    zero-range DMI/DX=0 are explicitly chosen conventions. EMA is SMA-seeded
    on valid RSI only. Every first_nominal_close_at is a scheduled candle close, not a source-known or received timestamp.
    """
    seq, reason = _closed_suffix(bars, now, step)
    rn, an = C.SUITE_RSI_LENGTH, C.SUITE_ADX_LENGTH
    required = dict(rsi=rn+1, dmi=an+1, adx=2*an, q_ema100=rn+100)
    ready = {name: len(seq) >= count for name,count in required.items()}
    status = reason or ("AVAILABLE" if all(ready.values()) else
                        "PARTIAL_WARMUP" if any(ready.values()) else "WARMUP")
    result = dict(status=status, candles=len(seq),
                  coverage={name: reason or ("AVAILABLE" if ok else "WARMUP")
                            for name,ok in ready.items()},
                  close=seq[-1].t+step if seq else None, required_candles=required,
                  first_nominal_close_at={}, rsi=None, plus_di=None, minus_di=None,
                  adx=None, q_ema100=None, q_cross=None,
                  basis="LOCAL_SMA_SEEDED_WILDER_RSI_DMI_ADX_EMA",
                  vendor_parity="UNKNOWN")
    if reason:
        return result
    changes = [b.c-a.c for a,b in zip(seq,seq[1:])]
    gains = _seeded_smooth([max(0,x) for x in changes],rn,1/rn)
    losses = _seeded_smooth([max(0,-x) for x in changes],rn,1/rn)
    rs = [100*g/(g+l) if g+l else 50.0 for g,l in zip(gains,losses)]
    if rs:
        result["rsi"] = rs[-1]
        result["first_nominal_close_at"]["rsi"] = seq[rn].t+step
    if len(rs) >= 100:
        q = _seeded_smooth(rs,100,2/101)
        result["q_ema100"] = q[-1]
        result["first_nominal_close_at"]["q_ema100"] = seq[rn+99].t+step
        if len(q) > 1:
            result["q_cross"] = crossing(rs[-2:],q[-2:])
    tr, plus, minus = [], [], []
    for a,b in zip(seq,seq[1:]):
        u,v = b.h-a.h,a.l-b.l
        tr.append(max(b.h,a.c)-min(b.l,a.c))
        plus.append(u if u>max(v,0) else 0.0)
        minus.append(v if v>max(u,0) else 0.0)
    tr = _seeded_smooth(tr,an,1/an)
    plus = _seeded_smooth(plus,an,1/an)
    minus = _seeded_smooth(minus,an,1/an)
    p = [100*x/y if y else 0.0 for x,y in zip(plus,tr)]
    m = [100*x/y if y else 0.0 for x,y in zip(minus,tr)]
    if p:
        result.update(plus_di=p[-1],minus_di=m[-1])
        result["first_nominal_close_at"]["dmi"] = seq[an].t+step
    dx = [100*abs(a-b)/(a+b) if a+b else 0.0 for a,b in zip(p,m)]
    adx = _seeded_smooth(dx,an,1/an)
    if adx:
        result["adx"] = adx[-1]
        result["first_nominal_close_at"]["adx"] = seq[2*an-1].t+step
    return result


def attach(d, f):
    """Passive diagnostic fields only. OFF by default; no mutation when OFF."""
    warmup = os.environ.get(FLAG) == "1"
    reference = os.environ.get(REFERENCE_FLAG) == "1"
    if not (warmup or reference):
        return False
    mods = d["suite"]["modules"]
    if warmup:
        q = mods["Q"]["metrics"]
        u = mods["Ultimate"]["metrics"]
        q["research_v3_warmup"] = q_ema100(f["m5"],f["now"])
        u["research_v3_coverage"] = ultimate_coverage(u.get("research_v2",{}))
    if reference:
        # A single bounded receipt. Native module metrics, scores and curves
        # stay byte-identical outside this opt-in diagnostic field.
        mods["Advanced RSI"]["metrics"]["research_v4_reference"] = reference_wilder(f["m5"],f["now"])
    return True

# CORE 10.1: source proof for the existing Five Elements display. This is
# deliberately independent of native votes, score, or admission.
FIVE_SOURCE_FLAG = "MOON_FIVE_FACTOR_SOURCE_DIAGNOSTICS"


def _number(v):
    return type(v) in (int,float) and isfinite(v)


def _equal(a,b):
    from math import isclose
    return (a is None and b is None) or (
        _number(a) and _number(b) and isclose(a,b,rel_tol=1e-10,abs_tol=1e-9))


def _quote_clock(row, decision):
    exchange,received=row.get("exchange_time"),row.get("received")
    if not all(_number(v) and v>0 for v in (exchange,received,decision)):
        return False
    return exchange<=received<=decision


def _delta_clock(row, decision):
    from zenalgo_flow_clock import positive_clock
    at=row.get("at")
    receipt,known,first=(row.get(x) for x in ("flow_received_ms","known_ms","first_verified_ms"))
    if (not row.get("valid") or row.get("disputed") or row.get("reason") or
            row.get("via") not in ("REST","WS") or not positive_clock(at) or
            not all(positive_clock(v) for v in (receipt,known,first))):
        return False
    return (max(at*1000,receipt,first)<=known<=decision*1000 and at*1000<=first and
            all(_number(row.get(x)) for x in ("buy","sell","delta")) and
            min(row["buy"],row["sell"])>=0 and _equal(row["buy"]-row["sell"],row["delta"]))


def _z(value, rows, field):
    if not _number(value) or len(rows)<C.MIN_BASIS_SAMPLES:
        return None
    values=[r[field] for r in rows]
    from statistics import pstdev
    sd=pstdev(values)
    return (value-mean(values))/sd if sd else None


def _z_receipts(history, current, reported, decision):
    out={}
    end=current["at"]
    # The native distribution uses the prior N observations, not contiguous
    # minutes; here we independently disclose both nominal and clock-backed
    # sample size, without changing the existing calculation or its result.
    prior=[r for r in history if _number(r.get("at")) and r["at"]<end]
    for field in ("volume","delta","oi","basis","stable"):
        rows=[r for r in prior if _number(r.get(field))][-C.BASIS_WINDOW:]
        if field=="delta":
            clocked=[r for r in rows if _delta_clock(r,decision)]
            current_clocked=_delta_clock(current,decision)
            clock_source="MEASURED_TRADE_RECEIPT"
        elif field=="oi":
            clocked=[r for r in rows if _quote_clock(r,decision)]
            current_clocked=_quote_clock(current,decision)
            clock_source="OI_QUOTE_RECEIPT"
        else:
            # Quote receive clock does not certify the unrelated raw M1,
            # spot-basis or USDC source. Do not borrow that timestamp.
            clocked=[];current_clocked=False
            clock_source="RAW_SOURCE_CLOCK_UNAVAILABLE"
        calc=_z(current.get(field),rows,field)
        gaps=sum(max(0,(b["at"]-a["at"])//60-1) for a,b in zip(rows,rows[1:]))
        out[field]=dict(reported=reported.get(field),recomputed=calc,
            same_native_distribution=_equal(calc,reported.get(field)),
            prior_observations=len(rows),first_nominal_close=rows[0]["at"] if rows else None,
            last_nominal_close=rows[-1]["at"] if rows else None,
            skipped_nominal_minutes=gaps,clock_proven_observations=len(clocked),
            raw_clock_basis=clock_source,
            clock_only_z=_z(current.get(field),clocked,field) if current_clocked else None)
    return out


def _spot_components(tape, end):
    """Arithmetic consistency only: source arrival was not persisted here."""
    actual=tape.get("spot_ratio_actual")
    if actual is None:
        return dict(status="UNAVAILABLE",ratio=None)
    if tape.get("at")!=end:
        return dict(status="STALE_MINUTE",ratio=None)
    vals=[tape.get(k) for k in ("spot_buy","spot_sell","spot_delta","spot_coverage")]
    if not all(_number(v) for v in vals):
        return dict(status="MISSING_CURRENT_COMPONENTS",ratio=None)
    buy,sell,delta,coverage=vals
    if not (min(buy,sell)>=0 and buy+sell>0 and C.TAPE_COVERAGE<=coverage<=1/C.TAPE_COVERAGE and
            _equal(buy-sell,delta) and _equal(delta/(buy+sell),actual)):
        return dict(status="ECONOMIC_MISMATCH",ratio=None)
    return dict(status="MATCHED_COMPONENTS_NO_SOURCE_CLOCK",ratio=actual)


def five_factor_sources(d, history, decision, f=None):
    """Passive same-decision source receipts. Never infer unavailable clocks.

    Use immutable as-of history. A later revised state alone cannot establish
    the clock of an earlier decision. No vendor or strategy efficacy claim.
    """
    from zenalgo_evidence import window
    if not _finite_positive(decision):
        return dict(status="INVALID_DECISION_CLOCK")
    trigger=d.get("trigger_bar")
    if type(trigger) is not int or trigger%60 or not 0<trigger+60<=decision:
        return dict(status="INVALID_TRIGGER")
    end=trigger+60
    if decision-end>C.SIGNAL_AGE:
        return dict(status="STALE_TRIGGER")
    if any(type(r.get("at")) is not int or r["at"]<=0 or r["at"]%60 for r in history):
        return dict(status="INVALID_HISTORY_TIMESTAMP")
    # Later ineligible closed minutes cannot change an earlier as-of prefix.
    history=[r for r in history if r["at"]<=end]
    current_candidates=[r for r in history if r["at"]==end]
    if len(current_candidates)!=1:
        return dict(status="CURRENT_RECEIPT_MISSING_OR_DUPLICATE")
    current=current_candidates[0]
    if any(b["at"]<=a["at"] for a,b in zip(history,history[1:])):
        return dict(status="INVALID_HISTORY_ORDER")
    suite=d["suite"];e=d["engine"];q=d["quote"];oi=d["oi"];tape=suite["tape"]
    metrics=suite["modules"]["Five Elements"]["metrics"]
    reported=metrics["z"]
    source={}
    # Volume ratio is a closed M1 calculation, not a trade-arrival clock.
    if f is not None:
        bars=[(b.t+60,b.v) for b in f.get("m1",[]) if b.t+60<=end][-C.SPIKE_LOOKBACK-1:]
    else:
        bars=[(r["at"],r.get("ohlcv",[None]*5)[4]) for r in history
              if r["at"]<=end and isinstance(r.get("ohlcv"),list) and len(r["ohlcv"])==5][-C.SPIKE_LOOKBACK-1:]
    volume=None
    if (len(bars)==C.SPIKE_LOOKBACK+1 and bars[-1][0]==end and
            all(b[0]-a[0]==60 for a,b in zip(bars,bars[1:])) and
            all(_number(v) and v>=0 for _,v in bars)):
        base=mean(v for _,v in bars[:-1])
        if base>0:volume=bars[-1][1]/base
    source["volume"]=dict(status=("CLOSED_PREFIX_NO_RAW_SOURCE_CLOCK" if volume is not None
                                  and _equal(volume,e["flow"].get("volume")) else
                                  "RATIO_MISMATCH" if volume is not None else "WINDOW_UNAVAILABLE"),
                           ratio=volume,native=e["flow"].get("volume"),nominal_close=end,
                           actual_known_ms=None)
    # Current tape and windows are separate from finite historical Z coverage.
    cutoff=int(decision*1000)
    one=window(history,end,1,cutoff_ms=cutoff)
    fourteen=window(history,end,C.DELTA_LENGTH,cutoff_ms=cutoff)
    aligned=(tape.get("at")==end and _equal(tape.get("delta"),current.get("delta")))
    required=[r for r in history if end-(C.DELTA_LENGTH-1)*60<=r["at"]<=end]
    strict=(len(required)==C.DELTA_LENGTH and all(_delta_clock(r,decision) for r in required) and
            aligned and not tape.get("disputed") and tape.get("valid") is True and
            not tape.get("reason") and not one.get("reason") and
            not fourteen.get("reason") and fourteen.get("thin")==0)
    if strict:
        from zenalgo_flow_clock import economic_proof
        proofs=[economic_proof(r) for r in required]
        known=max(p["known_ms"] if p else r["known_ms"] for p,r in zip(proofs,required))
        complete_economic_proofs=all(p is not None for p in proofs)
    else:
        known=None;complete_economic_proofs=False
    source["delta"]=dict(status=("EXACT_STRICT_WINDOWS_CLOCKED" if strict else
                "THIN_AGGREGATE_NOT_STRICT" if not one.get("reason") and not fourteen.get("reason")
                and fourteen.get("thin",0) else
                "CLOCK_OR_SOURCE_UNPROVEN" if not one.get("reason") and not fourteen.get("reason")
                else (one.get("reason") or fourteen.get("reason"))),
        native_source=tape.get("source"),nominal_close=end,
        receipt_ms=current.get("flow_received_ms"),recorded_known_ms=current.get("known_ms"),
        actual_known_ms=known,known_basis=("MATCHING_ECONOMIC_PAYLOAD_RECEIPTS" if complete_economic_proofs else "IMMUTABLE_ASOF_RECORDS" if strict else None),
        clocked_strict_minutes=sum(_delta_clock(r,decision) for r in required),
        m1_reason=one.get("reason"),delta14_reason=fourteen.get("reason"),thin14=fourteen.get("thin"))
    # Open interest is two timestamped observation points; the nominal M1
    # interval does not prove a continuous OI/tick path or exact flow pairing.
    prev=next((r for r in reversed(history) if r["at"]<end and _number(r.get("oi"))),None)
    now_quote=dict(exchange_time=q.get("asof"),received=q.get("received"))
    point=(oi.get("valid") is True and _number(q.get("oi")) and q["oi"]>0 and
           _equal(oi.get("oi"),q["oi"]) and _equal(current.get("oi"),q["oi"]) and
           _quote_clock(now_quote,decision) and _quote_clock(current,decision) and
           _equal(current.get("exchange_time"),q.get("asof")) and _equal(current.get("received"),q.get("received")) and
           decision-q["asof"]<=C.MAX_QUOTE_AGE)
    pair=bool(point and prev and _quote_clock(prev,decision) and
              prev["exchange_time"]<q["asof"] and prev["received"]<=q["received"] and
              0<q["asof"]-prev["exchange_time"]<=C.MAX_OI_GAP and
              _equal(prev.get("oi"),oi.get("previous_oi")))
    source["oi"]=dict(status="CLOCKED_QUOTE_PAIR_NOT_CONTINUOUS" if pair else "POINT_OR_PAIR_UNPROVEN",
        current_exchange=q.get("asof"),current_received=q.get("received"),previous_exchange=prev.get("exchange_time") if prev else None,
        previous_received=prev.get("received") if prev else None,
        observed_interval_s=q["asof"]-prev["exchange_time"] if pair else None,
        actual_known_ms=q["received"]*1000 if pair else None)
    # The basis ratio uses matched closed perp/spot candles. Archived rows only
    # have the reported pair-derived value and no separate spot candle receipt.
    basis=e["flow"].get("basis")
    reference=None
    if f is not None:
        last=next((b for b in reversed(f.get("m1",[])) if b.t+60==end),None)
        cash=f.get("spot",{}).get(trigger)
        if last is not None and cash is not None and cash.t==trigger and _finite_positive(cash.c) and _finite_positive(last.c):
            reference=last.c/cash.c-1
    source["basis"]=dict(status=("CLOSED_PAIR_NO_RAW_SOURCE_CLOCK" if reference is not None and _equal(reference,basis)
                                else "PAIR_MISMATCH" if reference is not None else
                                "SOURCE_PAIR_MISSING" if f is not None and _number(basis) else
                                "REPORTED_VALUE_ONLY" if _number(basis) and _equal(current.get("basis"),basis)
                                else "UNAVAILABLE_OR_MISMATCH"),
                         native=basis,recomputed=reference,nominal_close=end,actual_known_ms=None)
    stable=e.get("stable")
    source["stable"]=dict(status=("USDC_PROXY_NO_RAW_SOURCE_CLOCK" if _finite_positive(stable) and
                                  _equal(current.get("stable"),stable) and (f is None or _equal(f.get("stable"),stable))
                                  else "UNAVAILABLE_OR_MISMATCH"),
                         native=stable,actual_known_ms=None)
    zproof=_z_receipts(history,current,reported,decision)
    source_count=sum(v.get("actual_known_ms") is not None for v in source.values())
    return dict(status="OBSERVED_NOT_ADMISSION",decision=decision,nominal_close=end,
        native_non_null_z=sum(_number(v) for v in reported.values()),
        native_votes={side:{field:e["sides"][side]["votes"].get(field) for field in source}
                      for side in ("1","-1")},
        clocked_factor_count=source_count,source=source,z_provenance=zproof,
        spot_components=_spot_components(tape,end),vendor_parity="UNKNOWN")


def attach_five_sources(d, history, decision, f=None):
    """Fail-safe bounded receipt, no effect when absent/OFF."""
    if os.environ.get(FIVE_SOURCE_FLAG)!="1":
        return False
    try:
        metrics=d["suite"]["modules"]["Five Elements"]["metrics"]
        metrics["research_v5_sources"]=five_factor_sources(d,history,decision,f)
    except Exception:
        # Optional evidence should not interrupt the scanner or leak details.
        try:metrics["research_v5_sources"]={"status":"DIAGNOSTIC_ERROR"}
        except Exception:pass
    return True
