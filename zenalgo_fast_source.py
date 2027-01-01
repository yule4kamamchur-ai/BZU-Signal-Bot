"""CORE10.2 pure source contract for an isolated same-owner PAPER window.

No exchange/transport caller, file writer or trade authorization. Current BBO
must come from the existing atomic WS cache, not a refreshed wall clock on the
scan's cached REST ticker. Historical funding matches the acknowledged ordinary
scan; future funding is NOT inferred, even from a regular past schedule.
"""
from dataclasses import dataclass
from decimal import Decimal,InvalidOperation
from hashlib import sha256
import json
import math
from urllib.parse import urlencode

import zenalgo_config as C
from zenalgo_flow_clock import finite_numeric


WS_SOURCES=('push.depth.full','push.ticker')
MAX_JS_INTEGER=2**53-1
HOUR_MS=3600000
TICKER_URL='https://api.mexc.com/api/v1/contract/ticker'
FUNDING_ENDPOINT='https://api.mexc.com/api/v1/contract/funding_rate/history'


def clock(value,*,zero=False):
    return type(value) is int and (0 if zero else 1)<=value<=MAX_JS_INTEGER


def wire_integer(value):
    """Do not silently truncate provider timestamps or accept bool."""
    if type(value) not in (int,str,float):return None
    try:
        x=Decimal(str(value))
        if not x.is_finite() or not 1<=x<=MAX_JS_INTEGER or x!=x.to_integral_value():return None
        n=int(x)
        return n if clock(n) else None
    except (ValueError,TypeError,OverflowError,InvalidOperation):return None


@dataclass(frozen=True)
class BookWitness:
    symbol:str
    source:str
    exchange_ms:int
    received_ms:int
    bid:float
    ask:float
    checked_ms:int

    @property
    def tick(self):
        return [self.exchange_ms,self.received_ms,self.bid,self.ask]

    def audit(self):
        return dict(symbol=self.symbol,source=self.source,exchange_ms=self.exchange_ms,
                    received_ms=self.received_ms,bid=self.bid,ask=self.ask,
                    checked_ms=self.checked_ms,age_ms=self.checked_ms-self.exchange_ms)


def book_witness(raw,k,check_ms,*,after_ms,previous=None,max_age_ms=500):
    """Read one symbol from a caller-provided atomic *.book* mapping.

    'after_ms' binds the lease/position/plan floor. Previous is the last consumed
    witness in this owner generation (carry through CAS successors; do not
    reset after a rejected account). Keep PR57's 500-ms acquisition guard by
    default; max_age_ms can be no wider than the established 2-s ceiling.
    """
    if (not isinstance(raw,dict) or not isinstance(k,str) or not k or
            not clock(check_ms) or not clock(after_ms,zero=True) or
            type(max_age_ms) is not int or not 0<max_age_ms<=C.WATCH_MAX_AGE_MS):
        return None
    row=raw.get(k)
    if not isinstance(row,dict) or row.get('symbol')!=k or row.get('via') not in WS_SOURCES:return None
    exchange,received,bid,ask=(row.get(x) for x in ('timestamp','received','bid1','ask1'))
    if (not clock(exchange) or not clock(received) or
            not after_ms<exchange<=received<=check_ms or check_ms-exchange>max_age_ms or
            not all(finite_numeric(x) for x in (bid,ask)) or not 0<bid<=ask):
        return None
    if previous is not None:
        if (not isinstance(previous,BookWitness) or previous.symbol!=k or previous.source not in WS_SOURCES or
                not all(finite_numeric(x) for x in (previous.bid,previous.ask)) or not 0<previous.bid<=previous.ask or
                not all(clock(v) for v in (previous.exchange_ms,previous.received_ms,previous.checked_ms)) or
                not previous.exchange_ms<=previous.received_ms<=previous.checked_ms or
                not previous.exchange_ms<exchange or received<previous.received_ms or
                check_ms<previous.checked_ms):
            return None
    return BookWitness(k,row['via'],exchange,received,bid,ask,check_ms)


def cached_ticker_clock(feed,k,check_ms):
    """Original REST cache receipt, diagnostic only. Never a fast BBO."""
    cache=getattr(feed,'cache',None);receipts=getattr(feed,'receipts_ms',None)
    if not isinstance(cache,dict) or not isinstance(receipts,dict) or not clock(check_ms):return None
    rows=cache.get(TICKER_URL);receipt=receipts.get(TICKER_URL)
    if not isinstance(rows,list) or not clock(receipt) or receipt>check_ms:return None
    matching=[r for r in rows if isinstance(r,dict) and r.get('symbol')==k]
    if len(matching)!=1:return None
    exchange=wire_integer(matching[0].get('timestamp'))
    if exchange is None or exchange>receipt:return None
    return dict(symbol=k,source='REST_TICKER_CACHE',exchange_ms=exchange,
                received_ms=receipt,checked_ms=check_ms,age_ms=check_ms-exchange,
                authority='DIAGNOSTIC_ONLY')


def funding_url(k):
    return FUNDING_ENDPOINT+'?'+urlencode(dict(symbol=k,page_num=1,page_size=C.FUNDING_PAGE))


def _hold(reason):
    return dict(status='HOLD',reason=reason,authority='NO_FUTURE_SETTLEMENT_PROOF')


def _decimal(value):
    if type(value) not in (int,float,str):raise ValueError('invalid numeric')
    x=Decimal(str(value))
    if not x.is_finite() or not math.isfinite(float(x)):raise ValueError('invalid numeric')
    return x


def _funding_rows(raw,receipt):
    # Dedup exact provider timestamps and rates, reject fractional-second and
    # off-hour history under the existing native UTC-hour safety fence.
    if not isinstance(raw,dict) or not isinstance(raw.get('resultList'),list) or not raw['resultList']:
        raise ValueError('PAGE_MISSING')
    rows={}
    for item in raw['resultList']:
        try:
            ms=wire_integer(item['settleTime'])
            rate=_decimal(item['fundingRate'])
        except (ValueError,KeyError,TypeError,OverflowError,InvalidOperation):
            raise ValueError('PROVIDER_INVALID')
        if ms is None or ms>receipt or ms%1000:
            raise ValueError('PROVIDER_CLOCK')
        if ms%HOUR_MS:
            raise ValueError('NON_HOURLY_SETTLEMENT_HISTORY')
        previous=rows.get(ms)
        if previous is not None and previous!=rate:
            raise ValueError('PROVIDER_CONFLICT')
        rows[ms]=rate
    return rows


def funding_witness(feed,k,p,scan_s,check_ms):
    """Verify only an existing ordinary owner scan's published funding evidence.

    The cache was populated by that same Market instance's ordinary settlements
    call. No get(), refresh(), new URL, inferred future schedule or fabricated
    rate. Missing current page/receipt and crossed UTC hour HOLD. An order that
    truly opened within this scan and has no funding record uses the narrow
    existing same-hour fence, explicitly *not* authoritative future settlement
    proof. Caller still owns admission/management and native limits.
    """
    if (not isinstance(k,str) or not k or not isinstance(p,dict) or
            type(scan_s) is not int or scan_s<=0 or not clock(scan_s*1000) or
            not clock(check_ms) or check_ms<scan_s*1000 or
            getattr(feed,'now',None)!=scan_s or getattr(feed,'limited',True)):
        return _hold('SCAN_OR_FEED')
    if scan_s*1000//HOUR_MS!=check_ms//HOUR_MS:return _hold('FUNDING_BOUNDARY')
    opened=p.get('opened');checked=p.get('checked')
    if (type(opened) is not int or opened<=0 or not clock(opened*1000) or
            opened*1000>check_ms or type(checked) is not int or checked!=scan_s or
            p.get('symbol')!=k):
        return _hold('POSITION_CURSOR')
    events=p.get('funding_events');total=p.get('funding')
    if not isinstance(events,list) or not finite_numeric(total):return _hold('LEDGER_FUNDING')
    # New fills intentionally leave the full-minute replay cursor at parent.
    # No page is expected until a held position enters an ordinary scan.
    if opened>=scan_s and type(p.get('entry_cycle')) is int and p.get('entry_cycle')==scan_s and not events and total==0:
        if opened*1000%HOUR_MS==0:return _hold('ENTRY_SETTLEMENT_TIE')
        # Usually no funding page is available for a new fill. If a cached
        # page does exist, do NOT ignore contradictory or malformed evidence.
        cache=getattr(feed,'cache',None);receipts=getattr(feed,'receipts_ms',None)
        url=funding_url(k)
        if isinstance(cache,dict) and url in cache:
            r=receipts.get(url) if isinstance(receipts,dict) else None
            if not clock(r) or not scan_s*1000<=r<=check_ms:return _hold('PAGE_CLOCK')
            try:
                page=_funding_rows(cache[url],r)
                if any(ms>scan_s*1000 for ms in page):return _hold('SETTLEMENT_AFTER_SCAN')
                if opened*1000 in page:return _hold('ENTRY_SETTLEMENT_TIE')
            except (ValueError,TypeError,KeyError,OverflowError,InvalidOperation,AttributeError):
                return _hold('NEW_FILL_CONTRADICTORY_PAGE')
        return dict(status='NATIVE_SAME_HOUR_FENCE',reason=None,symbol=k,opened=opened,
                    scan_s=scan_s,checked_ms=check_ms,
                    authority='NO_CROSSED_UTC_HOUR_GUARD_ONLY',funding_events=0)
    if opened>=scan_s:return _hold('POSITION_CURSOR')

    cache=getattr(feed,'cache',None);receipts=getattr(feed,'receipts_ms',None)
    if not isinstance(cache,dict) or not isinstance(receipts,dict):return _hold('PAGE_MISSING')
    url=funding_url(k);raw=cache.get(url);received=receipts.get(url)
    if not clock(received) or not scan_s*1000<=received<=check_ms:return _hold('PAGE_CLOCK')
    try:
        rows=_funding_rows(raw,received)
        if min(rows)>opened*1000:return _hold('HISTORY_UNCOVERED')
        # Opening on the exact provider settlement second cannot be ordered
        # from the native whole-second cursor alone. Do not infer charge/no charge.
        if opened*1000 in rows:return _hold('ENTRY_SETTLEMENT_TIE')
        if any(ms>scan_s*1000 for ms in rows):
            return _hold('SETTLEMENT_AFTER_SCAN')
        expected={ms//1000:rate for ms,rate in rows.items() if opened*1000<ms<=scan_s*1000}
        observed={};last=0;costs=[]
        for row in events:
            at=row['at'];cost=row['cost'];rate=row['rate']
            if (type(at) is not int or not opened<at<=scan_s or at<=last or
                    not finite_numeric(cost) or not finite_numeric(rate)):
                return _hold('LEDGER_FUNDING_EVENT')
            observed[at]=float(rate);last=at;costs.append(cost)
        if set(observed)!=set(expected) or any(observed[t]!=float(expected[t]) for t in expected):
            return _hold('LEDGER_PROVIDER_MISMATCH')
        if not math.isclose(math.fsum(costs),total,rel_tol=1e-9,abs_tol=1e-9):
            return _hold('LEDGER_FUNDING_SUM')
        digest=sha256(json.dumps(raw,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        return dict(status='MATCHED_SCAN_LEDGER',reason=None,symbol=k,opened=opened,
                    scan_s=scan_s,checked_ms=check_ms,provider_received_ms=received,
                    page_sha256=digest,history_from_ms=min(rows),
                    provider_events=[dict(at=t,rate=float(expected[t])) for t in sorted(expected)],
                    ledger_funding_total=total,authority='PUBLISHED_SCAN_PLUS_NATIVE_SAME_HOUR_FENCE')
    except ValueError as e:
        reason=str(e) if str(e) in ('PAGE_MISSING','PROVIDER_INVALID','PROVIDER_CLOCK',
            'PROVIDER_CONFLICT','NON_HOURLY_SETTLEMENT_HISTORY') else 'PROVIDER_INVALID'
        return _hold(reason)
    except (TypeError,KeyError,OverflowError,InvalidOperation,AttributeError):
        return _hold('PROVIDER_INVALID')
