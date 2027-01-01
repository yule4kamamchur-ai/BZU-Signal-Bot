"""Historical receipt availability only, not a raw-trade replay.

Reproduce by providing the exact immutable zenalgo_state.json blob:
git show 700760360ad8e104ee02b79154824dfb4ea41187:zenalgo_state.json > state.json
python -m research.core12.oi_receipt_opportunity state.json
"""
import json
import hashlib
import sys
from zenalgo_delta import Bar
from zenalgo_oi_receipt_history import _native_exact
from zenalgo_market_receipts import wire_ms,received_ms

COMMIT='700760360ad8e104ee02b79154824dfb4ea41187'
BLOB='66aaa0b3aba56c28c49b5783965d82bff044a802'


def inspect(raw):
    blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
    if blob!=BLOB:raise ValueError('not the exact frozen source')
    d=json.loads(raw)
    result={}
    # Upper-bound snapshot-level availability. Later corroboration may
    # have arrived after the original quotes; never label a prior decision.
    cut=max(r.get('known_ms',0) or 0 for rows in d['measurements'].values() for r in rows)
    for symbol,rows in d['measurements'].items():
        quotes=[r for r in rows if 'oi' in r]
        by={r['at']:r for r in rows}
        counts=dict(quote_points=len(quotes),adjacent_pairs=len(quotes)-1,mature=0,
                    matched_native_exact=0,all_strict=0,non_strict_exact=0,
                    missing_ticker_price=0,missing_original_raw_trade_ids=0,certified_exact_intervals=0)
        for a,b in zip(quotes,quotes[1:]):
            start,stop=wire_ms(a.get('exchange_time')),wire_ms(b.get('exchange_time'))
            ar,br=received_ms(a.get('received')),received_ms(b.get('received'))
            if not (start and stop and ar and br and start<=ar<br and stop<=br and stop>start):
                continue
            first=start//60000*60
            last=stop//60000*60+60
            if last>rows[-1]['at']:continue
            counts['mature']+=1
            counts['missing_ticker_price']+=int(not a.get('ticker_price') or not b.get('ticker_price'))
            expected=[by.get(t) for t in range(first+60,last+1,60)]
            counts['missing_original_raw_trade_ids']+=int(any(not isinstance(r,dict) or not r.get('raw_trade_ids') for r in expected))
            if all(isinstance(r,dict) and len(r.get('ohlcv',[]))==5 and
                   _native_exact(r,Bar(r['at']-60,*r['ohlcv']),cut) for r in expected):
                counts['matched_native_exact']+=1
                counts['all_strict']+=int(all(r['valid'] for r in expected))
                counts['non_strict_exact']+=int(any(not r['valid'] for r in expected))
        result[symbol]=counts
    total={k:sum(r[k] for r in result.values()) for k in next(iter(result.values()))}
    return dict(commit=COMMIT,git_blob_sha1=blob,snapshot_updated=d['updated'],max_native_known_ms=cut,
                scope='Snapshot-level mature pair receipt opportunity; no historical raw IDs, no quote-interval or trading certification.',
                symbols=result,total=total)


if __name__=='__main__':
    with open(sys.argv[1],'rb') as f:print(json.dumps(inspect(f.read()),indent=2))
