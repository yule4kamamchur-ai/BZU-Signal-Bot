"""v17.0 Unified Confluence Engine for 5/7 PAPER execution.
Combines HTF Trend (H1 + M15 SuperTrend), Multi-Setup Confluence, Realistic R:R Geometry,
and Route-Level Rolling Evidence into one transparent 0..100 score.
Eliminates cold-start deadlocks while blocking chop, conflicting directions, and proven losers.
"""
from __future__ import annotations
import math, os
import mexc_supertrend_v166 as st

MIN_CONFLUENCE_SCORE = 60.0
MAX_REALISTIC_RR = 4.0
MIN_REALISTIC_RR = 1.8
COUNTERTREND_ROUTES = ('LIQUIDITY_SWEEP', 'SMC_SWEEP_MSS')


def enabled() -> bool:
    return os.getenv('BZU_V170_CONFLUENCE', 'false').lower() in ('true', '1', 'yes')


def route_evidence(route_name: str, side: int, history: list, probes: list, now: int) -> dict:
    """Aggregate rolling route-level stats (21d) without hyper-fragmented bucket starvation."""
    seen = set()
    vals = []
    cutoff = now - 21 * 86400000
    for src_rows in (history, probes):
        for h in src_rows:
            if h.get('v167_route') != route_name or h.get('side') != side:
                continue
            if h.get('quality') != 'OBSERVED_M1':
                continue
            end = h.get('closed_ts')
            v = h.get('net_r')
            if not isinstance(end, int) or end < cutoff or end >= now:
                continue
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                continue
            key = h.get('signal_event_key') or h.get('trade_id')
            if not key or key in seen:
                continue
            seen.add(key)
            vals.append(max(-2.5, min(4.0, float(v))))
    n = len(vals)
    avg_r = sum(vals) / n if n else 0.0
    wr = sum(1 for v in vals if v > 0) / n if n else 0.0
    # Block only routes with clear negative edge over a meaningful sample
    proven_loser = n >= 8 and avg_r <= -0.35
    return {'n': n, 'avg_r': avg_r, 'wr': wr, 'proven_loser': proven_loser}


def score_candidate(c: dict, z: dict, htf_ctx: dict | None,
                    agreeing_routes: set[str], opposing_routes: set[str],
                    ev: dict) -> dict:
    """Compute unified 0..100 confluence score and admission decision."""
    side = int(c['side'])
    rr = float(c.get('rr') or 0.0)
    route_name = str(c.get('v167_route') or '')
    barriers = int(c.get('v168_barrier_count') or 0)
    is_counter = route_name in COUNTERTREND_ROUTES

    # Hard guard 1: realistic R:R sweet spot (no 15R-23R lottery targets)
    if rr < MIN_REALISTIC_RR - 1e-8 or rr > MAX_REALISTIC_RR + 1e-8:
        return {'eligible': False, 'score': 0.0, 'reason': 'V170_RR_OUT_OF_SWEET_SPOT', 'details': {'rr': rr}}

    # Hard guard 2: proven losing route
    if ev.get('proven_loser'):
        return {'eligible': False, 'score': 0.0, 'reason': 'V170_PROVEN_LOSER_ROUTE', 'details': ev}

    # 1. HTF Trend & Regime Alignment (0..35 pts)
    trend_pts = 15.0
    htf_state = 'UNKNOWN'
    if htf_ctx:
        htf_state = htf_ctx.get('state', 'UNKNOWN')
        st_side = int(htf_ctx.get('side') or 0)
        h1_side = int(htf_ctx.get('h1_side') or 0)
        h1_er = float(htf_ctx.get('h1_er') or 0.0)
        if htf_state == 'FLAT' and not is_counter:
            return {'eligible': False, 'score': 0.0, 'reason': 'V170_FLAT_CHOP_FILTER', 'details': {'state': htf_state}}
        if st_side == side:
            trend_pts = 35.0 if htf_state == 'TREND' else 26.0
            if h1_side == -side and h1_er >= 0.55:
                trend_pts -= 10.0
        elif is_counter:
            # Liquidity sweep / MSS reversals are allowed counter-trend when structure is clean
            trend_pts = 24.0
        else:
            # Non-reversal setup fighting M15 SuperTrend
            return {'eligible': False, 'score': 0.0, 'reason': 'V170_COUNTER_M15_TREND', 'details': {'st_side': st_side, 'side': side}}

    # 2. Multi-Setup Confluence vs Conflict (-20..+25 pts)
    n_agree = len(agreeing_routes)
    n_oppose = len(opposing_routes)
    if n_oppose > 0 and n_oppose >= n_agree:
        return {'eligible': False, 'score': 0.0, 'reason': 'V170_CONFLICTING_SIGNALS', 'details': {'agree': n_agree, 'oppose': n_oppose}}
    confluence_pts = 25.0 if n_agree >= 3 else 18.0 if n_agree == 2 else 10.0
    if n_oppose > 0:
        confluence_pts -= 12.0

    # 3. Geometry & Cost Quality (0..25 pts)
    geom_pts = 20.0 if 1.9 <= rr <= 3.0 else 15.0
    if barriers <= 2:
        geom_pts += 5.0
    elif barriers >= 6:
        geom_pts -= 8.0
    if c.get('order_type') == 'LIMIT':
        geom_pts += 3.0

    # 4. Route Evidence Bonus/Penalty (-10..+15 pts)
    ev_pts = 0.0
    if ev['n'] >= 3:
        ev_pts = max(-10.0, min(15.0, ev['avg_r'] * 25.0))

    total = max(0.0, min(100.0, trend_pts + confluence_pts + geom_pts + ev_pts))
    eligible = total >= MIN_CONFLUENCE_SCORE
    # Estimated dollar ranking key: blends confluence score and net TP efficiency
    net_tp = float(z.get('v168_net_tp_usd') or 0.0)
    planned_loss = float(z.get('portfolio_reserved_risk_usd') or 5.0)
    # Conservative implied win prob from confluence score (0.38..0.52) for ranking only
    p_rank = 0.36 + 0.16 * (total / 100.0)
    rank_usd = p_rank * net_tp - (1.0 - p_rank) * planned_loss
    return {
        'eligible': eligible,
        'score': round(total, 1),
        'reason': 'V170_CONFLUENCE_READY' if eligible else 'V170_LOW_CONFLUENCE_SCORE',
        'htf_state': htf_state,
        'agree_count': n_agree,
        'oppose_count': n_oppose,
        'route_n': ev['n'],
        'route_avg_r': round(ev['avg_r'], 3),
        'expected_usd': round(max(0.1, rank_usd), 2),
        'expected_r': round(max(0.05, rank_usd / max(float(z.get('risk_usd') or 1.0), 1e-6)), 3),
    }


def direction_map(candidates: list[dict]) -> tuple[dict[int, set[str]], dict[int, set[str]]]:
    """Build per-direction sets of agreeing and opposing route names for a symbol."""
    by_side = {1: set(), -1: set()}
    for c in candidates:
        s = c.get('side')
        r = c.get('v167_route')
        if s in (1, -1) and r:
            by_side[s].add(str(r))
    return by_side, {1: by_side[-1], -1: by_side[1]}
