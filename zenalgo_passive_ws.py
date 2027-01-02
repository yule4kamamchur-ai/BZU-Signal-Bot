"""Ephemeral public MEXC prints from the existing collector, never an entry signal."""
import json
import math
import os
import time
from zenalgo_passive_clocks import clock

FLAG = 'MOON_PASSIVE_WS_PRINTS_ENABLED'
MAX_BYTES = 256 * 1024
SYMBOL_BYTES = 36 * 1024
MAX_AGE_MS = 5000


def capture(feed):
    """Read once before any per-symbol decision, without network access."""
    if (os.getenv(FLAG) != '1' or os.getenv('MOON_PASSIVE_DATA_PROOF_ENABLED') != '1'
            or not getattr(feed,'tape_root',None)):
        return
    feed.passive_ws = None
    try:
        with (feed.tape_root / '.moon-ws-prints').open('rb') as file:
            raw = file.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return
        data = json.loads(raw)
        read = (time.time_ns()+999999)//1000000
        if (clock(data['started']) and clock(data['now']) and
                data['started'] <= data['now'] <= read <= data['now']+MAX_AGE_MS and
                isinstance(data['rows'],dict)):
            feed.passive_ws = read,data
    except (AttributeError, OSError, TypeError, ValueError, KeyError, RecursionError, OverflowError):
        return


def retained_ok(receipt):
    if 'source' not in receipt and 'ws' not in receipt:
        return True
    if receipt.get('source') != 'WS_CONTINUOUS':
        return False
    try:
        meta=receipt['ws']
        events=receipt['prints']
        arrival=meta['received']
        t=receipt['minute']*1000
        stamp=meta['snapshot']
        read=receipt['deals_received_ms']
        return (all(clock(x) for x in (meta['started'],stamp,read)) and
                meta['started']<=t and t+60000<=stamp<=read<=stamp+MAX_AGE_MS and
                read<=receipt['observed_ms']<=stamp+MAX_AGE_MS+15000 and
                isinstance(arrival,list) and len(arrival)==len(events)>0 and
                all(clock(r) and x[1]<=r<=stamp for x,r in zip(events,arrival)) and
                max(arrival)<=receipt['native_known_ms']<=receipt['observed_ms'])
    except (KeyError,TypeError,ValueError,IndexError):
        return False


def read_rows(feed,symbol,cut,contract,wanted):
    """Use only fresh, intact, closed buckets. No trading input is mutated."""
    if os.getenv(FLAG) != '1' or not getattr(feed,'passive_ws',None):
        return {},set()
    try:
        read,data=feed.passive_ws
        started,stamp=data['started'],data['now']
        rows=data['rows'].get(symbol,{})
        if not (all(clock(v) for v in (read,started,stamp)) and started<=stamp<=read<=cut
                and cut-stamp<=MAX_AGE_MS+15000 and read-stamp<=MAX_AGE_MS
                and isinstance(rows,dict) and len(rows)<=3
                and len(json.dumps(rows,separators=(',',':'),ensure_ascii=False).encode())<=SYMBOL_BYTES):
            return {},set()
        valid={}
        failures=set()
        seen={}
        for key,items in rows.items():
            t=int(key)
            if str(t)!=key or t not in wanted or not started<=t*1000<(t+60)*1000<=stamp:
                continue
            if items=='CONFLICT':
                failures.add(t)
                continue
            if not isinstance(items,list) or not 0<len(items)<=1000:
                continue
            prints=[]
            for ident,ts,side,volume,price,received in items:
                if not (type(ident) is str and ident==ident.strip() and 0<len(ident)<=128
                        and clock(ts) and clock(received) and t*1000<=ts<(t+60)*1000
                        and ts<=received<=stamp and type(side) is int and side in (1,2)
                        and all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in (volume,price))):
                    return {},failures
                if ident in seen:
                    failures.update((t,seen[ident]))
                seen[ident]=t
                prints.append(([ident,ts,side,volume*contract,price],received))
            prints.sort(key=lambda x:(x[0][1],x[0][0]))
            valid[t]=([x[0] for x in prints],read,dict(started=started,snapshot=stamp,
                                                       received=[x[1] for x in prints]))
        return valid,failures
    except (AttributeError,TypeError,ValueError,KeyError,OverflowError,RecursionError):
        return {},set()


def supplement(feed,symbol,cut,contract,wanted,matching,lookup,by,m1,page,observed_ids,
               result,conflicts,witness,digest):
    """Accept a single continuous WS minute corroborated by native M1 and OHLCV."""
    rows,bad=read_rows(feed,symbol,cut,contract,wanted)
    conflicts.update(bad)
    if not rows:
        return
    seen={x[0]:(int(k),x) for k,r in result.items() for x in r['prints']}
    for t,(prints,read,meta) in rows.items():
        key=str(t)
        for x in prints:
            ident=x[0]
            if ident in seen and seen[ident]!=(t,x):
                conflicts.update((t,seen[ident][0]))
            if ident in observed_ids and observed_ids[ident]!=x:
                conflicts.add(t)
                other=observed_ids[ident]
                if other is not None:
                    conflicts.add(other[1]//60000*60)
        if key in result and any(x[0] not in seen for x in prints):
            conflicts.add(t)
        if t in conflicts or key in result or t not in matching:
            continue
        native=by.get(t,{})
        if (native.get('via')!='WS' or native.get('stream')!='continuous'
                or native.get('flow_received_ms')!=max(meta['received'])):
            continue
        candidate=witness(symbol,lookup[t],native,prints,contract,read,m1['received_ms'],cut)
        if not candidate:
            continue
        # Even a partial REST page can falsify this otherwise complete minute.
        ws_ids={x[0]:x for x in prints}
        if any(ws_ids.get(i)!=x for i,x in page.get(t,{}).items()):
            conflicts.add(t)
            continue
        candidate.update(source='WS_CONTINUOUS',ws=meta)
        if retained_ok(candidate):
            candidate['sha256']=digest({k:v for k,v in candidate.items() if k!='sha256'})
            result[key]=candidate
