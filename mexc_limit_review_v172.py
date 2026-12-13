"""Causal pending LIMIT thesis review for main PAPER only.

A normal adverse pullback is the purpose of a passive order. Do not cancel on
age, an isolated red/green candle, absence of a new setup or HTF disagreement.
Only cancel a still-pending order after fresh, confirmed adverse local structure.
No data fetch, no extended TTL, no change to entry/stop/target or filled trades.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
from mexc_direction import contiguous, scale, wave

STEP = 300_000
M1 = 60_000
REASON = 'LIMIT_THESIS_INVALIDATED'
QUALITY = 'REVIEW_CANCEL'


@dataclass(frozen=True)
class Bar:
    ts: int
    open: float
    high: float
    low: float
    close: float


def _closed(raw, step, cutoff, limit):
    """Only closed, valid bars, bounded tail; never silently bridge a gap."""
    by_ts = {}
    for b in (raw or [])[-limit:]:
        try:
            ts = int(b['t']) * 1000
            o, h, l, c = (float(b[k]) for k in ('o', 'h', 'l', 'c'))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if ts % step or ts + step > cutoff:
            continue
        if all(math.isfinite(x) for x in (o, h, l, c)) and 0 < l <= min(o, c) <= max(o, c) <= h:
            by_ts[ts] = Bar(ts, o, h, l, c)
    return [by_ts[t] for t in sorted(by_ts)]


def evaluate(active, item, now):
    """Evaluate at a real scan, never synthesize a historical cancellation.

    Reference = six closed M5 bars known at placement. Require a confirmed
    break against the thesis outside that range, not a touch of the order.
    Slow path: two post-placement M5 closes beyond the range + adverse wave.
    Fast path: one such M5 close + a persistent, fresh post-placement M1 wave.
    The current executable-side quote must still be outside the broken range.
    Insufficient or stale data is not evidence of invalidation.
    """
    try:
        placed = int(active['placed_ts']); side = int(active['side'])
        quote_ts = int(item.get('quote_ts') or 0)
        bid, ask, tick = float(item['bid']), float(item['ask']), float(active['tick'])
        entry = float(active['entry'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return dict(status='DATA_UNAVAILABLE', asof_ts=now)
    def result(status, **fields):
        return dict(status=status, asof_ts=now, **fields)
    if side not in (-1, 1) or not all(math.isfinite(v) for v in (bid, ask, tick, entry)) or not 0 < bid <= ask or tick <= 0 or entry <= 0:
        return result('DATA_UNAVAILABLE')
    if not (item.get('analysis_fresh') and item.get('quote_valid') and placed <= quote_ts <= now and now - quote_ts <= M1):
        return result('DATA_UNAVAILABLE')
    if now - placed < 2 * M1:
        return result('WAIT_FIRST_REVIEW')
    # If the quote already executes the order the lifecycle owns that fill.
    quote = ask if side == 1 else bid
    if side * (quote - entry) <= 0:
        return result('FILL_IN_RANGE')
    series = item.get('_potential_series') or {}
    five = _closed(series.get('Min5') or item.get('candles_5m'), STEP, quote_ts, 80)
    if not five or quote_ts - five[-1].ts - STEP >= STEP:
        return result('DATA_UNAVAILABLE')
    before = [b for b in five if b.ts + STEP <= placed]
    after = [b for b in five if b.ts >= placed]
    if not contiguous(before, STEP, 7) or placed - before[-1].ts - STEP >= STEP or not after:
        return result('WAIT_STRUCTURE' if before and not after else 'DATA_UNAVAILABLE')
    # Include the placement-straddling candle in continuity checks, but never
    # use it as post-placement proof of invalidation.
    joined = [b for b in five if b.ts >= before[-7].ts]
    if not contiguous(joined, STEP, len(joined)):
        return result('DATA_UNAVAILABLE')
    # A completed post-placement M5 bar that touched the limit can conceal
    # a fill in a missing M1 segment. Do not relabel that as a cancellation.
    if any(side * ((b.low if side == 1 else b.high) - entry) <= 0 for b in after):
        return result('FILL_IN_RANGE')
    atr = scale(before)
    if not math.isfinite(atr) or atr <= 0:
        return result('DATA_UNAVAILABLE')
    edge = min(b.low for b in before[-6:]) if side == 1 else max(b.high for b in before[-6:])
    margin = max(2 * tick, .15 * atr)
    broken = lambda px: side * (px - edge) <= -margin
    if not broken(after[-1].close) or not broken(quote):
        return result('KEEP')
    w5 = wave(five, 4, STEP, floor=1.25, efficiency_floor=.65)
    slow = len(after) >= 2 and broken(after[-2].close) and w5['side'] == -side
    fast = False
    w1 = None
    if not slow:
        one = _closed(series.get('Min1') or item.get('candles_1m'), M1, quote_ts, 40)
        tail = [b for b in one if b.ts >= placed]
        if contiguous(tail, M1, 7) and quote_ts - tail[-1].ts - M1 < M1:
            w1 = wave(tail, 6, M1, floor=1.8, efficiency_floor=.75)
            fast = (w1['side'] == -side and all(broken(b.close) for b in tail[-3:])
                    and side * (after[-1].close - after[-1].open) <= -.65 * atr)
    if not (slow or fast):
        return result('WATCH_OPPOSING_MOVE')
    return result('CANCEL', reason=REASON, evidence='M5_PERSISTENT_BREAK' if slow else 'M5_BREAK_M1_FOLLOWTHROUGH',
                  reference=edge, atr=round(atr, 10), quote=quote, quote_ts=quote_ts,
                  evidence_ts=after[-1].ts + STEP, move_atr=w5['move_atr'] if slow else w1['move_atr'],
                  efficiency=w5['efficiency'] if slow else w1['efficiency'])


def review(active, item, now):
    """Called after chronological fills/expiry/target checks, only in main PAPER."""
    if active.get('phase') != 'PENDING_LIMIT' or active.get('alpha_profile') != 'V168_PROFIT_5_7':
        return None
    info = evaluate(active, item, now)
    # Single replaceable diagnostic, no append-only history per scan.
    active['limit_review'] = info
    if info['status'] == 'CANCEL':
        return dict(reason=REASON, exit=float(active['entry']), closed_ts=now, quality=QUALITY)
    return None
