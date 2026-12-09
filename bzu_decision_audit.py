"""Read-only forensic extraction from archived BZU PAPER scanner states.

Feed ordered state snapshots, and optionally their compact same-revision
event indexes. No trading or network calls. Emits JSON Lines with provenance.
"""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path

PROFILE = "V168_PROFIT_5_7"
MAX_SYMBOLS, MAX_ROUTES, MAX_REASONS = 24, 32, 12
MAX_BYTE_SIZE = 16 * 1024 * 1024
VERSION = 1

def table(x):
    return x if isinstance(x, dict) else {}

def rows(x):
    return x if isinstance(x, list) else []

def tstamp(x):
    return x if type(x) is int and x > 0 else None

def fields(x, keys):
    out = {}
    for key in keys.split():
        value = table(x).get(key)
        if isinstance(value, str):
            out[key] = value[:240]
        elif isinstance(value, bool) or isinstance(value, int):
            out[key] = value
        elif isinstance(value, float) and math.isfinite(value):
            out[key] = value
    return out

def context(s, a):
    out = fields(a, "bias_4h bias_1h bias_15m market_regime regime htf_regime rvol volume_24h funding_rate quote_valid analysis_fresh")
    q = fields(a, "quote_ts price bid ask")
    if tstamp(q.get("quote_ts")) is not None:
        q["age_ms"] = s["updated_ts"] - q["quote_ts"]
    if out.get("quote_valid") is True and 0 <= q.get("age_ms", -1) <= 60_000:
        ask, bid = q.get("ask"), q.get("bid")
        if isinstance(ask, (float,int)) and isinstance(bid, (float,int)) and not isinstance(ask,bool) and not isinstance(bid,bool) and 0 < bid <= ask:
            q["spread_bps"] = 20_000 * (ask - bid) / (ask + bid)
    out.update(
        quote=q, market_state=fields(a.get("market_state"), "direction higher_direction phase structure liquidity volatility volatility_ratio"),
        btc=fields(s.get("btc_macro"), "symbol price state side bias_1h bias_15m"),
        relative_strength=fields(a.get("relative_strength"), "available beta beta_n relative_atr asset_return_pct btc_return_pct method"),
        local_waves={k: fields(table(a.get("local_wave")).get(k), "side move_atr efficiency directional_bars") for k in ("m5","m5_slow","m15")})
    return out

def score(a):
    m = table(a.get("v167_expected"))
    return dict(
        base=fields(m.get("v174_geometry_trend"), "version score geometry penalty tp_distance_cap_atr applied"),
        btc=fields(m.get("v175_btc_impulse"), "version score base_score btc_impulse relative_strength btc_available bar_end passed applied"),
        features=fields(a.get("v1685_features"), "target_atr stop_atr barriers er"))

def profile_options(d):
    codes = [x[:96] for x in rows(d.get("rejections"))[:MAX_REASONS] if isinstance(x,str)]
    route_values = fields(d.get("entry_routes"), " ".join(str(x) for x in list(table(d.get("entry_routes")))[:MAX_ROUTES]))
    option = table(d.get("best_target_option"))
    return dict(**fields(d,"disposition candidates target_option_count st_reason"),
                rejection_codes=codes, route_status=route_values, best_option=fields(option,
                 "route side order_type eligible reason analysis_reason entry stop tp rr barriers target_kind net_tp_usd planned_loss_usd research_only"),
                best_option_ranking=fields(option.get("v175_btc_impulse"),"score base_score btc_available passed applied"))

def identity(a):
    sym, sid = a.get("symbol"), a.get("trade_id") or a.get("signal_id")
    return (sym, sid) if isinstance(sym,str) and sym and isinstance(sid,str) and sid else None

def mark(a):
    return dict(**fields(a,"phase side entry stop initial_stop tp stop_effective_ts opened_ts placed_ts v167_route target_kind model_schema lifecycle_quality"), score=score(a),
                review=fields(a.get("v1715_decision"), "policy state reason next_action impulse structure m5_direction m15_direction h1_direction held_minutes stalled origin_break anchor_break pivot_break confirmed_exit exit_boundary evidence_bar_end_ts asof_ts remaining_target risk_ahead_usd remaining_net_usd potential_status"),
                runner_advisory_target=fields(table(a.get("v1713_runner_state")).get("next_target"), "kind projected low high known_ts"))

def close_record(x):
    return dict(**fields(x,"side entry exit reason net_usd net_r cost_r_estimate cost_status funding_r quality placed_ts opened_ts closed_ts initial_stop final_stop stop_effective_ts tp"),
                score=score(x),
                execution=fields(x.get("v1714_exit_evidence"), "source quote quote_ts bar_start_ts bar_end_ts open high low close applied_stop stop_effective_ts processed_at_ts"))

class Audit:
    def __init__(self):
        self.prev = None
        self.at = None
        self.session = None
        self.closed = {}

    def consume(self, s, ev=None, label=""):
        at=tstamp(s.get("updated_ts"))
        if at is None or (self.at is not None and at <= self.at):
            raise ValueError("Snapshot revision timestamps must be positive and strictly increasing")
        if s.get("main_profile") != PROFILE:
            raise ValueError("Snapshot is not the requested main PAPER profile")
        desk=table(table(table(s.get("parallel_v164")).get("accounts")).get(PROFILE))
        if not desk or desk.get("mode") not in ("PAPER", "PAPER_AUTO", "PAPER_SEPARATE_ACCOUNT"):
            raise ValueError("Missing main PAPER account or unexpected account mode")
        si=table(desk.get("financial_session"))
        session=(si.get("id"), si.get("started_ts"))
        baseline=self.prev is None or self.session != session
        prev={} if baseline else self.prev
        elapsed=at-self.at if self.at is not None else None
        expected=table(s.get("health")).get("expected_interval_sec")
        gap=bool(elapsed is not None and isinstance(expected,(int,float)) and expected>0 and elapsed>1.5*expected*1000)
        event_matching=bool(ev and ev.get("schema")==1 and ev.get("updated_ts")==at and tstamp(ev.get("last_attempt_ts")) is not None and ev.get("last_attempt_ts")==s.get("last_attempt_ts") and ev.get("revision")==max(at,ev["last_attempt_ts"]) and ev.get("main_profile")==PROFILE)
        current, closed_now, recent = {}, {}, {}
        if baseline:
            self.closed={}
        def emit(kind, **kw):
            return dict(schema=VERSION, kind=kind, observed_scan_ts=at, source_pin=label[:128], paper=True, **kw)
        output=[emit("SCAN", baseline=baseline, elapsed_since_previous_ms=elapsed, source_gap=gap, event_index_matched=event_matching, financial_session=fields(si,"id started_ts"),
                     health=fields(s.get("health"),"status run_id expected_interval_sec fresh_quotes fresh_analysis_count assets errors"),
                     account=fields(desk,"trades wins open_count free_slots realised_usdt admissions"),
                     detail_retention="Published reasons and best-option summaries are bounded; not a full candidate pool.")]
        for a in rows(s.get("instruments"))[:MAX_SYMBOLS]:
            if not isinstance(a,dict) or not isinstance(a.get("symbol"),str):
                continue
            sym = a["symbol"]
            d = table(table(desk.get("v168")).get(sym))
            out = context(s,a)
            if d:
                output.append(emit("MARKET_REVIEW", symbol=sym, market_asof_scan_not_at_entry=out,
                                   review=profile_options(d)))
            k=identity(a)
            if a.get("main_profile",PROFILE)!=PROFILE or not k or a.get("phase") not in ("OPEN","PENDING_LIMIT"):
                continue
            row=mark(a)
            current[k]=row
            old=table(prev.get(k))
            kind=("POSITION_SNAPSHOT" if baseline else ("RESERVATION_OBSERVED" if row.get("phase")=="PENDING_LIMIT" else "FILL_OBSERVED")) if not old else "FILL_OBSERVED" if old.get("phase")=="PENDING_LIMIT" and row.get("phase")=="OPEN" else None
            if kind:
                ts = row.get("opened_ts") if kind=="FILL_OBSERVED" else row.get("placed_ts") if kind=="RESERVATION_OBSERVED" else None
                output.append(emit(kind, symbol=sym, signal_id=k[1], event_ts=ts if isinstance(ts,int) and ts<=at else None,
                                   context_scope="OBSERVATION_SCAN_NOT_ENTRY", market_asof_scan_not_at_entry=out, position=row))
            review=row["review"]
            review_ts=tstamp(review.get("asof_ts"))
            if (row.get("phase")=="OPEN" and review_ts and review_ts<=at and
                (not old or review_ts!=old["review"].get("asof_ts"))):
                output.append(emit("POSITION_REVIEW", symbol=sym, signal_id=k[1], event_ts=review_ts,
                                   initial_snapshot=baseline, position=row, context_scope="SAVED_REVIEW_WITH_SCAN_CONTEXT",
                                   market_asof_scan_not_at_entry=out))
            if old and row.get("phase")=="OPEN" and old.get("phase")=="OPEN":
                for col, label2 in (("stop","SL_CHANGE_OBSERVED"),("tp","TP_CHANGE_OBSERVED")):
                    if col in row and col in old and row[col]!=old[col]:
                        ts=tstamp(row.get("stop_effective_ts")) if col=="stop" else None
                        if ts and not (self.at < ts <= at):
                            ts=None
                        output.append(emit(label2, symbol=sym, signal_id=k[1], event_ts=ts, before=old[col], after=row[col],
                                           context_scope="OBSERVATION_SCAN_NOT_CHANGE", market_asof_scan_not_at_entry=out, position=row))
        # Same-revision compact events are supplementary. Prefer full journal records.
        sources = [("SAME_REVISION_EVENT_INDEX", rows(ev.get("closed")))] if event_matching else []
        sources.append(("STATE_CLOSED_HISTORY",rows(s.get("closed_history"))))
        for source, group in sources:
            for x in group[-64:]:
                if not isinstance(x,dict):
                    continue
                k=identity(x); ts=tstamp(x.get("closed_ts"))
                if k and ts and ts<=at:
                    recent[(*k,ts)]=(x,source)
        for (sym,sid,ts), (x,source) in sorted(recent.items(),key=lambda kv:kv[0][2]):
            closed_now[(sym,sid,ts)] = None
            if baseline or (sym,sid,ts) in self.closed:
                continue
            # If a trade was absent on both samples don't backdate the scan as its admission context.
            output.append(emit("CLOSE_OBSERVED", symbol=sym, signal_id=sid, event_ts=ts, source=source, overdue_history=ts<=self.at,
                               position=close_record(x), context_scope="SAVED_EXECUTION_EVIDENCE_ONLY"))
        closekeys={(a,b) for a,b,c in closed_now}
        for sym,sid in sorted(set(prev)-set(current)-closekeys):
            output.append(emit("TRACKING_ENDED_UNCONFIRMED",symbol=sym,signal_id=sid,event_ts=None,
                               previous_phase=prev[(sym,sid)].get("phase"),
                               explanation="No matching close row. May be expired, canceled, filled and closed between snapshots, or omitted; do not infer outcome."))
        self.closed=dict(list({**self.closed, **closed_now}.items())[-256:])
        self.at,self.prev,self.session=at,current,session
        return output

def read(path):
    if path.stat().st_size>MAX_BYTE_SIZE:
        raise ValueError(f"{path.name} exceeds {MAX_BYTE_SIZE} bytes")
    return json.loads(path.read_text(encoding="utf-8"))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sample", action="append", nargs=3, metavar=("PIN","STATE","EVENTS_OR_DASH"), required=True)
    args=p.parse_args()
    audit=Audit()
    for pin,state,events in args.sample:
        for row in audit.consume(read(Path(state)), read(Path(events)) if events!="-" else None, pin):
            print(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",",":")))

if __name__=="__main__":
    main()
