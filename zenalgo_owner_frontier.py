"""Optional verified MEXC source frontier for same-owner PAPER replay.

This is a receipt consumer, not an exchange client. The new flag is OFF and
existing live capture does not produce all these receipts. Schedule continuity
is a necessary check, not a substitute for actual historical settlement rows.
An unexpected/changed schedule, missing settlement, incomplete candle prefix
or ambiguous chronology means HOLD. UTC hour handoff remains in the owner.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
import os

from zenalgo_delta import Bar
from zenalgo_fast_source import clock, wire_integer, funding_url, HOUR_MS

FLAG = 'MOON_OWNER_FRONTIER_V2'
NATIVE_FLAG = 'MOON_FUNDING_CONTINUITY_GUARD'
MAX_ROWS = 2000


def enabled():
    return os.getenv(FLAG) == '1'


def native_enabled():
    return os.getenv(NATIVE_FLAG) == '1'


@dataclass(frozen=True)
class ClosedM1:
    symbol: str
    source: str
    requested_ms: int
    received_ms: int
    bars: tuple


@dataclass(frozen=True)
class Schedule:
    symbol: str
    source: str
    exchange_ms: int
    received_ms: int
    next_ms: int
    cycle_hours: int


@dataclass(frozen=True)
class FundingHistory:
    symbol: str
    source: str
    requested_ms: int
    received_ms: int
    # Immutable provider (settleTime in milliseconds, fundingRate).
    rows: tuple


@dataclass(frozen=True)
class Frontier:
    bars: ClosedM1 | None
    schedule_before: Schedule
    schedule_after: Schedule
    history: FundingHistory


def fail(reason):
    raise ValueError('OWNER_FRONTIER_' + reason)


def rate(value):
    if type(value) not in (int, float, str):
        fail('RATE')
    try:
        r = Decimal(str(value))
        if not r.is_finite() or not math.isfinite(float(r)):
            fail('RATE')
        return r
    except (InvalidOperation, OverflowError, TypeError):
        fail('RATE')


def normalized(rows, receive_ms):
    """Exact timestamp/rate identities; reject conflicts, duplicate identical."""
    if type(rows) != tuple or not 0 < len(rows) <= MAX_ROWS or not clock(receive_ms):
        fail('HISTORY')
    output = {}
    for row in rows:
        if type(row) != tuple or len(row) != 2:
            fail('HISTORY')
        t = wire_integer(row[0])
        r = rate(row[1])
        if t is None or t > receive_ms or t % HOUR_MS:
            fail('SETTLEMENT_CLOCK')
        if t in output and output[t] != r:
            fail('SETTLEMENT_CONFLICT')
        output[t] = r
    return output


def ledger_prior(p, rows, opened, checked):
    if min(rows) > opened:
        fail('HISTORY_TRUNCATED')
    if opened in rows:
        fail('ENTRY_SETTLEMENT_TIE')
    prior = p.get('funding_events')
    if type(prior) != list:
        fail('LEDGER')
    expected = {t // 1000: r for t, r in rows.items() if opened < t <= checked}
    observed = {}
    costs = []
    last = 0
    for event in prior:
        if not isinstance(event, dict):
            fail('LEDGER')
        s = event.get('at')
        c = event.get('cost')
        r = rate(event.get('rate'))
        if type(s) != int or s <= last or not opened < s*1000 <= checked:
            fail('LEDGER')
        if type(c) not in (int, float) or not math.isfinite(c):
            fail('LEDGER')
        observed[s] = r
        costs.append(c)
        last = s
    # Compare normalized numeric rate as the ledger stores float.
    if set(expected) != set(observed) or any(float(expected[s]) != float(observed[s]) for s in expected):
        fail('LEDGER_PROVIDER_MISMATCH')
    total = p.get('funding')
    if type(total) not in (int, float) or not math.isfinite(total) or not math.isclose(math.fsum(costs), total, rel_tol=1e-9, abs_tol=1e-9):
        fail('LEDGER_SUM')


def schedule(s, symbol, at):
    if (type(s) != Schedule or s.symbol != symbol or s.source != 'MEXC_CONTRACT_FUNDING_SCHEDULE'
            or not all(clock(x) for x in (s.exchange_ms, s.received_ms, s.next_ms))
            or not s.exchange_ms <= s.received_ms <= at or not s.exchange_ms < s.next_ms
            or type(s.cycle_hours) != int or not 1 <= s.cycle_hours <= 24
            or s.next_ms % HOUR_MS or s.next_ms-s.exchange_ms > s.cycle_hours*HOUR_MS):
        fail('SCHEDULE')
    return s


def evidence_fields(symbol, p, tick, at, frontier):
    """Validate receipts and return native ReplayEvidence fields.

    The before schedule is known before the position's opening. This conservatively
    refuses legacy positions without historical schedule evidence. No guessed
    settlement rate or empty settlement list is treated as proof.
    """
    if type(frontier) != Frontier or not clock(at):
        fail('TYPE')
    opened, checked = p.get('opened'), p.get('checked')
    if type(opened) != int or type(checked) != int or not clock(opened*1000) or not clock(checked*1000):
        fail('CURSOR')
    if p.get('symbol') != symbol or not isinstance(tick, (list, tuple)) or len(tick) != 4:
        fail('IDENTITY')
    ex, recv, _, _ = tick
    if not clock(ex) or not clock(recv) or not max(opened,checked)*1000 < ex <= recv <= at:
        fail('CLOCK')
    first = schedule(frontier.schedule_before, symbol, at)
    last = schedule(frontier.schedule_after, symbol, at)
    if first.received_ms > opened*1000 or last.exchange_ms < ex or last.cycle_hours != first.cycle_hours:
        fail('SCHEDULE_WINDOW')
    period = first.cycle_hours*HOUR_MS
    # Require all due boundaries after the first observed schedule. A schedule
    # cannot prove an event occurred; only a matching real provider row can.
    span = (ex-first.next_ms)//period+1
    n = max(0,span)
    if n>MAX_ROWS:
        fail('SCHEDULE_SPAN')
    due = tuple(first.next_ms+i*period for i in range(n))
    if last.next_ms != first.next_ms+n*period:
        fail('SCHEDULE_CHANGED')
    h = frontier.history
    if (type(h)!=FundingHistory or h.symbol!=symbol or h.source!='MEXC_CONTRACT_FUNDING_HISTORY'
            or not clock(h.requested_ms) or not clock(h.received_ms)
            or not h.requested_ms<=h.received_ms<=at):
        fail('HISTORY')
    if due and h.requested_ms < due[-1]:
        fail('HISTORY_BEFORE_SETTLEMENT')
    rows=normalized(h.rows,h.received_ms)
    if any(t>ex for t in rows):
        fail('HISTORY_AFTER_TICK')
    if opened*1000 in due or ex in due:
        fail('SETTLEMENT_TIE')
    expected={t for t in due if opened*1000<t<ex}
    actual={t for t in rows if opened*1000<t<ex}
    if expected != actual:
        fail('SCHEDULE_HISTORY_MISMATCH')
    ledger_prior(p,rows,opened*1000,checked*1000)
    settlements=tuple((t//1000,float(rows[t])) for t in sorted(actual) if checked*1000<t)
    now=ex//1000
    start=max((opened+59)//60*60,checked//60*60)
    count=max(0,(now//60*60-start)//60)
    m=frontier.bars
    if count:
        end=start+60*count
        if (type(m)!=ClosedM1 or m.symbol!=symbol or m.source!='MEXC_CONTRACT_REST_KLINE_CLOSED'
                or not clock(m.requested_ms) or not clock(m.received_ms)
                or not end*1000<=m.requested_ms<=m.received_ms<=at
                or type(m.bars)!=tuple or len(m.bars)!=count or count>MAX_ROWS):
            fail('M1_RECEIPT')
        for i,b in enumerate(m.bars):
            if (type(b)!=Bar or type(b.t)!=int or b.t!=start+60*i
                    or (b.t+60)*1000>ex
                    or not all(type(v) in (int,float) and math.isfinite(v) for v in (b.o,b.h,b.l,b.c,b.v))
                    or not 0<b.l<=min(b.o,b.c)<=max(b.o,b.c)<=b.h or b.v<0):
                fail('M1_PREFIX')
        bars=m.bars; known=m.received_ms
    else:
        if m is not None:
            fail('M1_UNEXPECTED')
        bars=(); known=recv
    return (symbol,opened,checked,bars,known,settlements,max(last.received_ms,h.received_ms,recv),now,True)


def make_evidence(symbol,p,tick,at,frontier):
    """Build native receipt; only same-owner can consume, default OFF."""
    if not enabled():
        fail('OFF')
    from zenalgo_owner_management import ReplayEvidence
    return ReplayEvidence(*evidence_fields(symbol,p,tick,at,frontier),frontier=frontier)


def verify(symbol,p,tick,at,evidence):
    """Re-derive all native fields; forged bool/clock/settlements are rejected."""
    wanted=make_evidence(symbol,p,tick,at,evidence.frontier)
    if wanted != evidence:
        fail('MISMATCH')


def native_guard(feed,k,p,pending):
    """Existing Market cache ONLY; detect late settlement or entry tie.

    Guard is separate OFF flag. Never silently charge a newly visible old event
    at today's quote; do not advance an unreconciled position. No request()
    or get() here. Recovery requires chronological authoritative data.
    """
    url=funding_url(k)
    page=getattr(feed,'cache',{}).get(url)
    recv=getattr(feed,'receipts_ms',{}).get(url)
    if not isinstance(page,dict) or type(page.get('resultList'))!=list or not clock(recv):
        fail('NATIVE_PAGE')
    raw=page['resultList']
    if any(not isinstance(r,dict) for r in raw):
        fail('NATIVE_PAGE')
    rows=normalized(tuple((r.get('settleTime'),r.get('fundingRate')) for r in raw),recv)
    opened=p.get('opened'); checked=p.get('checked')
    if type(opened)!=int or type(checked)!=int or not clock(opened*1000) or not clock(checked*1000):
        fail('CURSOR')
    if getattr(feed,'now',0)*1000>recv:
        fail('NATIVE_PAGE_CLOCK')
    ledger_prior(p,rows,opened*1000,checked*1000)
    expected=[(t//1000,float(rows[t])) for t in sorted(rows) if max(opened,checked)*1000<t<=feed.now*1000]
    if pending!=expected:
        fail('NATIVE_PENDING_MISMATCH')
