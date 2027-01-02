"""Optional first-observation receipts for the Five M1 delta statistic only.

A receipt is an observation of a native aggregate, not raw ID authentication.
It never supplies a decision time for an intervening minute.
"""
import base64
import hashlib
import json
import math
import zlib
from statistics import mean,pstdev

import zenalgo_config as C
from zenalgo_passive_clocks import clock, finite_numeric, economic_proof, payload, equivalent

KEY='m1_origin_v1'
MAX_RAW=16384
MAX_STORED=6144
SOURCES=('REST','WS/continuous','WS/cycle')


def wire(x):
    return json.dumps(x,allow_nan=False,sort_keys=True,separators=(',',':')).encode()


def token(x):
    return base64.urlsafe_b64encode(hashlib.sha256(wire(x)).digest()).decode().rstrip('=')


def pack(symbol,end,cut,entries):
    raw=wire([symbol,end,cut,entries])
    if len(raw)>MAX_RAW:
        raise ValueError('origin overflow')
    return dict(data=base64.b64encode(zlib.compress(raw)).decode(),digest=token([symbol,end,cut,entries]))


def valid_arrival(src,t,received,known):
    earliest=(t-60 if src.startswith('WS/') else t)*1000
    return earliest<=received<=known


def unpack(symbol,old):
    if old is None:
        return 0,0,{}
    if not isinstance(old,dict) or len(wire(old))>MAX_STORED:
        raise ValueError('bad envelope')
    stream=zlib.decompressobj()
    raw=stream.decompress(base64.b64decode(old['data'],validate=True),MAX_RAW+1)
    if len(raw)>MAX_RAW or not stream.eof or stream.unused_data or stream.unconsumed_tail:
        raise ValueError('bad stream')
    body=json.loads(raw)
    k,end,cut,entries=body
    if (raw!=wire(body) or token(body)!=old['digest'] or k!=symbol or not clock(end)
            or end%60 or not clock(cut) or cut<end*1000 or not isinstance(entries,dict)
            or len(entries)>C.OBSERVATIONS):
        raise ValueError('bad binding')
    for key,x in entries.items():
        t=int(key)
        if str(t)!=key or t<=0 or t%60 or t>end:
            raise ValueError('bad minute')
        if x=='CONFLICT':
            continue
        src,received,known,observed,first,later=x
        if (src not in SOURCES or not all(clock(v) for v in (received,known,observed))
                or not t*1000<=known<=observed<=cut or not valid_arrival(src,t,received,known)
                or not isinstance(first,list) or len(first)!=2 or not finite_numeric(first[0])
                or not isinstance(first[1],list) or len(first[1])!=8 or first[1][0]!=t):
            raise ValueError('bad receipt')
        if later is not None and later!='CONFLICT':
            source,arrival,stamp,seen=later
            if (source not in SOURCES or not all(clock(v) for v in (arrival,stamp,seen))
                    or not known<=stamp<=seen<=cut or not valid_arrival(source,t,arrival,stamp) or seen<=observed):
                raise ValueError('bad revision')
    return end,cut,entries


def witness(row,contract,cut):
    p=economic_proof(row)
    if not p or row.get('valid') is not True or not finite_numeric(row.get('delta')):
        return None
    src=p['via'] if p['via']=='REST' else 'WS/'+str(p.get('stream'))
    known=p['known_ms']
    received=p['received_ms']
    if (src not in SOURCES or not clock(known) or not clock(received)
            or not row['at']*1000<=known<=cut or not valid_arrival(src,row['at'],received,known)
            or any(not clock(row[key]) or row[key]>known for key in
                   ('first_observed_ms','first_verified_ms','revised_ms') if key in row)
            or abs(row['delta'])<=row['ohlcv'][4]*1e-10):
        return None
    return src,received,known,[contract,payload(row)]


def same_observation(left,right):
    # Existing CORE receipt equivalence allows only addition/subtraction noise
    # in the split. Candle, count, contract and direction must still agree.
    a,b=left[1],right[1]
    return (left[0]==right[0] and equivalent(a,b) and
            finite_numeric(a[7]) and finite_numeric(b[7]) and (a[7]>0)==(b[7]>0))


def collect(symbol,rows,cut,contract,reported,old,budget,minutes):
    """Save first observations only. Reject late backfill and source disagreements."""
    end=rows[-1]['at']
    prior,previous,archive=unpack(symbol,old)
    if (not clock(cut) or not clock(end) or end%60 or end*1000>cut or cut<=previous
            or end<=prior or not finite_numeric(contract) or contract<=0
            or any(not clock(r['at']) or r['at']%60 for r in rows)
            or any(a['at']>=b['at'] for a,b in zip(rows,rows[1:]))):
        raise ValueError('clock or contract')
    baseline=[r for r in rows[:-1] if finite_numeric(r.get('delta'))][-C.BASIS_WINDOW:]
    sample=baseline+[rows[-1]]
    keys={str(r['at']) for r in sample}
    kept={}
    bound=set()
    for row in rows:
        t=row['at']
        key=str(t)
        item=archive.get(key)
        if key not in keys and item is None:
            continue
        if (item=='CONFLICT' or item and item[-1]=='CONFLICT' or row.get('disputed') or row.get('conflict')
                or row.get('reason') in ('SOURCE_DISAGREEMENT','CONFLICT_ID')
                or minutes.get(str(t-60),{}).get('status')=='CONFLICT'):
            kept[key]='CONFLICT' if not item or item=='CONFLICT' else item[:5]+['CONFLICT']
            continue
        if key not in keys:
            continue
        proof=witness(row,contract,cut)
        if item is None:
            if not proof or not max(prior,end-120)<t<=end:
                continue
            src,received,known,first=proof
            if (known<=previous or row.get('first_observed_ms')!=known
                    or row.get('first_verified_ms')!=known or row.get('revised_ms') is not None):
                continue
            item=[src,received,known,cut,first,None]
        elif proof:
            src,received,known,first=proof
            last=item[-1] or item[:4]
            if (not same_observation(first,item[4]) or known<last[2] or row.get('first_observed_ms')!=item[2]
                    or row.get('first_verified_ms')!=item[2]):
                kept[key]=item[:5]+['CONFLICT']
                continue
            if [src,received,known]!=last[:3]:
                if known<=previous or row.get('revised_ms')!=known:
                    kept[key]=item[:5]+['CONFLICT']
                    continue
                item=item[:5]+[[src,received,known,cut]]
        else:
            # Missing evidence cannot earn a binding. A contradictory native
            # aggregate cannot regain one by reverting on a subsequent scan.
            if payload(row) is not None and not same_observation([contract,payload(row)],item[4]):
                item=item[:5]+['CONFLICT']
            kept[key]=item
            continue
        kept[key]=item
        bound.add(key)
    result=dict(status='UNKNOWN',bound=len(bound),required=len(sample),z=None,
                authority='OBSERVED_M1_ONLY_NO_TRADING_VOTE')
    if len(baseline)>=C.MIN_BASIS_SAMPLES and bound==keys:
        values=[kept[str(r['at'])][4][1][7] for r in baseline]
        sd=pstdev(values)
        if sd and finite_numeric(reported):
            z=(kept[str(end)][4][1][7]-mean(values))/sd
            if finite_numeric(z) and math.isclose(z,reported,abs_tol=1e-9,rel_tol=1e-10):
                result.update(status='OBSERVED_M1_Z',z=z)
    cap=min(budget,MAX_STORED)
    result.update(pack(symbol,end,cut,kept))
    if len(wire(result))<=cap:
        return result
    # Shrink only the optional history. Preserve the watermark, newest
    # receipts and every sticky contradiction. Evicted minutes cannot refill.
    candidates=[k for k,x in kept.items() if x!='CONFLICT' and x[-1]!='CONFLICT']
    if candidates:
        result.update(status='UNKNOWN',reason='BYTE_CAP',z=None)
        for key in sorted(candidates,key=int)[:6]:
            del kept[key]
            bound.discard(key)
            result.update(pack(symbol,end,cut,kept),bound=len(bound))
            if len(wire(result))<=cap:
                return result
    # Never discard legacy Five or raw evidence. Retain conflict tombstones
    # and the watermark before any positive evidence. Rebuild prospectively.
    markers={k:'CONFLICT' for k,x in kept.items() if x=='CONFLICT' or x[-1]=='CONFLICT'}
    fallback=dict(status='UNKNOWN',reason='BYTE_CAP',**pack(symbol,end,cut,markers))
    return fallback if len(wire(fallback))<=cap else None


def add(symbol,entry,old,rows,contract,reported,cut,limit):
    """An optional failure cannot invalidate the existing diagnostic object."""
    try:
        overhead=len(wire(dict(entry,**{KEY:None})))-4
        result=collect(symbol,rows,cut,contract,reported,old.get(KEY),limit-overhead,
                       entry['oi']['minutes'])
        if result is not None:
            entry[KEY]=result
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError,
            RecursionError,zlib.error):
        # Reset at this scan's actual cutoff. A corrupt previous envelope
        # must neither wedge collection forever nor authorize backfill.
        reason=dict(status='UNKNOWN',reason='INVALID_ORIGIN')
        if rows and clock(cut) and clock(rows[-1].get('at')) and rows[-1]['at']*1000<=cut:
            reason.update(pack(symbol,rows[-1]['at'],cut,{}))
        if len(wire(dict(entry,**{KEY:reason})))<=limit:
            entry[KEY]=reason
