"""Research-only causal volume/Delta calibration. No trading consumer.

The number of individually observed prints is a participation measure, not
an error bar on net signed volume. An exactly reconciled single-source
minute can be thin but still measured. Never infer print count or direction
from OHLCV, combine overlapping sources, or treat diagnostic coverage as
eligibility. All clocks and windows are as-of the immutable source snapshot.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import zenalgo_config as C
from zenalgo_delta import Bar, split
from zenalgo_flow_clock import finite_numeric
from zenalgo_receipts import exact_minute


def _clock(v, floor, cutoff):
    return finite_numeric(v) and floor <= v <= cutoff


def _ohlcv(r):
    a = r.get("ohlcv")
    if not isinstance(a, (list, tuple)) or len(a) != 5:
        return None
    if not all(finite_numeric(v) for v in a):
        return None
    o, h, l, c, v = a
    if not (0 < l <= min(o, c) <= max(o, c) <= h and v >= 0):
        return None
    return a


def classify_minute(row, end, cutoff_ms):
    """Single-source measured volume and an auditable quality partition."""
    def result(status, **extra):
        return dict(status=status, delta=None, buy=None, sell=None, trades=None,
                    residual=None, proxy=proxy, **extra)

    proxy = None
    if row is None:
        return result("GAP")
    if not isinstance(row, dict):
        return result("MALFORMED_RECEIPT")
    if row.get("at") != end or not _clock(row.get("known_ms"), end * 1000, cutoff_ms):
        return result("UNKNOWN_OR_LATE_CLOCK")
    if any(row.get(k) is not None and not _clock(row[k], end * 1000, row["known_ms"])
           for k in ("first_observed_ms", "first_verified_ms")):
        return result("INCONSISTENT_CLOCK")
    values = _ohlcv(row)
    if values is None:
        return result("INVALID_OHLCV")
    o, h, l, c, v = values
    b, s, _ = split(Bar(end - 60, o, h, l, c, v))
    proxy = b - s
    if row.get("disputed") or row.get("reason") in ("SOURCE_DISAGREEMENT", "CONFLICT_ID"):
        return result("CONFLICT")
    if row.get("via") not in ("REST", "WS"):
        return result("UNVERIFIED_SOURCE")
    n, b, s = row.get("trades"), row.get("buy"), row.get("sell")
    if type(n) is not int or n < 1:
        # Zero prints in an unproven interval are not zero volume or proof
        # of inactivity, even if the observation is labelled LOW_COUNT.
        return result("NO_PRINT_PROOF")
    if not _clock(row.get("flow_received_ms"), (end - 60) * 1000, row["known_ms"]):
        return result("UNKNOWN_OR_LATE_RECEIVE")
    if not all(finite_numeric(x) and x >= 0 for x in (b, s)) or v <= 0:
        return result("INVALID_VOLUME")
    if not finite_numeric(b + s):
        return result("INVALID_VOLUME")
    residual = abs(v - b - s)
    if not math.isclose(b + s, v, rel_tol=1e-10, abs_tol=0):
        return result("VOLUME_NOT_EXACT")
    delta = b - s
    if type(row.get("valid")) is not bool or (row["valid"] is False and row.get("delta") is not None):
        return result("INCONSISTENT_RECEIPT")
    native = exact_minute(row, end)
    if native is not None:
        if row["valid"] and abs(delta) <= residual + 1e-10 * v:
            return result("INCONSISTENT_RECEIPT")
        # Native exact receipt, either strict or fully matched low count.
        status = "EXACT_STRICT" if row["valid"] else "EXACT_THIN"
    elif (row.get("valid") is False and row.get("delta") is None
          and row.get("reason") == "AMBIGUOUS" and n >= C.TAPE_MIN_TRADES
          and abs(delta) <= residual + 1e-10 * v):
        # Numerical neutrality is a measurement, not an entry vote.
        status = "EXACT_BALANCED"
    else:
        return result("INCONSISTENT_RECEIPT")
    return dict(status=status, delta=delta, buy=b, sell=s, trades=n,
                residual=residual, proxy=proxy, volume=v, via=row.get("via"))


def delta14(history, end, cutoff_ms):
    """Compare strict-chain, exact aggregate and same-window candle proxy.

    Confidence components describe observed evidence and conservative
    signed-volume residual bounds, not probabilities of successful trades.
    Unknown windows never become zero measurements. No native gate changes.
    """
    if (type(end) is not int or end <= 0 or end % 60
            or not _clock(cutoff_ms, end * 1000, float("inf"))):
        raise ValueError("invalid close/cutoff")
    expected = list(range(end - (C.DELTA_LENGTH - 1) * 60, end + 1, 60))
    by_close = {}
    duplicate = set()
    for row in history:
        t = row.get("at") if isinstance(row, dict) else None
        if type(t) is int and t in expected:
            if t in by_close:
                duplicate.add(t)
            by_close[t] = row
    minute = {t: classify_minute(by_close.get(t), t, cutoff_ms) if t not in duplicate
              else dict(status="DUPLICATE", delta=None, proxy=None) for t in expected}
    vals = list(minute.values())
    exact = [r for r in vals if r["delta"] is not None]
    statuses = Counter(r["status"] for r in vals)
    out = dict(authority="RESEARCH_ONLY_NO_ADMISSION", end=end,
               cutoff_ms=cutoff_ms, exact_minutes=len(exact),
               strict_minutes=statuses["EXACT_STRICT"], thin_minutes=statuses["EXACT_THIN"],
               balanced_minutes=statuses["EXACT_BALANCED"], reasons=dict(statuses),
               complete=False, aggregate_delta=None, strict_delta=None, proxy_delta=None,
               normalized_delta=None, normalized_uncertainty=None, direction=None,
               trades=None, min_minute_trades=None, largest_minute_volume_fraction=None,
               thin_volume_fraction=None, direction_certified=False)
    if all(r["proxy"] is not None for r in vals):
        try:
            out["proxy_delta"] = math.fsum(r["proxy"] for r in vals)
        except (OverflowError, ValueError):
            out["numeric_error"] = "PROXY_TOTAL_OUT_OF_RANGE"
    if len(exact) == C.DELTA_LENGTH:
        try:
            delta = math.fsum(r["delta"] for r in exact)
            volume = math.fsum(r["volume"] for r in exact)
            residual = math.fsum(r["residual"] for r in exact)
        except (OverflowError, ValueError):
            out["numeric_error"] = "MEASURED_TOTAL_OUT_OF_RANGE"
            return out
        # Exact reconciliation tolerance and floating representation are
        # uncertainty, even where abs(volume - buy - sell) rounds to zero.
        uncertainty = residual + 1e-10 * volume
        total = sum(r["trades"] for r in exact)
        direction = (1 if delta > uncertainty else -1 if delta < -uncertainty else 0)
        out.update(complete=True, aggregate_delta=delta, trades=total,
                   min_minute_trades=min(r["trades"] for r in exact),
                   normalized_delta=delta / volume, normalized_uncertainty=uncertainty / volume,
                   direction=direction, direction_certified=bool(direction),
                   largest_minute_volume_fraction=max(r["volume"] for r in exact) / volume,
                   thin_volume_fraction=math.fsum(r["volume"] for r in exact if r["status"] == "EXACT_THIN") / volume)
        if out["strict_minutes"] == C.DELTA_LENGTH:
            out["strict_delta"] = delta
    return out


def audit(folder, manifest):
    """Read frozen Git blob witnesses, without retrospective clock backfill."""
    snapshots = []
    seen_commit = set()
    for line in manifest.read_text().splitlines():
        commit, blob = line.split()
        if commit in seen_commit:
            raise ValueError("duplicate commit")
        seen_commit.add(commit)
        raw = (folder / (commit + ".json")).read_bytes()
        if hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != blob:
            raise ValueError("blob mismatch " + commit)
        state = json.loads(raw)
        if (state["mode"] != "PAPER" or state["ledger"] != C.LEDGER or state.get("handoff")
                or set(state["rows"]) != set(C.SYMBOLS)):
            raise ValueError("wrong source scope")
        snapshots.append((commit, state))
    snapshots.sort(key=lambda x: x[1]["updated"])
    if not snapshots or any(b[1]["updated"] - a[1]["updated"] != C.CYCLE_SECONDS
                            for a, b in zip(snapshots, snapshots[1:])):
        raise ValueError("non-consecutive scans")
    symbols = defaultdict(Counter)
    errors = defaultdict(list)
    seen_minute = set()
    for _, state in snapshots:
        for symbol, d in state["rows"].items():
            end = d["trigger_bar"] + 60
            cutoff = d["data_quality"]["decision_timestamp"] * 1000
            if (symbol, end) in seen_minute:
                raise ValueError("repeated symbol/minute")
            seen_minute.add((symbol, end))
            if d["data_quality"]["quality"] != "OK":
                raise ValueError("non-OK source")
            suite = d["suite"]
            current = classify_minute(suite["tape"], end, cutoff)
            window = delta14(state["measurements"][symbol], end, cutoff)
            native = suite["modules"]["Delta"]["metrics"]["research_v2"]
            c = symbols[symbol]
            c["n"] += 1
            c["m1/" + current["status"]] += 1
            c["native_strict_delta14"] += native["actual14"] is not None
            c["native_delta14_oi"] += d["core"]["basis"] == "DEALS_14_OI"
            c["nominal_oi"] += d["oi"]["valid"] is True
            # The native OI flag is not quote-to-quote raw trade proof.
            c["recorded_exact_aligned_oi_receipt"] += (suite.get("oi_trade_alignment", {}).get("status")
                                                        == "EXACT_HISTORICAL_INTERVAL")
            # Raw ID/timestamp receipts are not retained in these state blobs,
            # so a recorded status cannot count as independently proven.
            c["exact_aligned_oi_proof"] += 0
            c["aggregate_complete"] += window["complete"]
            c["aggregate_direction_certified"] += window["direction_certified"]
            c["aggregate_only_complete"] += window["complete"] and window["strict_delta"] is None
            c["strict_asof_exact_delta14"] += window["strict_delta"] is not None
            c["proxy_complete"] += window["proxy_delta"] is not None
            for reason, count in window["reasons"].items():
                c["window_minute/" + reason] += count
            if window["complete"]:
                n = window["trades"]
                c["aggregate_window_n_ge_10"] += n >= C.TAPE_MIN_TRADES
                c["aggregate_complete_nominal_oi"] += d["oi"]["valid"] is True
                if window["proxy_delta"] is not None:
                    p = window["proxy_delta"]
                    actual = window["aggregate_delta"]
                    p_sign = (p > 0) - (p < 0)
                    if window["direction_certified"]:
                        c["paired_decisive"] += 1
                        c["proxy_sign_agrees"] += p_sign == window["direction"]
                    volume = math.fsum(x["ohlcv"][4] for x in state["measurements"][symbol]
                                       if end - 13 * 60 <= x["at"] <= end)
                    errors[symbol].append(abs(actual - p) / volume)
    return dict(source_revisions=sorted({s["revision_sha"] for _, s in snapshots}),
                first=snapshots[0][0], last=snapshots[-1][0], scans=len(snapshots),
                manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                symbols={k: dict(v) for k, v in symbols.items()},
                proxy_normalized_absolute_error_median={k: statistics.median(v) for k, v in errors.items()},
                source_identity="IMMUTABLE_NATIVE_SNAPSHOT_AGGREGATES_NOT_RAW_IDS",
                exact_oi_limit="Raw quote-to-quote IDs and server-side holdVol clock are not supplied.",
                authority="RESEARCH_ONLY_NO_ADMISSION", new_exchange_GET=0)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("manifest", type=Path)
    args = p.parse_args()
    print(json.dumps(audit(args.folder, args.manifest), indent=2, sort_keys=True, allow_nan=False))
