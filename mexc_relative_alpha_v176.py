"""Live intraday Alt-vs-BTC Relative Alpha Engine (v17.6 · 30m / 1h / 4h).

Works directly from the scanner's already-fetched closed M15 bars (alt + BTC_USDT)
and the existing SHRUNK_BETA_RESIDUAL relative_strength dict.
Uses 30m (20%), 1h (40%), and 4h (40%) excess return vs beta*BTC plus 6h pullback
resilience so yesterday's pump never freezes today's reversal or early counter-entry.
"""
from __future__ import annotations

import math

VERSION = "V176_RELATIVE_ALPHA_30M_1H_4H"

# Window sizes in M15 bars
BARS_30M = 2
BARS_1H = 4
BARS_4H = 16
BARS_6H = 24
BARS_24H = 96

MIN_MATCHED_RETURNS = 16
MIN_DOWN_BARS = 4
CORR_INDEPENDENT_THRESHOLD = 0.25
CORR_VETO_THRESHOLD = 0.30

# Intraday Leader / Laggard thresholds (in % excess return vs beta*BTC)
LEADER_ALPHA_4H_PCT = 0.55
LAGGARD_ALPHA_4H_PCT = -0.55
BREAKOUT_ALPHA_1H_PCT = 0.70
BLEED_ALPHA_4H_PCT = -0.75
FLIP_30M_TOLERANCE_PCT = 0.15

# Extreme counter-leader veto (only blocks extreme counter-entries while 30m confirms)
VETO_REL_ATR = 1.25
VETO_ALPHA_4H_PCT = 0.50
MAX_RANK_DELTA = 0.35

LABEL_UA = {
    "LEADER": "Лідер ↑",
    "LAGGARD": "Аутсайдер ↓",
    "INDEPENDENT": "Незалежний",
    "NEUTRAL": "Нейтральний",
    "UNAVAILABLE": "Немає BTC-даних",
}


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(x)))


def _bar_ts(bar) -> int:
    return int(bar.ts if hasattr(bar, "ts") else bar["t"])


def _bar_close(bar) -> float:
    return float(bar.close if hasattr(bar, "close") else bar["c"])


def _pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0.0 or vy <= 0.0:
        return 0.0
    return _clip(cov / math.sqrt(vx * vy), -1.0, 1.0)


def _shrunk_beta(btc_rets: list[float], alt_rets: list[float], shrink: float = 10.0) -> float:
    n = len(btc_rets)
    if n < 5:
        return 1.0
    mx = sum(btc_rets) / n
    my = sum(alt_rets) / n
    var_x = sum((x - mx) ** 2 for x in btc_rets)
    if var_x <= 0.0:
        return 1.0
    cov = sum((x - mx) * (y - my) for x, y in zip(btc_rets, alt_rets))
    raw = cov / var_x
    w = n / (n + shrink)
    return max(0.25, min(2.0, w * raw + (1.0 - w) * 1.0))


def compute_relative_alpha(bars_15m, btc_bars_15m, relative_strength=None) -> dict:
    """Compute live intraday 30m / 1h / 4h Alt-vs-BTC metrics from matched closed M15 bars."""
    base = {
        "available": False,
        "version": VERSION,
        "label": "UNAVAILABLE",
        "label_ua": LABEL_UA["UNAVAILABLE"],
        "alpha_score": 0.0,
        "alpha_30m_pct": None,
        "alpha_1h_pct": None,
        "alpha_4h_pct": None,
        "alpha_24h_pct": None,
        "pullback_resilience_pct": None,
        "corr_btc": None,
        "beta": None,
        "btc_ret_15m_pct": None,
        "btc_ret_30m_pct": None,
        "btc_ret_1h_pct": None,
        "matched_bars": 0,
        "down_bars": 0,
    }
    if not bars_15m or not btc_bars_15m:
        return base

    a_map = {_bar_ts(b): _bar_close(b) for b in bars_15m}
    b_map = {_bar_ts(b): _bar_close(b) for b in btc_bars_15m}
    common_ts = sorted(set(a_map) & set(b_map))
    if len(common_ts) < MIN_MATCHED_RETURNS + 1:
        return base

    btc_rets: list[float] = []
    alt_rets: list[float] = []
    for i in range(1, len(common_ts)):
        t0, t1 = common_ts[i - 1], common_ts[i]
        if (t1 - t0) not in (900, 900_000):
            continue
        p0a, p1a = a_map[t0], a_map[t1]
        p0b, p1b = b_map[t0], b_map[t1]
        if min(p0a, p1a, p0b, p1b) <= 0.0:
            continue
        alt_rets.append((p1a / p0a - 1.0) * 100.0)
        btc_rets.append((p1b / p0b - 1.0) * 100.0)

    n = len(btc_rets)
    if n < MIN_MATCHED_RETURNS:
        return base

    rs = relative_strength or {}
    if _finite(rs.get("beta")) and _finite(rs.get("beta_n")) and rs["beta_n"] >= 20:
        beta = max(0.25, min(2.0, float(rs["beta"])))
    else:
        beta = _shrunk_beta(btc_rets[-BARS_6H:], alt_rets[-BARS_6H:])

    # Fresher 6h intraday correlation to BTC
    corr_w = min(BARS_6H, n)
    corr = _pearson(btc_rets[-corr_w:], alt_rets[-corr_w:])

    def _window_alpha(bars: int, min_bars: int) -> float | None:
        if n < min_bars:
            return None
        w = min(bars, n)
        return round(sum(alt_rets[-w:]) - beta * sum(btc_rets[-w:]), 3)

    alpha_30m = _window_alpha(BARS_30M, BARS_30M)
    alpha_1h = _window_alpha(BARS_1H, BARS_1H)
    alpha_4h = _window_alpha(BARS_4H, 12)
    alpha_24h = _window_alpha(BARS_24H, 48)  # informational only
    btc_ret_15m = round(btc_rets[-1], 3) if n >= 1 else None
    btc_ret_30m = round(sum(btc_rets[-BARS_30M:]), 3) if n >= BARS_30M else None
    btc_ret_1h = round(sum(btc_rets[-BARS_1H:]), 3) if n >= BARS_1H else None

    # Intraday 6h pullback resilience on BTC red/flat M15 bars
    res_w = min(BARS_6H, n)
    down_res = [
        alt_rets[i] - beta * btc_rets[i]
        for i in range(n - res_w, n)
        if btc_rets[i] <= 0.0
    ]
    resil = round(sum(down_res) / len(down_res), 4) if len(down_res) >= MIN_DOWN_BARS else None

    # Intraday classification: 30m acts as early flip switch, 1h+4h confirm direction.
    # Sharp decoupling (LEADER/LAGGARD) takes priority over INDEPENDENT.
    a30_ok_up = alpha_30m is None or alpha_30m >= -FLIP_30M_TOLERANCE_PCT
    a30_ok_dn = alpha_30m is None or alpha_30m <= FLIP_30M_TOLERANCE_PCT

    is_leader = (
        alpha_4h is not None
        and alpha_4h >= LEADER_ALPHA_4H_PCT
        and (alpha_1h is not None and alpha_1h >= 0.0)
        and a30_ok_up
        and (resil is None or resil > 0.0)
    ) or (
        alpha_1h is not None
        and alpha_1h >= BREAKOUT_ALPHA_1H_PCT
        and (alpha_30m is not None and alpha_30m >= 0.10)
        and (alpha_4h is None or alpha_4h >= 0.0)
    )

    is_laggard = (
        alpha_4h is not None
        and alpha_4h <= LAGGARD_ALPHA_4H_PCT
        and (alpha_1h is not None and alpha_1h <= 0.0)
        and a30_ok_dn
        and (resil is None or resil < 0.0)
    ) or (
        alpha_1h is not None
        and alpha_1h <= -BREAKOUT_ALPHA_1H_PCT
        and (alpha_30m is not None and alpha_30m <= -0.10)
        and (alpha_4h is None or alpha_4h <= 0.0)
    ) or (
        alpha_4h is not None
        and alpha_4h <= BLEED_ALPHA_4H_PCT
        and (alpha_1h is not None and alpha_1h < 0.0)
        and a30_ok_dn
    )

    if is_leader and not is_laggard:
        label = "LEADER"
    elif is_laggard and not is_leader:
        label = "LAGGARD"
    elif abs(corr) < CORR_INDEPENDENT_THRESHOLD:
        label = "INDEPENDENT"
    else:
        label = "NEUTRAL"

    # Weighted intraday score: 30m (20%) + 1h (40%) + 4h (40%)
    parts = []
    if alpha_30m is not None:
        parts.append((0.20, _clip(alpha_30m / 0.6)))
    if alpha_1h is not None:
        parts.append((0.40, _clip(alpha_1h / 1.0)))
    if alpha_4h is not None:
        parts.append((0.40, _clip(alpha_4h / 2.0)))
    w_sum = sum(w for w, _ in parts)
    raw_score = sum(w * v for w, v in parts) / w_sum if w_sum > 0 else 0.0
    # Unclipped weighted strength for tie-free cross-sectional TOP-2 / BOTTOM-2 ranking
    uc_parts = []
    if alpha_30m is not None:
        uc_parts.append((0.20, alpha_30m / 0.6))
    if alpha_1h is not None:
        uc_parts.append((0.40, alpha_1h / 1.0))
    if alpha_4h is not None:
        uc_parts.append((0.40, alpha_4h / 2.0))
    uc_w = sum(w for w, _ in uc_parts)
    rank_alpha = round(sum(w * v for w, v in uc_parts) / uc_w, 4) if uc_w > 0 else 0.0
    corr_factor = 1.0 if (abs(corr) >= CORR_INDEPENDENT_THRESHOLD or label in ("LEADER", "LAGGARD")) else 0.25
    alpha_score = round(_clip(raw_score * corr_factor), 3)

    return {
        "available": True,
        "version": VERSION,
        "label": label,
        "label_ua": LABEL_UA[label],
        "alpha_score": alpha_score,
        "rank_alpha": rank_alpha,
        "alpha_30m_pct": alpha_30m,
        "alpha_1h_pct": alpha_1h,
        "alpha_4h_pct": alpha_4h,
        "alpha_24h_pct": alpha_24h,
        "pullback_resilience_pct": resil,
        "corr_btc": round(corr, 3),
        "beta": round(beta, 3),
        "btc_ret_15m_pct": btc_ret_15m,
        "btc_ret_30m_pct": btc_ret_30m,
        "btc_ret_1h_pct": btc_ret_1h,
        "matched_bars": n,
        "down_bars": len(down_res),
    }


def evaluate_relative_alpha_gate(side: int, rel_alpha: dict | None, relative_strength: dict | None = None, btc_macro: dict | None = None) -> dict:
    """Evaluate live slot ranking delta and extreme counter-leader veto.

    30m never vetoes alone — it only confirms whether a leader/laggard is still active,
    so early reversals immediately unlock counter-entries.
    """
    out = {"veto": False, "code": None, "reason_ua": None, "rank_delta": 0.0, "label": "UNAVAILABLE"}
    if not rel_alpha or not rel_alpha.get("available"):
        return out

    label = rel_alpha.get("label", "NEUTRAL")
    out["label"] = label
    corr = rel_alpha.get("corr_btc")
    a30 = rel_alpha.get("alpha_30m_pct")
    a4 = rel_alpha.get("alpha_4h_pct")
    resil = rel_alpha.get("pullback_resilience_pct")
    score = rel_alpha.get("alpha_score", 0.0)
    rs = relative_strength or {}
    rel_atr = rs.get("relative_atr")

    # Redundant rank_delta removed; ranking uses only SHOCK_PRIORITY_BOOST + lag_8h_rank_delta.

    # Extreme counter-leader veto (disabled immediately when 30m flips against the leader/laggard)
    if _finite(corr) and corr >= CORR_VETO_THRESHOLD and _finite(rel_atr) and _finite(a4) and _finite(resil):
        still_up = (a30 is None) or (a30 >= -FLIP_30M_TOLERANCE_PCT)
        still_dn = (a30 is None) or (a30 <= FLIP_30M_TOLERANCE_PCT)
        if side == -1 and still_up and rel_atr >= VETO_REL_ATR and a4 > VETO_ALPHA_4H_PCT and resil > 0.0:
            out["veto"] = True
            out["code"] = "V176_ALPHA_COUNTER_LEADER_SHORT"
            out["reason_ua"] = f"блокування SHORT проти лідера (relATR={rel_atr:+.2f}, 4h={a4:+.2f}%, res={resil:+.3f}%)"
        elif side == 1 and still_dn and rel_atr <= -VETO_REL_ATR and a4 < -VETO_ALPHA_4H_PCT and resil < 0.0:
            out["veto"] = True
            out["code"] = "V176_ALPHA_COUNTER_LAGGARD_LONG"
            out["reason_ua"] = f"блокування LONG на аутсайдері (relATR={rel_atr:+.2f}, 4h={a4:+.2f}%, res={resil:+.3f}%)"

    # BTC BULLISH pullback guard: allow SHORT only when non-LEADER AND BTC ret_15m < 0 AND (ret_30m < 0 OR ret_1h < 0)
    if side == -1 and not out["veto"] and isinstance(btc_macro, dict) and btc_macro.get("state") == "BULLISH":
        pressure = btc_macro.get("pressure") or {}
        b15 = rel_alpha.get("btc_ret_15m_pct")
        if not _finite(b15):
            b15 = pressure.get("ret_15m")
        b30 = rel_alpha.get("btc_ret_30m_pct")
        b1h = rel_alpha.get("btc_ret_1h_pct")
        if not _finite(b1h):
            b1h = pressure.get("ret_1h")
        if label == "LEADER":
            out["veto"] = True
            out["code"] = "V176_BTC_BULLISH_SHORT_LEADER"
            out["reason_ua"] = "BTC BULLISH · заборона SHORT по Лідер ↑"
        elif _finite(b15) and (_finite(b30) or _finite(b1h)):
            pullback_ok = (b15 < 0.0) and ((_finite(b30) and b30 < 0.0) or (_finite(b1h) and b1h < 0.0))
            if not pullback_ok:
                out["veto"] = True
                out["code"] = "V176_BTC_BULLISH_SHORT_GUARD"
                b30_txt = f", 30m={b30:+.2f}%" if _finite(b30) else ""
                b1h_txt = f", 1h={b1h:+.2f}%" if _finite(b1h) else ""
                out["reason_ua"] = f"BTC BULLISH без відкату вниз (15m={b15:+.2f}%{b30_txt}{b1h_txt})"

    # Symmetric BTC BEARISH bounce guard: allow LONG only when non-LAGGARD AND BTC ret_15m > 0 AND (ret_30m > 0 OR ret_1h > 0)
    if side == 1 and not out["veto"] and isinstance(btc_macro, dict) and btc_macro.get("state") == "BEARISH":
        pressure = btc_macro.get("pressure") or {}
        b15 = rel_alpha.get("btc_ret_15m_pct")
        if not _finite(b15):
            b15 = pressure.get("ret_15m")
        b30 = rel_alpha.get("btc_ret_30m_pct")
        b1h = rel_alpha.get("btc_ret_1h_pct")
        if not _finite(b1h):
            b1h = pressure.get("ret_1h")
        if label == "LAGGARD":
            out["veto"] = True
            out["code"] = "V176_BTC_BEARISH_LONG_LAGGARD"
            out["reason_ua"] = "BTC BEARISH · заборона LONG по Аутсайдер ↓"
        elif _finite(b15) and (_finite(b30) or _finite(b1h)):
            bounce_ok = (b15 > 0.0) and ((_finite(b30) and b30 > 0.0) or (_finite(b1h) and b1h > 0.0))
            if not bounce_ok:
                out["veto"] = True
                out["code"] = "V176_BTC_BEARISH_LONG_GUARD"
                b30_txt = f", 30m={b30:+.2f}%" if _finite(b30) else ""
                b1h_txt = f", 1h={b1h:+.2f}%" if _finite(b1h) else ""
                out["reason_ua"] = f"BTC BEARISH без відскоку вгору (15m={b15:+.2f}%{b30_txt}{b1h_txt})"

    return out

SHOCK_PRIORITY_BOOST = 0.35

def _bar_close_map(item: dict) -> dict[int, float]:
    out = {}
    for b in (item.get("candles_15m") or []):
        try:
            t = int(b["t"])
            c = float(b["c"])
            if math.isfinite(c) and c > 0:
                out[t] = c
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _range_pos_20h_pct(item: dict) -> float | None:
    bars = item.get("candles_15m") or []
    if len(bars) < 12:
        return None
    lows, highs = [], []
    last_c = None
    for b in bars[-80:]:
        try:
            lo = float(b["l"])
            hi = float(b["h"])
            cl = float(b["c"])
            if math.isfinite(lo) and math.isfinite(hi) and math.isfinite(cl) and hi >= lo > 0:
                lows.append(lo)
                highs.append(hi)
                last_c = cl
        except (KeyError, TypeError, ValueError):
            continue
    if len(lows) < 12 or last_c is None:
        return None
    mn, mx = min(lows), max(highs)
    if mx <= mn:
        return None
    return round(100.0 * _clip((last_c - mn) / (mx - mn), 0.0, 1.0), 1)


def _compute_lag_8h_metrics(eligible: list[dict], bottom_n: int = 2, lookback_bars: int = 32) -> dict[str, dict]:
    """Count how often each coin ranked in bottom_n over the last 8h (32 M15 bars).

    Uses 0.5*ret_1h (4 bars) + 0.5*ret_4h (16 bars) from already-fetched candles_15m.
    No lookahead, zero extra API calls.
    """
    maps = {}
    all_ts = set()
    for r in eligible:
        sym = r.get("symbol")
        if not sym:
            continue
        m = _bar_close_map(r)
        if len(m) >= 20:
            maps[sym] = m
            all_ts.update(m.keys())
    if len(maps) < max(4, bottom_n + 2) or not all_ts:
        return {}
    ts_sorted = sorted(all_ts)
    target_ts = ts_sorted[-lookback_bars:]
    lag_counts = {sym: 0 for sym in maps}
    sample_counts = {sym: 0 for sym in maps}
    for t in target_ts:
        t_1h = t - 4 * 900
        t_4h = t - 16 * 900
        scores = []
        for sym, m in maps.items():
            c_now = m.get(t)
            c_1h = m.get(t_1h)
            c_4h = m.get(t_4h)
            if c_now and c_1h and c_4h:
                r1 = (c_now - c_1h) / c_1h
                r4 = (c_now - c_4h) / c_4h
                scores.append((0.5 * r1 + 0.5 * r4, sym))
        if len(scores) < max(4, bottom_n + 2):
            continue
        scores.sort()
        bot = {sym for _, sym in scores[:bottom_n]}
        for _, sym in scores:
            sample_counts[sym] += 1
            if sym in bot:
                lag_counts[sym] += 1
    out = {}
    for sym in maps:
        n = sample_counts[sym]
        if n >= 8:
            cnt = lag_counts[sym]
            out[sym] = {
                "lag_share_8h": round(cnt / n, 3),
                "lag_count_8h": cnt,
                "lag_samples_8h": n,
            }
    return out


def _lag_8h_rank_delta(side: int | None, lag_share: float | None) -> tuple[float, str | None]:
    """Soft ranking nudge only — never blocks or vetoes an entry."""
    if side not in (1, -1) or not _finite(lag_share):
        return 0.0, None
    ls = float(lag_share)
    if ls >= 0.65:
        delta = -0.60 if side == 1 else 0.25
        note = f"хронічний аутсайдер 8г ({int(round(ls * 100))}%, ранг {delta:+.2f})"
        return delta, note
    if ls >= 0.40:
        delta = -0.30 if side == 1 else 0.15
        note = f"частий аутсайдер 8г ({int(round(ls * 100))}%, ранг {delta:+.2f})"
        return delta, note
    if ls < 0.15:
        delta = 0.25 if side == 1 else -0.25
        note = f"стабільно не аутсайдер 8г ({int(round(ls * 100))}%, ранг {delta:+.2f})"
        return delta, note
    return 0.0, None


def assign_cross_sectional_alpha(results: list[dict], btc_macro: dict | None = None, top_n: int = 2, bottom_n: int = 2) -> list[dict]:
    """Cross-sectional TOP-2 / BOTTOM-2 ranking across active crypto alts in one scan.

    Prevents 7/7 coins turning LEADER during a BTC shock and applies a priority boost
    when BTC shock aligns with LEADER (LONG) or LAGGARD (SHORT).
    """
    eligible = []
    for r in results:
        if r.get("retired_symbol"):
            continue
        ra = r.get("relative_alpha")
        if isinstance(ra, dict) and ra.get("available"):
            eligible.append(r)

    if len(eligible) >= top_n + bottom_n:
        def _sort_key(item: dict) -> float:
            ra = item["relative_alpha"]
            if _finite(ra.get("rank_alpha")):
                return float(ra["rank_alpha"])
            # Fallback if snapshot came from older alpha dict
            a30 = ra.get("alpha_30m_pct")
            a1 = ra.get("alpha_1h_pct")
            a4 = ra.get("alpha_4h_pct")
            parts = []
            if _finite(a30): parts.append((0.20, float(a30) / 0.6))
            if _finite(a1): parts.append((0.40, float(a1) / 1.0))
            if _finite(a4): parts.append((0.40, float(a4) / 2.0))
            if parts:
                return sum(w * v for w, v in parts) / sum(w for w, _ in parts)
            return float(ra.get("alpha_score") or 0.0)

        ordered = sorted(eligible, key=_sort_key, reverse=True)
        total = len(ordered)
        for idx, item in enumerate(ordered):
            ra = item["relative_alpha"]
            ra["cross_rank"] = idx + 1
            corr = ra.get("corr_btc")
            if idx < top_n:
                lbl = "LEADER"
            elif idx >= total - bottom_n:
                lbl = "LAGGARD"
            elif _finite(corr) and abs(float(corr)) < CORR_INDEPENDENT_THRESHOLD:
                lbl = "INDEPENDENT"
            else:
                lbl = "NEUTRAL"
            ra["label"] = lbl
            ra["label_ua"] = LABEL_UA[lbl]

    # BTC shock priority boost:
    # - BTC shock UP   -> boost LONG entries on LEADER
    # - BTC shock DOWN -> boost SHORT entries on LAGGARD
    pressure = (btc_macro or {}).get("pressure") or {}
    shock_level = int(pressure.get("level") or 0) if _finite(pressure.get("level")) else 0
    shock_side = int(pressure.get("pressure_side") or 0) if _finite(pressure.get("pressure_side")) else 0

    for r in eligible:
        ra = r["relative_alpha"]
        lbl = ra.get("label")
        side = r.get("side")
        boost = 0.0
        note = None
        if shock_level >= 1 and shock_side == 1 and lbl == "LEADER" and side == 1:
            boost = SHOCK_PRIORITY_BOOST
            note = f"BTC шок ↑ + Лідер ↑ (пріоритет LONG +{boost:.2f})"
        elif shock_level >= 1 and shock_side == -1 and lbl == "LAGGARD" and side == -1:
            boost = SHOCK_PRIORITY_BOOST
            note = f"BTC шок ↓ + Аутсайдер ↓ (пріоритет SHORT +{boost:.2f})"
        r["alpha_shock_boost"] = boost
        if boost > 0.0:
            if _finite(r.get("rank_score")):
                r["rank_score"] = round(float(r["rank_score"]) + boost, 3)
            if note and note not in str(r.get("reason_ua") or ""):
                r["reason_ua"] = (str(r.get("reason_ua") or "").strip() + " · " + note).strip(" ·")

    # Soft 8h LAGGARD persistence scoring + informational 20h range position (no hard veto)
    lag_metrics = _compute_lag_8h_metrics(eligible, bottom_n=bottom_n, lookback_bars=32)
    for r in eligible:
        ra = r["relative_alpha"]
        rp20 = _range_pos_20h_pct(r)
        if rp20 is not None:
            ra["range_pos_20h_pct"] = rp20
        sym = r.get("symbol")
        lm = lag_metrics.get(sym)
        if lm:
            ra.update(lm)
        delta, lnote = _lag_8h_rank_delta(r.get("side"), lm.get("lag_share_8h") if lm else None)
        ra["lag_8h_rank_delta"] = delta
        r["alpha_lag_8h_delta"] = delta
        if delta != 0.0:
            if _finite(r.get("rank_score")):
                r["rank_score"] = round(float(r["rank_score"]) + delta, 3)
            if lnote and lnote not in str(r.get("reason_ua") or ""):
                r["reason_ua"] = (str(r.get("reason_ua") or "").strip() + " · " + lnote).strip(" ·")

    return results
