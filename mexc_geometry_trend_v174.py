"""Frozen Geometry + obstacles + ATR + Trend ranking, PAPER Asset-DNA only.

Frozen linear model from the Geometry & Trend LAB (122 training episodes,
closed before 2026-12-05 00:00 Kyiv), with a V175-only distance saturation.
Experimental ranking, not calibrated probability or proof of a positive edge.
No new data source or online fit.
"""
from __future__ import annotations
import math
import os
from mexc_direction import wave, closed_prefix

VERSION = 'V174_GEOMETRY_TREND'
MEANS = (11.28688524590164, 2.617163556782251, 16.162733151176937)
SCALES = (4.235833686491762, 1.1992941216301682, 12.689569858375682)
COEFS = (-0.17911083553976953, -0.03071739339336814, 0.16417741882644085)
INTERCEPT = -0.0307585221895274
WAVE_WEIGHTS = (.35, .35, .30)
PENALTY_WEIGHT = .35
# Saturate only the positive distance contribution at the frozen training mean.
# No cap on the actual structural target; the legacy V174 score is unchanged.
TP_DISTANCE_CAP_ATR = MEANS[2]


def enabled():
    return os.getenv('BZU_V174_GEOMETRY_TREND', 'true').lower() in ('true', '1', 'yes')


def tp_distance_cap_enabled():
    """Default for V175 only; an explicit opt-out restores the exact old score."""
    return (os.getenv('BZU_V175_BTC_IMPULSE', 'true').lower() in ('true', '1', 'yes') and
            os.getenv('BZU_V175_TP_DISTANCE_CAP', 'true').lower() in ('true', '1', 'yes'))


def prefix(rows, step, now):
    """Replicate the LAB: fresh, contiguous closed suffix of 16-40 bars."""
    a = closed_prefix(rows, step, now)
    if len(a) < 16 or not 0 <= now - (a[-1].ts + step) < step:
        return []
    i = len(a) - 1
    while i > 0 and a[i].ts - a[i-1].ts == step:
        i -= 1
    return a[max(i, len(a)-40):] if len(a)-i >= 16 else []


def context(m5, m15, now):
    a, b = prefix(m5, 300000, now), prefix(m15, 900000, now)
    if not a or not b:
        return None
    return (wave(a, 4, 300000, floor=.85, efficiency_floor=.50),
            wave(a, 8, 300000, floor=1.35),
            wave(b, 3, 900000, floor=.75))


def geometry(c, *, cap_tp=None):
    try:
        risk, entry, tp = float(c['risk']), float(c['entry']), float(c['tp'])
        count = float(c['v168_barrier_count'])
        target_atr = float(c['v1685_features']['target_atr'])
        side = int(c['side'])
        if side not in (-1, 1) or not all(math.isfinite(v) for v in (risk, entry, tp, count, target_atr)):
            return None
        if risk <= 0 or entry <= 0 or tp <= 0 or count < 0 or target_atr <= 0 or side*(tp-entry) <= 0:
            return None
        use_cap = tp_distance_cap_enabled() if cap_tp is None else cap_tp
        rating_atr = min(target_atr, TP_DISTANCE_CAP_ATR) if use_cap else target_atr
        x = (count, abs(tp-entry)/risk, rating_atr)
        out = INTERCEPT + sum(w*(v-m)/s for v, m, s, w in zip(x, MEANS, SCALES, COEFS))
        return out if math.isfinite(out) else None
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return None


def score(c, ctx, *, cap_tp=None):
    use_cap = tp_distance_cap_enabled() if cap_tp is None else cap_tp
    g = geometry(c, cap_tp=use_cap)
    if g is None or ctx is None:
        return None
    side = int(c['side'])
    pressure = sum(w*max(0., -side*x['side'])*min(x['move_atr']/2, 1.)*x['efficiency']
                   for w, x in zip(WAVE_WEIGHTS, ctx))
    penalty = PENALTY_WEIGHT*pressure
    result = dict(version=VERSION, score=g-penalty, geometry=g, penalty=penalty, applied=False)
    if use_cap:
        # Keep the original feature and actual TP untouched. A compact policy
        # marker also distinguishes new reservations from pre-patch positions.
        result['tp_distance_cap_atr'] = TP_DISTANCE_CAP_ATR
    return result


def apply_pool(pool):
    """Use a single scale per scan. Incomplete coverage falls back, not vetoes.

    All existing admission gates, including the legacy active-position floor,
    are deliberately separate from this experimental ordering.
    """
    metas = [(c.get('v167_expected') or {}).get('v174_geometry_trend') for c in pool]
    usable = bool(pool) and all(c.get('v171_runner') and q is not None and
                               q.get('version') == VERSION and math.isfinite(q['score'])
                               for c, q in zip(pool, metas))
    for q in metas:
        if q is not None:
            q['applied'] = usable
    return usable
