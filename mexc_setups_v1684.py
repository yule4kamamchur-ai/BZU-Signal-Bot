"""Promoted trend-continuation setups (4 kept from R24) running under Asset-DNA.
Closed bars only. All 20 underperforming R24_* routes have been retired.
"""
from __future__ import annotations
import math
from mexc_direction import closed_prefix, contiguous, scale, signal_event_key
from mexc_geometry import directional_round
from mexc_opportunity import rates, cost_r

NAMES = (
    'PULLBACK_CONTINUATION',
    'FRESH_BASE_CONTINUATION',
    'MOMENTUM_NO_PULLBACK_CONTINUATION',
    'TREND_IGNITION',
)
ROUTES = tuple('R24_' + x for x in NAMES)
HOUR = 3600000
DAY = 24 * HOUR


def patterns(rows, step, now, session_rows, trend, hour_rows=()):
    """Evaluate the 4 promoted trend-continuation setups on closed bars only."""
    r = closed_prefix(rows, step, now)
    if not contiguous(r, step, 25):
        return {}, 'DATA_UNAVAILABLE'
    a = scale(r[:-1])
    b = r[-1]
    p = r[-2]
    tick = 1e-10
    if not math.isfinite(a) or a <= 0:
        return {}, 'DATA_UNAVAILABLE'
    pre = r[-13:-1]
    body = b.close - b.open
    mid = (b.high + b.low) / 2
    out = {}

    def put(n, s, level, anchor, ok):
        if ok and min(level, anchor) > 0 and s * (level - anchor) > tick:
            out.setdefault(n, []).append((s, level, anchor))

    def close_ok(s):
        return s * (b.close - mid) >= .15 * a and s * body >= .25 * a

    def edge(s, xs):
        return max(x.high for x in xs) if s == 1 else min(x.low for x in xs)

    def anchor(s, xs):
        return min(x.low for x in xs) if s == 1 else max(x.high for x in xs)

    for s in (1, -1):
        level = edge(s, pre)
        base = r[-7:-1]
        base_width = max(x.high for x in base) - min(x.low for x in base)
        base_edge = edge(s, base)
        break_ok = .05 * a <= s * (b.close - base_edge) <= .85 * a and close_ok(s) and b.high - b.low < 2.4 * a
        put('FRESH_BASE_CONTINUATION', s, base_edge, anchor(s, base), trend == s and base_width < 3.4 * a and break_ok)
        put('TREND_IGNITION', s, base_edge, anchor(s, base), base_width < 2.5 * a and s * body > .55 * a and break_ok and s * (r[-7].close - r[-13].close) < .7 * a)
        mean = sum(x.close for x in r[-12:-1]) / 11
        put('PULLBACK_CONTINUATION', s, mean, anchor(s, r[-4:]), trend == s and s * (p.close - mean) < .20 * a and s * (b.close - mean) > .10 * a and close_ok(s))
        leg = s * (p.close - r[-6].open)
        noback = all(s * (y.close - x.close) >= -.15 * a for x, y in zip(r[-6:-1], r[-5:]))
        put('MOMENTUM_NO_PULLBACK_CONTINUATION', s, b.open, anchor(s, r[-3:]), trend == s and leg >= 1.8 * a and noback and .45 * a < s * body < 1.45 * a and s * (b.close - level) > .08 * a and s * (b.close - level) < .9 * a)

    return out, set()


def select(sc, base, series, spec, now, consumed):
    m1, m5, m15, h1, h4 = series
    tick = float(base['tick'])
    out = []
    diag = {r: 'NO_PATTERN' for r in ROUTES}
    trend = 1 if len(h1) > 8 and h1[-1].close > h1[-9].close else -1 if len(h1) > 8 and h1[-1].close < h1[-9].close else 0
    if not contiguous(m1, 60000, 3) or not 0 <= now - m1[-1].ts - 60000 < 60000:
        return [], dict.fromkeys(ROUTES, 'DATA_UNAVAILABLE')
    a5 = scale(m5)
    a1 = scale(m1)
    if not a5 or not a1:
        return [], dict.fromkeys(ROUTES, 'DATA_UNAVAILABLE')
    for tf, step, rows in (('M15', 900000, m15), ('H1', HOUR, h1), ('H4', 4 * HOUR, h4)):
        if not rows or not 0 <= now - (rows[-1].ts + step) < 600000:
            continue
        hits, missing = patterns(rows, step, now, (), trend, h1)
        if missing == 'DATA_UNAVAILABLE':
            for route in ROUTES:
                if diag[route] == 'NO_PATTERN':
                    diag[route] = 'DATA_UNAVAILABLE'
            continue
        for name, choices in hits.items():
            route = 'R24_' + name
            for s, level, anchor in choices:
                if any(c['setup'] == route for c in out):
                    break
                known = rows[-1].ts + step
                event = signal_event_key(base['symbol'], s, known)
                q = float(base['ask' if s == 1 else 'bid'])
                e = directional_round(level, tick, -s)
                later = [x for x in m1 if x.ts >= known]
                if event in consumed or [x.ts for x in later] != list(range(known, now - now % 60000, 60000)):
                    continue
                if not max(2 * tick, .08 * a5) <= s * (q - e) <= 1.1 * a5 or s * (e - anchor) <= 0 or any(s * ((x.low if s == 1 else x.high) - anchor) <= 0 for x in later) or s * (m1[-1].close - m1[-1].open) < -.8 * a1:
                    continue
                dist = max(float(spec['min_stop_pct']) * e, 1.35 * a5, s * (e - anchor) + max(2 * tick, .25 * a5))
                stop = directional_round(e - s * dist, tick, -s)
                d = s * (e - stop)
                if stop <= 0 or d / e > float(spec['max_stop_pct']) or base['ask'] - base['bid'] > .20 * d:
                    continue
                tp = directional_round(e + s * 2.5 * d, tick, -s)
                if tp <= 0:
                    continue
                fees = rates(base['symbol'], 'LIMIT')
                rr = s * (tp - e) / d
                c = {
                    **base, **fees,
                    'side': s, 'entry': e, 'stop': stop, 'risk': d, 'tp': tp, 'tick': tick,
                    'order_type': 'LIMIT',
                    'fee_rate': (fees['entry_fee_rate'] + fees['exit_fee_rate']) / 2,
                    'slippage_rate': (fees['entry_slip_rate'] + fees['exit_slip_rate']) / 2,
                    'spread_cost_rate': .0004 + (base['ask'] - base['bid']) / (2 * e),
                    'status': 'READY', 'setup': route, 'setup_ua': name, 'family': 'BREAKOUT_RETEST',
                    'regime': 'TREND' if trend == s else 'TRANSITION',
                    'signal_id': f"{base['symbol']}:{s}:{route}:{tf}:{known}",
                    'signal_event_key': event, 'signal_known_ts': known,
                    'trigger_tf': 'M5', 'setup_timeframe': tf, 'trigger_ts': rows[-1].ts,
                    'rr': rr, 'net_rr_estimate': rr, 'net_rr': rr, 'score': 80,
                    'valid': True, 'rejection_codes': [], 'structural_stop': anchor,
                    'reference': q, 'retest_level': e, 'alpha_limit_strict': True,
                    'limit_ttl_min': 6, 'maker_pullback': True, 'trail_atr_m5': a5,
                    'v1684_reconstructed': True, 'risk_multiplier': 1.,
                }
                c['net_rr'] = c['net_rr_estimate'] = rr - cost_r(c, tp, partial=False)
                out.append(c)
                diag[route] = 'DETECTED'
                break
    return out, diag
