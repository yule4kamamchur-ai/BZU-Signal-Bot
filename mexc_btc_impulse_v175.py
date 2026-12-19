"""PAPER-only entry score overlay + BTC Impulse Pressure 2-tier counter-trend protection.

No private endpoints, no order execution, no changes to active/pending positions.
Shadow probes keep seeing unfiltered candidates so the filter remains measurable.
"""
from __future__ import annotations
import math
import os
from mexc_direction import closed_prefix

VERSION = 'V175_BTC_IMPULSE_RELATIVE'
KEY = 'v175_btc_impulse'
PRESSURE_KEY = 'v175_pressure'
STEP = 900000
THRESHOLD = 0.0
WEIGHT = .15
NEGATIVE = 'V175_NEGATIVE_SCORE'
MISSING = 'V175_SCORE_UNAVAILABLE'
TIER1_VETO = 'V175_BTC_TIER1_MARKET_VETO'
TIER2_VETO = 'V175_BTC_TIER2_SHOCK_VETO'
NORMALIZED_TTL_MS = 15 * 60 * 1000
TIER2_HOLD_MS = 6 * 60 * 1000


def _flag(name, default=True):
    raw = os.getenv(name)
    if raw is None or raw.strip() == '':
        return default
    return raw.strip().lower() in ('true', '1', 'yes', 'on')


def _num(name, default, lo, hi):
    try:
        v = float(os.getenv(name, default))
    except (TypeError, ValueError):
        return float(default)
    return v if math.isfinite(v) and lo <= v <= hi else float(default)


def enabled():
    return _flag('BZU_V175_BTC_IMPULSE', True)


def pressure_enabled():
    return _flag('BZU_V175_PRESSURE', True)


def pressure_settings():
    return dict(
        shock_15m_pct=_num('BZU_V175_SHOCK_15M_PCT', 0.80, 0.2, 10.0),
        shock_4h_pct=_num('BZU_V175_SHOCK_4H_PCT', 2.50, 0.5, 25.0),
        tier1_1h_pct=_num('BZU_V175_TIER1_1H_PCT', 1.00, 0.3, 15.0),
        z15_shock=_num('BZU_V175_Z15_SHOCK', 2.0, 0.8, 10.0),
        z1h_tier1=_num('BZU_V175_Z1H_TIER1', 1.5, 0.5, 10.0),
        rebound_15m_pct=_num('BZU_V175_REBOUND_15M_PCT', 0.35, 0.1, 5.0),
        rebound_z15=_num('BZU_V175_REBOUND_Z15', 0.8, 0.2, 5.0),
        flat_15m_pct=_num('BZU_V175_FLAT_15M_PCT', 0.40, 0.1, 2.0),
        vwap_dist_pct=_num('BZU_V175_VWAP_DIST_PCT', 2.0, 0.5, 15.0),
        breadth_min=_num('BZU_V175_BREADTH_MIN', 0.85, 0.5, 1.0),
    )


def finite(x):
    return isinstance(x, (float, int)) and not isinstance(x, bool) and math.isfinite(x)


def context(row, m15, now, btc_macro):
    """Use only the current scanner's matched, fully closed M15 bucket."""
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
    """Filter only newly eligible ALT candidates; leave shadow candidates intact."""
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


# ------------------------------------------------ BTC Impulse Pressure (v175)
def _atr_pct(bars, period=14):
    if not bars or len(bars) < 3:
        return None
    trs = []
    tail = bars[-(period + 1):]
    for prev, cur in zip(tail, tail[1:]):
        tr = max(cur.high - cur.low, abs(cur.high - prev.close), abs(cur.low - prev.close))
        if cur.close > 0 and math.isfinite(tr):
            trs.append(100.0 * tr / cur.close)
    return sum(trs) / len(trs) if trs else None


def _contiguous_tail(bars,step):
    bars=sorted(bars,key=lambda b:b.ts)
    i=len(bars)-1
    while i>0 and bars[i].ts-bars[i-1].ts==step:i-=1
    return bars[i:] if bars else []

def _bar_ret(bars, lookback, live_price=None):
    if not bars or len(bars) <= lookback:
        return None
    ref = bars[-(lookback + 1)].close
    cur = live_price if (finite(live_price) and live_price > 0) else bars[-1].close
    if not (finite(ref) and ref > 0 and finite(cur) and cur > 0):
        return None
    return 100.0 * (cur / ref - 1.0)


def _alt_breadth(instruments, pressure_side):
    if not instruments or pressure_side not in (-1, 1):
        return None
    aligned, total = 0, 0
    for row in instruments:
        sym = row.get('symbol') or ''
        if not sym.endswith('_USDT') or 'OIL' in sym or 'XPT' in sym:
            continue
        rs = row.get('relative_strength') or {}
        ret = rs.get('asset_return_pct')
        if not finite(ret):
            ret = row.get('observed_wave_side')
        if finite(ret) and ret != 0:
            total += 1
            if (ret > 0 and pressure_side == 1) or (ret < 0 and pressure_side == -1):
                aligned += 1
    return aligned / total if total >= 3 else None


def evaluate_pressure(btc_macro, bars_15m, bars_1h, instruments=None, now=None):
    """Evaluate 2-tier BTC Impulse Pressure + Exhaustion/Rebound Release."""
    cfg = pressure_settings()
    macro = btc_macro or {}
    price = macro.get('price')
    vwap = macro.get('vwap')
    b15 = [b for b in (bars_15m or []) if finite(getattr(b, 'close', None)) and b.close > 0]
    b1 = [b for b in (bars_1h or []) if finite(getattr(b, 'close', None)) and b.close > 0]
    if now is not None:
        b15_closed = [b for b in b15 if b.ts + STEP <= now]
        b1_closed = [b for b in b1 if b.ts + 3600000 <= now]
    else:
        b15_closed, b1_closed = b15, b1

    # Fixed horizons end at the same last closed bar, not the current tick.
    b15_closed=_contiguous_tail(b15_closed,900000)
    b1_closed=_contiguous_tail(b1_closed,3600000)
    ret_15m = _bar_ret(b15_closed, 1)
    if ret_15m is None and len(b15_closed) >= 1 and b15_closed[-1].open > 0:
        cur = b15_closed[-1].close
        ret_15m = 100.0 * (cur / b15_closed[-1].open - 1.0)
    ret_1h = _bar_ret(b15_closed, 4)
    if ret_1h is None:
        ret_1h = _bar_ret(b1_closed, 1)
    ret_4h = _bar_ret(b15_closed, 16)
    if ret_4h is None:
        ret_4h = _bar_ret(b1_closed, 4)

    atr15 = _atr_pct(b15_closed)
    atr1h = _atr_pct(b1_closed)
    z_15m = (ret_15m / max(0.05, atr15)) if (ret_15m is not None and atr15 is not None) else None
    z_1h = (ret_1h / max(0.05, atr1h)) if (ret_1h is not None and atr1h is not None) else None
    z_4h = (ret_4h / max(0.10, atr1h * 2.0)) if (ret_4h is not None and atr1h is not None) else None
    vwap_dist = (100.0 * (price / vwap - 1.0)) if (finite(price) and finite(vwap) and vwap > 0) else None

    # Direction belongs to the horizon that actually triggered the shock.
    shock_15 = ret_15m is not None and abs(ret_15m)>=cfg['shock_15m_pct']
    shock_z15 = z_15m is not None and abs(z_15m)>=cfg['z15_shock']
    shock_4h = ret_4h is not None and abs(ret_4h)>=cfg['shock_4h_pct']
    cause='M15_SHOCK' if shock_15 or shock_z15 else 'H4_SHOCK' if shock_4h else 'H1_PRESSURE'
    anchor_val=ret_15m if cause=='M15_SHOCK' else ret_4h if cause=='H4_SHOCK' else ret_1h
    pressure_side=(1 if anchor_val>0 else -1) if anchor_val else int(macro.get('side') or 0)
    breadth=_alt_breadth(instruments,pressure_side)

    if not pressure_enabled() or macro.get('state') == 'UNKNOWN' or (ret_15m is None and ret_1h is None and ret_4h is None):
        return dict(enabled=pressure_enabled(), level=0, pressure_side=0, status='CALM',
                    label_ua='Звичайний шум', alert_title=None, ret_15m=ret_15m, ret_1h=ret_1h,
                    ret_4h=ret_4h, z_15m=z_15m, z_1h=z_1h, z_4h=z_4h,
                    vwap_dist_pct=vwap_dist, breadth=breadth, hard_veto_released=False,
                    allow_counter_market=True, allow_counter_limit=True, ts=now)

    shock_15 = ret_15m is not None and abs(ret_15m) >= cfg['shock_15m_pct']
    shock_z15 = z_15m is not None and abs(z_15m) >= cfg['z15_shock']
    shock_4h = ret_4h is not None and abs(ret_4h) >= cfg['shock_4h_pct']
    shock_sync = (vwap_dist is not None and ret_1h is not None and
                  vwap_dist * ret_1h > 0 and
                  abs(vwap_dist) >= cfg['vwap_dist_pct'] and
                  breadth is not None and breadth >= cfg['breadth_min'] and
                  abs(ret_1h) >= cfg['tier1_1h_pct'])
    raw_tier2 = shock_15 or shock_z15 or shock_4h or shock_sync

    # Check Exhaustion / Rebound Release (Step 1: release Tier 2 hard veto)
    shock_side=pressure_side
    rebound_trigger = (
        shock_side in (-1, 1) and (
            (ret_15m is not None and shock_side * ret_15m <= -cfg['rebound_15m_pct']) or
            (z_15m is not None and shock_side * z_15m <= -cfg['rebound_z15'])
        )
    )
    last2_flat = False
    if len(b15_closed) >= 2 and not (shock_15 or shock_z15):
        r1 = abs(100.0 * (b15_closed[-1].close / b15_closed[-1].open - 1.0)) if b15_closed[-1].open > 0 else 99.0
        r2 = abs(100.0 * (b15_closed[-2].close / b15_closed[-2].open - 1.0)) if b15_closed[-2].open > 0 else 99.0
        last2_flat = (r1 < cfg['flat_15m_pct'] and r2 < cfg['flat_15m_pct'] and (ret_15m is None or abs(ret_15m) < cfg['flat_15m_pct']))

    hard_veto_released = bool(raw_tier2 and not (shock_15 or shock_z15) and (rebound_trigger or last2_flat))

    # Tier 1 check (Moderate pressure -> block counter-trend MARKET, allow LIMIT)
    tier1_raw = ((ret_1h is not None and abs(ret_1h) >= max(1.25, cfg['tier1_1h_pct']) and z_1h is not None and abs(z_1h) >= 1.3) or (z_1h is not None and abs(z_1h) >= max(1.8, cfg['z1h_tier1'])))
    bias_15m = int(macro.get('bias_15m') or 0)
    step2_flipped = (shock_side in (-1, 1) and bias_15m == -shock_side and ret_15m is not None and shock_side * ret_15m <= -0.25)

    if raw_tier2 and not hard_veto_released:
        level = 2
        status = 'SHOCK'
        label_ua = 'Рівень 2 — Сильний шок'
        alert_title = 'Увага: BTC виходить за межі звичайного шуму'
    elif (tier1_raw or hard_veto_released) and not step2_flipped:
        level = 1
        status = 'NORMALIZED' if hard_veto_released else 'PRESSURE'
        label_ua = 'рух нормалізовано - знято жорстке вето BTC' if hard_veto_released else 'Рівень 1 — Помірний тиск'
        alert_title = None if hard_veto_released else 'Увага: BTC виходить за межі звичайного шуму'
        if hard_veto_released and shock_side in (-1, 1):
            pressure_side = shock_side
    else:
        level = 0
        status = 'CALM'
        label_ua = 'Звичайний шум'
        alert_title = None
        pressure_side = 0

    return dict(
        enabled=True,
        level=level,
        pressure_side=pressure_side,
        pressure_cause=cause if level else 'NONE',
        status=status,
        label_ua=label_ua,
        alert_title=alert_title,
        ret_15m=round(ret_15m, 3) if ret_15m is not None else None,
        ret_1h=round(ret_1h, 3) if ret_1h is not None else None,
        ret_4h=round(ret_4h, 3) if ret_4h is not None else None,
        z_15m=round(z_15m, 2) if z_15m is not None else None,
        z_1h=round(z_1h, 2) if z_1h is not None else None,
        z_4h=round(z_4h, 2) if z_4h is not None else None,
        vwap_dist_pct=round(vwap_dist, 2) if vwap_dist is not None else None,
        breadth=round(breadth, 2) if breadth is not None else None,
        hard_veto_released=hard_veto_released,
        allow_counter_market=(level == 0),
        allow_counter_limit=(level < 2),
        ts=now,
    )


def _with_book_state(btc_macro, book, now):
    p = dict((btc_macro or {}).get('pressure') or {})
    if not p:
        return dict(enabled=pressure_enabled(), level=0, pressure_side=0, status='CALM',
                    label_ua='Звичайний шум', alert_title=None, allow_counter_market=True,
                    allow_counter_limit=True, ts=now)
    if book is None or now is None:
        return p
    cfg = pressure_settings()
    st = book.setdefault('v175_pressure_state', {})
    lvl = int(p.get('level') or 0)
    r15 = p.get('ret_15m')
    pside = int(p.get('pressure_side') or 0)
    last_t2_ts = int(st.get('last_tier2_ts') or 0)
    last_t2_side = int(st.get('last_tier2_side') or 0)

    # Hysteresis: prevent 2-minute flickering when ret_15m wiggles around 0.80% (e.g. +0.81% -> +0.74%)
    if lvl >= 2:
        st['last_tier2_ts'] = now
        st['last_tier2_side'] = pside
        st['last_active_ts'] = now
        st['normalized_until_ts'] = 0
    elif last_t2_ts and 0 <= now - last_t2_ts < TIER2_HOLD_MS and not p.get('hard_veto_released'):
        # Keep Tier 2 until either real rebound or ret_15m cools well below hysteresis band (0.60%)
        rebound = r15 is not None and last_t2_side in (-1, 1) and last_t2_side * r15 <= -cfg['rebound_15m_pct']
        cooled = r15 is not None and abs(r15) < 0.60
        if not rebound and not cooled:
            p['level'] = 2
            p['pressure_side'] = last_t2_side or pside
            p['status'] = 'SHOCK'
            p['label_ua'] = 'Рівень 2 — Сильний шок'
            p['alert_title'] = 'Увага: BTC виходить за межі звичайного шуму'
            p['allow_counter_market'] = False
            p['allow_counter_limit'] = False
            st['last_active_ts'] = now
            return p

    if int(p.get('level') or 0) == 1:
        st['last_active_ts'] = now
        if p.get('hard_veto_released'):
            st['last_tier2_ts'] = 0
            st['normalized_until_ts'] = now + NORMALIZED_TTL_MS
    elif int(p.get('level') or 0) == 0:
        last_ts = int(st.get('last_active_ts') or 0)
        if last_ts and 0 <= now - last_ts <= NORMALIZED_TTL_MS:
            st['normalized_until_ts'] = now + NORMALIZED_TTL_MS
            st['last_active_ts'] = 0
            st['last_tier2_ts'] = 0
        if (st.get('normalized_until_ts') or 0) > now:
            p['status'] = 'NORMALIZED'
            p['label_ua'] = 'рух нормалізовано - знято жорстке вето BTC'
            p['alert_title'] = None
            p['hard_veto_released'] = True
    return p


def filter_pool(pool, btc_macro, book, now):
    """Filter eligible main-account candidates against BTC Impulse Pressure.

    Shadow probes keep the unfiltered watch_pool intact.
    """
    p = _with_book_state(btc_macro, book, now)
    lvl = int(p.get('level') or 0)
    pside = int(p.get('pressure_side') or 0)
    stats = book.setdefault('v175_pressure_stats', {'checked': 0, 'passed': 0, 'rejected': {}})
    report = {}
    if not pressure_enabled() or lvl == 0 or pside == 0:
        return pool, report
    kept = []
    for c in pool:
        stats['checked'] += 1
        sym = c.get('symbol')
        cside = int(c.get('side') or 0)
        otype = c.get('order_type') or 'MARKET'
        why = None
        if cside == -pside:
            if lvl >= 2:
                why = TIER2_VETO
            elif lvl == 1 and otype == 'MARKET':
                why = TIER1_VETO
        if why:
            stats['rejected'][why] = stats['rejected'].get(why, 0) + 1
            report.setdefault(sym, []).append(dict(ts=now, sym=sym, side=cside, route=c.get('v167_route'), order=otype, ok=False, why=why, level=lvl))
        else:
            stats['passed'] += 1
            kept.append(c)
    return kept, report


def summary(book, btc_macro, now):
    p = _with_book_state(btc_macro, book, now)
    st = (book or {}).get('v175_pressure_stats') or {'checked': 0, 'passed': 0, 'rejected': {}}
    return {**p, 'stats': st}
