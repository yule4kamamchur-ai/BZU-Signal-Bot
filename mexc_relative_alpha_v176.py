"""Live multi-horizon Alt-vs-BTC Relative Alpha, Pullback Resilience & Correlation Engine (v17.6).

Works directly from the scanner's already-fetched closed M15 bars (alt + BTC_USDT)
and the existing SHRUNK_BETA_RESIDUAL relative_strength dict.
No external API calls, no waiting period required.
"""
from __future__ import annotations

import math

VERSION = "V176_RELATIVE_ALPHA"

# Thresholds
MIN_MATCHED_RETURNS = 20
MIN_DOWN_BARS = 8
CORR_INDEPENDENT_THRESHOLD = 0.25
CORR_VETO_THRESHOLD = 0.30

# Leader / Laggard classification thresholds (in % excess return vs beta*BTC)
LEADER_ALPHA_4H_PCT = 0.35
LAGGARD_ALPHA_4H_PCT = -0.35
LEADER_ALPHA_1H_FLOOR_PCT = -0.25
LAGGARD_ALPHA_1H_CEIL_PCT = 0.25

# Extreme counter-leader veto (blocks clearly suicidal counter-entries only)
VETO_REL_ATR = 1.25
VETO_ALPHA_4H_PCT = 0.50
MAX_RANK_DELTA = 0.35

LABEL_UA = {
    "LEADER": "Лідер vs BTC ↑",
    "LAGGARD": "Аутсайдер vs BTC ↓",
    "INDEPENDENT": "Незалежний від BTC",
    "NEUTRAL": "Нейтральний до BTC",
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
    """Compute 4 live Alt-vs-BTC metrics from matched closed M15 bars.

    Returns a JSON-serializable dict with:
      available, version, label, label_ua, alpha_score,
      alpha_1h_pct, alpha_4h_pct, alpha_24h_pct,
      pullback_resilience_pct, corr_btc, beta, matched_bars, down_bars
    """
    base = {
        "available": False,
        "version": VERSION,
        "label": "UNAVAILABLE",
        "label_ua": LABEL_UA["UNAVAILABLE"],
        "alpha_score": 0.0,
        "alpha_1h_pct": None,
        "alpha_4h_pct": None,
        "alpha_24h_pct": None,
        "pullback_resilience_pct": None,
        "corr_btc": None,
        "beta": None,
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

    # Matched consecutive M15 returns (in %)
    btc_rets: list[float] = []
    alt_rets: list[float] = []
    for i in range(1, len(common_ts)):
        t0, t1 = common_ts[i - 1], common_ts[i]
        # Accept consecutive 15m bars (in ms or sec)
        dt = t1 - t0
        if dt not in (900, 900_000):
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

    # Reuse beta from scanner's SHRUNK_BETA_RESIDUAL if reliable, else compute locally
    rs = relative_strength or {}
    if _finite(rs.get("beta")) and _finite(rs.get("beta_n")) and rs["beta_n"] >= 20:
        beta = max(0.25, min(2.0, float(rs["beta"])))
    else:
        beta = _shrunk_beta(btc_rets[-96:], alt_rets[-96:])

    corr = _pearson(btc_rets[-48:], alt_rets[-48:])

    def _window_alpha(bars: int, min_bars: int) -> float | None:
        if n < min_bars:
            return None
        w = min(bars, n)
        return round(sum(alt_rets[-w:]) - beta * sum(btc_rets[-w:]), 3)

    alpha_1h = _window_alpha(4, 4)
    alpha_4h = _window_alpha(16, 12)
    alpha_24h = _window_alpha(96, 48)

    # Pullback resilience: average excess return on BTC red/flat M15 bars
    window = min(96, n)
    down_res = [
        alt_rets[i] - beta * btc_rets[i]
        for i in range(n - window, n)
        if btc_rets[i] <= 0.0
    ]
    resil = round(sum(down_res) / len(down_res), 4) if len(down_res) >= MIN_DOWN_BARS else None

    # Classification: check true Leader / Laggard divergence FIRST so a coin
    # decoupling sharply up or down (like LTC dumping -2% vs BTC) is NOT masked as INDEPENDENT.
    is_leader = (
        alpha_4h is not None
        and alpha_4h >= 0.30
        and (resil is not None and resil > 0.0)
        and (alpha_1h is None or alpha_1h >= LEADER_ALPHA_1H_FLOOR_PCT)
    ) or (
        alpha_1h is not None
        and alpha_1h >= 0.70
        and (alpha_24h is None or alpha_24h >= 1.50)
        and (alpha_4h is None or alpha_4h >= 0.0)
        and (resil is None or resil >= 0.0)
    )
    is_laggard = (
        alpha_4h is not None
        and alpha_4h <= -0.30
        and (resil is not None and resil < 0.0)
        and (alpha_1h is None or alpha_1h <= LAGGARD_ALPHA_1H_CEIL_PCT)
    ) or (
        alpha_1h is not None
        and alpha_1h <= -0.70
        and (
            (alpha_24h is not None and alpha_24h <= -0.50)
            or (alpha_4h is not None and alpha_4h <= -0.50)
        )
    )
    if is_leader and not is_laggard:
        label = "LEADER"
    elif is_laggard and not is_leader:
        label = "LAGGARD"
    elif abs(corr) < CORR_INDEPENDENT_THRESHOLD:
        label = "INDEPENDENT"
    else:
        label = "NEUTRAL"

    # Normalized composite score in [-1, +1]
    parts = []
    if alpha_1h is not None:
        parts.append((0.25, _clip(alpha_1h / 1.0)))
    if alpha_4h is not None:
        parts.append((0.35, _clip(alpha_4h / 2.0)))
    if alpha_24h is not None:
        parts.append((0.20, _clip(alpha_24h / 5.0)))
    if resil is not None:
        parts.append((0.20, _clip(resil / 0.15)))
    w_sum = sum(w for w, _ in parts)
    raw_score = sum(w * v for w, v in parts) / w_sum if w_sum > 0 else 0.0
    # Dampen score when asset is decoupled from BTC
    corr_factor = 1.0 if (abs(corr) >= CORR_INDEPENDENT_THRESHOLD or label in ('LEADER', 'LAGGARD')) else 0.25
    alpha_score = round(_clip(raw_score * corr_factor), 3)

    return {
        "available": True,
        "version": VERSION,
        "label": label,
        "label_ua": LABEL_UA[label],
        "alpha_score": alpha_score,
        "alpha_1h_pct": alpha_1h,
        "alpha_4h_pct": alpha_4h,
        "alpha_24h_pct": alpha_24h,
        "pullback_resilience_pct": resil,
        "corr_btc": round(corr, 3),
        "beta": round(beta, 3),
        "matched_bars": n,
        "down_bars": len(down_res),
    }


def evaluate_relative_alpha_gate(side: int, rel_alpha: dict | None, relative_strength: dict | None = None) -> dict:
    """Evaluate live slot ranking delta and extreme counter-leader veto.

    Never blocks ordinary pullbacks or early reversals — only vetoes extreme
    counter-entries directly against a confirmed BTC-correlated leader/laggard.
    """
    out = {"veto": False, "code": None, "reason_ua": None, "rank_delta": 0.0, "label": "UNAVAILABLE"}
    if not rel_alpha or not rel_alpha.get("available"):
        return out

    label = rel_alpha.get("label", "NEUTRAL")
    out["label"] = label
    corr = rel_alpha.get("corr_btc")
    a4 = rel_alpha.get("alpha_4h_pct")
    resil = rel_alpha.get("pullback_resilience_pct")
    score = rel_alpha.get("alpha_score", 0.0)
    rs = relative_strength or {}
    rel_atr = rs.get("relative_atr")

    # Gentle ranking nudge for slot competition (leaders preferred for LONG, laggards for SHORT)
    if _finite(corr) and abs(corr) >= CORR_INDEPENDENT_THRESHOLD:
        out["rank_delta"] = round(_clip(MAX_RANK_DELTA * side * float(score), -MAX_RANK_DELTA, MAX_RANK_DELTA), 3)

    # Extreme counter-leader veto
    if _finite(corr) and corr >= CORR_VETO_THRESHOLD and _finite(rel_atr) and _finite(a4) and _finite(resil):
        if side == -1 and rel_atr >= VETO_REL_ATR and a4 > VETO_ALPHA_4H_PCT and resil > 0.0:
            out["veto"] = True
            out["code"] = "V176_ALPHA_COUNTER_LEADER_SHORT"
            out["reason_ua"] = f"блокування SHORT проти лідера vs BTC (relATR={rel_atr:+.2f}, 4h={a4:+.2f}%, res={resil:+.3f}%)"
        elif side == 1 and rel_atr <= -VETO_REL_ATR and a4 < -VETO_ALPHA_4H_PCT and resil < 0.0:
            out["veto"] = True
            out["code"] = "V176_ALPHA_COUNTER_LAGGARD_LONG"
            out["reason_ua"] = f"блокування LONG на аутсайдері vs BTC (relATR={rel_atr:+.2f}, 4h={a4:+.2f}%, res={resil:+.3f}%)"

    return out
