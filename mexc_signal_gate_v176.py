"""v17.6 PAPER-only entry gate: signal freshness, LIMIT lifetime, order-flow filter.

Purpose: reduce losses from stale ideas and from entries taken against live flow.
No private endpoints, no order execution, no change to entry / stop / target.

1. Freshness. A new order is admitted only when the detector's own signal time
   (`signal_known_ts`) is at most MAX_SIGNAL_AGE_MIN old at the scan that would
   place it. Unknown age is refused, not guessed.
2. LIMIT lifetime. A new LIMIT lives LIMIT_TTL_MIN..LIMIT_TTL_MAX minutes
   (default 10..15). Nothing is extended: after expiry the idea is dead, and a
   new order on that symbol needs a NEW signal that passes this gate again
   (the existing consumed-signal rule already forbids reopening the same idea).
   Already-resting LIMITs are only ever SHORTENED to the cap, chronologically,
   so a fill that happened before the new expiry is never erased.
3. Order flow. The fresh public snapshot collected every scan
   (mexc_microstructure_v164.fresh) is used as a veto: spread much wider than
   the symbol's own recent norm, and book / trade imbalance clearly AGAINST the
   side of the order. Missing flow data is NOT treated as evidence of danger
   (fail-open) unless BZU_V176_FLOW_REQUIRED=true.

The gate acts only on the main account's new admissions. Shadow probes, the
learner and all evidence streams keep seeing the unfiltered candidates, so the
effect of the gate stays measurable. Thresholds are first-version research
values calibrated on archived PAPER shadow outcomes; they are not proof of
profitability.
"""
from __future__ import annotations
import math, os

MIN = 60_000
KEY = 'v176_gate'
BASELINE_N = 90        # recent spread samples kept per symbol
BASELINE_MIN = 20      # samples needed before the relative-spread test applies
LOG_CAP = 100
FUTURE_TOLERANCE_MS = 5_000


# ---------------------------------------------------------------- settings
def _flag(name, default):
    raw = os.getenv(name)
    if raw is None or raw.strip() == '':
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def _num(name, default, lo, hi):
    try:
        v = float(os.getenv(name, default))
    except (TypeError, ValueError):
        return float(default)
    return v if math.isfinite(v) and lo <= v <= hi else float(default)


def enabled():
    return _flag('BZU_V176_GATE', True)


def freshness_enabled():
    return enabled() and _flag('BZU_V176_FRESHNESS', True)


def ttl_enabled():
    return enabled() and _flag('BZU_V176_TTL', True)


def flow_enabled():
    return enabled() and _flag('BZU_V176_FLOW_FILTER', True)


def settings():
    ttl_lo = _num('BZU_V176_LIMIT_TTL_MIN', 10, 1, 120)
    ttl_hi = _num('BZU_V176_LIMIT_TTL_MAX', 15, 1, 120)
    if ttl_lo > ttl_hi:
        ttl_lo, ttl_hi = 10., 15.
    return dict(
        max_signal_age_min=_num('BZU_V176_MAX_SIGNAL_AGE_MIN', 10, 1, 240),
        limit_ttl_min=ttl_lo,
        limit_ttl_max=ttl_hi,
        spread_ratio_max=_num('BZU_V176_SPREAD_RATIO', 2.0, 1.1, 10),
        spread_hard_max_bps=_num('BZU_V176_SPREAD_MAX_BPS', 15, 1, 200),
        depth_qty_adverse=_num('BZU_V176_DEPTH_QTY_ADVERSE', 0.30, 0.05, 1),
        depth_count_adverse=_num('BZU_V176_DEPTH_COUNT_ADVERSE', 0.40, 0.05, 1),
        trade_adverse=_num('BZU_V176_TRADE_ADVERSE', 0.70, 0.05, 1),
        trade_min_count=int(_num('BZU_V176_TRADE_MIN_COUNT', 8, 1, 100)),
        flow_required=_flag('BZU_V176_FLOW_REQUIRED', False),
    )


# --------------------------------------------------------------- freshness
def signal_age_ms(c, now):
    """Age of the detector signal at `now`, or None when it cannot be known."""
    known = c.get('signal_known_ts')
    if isinstance(known, bool) or not isinstance(known, (int, float)) or not math.isfinite(known) or known <= 0:
        return None
    return int(now) - int(known)


def freshness(c, now, cfg=None):
    cfg = cfg or settings()
    age = signal_age_ms(c, now)
    if age is None:
        return dict(ok=False, reason='V176_SIGNAL_AGE_UNKNOWN', age_s=None)
    if age < -FUTURE_TOLERANCE_MS:
        return dict(ok=False, reason='V176_SIGNAL_FROM_FUTURE', age_s=round(age / 1000, 1))
    if age > cfg['max_signal_age_min'] * MIN:
        return dict(ok=False, reason='V176_SIGNAL_STALE', age_s=round(age / 1000, 1))
    return dict(ok=True, reason=None, age_s=round(max(0, age) / 1000, 1))


# ------------------------------------------------------------- LIMIT lifetime
def apply_ttl(c, cfg=None):
    """Return the candidate with `limit_ttl_min` inside the allowed band.

    Only LIMIT orders are touched. The input dict is never mutated.
    """
    if not ttl_enabled() or c.get('order_type') != 'LIMIT':
        return c
    cfg = cfg or settings()
    try:
        original = float(c.get('limit_ttl_min') or 8)
    except (TypeError, ValueError):
        original = 8.
    if not math.isfinite(original) or original <= 0:
        original = 8.
    target = int(round(min(max(original, cfg['limit_ttl_min']), cfg['limit_ttl_max'])))
    if target == original:
        return c
    return {**c, 'limit_ttl_min': target, 'v176_ttl_original_min': original}


def cap_pending_expiry(actives, now, cfg=None):
    """Shorten (never extend) the expiry of resting, unfilled LIMIT orders.

    Fills are resolved chronologically by the lifecycle against the new, earlier
    `expires_ts`, so a fill that happened before it is preserved.
    """
    if not ttl_enabled():
        return 0
    cfg = cfg or settings()
    capped = 0
    for a in actives:
        if a.get('phase') != 'PENDING_LIMIT' or a.get('opened_ts') is not None:
            continue
        placed, expires = a.get('placed_ts'), a.get('expires_ts')
        if not isinstance(placed, int) or not isinstance(expires, int):
            continue
        limit = placed + int(cfg['limit_ttl_max'] * MIN)
        if expires > limit:
            a['v176_expiry_capped_from'] = expires
            a['expires_ts'] = limit
            capped += 1
    return capped


# --------------------------------------------------------------- order flow
def _valid(x, lo=-1., hi=1.):
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x) and lo <= x <= hi


def spread_bps(bid, ask):
    try:
        bid, ask = float(bid), float(ask)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
        return None
    return 1e4 * (ask - bid) / ((ask + bid) / 2)


def _snapshot_spread(snap, c):
    v = spread_bps((snap or {}).get('best_bid'), (snap or {}).get('best_ask'))
    return v if v is not None else spread_bps(c.get('bid'), c.get('ask'))


def _median(values):
    rows = sorted(values)
    n = len(rows)
    return None if not n else (rows[n // 2] if n % 2 else (rows[n // 2 - 1] + rows[n // 2]) / 2)


def observe(book, snaps, now):
    """Record one spread sample per symbol per scan (bounded rolling baseline)."""
    st = book.setdefault(KEY, {})
    if st.get('observed_ts', -1) >= now:
        return
    st['observed_ts'] = now
    base = st.setdefault('spread_bps', {})
    for sym, snap in (snaps or {}).items():
        v = spread_bps((snap or {}).get('best_bid'), (snap or {}).get('best_ask'))
        if v is None:
            continue
        rows = base.setdefault(sym, [])
        rows.append(round(v, 3))
        del rows[:-BASELINE_N]


def flow_check(c, snap, book, cfg=None):
    cfg = cfg or settings()
    snap = snap or {}
    try:
        side = int(c['side'])
    except (KeyError, TypeError, ValueError):
        side = 0
    out = dict(ok=True, reason=None, status='OK')
    if side not in (-1, 1):
        return dict(ok=False, reason='V176_SIDE_UNKNOWN', status='BAD_SIDE')
    sp = _snapshot_spread(snap, c)
    out['spread_bps'] = None if sp is None else round(sp, 3)
    dq, dc = snap.get('depth_qty_imbalance'), snap.get('depth_count_imbalance')
    ti, tc = snap.get('trade_imbalance'), snap.get('trade_count')
    # Side-adjusted: positive = supportive of the order, negative = against it.
    out['dq'] = round(side * dq, 4) if _valid(dq) else None
    out['dc'] = round(side * dc, 4) if _valid(dc) else None
    out['ti'] = round(side * ti, 4) if _valid(ti) else None
    out['tc'] = int(tc) if isinstance(tc, int) and not isinstance(tc, bool) else None
    have_book = out['dq'] is not None or out['dc'] is not None
    have_trades = out['ti'] is not None and out['tc'] is not None
    if not have_book and not have_trades:
        out['status'] = 'FLOW_UNAVAILABLE'
    if sp is not None:
        if sp > cfg['spread_hard_max_bps']:
            return {**out, 'ok': False, 'reason': 'V176_SPREAD_WIDE'}
        history = ((book.get(KEY) or {}).get('spread_bps') or {}).get(c.get('symbol')) or []
        if len(history) >= BASELINE_MIN:
            norm = _median(history)
            if norm and sp > cfg['spread_ratio_max'] * norm:
                out['spread_norm_bps'] = round(norm, 3)
                return {**out, 'ok': False, 'reason': 'V176_SPREAD_WIDENED'}
    if out['dq'] is not None and out['dq'] <= -cfg['depth_qty_adverse']:
        return {**out, 'ok': False, 'reason': 'V176_DEPTH_QTY_AGAINST'}
    if out['dc'] is not None and out['dc'] <= -cfg['depth_count_adverse']:
        return {**out, 'ok': False, 'reason': 'V176_DEPTH_COUNT_AGAINST'}
    if have_trades and out['tc'] >= cfg['trade_min_count'] and out['ti'] <= -cfg['trade_adverse']:
        return {**out, 'ok': False, 'reason': 'V176_TRADE_FLOW_AGAINST'}
    if out['status'] == 'FLOW_UNAVAILABLE' and cfg['flow_required']:
        return {**out, 'ok': False, 'reason': 'V176_FLOW_UNAVAILABLE'}
    return out


# ------------------------------------------------------------------ the gate
def check(c, snap, book, now, cfg=None):
    cfg = cfg or settings()
    verdict = dict(ok=True, reason=None)
    if freshness_enabled():
        f = freshness(c, now, cfg)
        verdict['age_s'] = f['age_s']
        if not f['ok']:
            return {**verdict, 'ok': False, 'reason': f['reason']}
    if flow_enabled():
        fl = flow_check(c, snap, book, cfg)
        verdict.update({k: v for k, v in fl.items() if k not in ('ok', 'reason')})
        if not fl['ok']:
            return {**verdict, 'ok': False, 'reason': fl['reason']}
    return verdict


def _log_row(c, verdict, now):
    row = dict(ts=now, sym=c.get('symbol'), side=c.get('side'), route=c.get('v167_route'),
               order=c.get('order_type'), ok=bool(verdict['ok']), why=verdict.get('reason'),
               id=c.get('signal_event_key') or c.get('signal_id'))
    for short, key in (('age_s', 'age_s'), ('sp', 'spread_bps'), ('dq', 'dq'), ('dc', 'dc'), ('ti', 'ti'), ('tc', 'tc')):
        if verdict.get(key) is not None:
            row[short] = verdict[key]
    return row


def _append_log(st, row):
    log = st.setdefault('log', [])
    log.append(row)
    del log[:-LOG_CAP]


def filter_pool(pool, snaps, book, now):
    """Return (admitted candidates, per-symbol report). Pure w.r.t. the pool order."""
    if not enabled():
        return list(pool), {}
    cfg = settings()
    st = book.setdefault(KEY, {})
    stats = st.setdefault('stats', dict(checked=0, passed=0, rejected={}))
    kept, report, seen = [], {}, set()
    for c in pool:
        verdict = check(c, (snaps or {}).get(c.get('symbol')) or {}, book, now, cfg)
        marker = (c.get('symbol'), c.get('signal_event_key') or c.get('signal_id'), verdict['reason'])
        fresh_marker = marker not in seen
        seen.add(marker)
        if fresh_marker:
            stats['checked'] += 1
        if verdict['ok']:
            # In place on purpose: v168 later tests `c is not selected` to avoid
            # starting a shadow probe that duplicates the admitted order.
            c['v176_gate'] = verdict
            kept.append(c)
            if fresh_marker:
                stats['passed'] += 1
            continue
        if fresh_marker:
            stats['rejected'][verdict['reason']] = stats['rejected'].get(verdict['reason'], 0) + 1
            _append_log(st, _log_row(c, verdict, now))
            report.setdefault(c['symbol'], []).append(
                {k: v for k, v in _log_row(c, verdict, now).items() if k not in ('ts', 'sym')})
    for sym in report:
        report[sym] = report[sym][:8]
    return kept, report


def record_pick(book, pick, now):
    """Log the gate context of the order that was actually admitted."""
    verdict = (pick or {}).get('v176_gate')
    if verdict:
        _append_log(book.setdefault(KEY, {}), _log_row(pick, verdict, now))


def summary(book):
    st = book.get(KEY) or {}
    return dict(enabled=enabled(), freshness=freshness_enabled(), ttl=ttl_enabled(), flow=flow_enabled(),
                settings=settings(), stats=st.get('stats') or dict(checked=0, passed=0, rejected={}),
                baseline_samples={k: len(v) for k, v in (st.get('spread_bps') or {}).items()},
                recent=(st.get('log') or [])[-12:])
