"""Passive bounded raw-ID receipt retention on the existing ordinary scan.

The existing strict Delta/OI votes and the old exact_oi_interval diagnostic
are unchanged. No additional GET or WS subscription. Optional local WS cache only.
Each retained exact minute comes from one REST page or one continuous WS bucket with one
closed M1 raw response and the native volume/split witness. Never union
partial pages or use the absence of a trade as a zero observation.
"""
from copy import deepcopy
from hashlib import sha256
import json
import math
import os

import zenalgo_config as C
import zenalgo_passive_codec as codec
from zenalgo_passive_clocks import clock, wire_integer, TICKER_URL, finite_numeric, wire_ms, received_ms
from zenalgo_passive_market_proof import _cached_rows, futures_url
from zenalgo_receipts import oi_state
import zenalgo_passive_ws as passive_ws

FLAG = 'MOON_PASSIVE_DATA_PROOF_ENABLED'
COMPRESSION_FLAG = 'MOON_PASSIVE_COMPRESSION_ENABLED'
KEY = 'oi_raw_receipt_history_v1'
OUTPUT = 'oi_interval_raw_receipt_v1'
MAX_QUOTES = 3
MAX_SCAN_GAP = C.CYCLE_SECONDS + 30 # diagnostic continuity, not an entry gate
# Two consecutive prior scan points and their boundary minutes fit inside
# the same 14-minute Delta window, even at the maximum allowed scan gap.
MAX_MINUTES = max(C.DELTA_LENGTH, math.ceil(2*MAX_SCAN_GAP/60)+2)
MAX_SYMBOL_BYTES = 15000
MAX_ID_LEN = 128


def enabled():
    return os.getenv(FLAG) == '1'


def digest(x):
    return sha256(json.dumps(x, allow_nan=False, separators=(',', ':'), sort_keys=True).encode()).hexdigest()


def number(x):
    if type(x) not in (int, float, str):
        raise ValueError('numeric wire value')
    value = float(x)
    if not math.isfinite(value) or value <= 0:
        raise ValueError('nonpositive wire value')
    return value


def near(x, y):
    return finite_numeric(x) and finite_numeric(y) and math.isclose(x,y, rel_tol=1e-10, abs_tol=0)


def missing(reason, **extra):
    return dict(status='UNKNOWN', reason=reason, delta=None, tag=None,
                authority='RESEARCH_ONLY_NO_TRADING_VOTE', **extra)


def quote_proof(feed, symbol, q, cut):
    """Use original get() clock, NOT time.time() set by cached quotes()."""
    if not clock(cut):
        return None
    received = getattr(feed, 'receipts_ms', {}).get(TICKER_URL)
    page = getattr(feed, 'cache', {}).get(TICKER_URL)
    if not clock(received) or not isinstance(page, list):
        return None
    matched = [r for r in page if isinstance(r,dict) and r.get('symbol') == symbol]
    if len(matched) != 1:
        return None
    try:
        r = matched[0]
        t = wire_integer(r['timestamp'])
        p = number(r['lastPrice']); oi = number(r['holdVol'])
        bid, ask = number(r['bid1']), number(r['ask1'])
        if (not clock(t) or not t <= received <= cut or
                cut-t > C.MAX_QUOTE_AGE*1000 or
                wire_ms(q.get('asof')) != t or
                not received <= (received_ms(q.get('received')) or 0) <= cut or
                not 0 < bid <= ask or
                not all(type(q.get(key)) in (int,float) and q[key] == value
                        for key,value in [('price',p),('oi',oi),('bid',bid),('ask',ask)])):
            return None
        receipt=dict(symbol=symbol,scan=getattr(feed,'now',None),exchange_ms=t, received_ms=received, price=p, oi=oi,
                     bid=bid, ask=ask, source='MEXC_TICKER_RAW_CACHE',
                     oi_clock='TICKER_PAYLOAD_TIMESTAMP_ONLY')
        return dict(receipt,sha256=digest(receipt))
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def _native_exact(native, bar, cut):
    # A complete sparse or balanced minute is real observed flow but never
    # a replacement for the existing participation/count threshold.
    if (not isinstance(native,dict) or native.get('at')!=bar.t+60 or native.get('disputed') or
            native.get('via') not in ('REST','WS') or
            native.get('ohlcv')!=[bar.o,bar.h,bar.l,bar.c,bar.v] or
            not clock(native.get('known_ms')) or not (bar.t+60)*1000<=native['known_ms']<=cut or
            type(native.get('valid')) is not bool):
        return False
    n=native.get('trades');buy=native.get('buy');sell=native.get('sell')
    if (type(n) is not int or n<=0 or not finite_numeric(buy) or not finite_numeric(sell) or
            min(buy,sell)<0 or not finite_numeric(bar.v) or bar.v<=0 or not near(buy+sell,bar.v)):
        return False
    if native['valid']:
        return (native.get('reason') is None and n>=C.TAPE_MIN_TRADES and
                finite_numeric(native.get('delta')) and abs(buy-sell)>bar.v*1e-10 and near(native['delta'],buy-sell))
    return native.get('delta') is None and (
        native.get('reason')=='LOW_COUNT' and n<C.TAPE_MIN_TRADES or
        native.get('reason')=='AMBIGUOUS' and n>=C.TAPE_MIN_TRADES and abs(buy-sell)<=bar.v*1e-10)


def _print(event,t,contract):
    ident=event['i']
    if type(ident) not in (int,str):
        raise ValueError('opaque id required')
    ident=str(ident).strip()
    side=wire_integer(event['T'])
    qty=number(event['v'])*contract
    px=number(event['p'])
    if (not ident or len(ident)>MAX_ID_LEN or side not in (1,2) or
            not finite_numeric(qty) or qty<=0):
        raise ValueError('malformed print')
    return [ident,t,side,qty,px]


def raw_page(raw,rest_ms,cut,wanted,contract):
    if not isinstance(raw,list) or len(raw)>1000 or not clock(rest_ms) or not rest_ms<=cut:
        return {},set(),{}
    result={}; ids={}; conflicts=set(); invalid_ids=set()
    for event in raw:
        t=minute=None; ident=None
        try:
            t=wire_integer(event['t'])
            if t is None:
                return {},set(wanted),{} # malformed timestamp cannot be assigned to a minute
            minute=t//60000*60
            try:
                ident=event['i']
                if type(ident) in (int,str):ident=str(ident).strip()
                else:ident=None
            except (KeyError,TypeError):
                pass
            item=_print(event,t,contract)
            ident=item[0]
            if t>rest_ms:
                invalid_ids.add(ident)
                if minute in wanted:conflicts.add(minute)
            prev=ids.get(ident)
            if prev is not None and prev[1]!=item:
                conflicts.update((prev[0],minute))
                invalid_ids.add(ident)
            else:
                ids[ident]=(minute,item)
            if minute in wanted:
                result.setdefault(minute,{})[ident]=item
        except (KeyError,TypeError,ValueError,OverflowError):
            if t is not None:
                if minute in wanted:conflicts.add(minute)
                if ident is not None:invalid_ids.add(ident)
                else:return {},set(wanted),{}
            else:
                return {},set(wanted),{}
    for ident in invalid_ids:
        if ident in ids:conflicts.add(ids[ident][0])
    observed={ident:item for ident,(minute,item) in ids.items()}
    observed.update({ident:None for ident in invalid_ids})
    return result,conflicts,observed


def _witness(symbol,bar,native,prints,contract,rest_ms,bar_ms,cut):
    if not _native_exact(native,bar,cut) or not clock(rest_ms) or not clock(bar_ms):
        return None
    if not (bar.t+60)*1000<=min(rest_ms,bar_ms)<=max(rest_ms,bar_ms)<=cut:
        return None
    if len(prints)!=native['trades'] or any(not bar.l<=x[4]<=bar.h for x in prints):
        return None
    buy=math.fsum(x[3] for x in prints if x[2]==1)
    sell=math.fsum(x[3] for x in prints if x[2]==2)
    if not near(buy,native['buy']) or not near(sell,native['sell']) or not near(buy+sell,bar.v):
        return None
    body=dict(symbol=symbol,minute=bar.t,ohlcv=[bar.o,bar.h,bar.l,bar.c,bar.v],contract=contract,
              prints=sorted(prints,key=lambda x:(x[1],x[0])),deals_received_ms=rest_ms,
              m1_received_ms=bar_ms, native_known_ms=native['known_ms'],observed_ms=cut,
              native_strict=native['valid'])
    return dict(body,sha256=digest(body))


def _validate_receipt(old,symbol,bar,native,contract,cut):
    try:
        if (not isinstance(old,dict) or old.get('symbol')!=symbol or old.get('minute')!=bar.t or
                old.get('contract')!=contract or old.get('ohlcv')!=[bar.o,bar.h,bar.l,bar.c,bar.v] or
                not clock(old.get('observed_ms')) or old['observed_ms']>cut or type(old.get('native_strict')) is not bool or
                old.get('sha256')!=digest({k:v for k,v in old.items() if k!='sha256'})):
            return False
        if not passive_ws.retained_ok(old):
            return False
        prints=old['prints']
        if not isinstance(prints,list) or len({x[0] for x in prints})!=len(prints):
            return False
        for x in prints:
            if (not isinstance(x,list) or len(x)!=5 or type(x[0]) is not str or not 0<len(x[0])<=MAX_ID_LEN or
                    not clock(x[1]) or not bar.t*1000<=x[1]<(bar.t+60)*1000 or
                    type(x[2]) is not int or x[2] not in (1,2) or
                    not finite_numeric(x[3]) or x[3]<=0 or not finite_numeric(x[4]) or not bar.l<=x[4]<=bar.h):
                return False
        if not clock(old.get('native_known_ms')) or not (bar.t+60)*1000<=old['native_known_ms']<=old['observed_ms']:
            return False
        if native['known_ms'] < old['native_known_ms']:
            return False
        return _witness(symbol,bar,native,prints,contract,old['deals_received_ms'],old['m1_received_ms'],cut) is not None and max(
            old['deals_received_ms'],old['m1_received_ms'])<=old['observed_ms']
    except (KeyError,TypeError,ValueError,OverflowError):
        return False


def retained_minutes(old,symbol,bars,history,feed,contract,cut,*,compress=False):
    end=bars[-1].t+60
    wanted={b.t for b in bars if end-MAX_MINUTES*60<=b.t<end}
    if len(wanted)!=min(MAX_MINUTES,len(bars)) or not wanted:
        return {}
    lookup={b.t:b for b in bars if b.t in wanted}
    if len(lookup)!=len(wanted) or len([b for b in bars if b.t in wanted])!=len(wanted):
        return {}
    by={r['at']-60:r for r in history if isinstance(r,dict) and type(r.get('at')) is int and r['at']-60 in wanted}
    if len(by)!=len([r for r in history if isinstance(r,dict) and type(r.get('at')) is int and r['at']-60 in wanted]):
        return {}
    url='https://api.mexc.com/api/v1/contract/deals/'+symbol+'?limit=1000'
    cache=getattr(feed,'cache',{})
    clocks=getattr(feed,'receipts_ms',{})
    page, conflicts, observed_ids=raw_page(cache.get(url),clocks.get(url),cut,wanted,contract)
    # Independent closed M1 rows from the actual same-cycle cache. A preloaded
    # unclocked bar cannot manufacture a receipt.
    m1=_cached_rows(feed,futures_url(symbol,end),end,cut,spot=False,wanted=wanted,multiplier=contract)
    matching=set()
    if m1:
        matching={r[0] for r in m1['rows'] if r==[lookup[r[0]].t,lookup[r[0]].o,lookup[r[0]].h,lookup[r[0]].l,lookup[r[0]].c,lookup[r[0]].v]}
    result={}; retained_ids={}
    for minute in sorted(wanted):
        key=str(minute); native=by.get(minute,{})
        before=old.get(key)
        if isinstance(before,dict) and before.get('status')=='CONFLICT':
            conflicts.add(minute)
        if native.get('disputed') or native.get('reason') in ('SOURCE_DISAGREEMENT','CONFLICT_ID'):
            conflicts.add(minute)
        if _validate_receipt(before,symbol,lookup[minute],native,contract,cut):
            existing={x[0]:x for x in before['prints']}
            for ident,item in existing.items():
                if ident in retained_ids and retained_ids[ident][1]!=item:
                    conflicts.update((minute,retained_ids[ident][0]))
                retained_ids[ident]=(minute,item)
            if any(ident not in existing or existing[ident]!=item for ident,item in page.get(minute,{}).items()):
                conflicts.add(minute) # even a partial newer page can falsify a complete old ID witness
            result[key]=before
        if key not in result and minute in matching and page.get(minute):
            obj=_witness(symbol,lookup[minute],native,list(page[minute].values()),contract,clocks.get(url),m1['received_ms'],cut)
            if obj:
                result[key]=obj
    passive_ws.supplement(feed,symbol,cut,contract,wanted,matching,lookup,by,m1,page,
                          observed_ids,result,conflicts,_witness,digest)
    # Compare every ID in the new page, including rows outside the rolling
    # M1 window, against retained exact raw IDs from prior cycles.
    for ident,item in observed_ids.items():
        if ident in retained_ids and retained_ids[ident][1]!=item:
            conflicts.add(retained_ids[ident][0])
            if item is not None:conflicts.add(item[1]//60000*60)
    for minute in conflicts:
        if minute in wanted:
            result[str(minute)]=dict(status='CONFLICT')
    if compress:
        return codec.encode(result, MAX_SYMBOL_BYTES)
    # Bounded metadata only. Never truncate an individual exact minute.
    # Retention prioritizes newest minutes. Cap drops whole receipts, not
    # prints; downstream coverage reports missing, never partial totals.
    bounded={key:value for key,value in result.items() if value.get('status')=='CONFLICT'}
    for key,value in sorted(result.items(),key=lambda p:int(p[0]),reverse=True):
        if key in bounded:
            continue
        candidate=dict(bounded,**{key:value})
        if len(json.dumps(candidate,separators=(',', ':'),ensure_ascii=False).encode())<=MAX_SYMBOL_BYTES:
            bounded=candidate
        else:
            marker=dict(bounded,**{key:dict(status='CAP')})
            if len(json.dumps(marker,separators=(',', ':')).encode())<=MAX_SYMBOL_BYTES:
                bounded=marker
    return bounded


def interval(symbol,quotes,mins,bars,history,contract,cut):
    # The latest two prior ordinary scan points, not older profitable pairs.
    if len(quotes)<3:
        return missing('NEED_TWO_PRIOR_QUOTES')
    sa,sb=quotes[-3:-1]
    a,b=sa,sb
    if not all(isinstance(x,dict) and x.get('proof') for x in (a,b)):
        return missing('QUOTE_PROOF_MISSING')
    a,b=a['proof'],b['proof']
    try:
        if not all(q.get('symbol')==symbol and q.get('scan')==record['scan'] and type(q.get('scan')) is int and q.get('source')=='MEXC_TICKER_RAW_CACHE' and
                   q.get('oi_clock')=='TICKER_PAYLOAD_TIMESTAMP_ONLY' and
                   q.get('sha256')==digest({k:v for k,v in q.items() if k!='sha256'}) for q,record in ((a,sa),(b,sb))):
            return missing('QUOTE_RECEIPT_CHANGED')
        start,stop=a['exchange_ms'],b['exchange_ms']
        if (not all(clock(x) for x in (start,stop,a['received_ms'],b['received_ms'])) or
                not 0<stop-start<=C.MAX_OI_GAP*1000 or
                not start<=a['received_ms']<b['received_ms']<=cut or stop>b['received_ms'] or
                not all(finite_numeric(q[key]) and q[key]>0 for q in (a,b) for key in ('price','oi'))):
            return missing('QUOTE_GAP_OR_CLOCK')
        expected=list(range(start//60000*60,stop//60000*60+60,60))
        if expected[-1]+60>bars[-1].t+60:
            return missing('BOUNDARY_NOT_CLOSED')
        lookup={x.t:x for x in bars};by={x['at']-60:x for x in history}
        used=set(); selected=[]; source_known=[a['received_ms'],b['received_ms']]; proofs=[]; strict=True
        for minute in expected:
            old=mins.get(str(minute),{})
            if old.get('status')=='CONFLICT':
                return missing('CONFLICT_ID',minute=minute)
            if minute not in lookup or minute not in by or not _validate_receipt(old,symbol,lookup[minute],by[minute],contract,cut):
                return missing('RAW_MINUTE_UNPROVEN',minute=minute)
            for ident,t,s,q,px in old['prints']:
                if ident in used:
                    return missing('CONFLICT_ID',minute=minute)
                used.add(ident)
                if t in (start,stop):
                    return missing('BOUNDARY_TIE',minute=minute)
                if start<t<stop:
                    selected.append((s,q))
            strict=strict and by[minute]['valid'] is True and old['native_strict'] is True
            proofs.append(old['sha256'])
            source_known.extend((old['observed_ms'],old['m1_received_ms'],old['deals_received_ms'],by[minute]['known_ms']))
        if not selected:
            return missing('NO_OBSERVED_INTERVAL_PRINTS')
        buy=math.fsum(q for s,q in selected if s==1)
        sell=math.fsum(q for s,q in selected if s==2)
        move=100*(b['price']/a['price']-1);change=100*(b['oi']/a['oi']-1)
        if not all(finite_numeric(x) for x in (buy,sell,buy-sell,move,change)):
            return missing('NONFINITE_TOTAL')
        ws_count=sum(mins[str(t)].get('source')=='WS_CONTINUOUS' for t in expected)
        return dict(status='EXACT_OBSERVED_INTERVAL',reason=None,authority='RESEARCH_ONLY_NO_TRADING_VOTE',
                    count_class='ALL_STRICT' if strict and len(selected)>=C.TAPE_MIN_TRADES else 'THIN_OR_BALANCED_RESEARCH_ONLY',
                    start=a,end=b,known_ms=cut,source_known_ms=max(source_known),delay_ms=cut-stop,
                    matched_m1=len(expected),minute_receipt_sha256=proofs,trades=len(selected),buy=buy,sell=sell,
                    delta=buy-sell,price_pct=move,oi_pct=change,tag=oi_state(move,change),
                    oi_clock='TICKER_PAYLOAD_TIMESTAMP_ONLY',**({'ws_minutes':ws_count} if ws_count else {}))
    except (KeyError,TypeError,ValueError,OverflowError,IndexError):
        return missing('MALFORMED_RECEIPT')


def observed_delta14(symbol,mins,bars,history,contract,cut):
    # Exact full 14 closed minutes, all distinct raw IDs. Any missing
    # receipt remains UNKNOWN instead of moving the window backward.
    if len(bars)<C.DELTA_LENGTH:return missing('NEED_14_M1')
    window=bars[-C.DELTA_LENGTH:]
    if any(b.t-a.t!=60 for a,b in zip(window,window[1:])):return missing('M1_GAP')
    rows={r['at']-60:r for r in history}
    ids=set();buys=[];sells=[];strict=0;known=[]
    for bar in window:
        rec=mins.get(str(bar.t),{})
        if rec.get('status')=='CONFLICT':return missing('CONFLICT_ID',minute=bar.t)
        native=rows.get(bar.t)
        if not _validate_receipt(rec,symbol,bar,native,contract,cut):
            return missing('RAW_MINUTE_UNPROVEN',minute=bar.t)
        for ident,t,side,qty,price in rec['prints']:
            if ident in ids:return missing('CONFLICT_ID',minute=bar.t)
            ids.add(ident);(buys if side==1 else sells).append(qty)
        strict+=int(native['valid'] is True and rec['native_strict'] is True)
        known.extend((rec['observed_ms'],native['known_ms']))
    buy=math.fsum(buys);sell=math.fsum(sells)
    if not all(finite_numeric(x) for x in (buy,sell,buy-sell)):return missing('NONFINITE_TOTAL')
    ws_count=sum(mins[str(b.t)].get('source')=='WS_CONTINUOUS' for b in window)
    return dict(status='EXACT_OBSERVED_DELTA14',reason=None,authority='RESEARCH_ONLY_NO_TRADING_VOTE',
                start=window[0].t,end=window[-1].t+60,known_ms=cut,source_known_ms=max(known),
                trades=len(ids),native_strict_minutes=strict,buy=buy,sell=sell,delta=buy-sell,
                **({'ws_minutes':ws_count} if ws_count else {}))


def attach(state,symbol,suite,bars,history,q,feed,cut):
    if not enabled():
        return False
    try:
        if symbol not in C.SYMBOLS or not clock(cut) or not bars or not finite_numeric(q.get('contract')) or q['contract']<=0:
            suite[OUTPUT]=missing('INPUT_UNKNOWN')
            return True
        scan=getattr(feed,'now',None)
        if type(scan) is not int or not clock(scan*1000) or scan*1000>cut:
            suite[OUTPUT]=missing('SCAN_CLOCK_UNKNOWN')
            return True
        store=state.get(KEY,{})
        if not isinstance(store,dict):
            state[KEY]={}
            suite[OUTPUT]=missing('CORRUPT_HISTORY_RESET')
            return True
        previous=store.get(symbol,{})
        if not isinstance(previous,dict):
            store[symbol]=dict(quotes=[],minutes={})
            suite[OUTPUT]=missing('CORRUPT_HISTORY_RESET')
            return True
        old=previous.get('minutes',{})
        try:
            old=codec.decode(old,MAX_SYMBOL_BYTES,MAX_MINUTES)
        except (TypeError, ValueError, OverflowError):
            # Do not rebuild the same scan from another source after corruption.
            # Keep explicit conflict history even when packed data cannot be read.
            conflicts={k:v for k,v in old.items() if v=={'status':'CONFLICT'}}
            store[symbol]=dict(quotes=[],minutes=conflicts)
            suite[OUTPUT]=missing('CORRUPT_PACKED_MINUTES')
            return True
        quotes=deepcopy(previous.get('quotes',[]))
        if (not isinstance(old,dict) or not isinstance(quotes,list) or len(quotes)>MAX_QUOTES or
                any(not isinstance(x,dict) or type(x.get('scan')) is not int for x in quotes) or
                any(b['scan']<=a['scan'] for a,b in zip(quotes,quotes[1:]))):
            state.setdefault(KEY,{})[symbol]=dict(quotes=[],minutes={})
            suite[OUTPUT]=missing('CORRUPT_HISTORY_RESET')
            return True
        if quotes and scan<=quotes[-1]['scan']:
            suite[OUTPUT]=missing('SCAN_ORDER')
            return True
        gap=bool(quotes and scan-quotes[-1]['scan']>MAX_SCAN_GAP)
        quotes=(([] if gap else quotes)+[dict(scan=scan,proof=quote_proof(feed,symbol,q,cut))])[-MAX_QUOTES:]
        stored=retained_minutes(old,symbol,bars,history,feed,q['contract'],cut,
                                compress=os.getenv(COMPRESSION_FLAG)=='1')
        mins=codec.decode(stored,MAX_SYMBOL_BYTES,MAX_MINUTES)
        result=missing('SCAN_GAP') if gap else interval(symbol,quotes,mins,bars,history,q['contract'],cut)
        result['observed_delta14']=observed_delta14(symbol,mins,bars,history,q['contract'],cut)
        state.setdefault(KEY,{})[symbol]=dict(quotes=quotes,minutes=stored)
        suite[OUTPUT]=result
        return True
    except (KeyError,TypeError,ValueError,OverflowError,IndexError,AttributeError,ArithmeticError):
        suite[OUTPUT]=missing('DIAGNOSTIC_ERROR')
        return True
