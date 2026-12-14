"""Bounded dashboard lifecycle journal, independent of trading memory and Telegram.
Only committed main-profile PAPER snapshots are compared. No inference from quotes.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path

PROFILE = 'V168_PROFIT_5_7'
LIMIT = 80
TRACK_LIMIT = 16
SCHEMA = 1
SKIP_ALERTS = {'V171_PROFIT_LOCK_RUNNER', 'V1713_ADAPTIVE_RETENTION', 'V1715_POSITION_INTELLIGENCE'}


def number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def stamp(x):
    return int(x) if number(x) is not None and x > 0 else 0


def short(x, limit=140):
    return str(x or '')[:limit]


def identity(a):
    opened = stamp(a.get('opened_ts'))
    if not a.get('symbol') or not opened:
        return None
    ident = a.get('trade_id') or a.get('signal_id') or [a.get('side'), a.get('entry'), a.get('placed_ts')]
    raw = json.dumps([a['symbol'], ident, opened], ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def valid(s):
    return bool(s and s.get('main_profile') == PROFILE and s.get('main_status') == 'OK'
                and stamp(s.get('updated_ts')) and s.get('health', {}).get('status') not in ('FAILED_DATA', 'FAILED_CYCLE'))


def active_snapshot(s):
    result = {}
    for name in ('oil_slot', 'cm_slot', 'metal_slot'):
        slot = s.get(name) or {}
        rows = slot.get('active_positions')
        if not isinstance(rows, list):
            rows = [slot.get('active')]
        for a in rows:
            if not a or a.get('phase') == 'PENDING_LIMIT':
                continue
            k = identity(a)
            if not k:
                continue
            alert = a.get('action_alert') or {}
            runner = a.get('v1713_runner_state') or {}
            result[k] = dict(symbol=short(a['symbol'], 48), opened=stamp(a['opened_ts']),
                             side=number(a.get('side')), entry=number(a.get('entry')), stop=number(a.get('stop')),
                             stop_ts=stamp(a.get('stop_effective_ts')), tp=number(a.get('tp')),
                             tp1=number(a.get('tp1')) if a.get('tp1_enabled') or a.get('tp1_hit') else None,
                             tp1_hit=bool(a.get('tp1_hit')), tp1_fill=number(a.get('tp1_fill_price')),
                             tp1_ts=stamp(a.get('tp1_hit_ts')), runner=bool(a.get('v171_runner')),
                             target_reached=bool(runner.get('initial_target_reached')),
                             order_type=short(a.get('order_type'), 24), alert_ts=stamp(alert.get('ts')),
                             alert_code=short(alert.get('code'), 80), alert_title=short(alert.get('title_ua')))
    return result


def price(x):
    return format(x, '.10g') if number(x) is not None else '\u2014'


def journal(state, previous=None):
    previous = previous or {}
    old = previous.get('notification_center') or {}
    if previous.get('main_profile') != PROFILE or old.get('schema') != SCHEMA:
        old = {}
    events = list(old.get('events') or [])[-LIMIT:]
    session_id=old.get('financial_session_id') or (previous.get('main_summary') or {}).get('financial_session',{}).get('id')
    asof = stamp(old.get('asof_ts'))
    tracked = dict(old.get('active') or {})
    if not asof and valid(previous):
        asof, tracked = stamp(previous['updated_ts']), active_snapshot(previous)
    now = stamp(state.get('updated_ts'))
    def result():
        return {'schema': SCHEMA, 'asof_ts': asof, 'active': dict(list(tracked.items())[-TRACK_LIMIT:]), 'events': events[-LIMIT:], **({'financial_session_id':session_id} if session_id else {})}
    if not valid(state) or now <= asof:
        return result()
    current = active_snapshot(state)
    new_session=(state.get("main_summary") or {}).get("financial_session",{}).get("id")
    if new_session and new_session != session_id:
        # Start the UI journal at the new PAPER session, not fake close alerts.
        events=[];asof,tracked=now,current;session_id=new_session
        return result()
    if not asof:
        # Fresh installation without a trustworthy previous state: establish baseline.
        asof, tracked = now, current
        return result()
    ids = {e['id'] for e in events}
    additions = []
    def emit(k, a, code, kind, when, title, detail):
        when = stamp(when) or now
        title, detail = short(title), short(detail, 180)
        raw = json.dumps([k, code, when, detail], ensure_ascii=False, separators=(',', ':'))
        eid = hashlib.sha256(raw.encode()).hexdigest()[:24]
        if eid not in ids:
            ids.add(eid)
            additions.append(dict(id=eid, symbol=short(a.get('symbol'), 48), kind=kind, code=code,
                                  when=when, title=title, detail=detail))
    def opened(k, a):
        side = 'LONG' if a.get('side') == 1 else 'SHORT' if a.get('side') == -1 else ''
        title = 'LIMIT виконано \u00b7 угоду відкрито' if 'LIMIT' in str(a.get('order_type') or '').upper() else 'Відкрито угоду'
        emit(k, a, 'OPEN', 'entry', a.get('opened'), title, f'{side} \u00b7 Вхід {price(a.get("entry"))}')
    def partial(k, a):
        emit(k, a, 'TP1_HIT', 'win', a.get('tp1_ts') or now, 'TP1 \u00b7 часткова фіксація', f'Ціна {price(a.get("tp1_fill") if a.get("tp1_fill") is not None else a.get("tp1"))}')
    for k, a in current.items():
        before = tracked.get(k)
        if before is None:
            # A newly confirmed fill may have been discovered by delayed M1 catch-up.
            opened(k, a)
            if a['tp1_hit']:
                partial(k, a)
            continue
        stop_changed = before.get('stop') is not None and a['stop'] is not None and before['stop'] != a['stop']
        if stop_changed:
            emit(k, a, 'SL', 'action', a['stop_ts'] or now, 'Стоп перенесено', f'{price(before["stop"])} \u2192 {price(a["stop"])}')
        if before.get('tp') is not None and a['tp'] is not None and before['tp'] != a['tp']:
            title = 'Орієнтир перенесено' if a['runner'] else 'Тейк перенесено'
            emit(k, a, 'TP', 'action', now, title, f'{price(before["tp"])} \u2192 {price(a["tp"])}')
        if a['tp1_hit'] and not before.get('tp1_hit'):
            partial(k, a)
        elif before.get('tp1') != a['tp1'] and a['tp1'] is not None and not a['tp1_hit']:
            emit(k, a, 'TP1_MOVE', 'action', now, 'Рівень TP1 оновлено', f'{price(before.get("tp1"))} \u2192 {price(a["tp1"])}')
        if a['target_reached'] and not before.get('target_reached'):
            emit(k, a, 'TARGET', 'action', now, 'Орієнтир Runner досягнуто', 'Позиція ще відкрита')
        if (not stop_changed and a['alert_ts'] > max(asof, before.get('alert_ts') or 0)
                and a['alert_title'] and a['alert_code'] not in SKIP_ALERTS):
            emit(k, a, 'ACTION', 'action', a['alert_ts'], a['alert_title'], '')
    closed_ids = set()
    for h in state.get('closed_history') or []:
        k, when = identity(h), stamp(h.get('closed_ts'))
        if not k or not when:
            continue
        closed_ids.add(k)
        before = tracked.get(k)
        if when <= asof and before is None:
            continue
        a = dict(symbol=h['symbol'], side=h.get('side'), opened=stamp(h.get('opened_ts')), entry=h.get('entry'), order_type=h.get('order_type'), tp1_fill=h.get('tp1_fill_price'), tp1_ts=stamp(h.get('tp1_hit_ts')) or when)
        if before is None and a['opened'] > asof and k not in current:
            opened(k, a)
        if h.get('tp1_hit') and not (before or {}).get('tp1_hit') and k not in current:
            partial(k, a)
        pnl = number(h.get('net_usd'))
        reason = h.get('reason')
        is_manual = reason == 'MANUAL_CLOSE' or h.get('close_origin') == 'MANUAL'
        title = 'Закрито вручну людиною' if is_manual else 'Угоду закрито'
        if reason == 'TAKE_PROFIT':
            title = 'Тейк спрацював \u00b7 угоду закрито'
        elif reason in ('STOP', 'STOP_LOSS', 'BE_STOP', 'TRAIL_STOP'):
            title = 'Стоп спрацював \u00b7 угоду закрито'
        detail = (f'{pnl:+.2f} USDT' if pnl is not None else 'P&L \u2014')
        if is_manual and h.get('manual_actor'):
            detail += ' \u00b7 ' + short(h['manual_actor'], 40)
        if h.get('reason_ua'):
            detail += ' \u00b7 ' + short(h['reason_ua'], 110)
        emit(k, a, 'CLOSE', 'neutral' if pnl is None or pnl == 0 else 'win' if pnl > 0 else 'loss', when, title, detail)
    # Keep an unresolved identity during a temporarily incomplete snapshot; never invent a close.
    tracked = {k: a for k, a in tracked.items() if k not in closed_ids and k not in current}
    tracked.update(current)
    asof = now
    events.extend(sorted(additions, key=lambda e: e['when']))
    return result()


def update(state, path: Path):
    """One read of the existing public snapshot; no new file, network or ledger writes."""
    previous = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    state['notification_center'] = journal(state, previous)
