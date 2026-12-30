"""Read-only rolling snapshot diagnostics. No retrospective entry decisions."""
import json
import math
import sys
from collections import Counter


def classify(row):
    if row.get('disputed') or row.get('reason') in ('SOURCE_DISAGREEMENT','CONFLICT_ID'):
        return 'conflict'
    volume=(row.get('ohlcv') or [0])[-1]
    buy,sell=row.get('buy'),row.get('sell')
    if not volume or buy is None or sell is None or min(buy,sell)<0:
        return 'unknown'
    if row.get('valid'):
        return 'valid'
    if (row.get('reason')=='LOW_COUNT' and 0<row.get('trades',0)<10
            and math.isclose(buy+sell,volume,rel_tol=1e-10)
            and abs(buy-sell)>volume*1e-10):
        return 'thin_exact'
    return 'other'


def audit(rows):
    counts=Counter()
    last=None
    strict=potential=0
    for r in rows:
        if last is not None:
            if r['at']<=last:raise ValueError('duplicate or reversed minute')
            if r['at']!=last+60:strict=potential=0
        last=r['at']
        kind=classify(r)
        counts[kind]+=1
        if kind=='thin_exact' and r.get('proxy'):
            counts['paired']+=1
            counts['opposed']+=(r['buy']-r['sell'])*r['proxy']<0
        strict=strict+1 if kind=='valid' else 0
        potential=potential+1 if kind in ('valid','thin_exact') else 0
        counts['strict14']+=strict>=14
        counts['potential14']+=potential>=14
        counts['continuous']+=kind=='valid' and r.get('stream')=='continuous'
    return [len(rows)]+[counts[k] for k in ('valid','thin_exact','conflict','other','unknown','strict14','potential14','continuous','paired','opposed')]


if __name__=='__main__':
    state=json.load(sys.stdin)
    for k,rows in state['measurements'].items():
        print(k,*audit(rows))
