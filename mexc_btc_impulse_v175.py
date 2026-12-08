"""PAPER-only entry score overlay, frozen from BTC Impulse & RS LAB.

No online fit, additional requests, or changes to active/pending positions.
The score is an experimental ranking, NOT calibrated expected profit.
"""
from __future__ import annotations
import math
import os
from mexc_direction import closed_prefix

VERSION = 'V175_BTC_IMPULSE_RELATIVE'
KEY = 'v175_btc_impulse'
STEP = 900000
THRESHOLD = 0.0
WEIGHT = .15
NEGATIVE = 'V175_NEGATIVE_SCORE'
MISSING = 'V175_SCORE_UNAVAILABLE'


def enabled():
    return os.getenv('BZU_V175_BTC_IMPULSE', 'true').lower() in ('true', '1', 'yes')


def finite(x):
    return isinstance(x, (float, int)) and not isinstance(x, bool) and math.isfinite(x)


def context(row, m15, now, btc_macro):
    """Use only the current scanner's matched, fully closed M15 bucket.

    Scanner already calculates the shrunk beta residual from BTC and asset
    bars. Reject stale, unaligned or unit-beta fallback data; missing BTC
    context is neutral, not a new entry veto.
    """
    q = row.get('relative_strength') or {}
    ts = row.get('quote_ts')
    if (not row.get('analysis_fresh') or not row.get('quote_valid') or
            not finite(ts) or not 0 <= now-ts <= 60000 or
            (btc_macro or {}).get('state') not in ('BULLISH','BEARISH','NEUTRAL') or
            not q.get('available') or q.get('method') != 'SHRUNK_BETA_RESIDUAL' or
            not finite(q.get('beta_n')) or q['beta_n'] < 20 or
            not all(finite(q.get(k)) for k in ('beta','btc_return_pct','asset_return_pct','relative_atr'))):
        return None
    a = closed_prefix(m15, STEP, now)[-5:]
    if (len(a) != 5 or a[-1].ts + STEP != now//STEP*STEP or
            now//STEP != ts//STEP or
            any(y.ts-x.ts != STEP for x,y in zip(a,a[1:])) or
            not all(finite(b.close) and b.close > 0 for b in a)):
        return None
    ret = 100*(a[-1].close/a[0].close-1)
    if abs(ret-q['asset_return_pct']) > .00051:
        return None
    return dict(btc_return_pct=q['btc_return_pct'],relative_atr=q['relative_atr'],bar_end=a[-1].ts+STEP)


def clip(x):
    return max(-1., min(1., x))


def score(base_score, side, ctx):
    """Exact exploratory LAB formula, no recalibration or new coefficients."""
    if side not in (-1,1) or not finite(base_score):
        return None
    available = ctx is not None and all(finite(ctx.get(k)) for k in ('btc_return_pct','relative_atr'))
    impulse = WEIGHT*side*clip(ctx['btc_return_pct']) if available else 0.
    relative = WEIGHT*side*clip(ctx['relative_atr']/2.) if available else 0.
    total = base_score+impulse+relative
    if not finite(total):
        return None
    return dict(version=VERSION,score=total,base_score=base_score,
                btc_impulse=impulse,relative_strength=relative,btc_available=available,
                bar_end=ctx.get('bar_end') if available else None,
                passed=total>=THRESHOLD,applied=False)


def screen(pool, pairs, diag):
    """Filter only newly eligible ALT candidates; leave shadow candidates intact.

    Missing base score is not permission to open on a different rank scale.
    A missing score for one asset must not veto a scored, positive other asset.
    Existing lifecycle, risk gates and the legacy active-position floor stay in
    the caller. Never screen any existing order or position.
    """
    rejected = set()
    bad_by_route = {}
    bad_by_sym = {}
    good_routes = set()
    good_syms = set()
    counts = dict(version=VERSION,threshold=THRESHOLD,candidates=len(pairs),
                  scored=0,btc_available=0,positive=0,negative=0,missing=0,
                  applied=False,validated=False)
    for c,o in pairs:
        meta = c.get('v167_expected') or {}
        q = meta.get(KEY)
        g = meta.get('v174_geometry_trend')
        sym, route = c['symbol'], c['v167_route']
        if q is not None and q.get('version') == VERSION and finite(q.get('score')):
            q['applied'] = True
            if g is not None: g['applied'] = True
            counts['scored'] += 1
            counts['btc_available'] += int(q['btc_available'])
            counts['applied'] = True
            if q['score'] >= THRESHOLD:
                counts['positive'] += 1
                good_routes.add((sym,route));good_syms.add(sym)
                continue
            reason=NEGATIVE;counts['negative']+=1
        else:
            reason=MISSING;counts['missing']+=1
        rejected.add(id(c))
        o.update(eligible=False,reason=reason,analysis_reason=reason)
        bad_by_route.setdefault((sym,route),set()).add(reason)
        bad_by_sym.setdefault(sym,set()).add(reason)
    for (sym,route),reasons in bad_by_route.items():
        if (sym,route) not in good_routes:
            diag[sym]['entry_routes'][route] = NEGATIVE if NEGATIVE in reasons else MISSING
    for sym,reasons in bad_by_sym.items():
        if sym not in good_syms:
            d=diag[sym];reason=NEGATIVE if NEGATIVE in reasons else MISSING
            d['rejections']=[reason]+[r for r in d['rejections'] if r!=reason][:11]
    return [c for c in pool if id(c) not in rejected], counts
