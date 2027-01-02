"""Read-only public MEXC load check. Fresh disposable state, no persist, no keys."""
import json
import math
import os
import time
from unittest.mock import patch
import zenalgo as owner
from zenalgo_market import Market
from zenalgo_passive_data import KEY,size
from zenalgo_defensive import evaluate
from zenalgo_profile import controls,periods
import zenalgo_config as C


def scan(state):
    start=time.time()
    feed=Market(int(start))
    with patch.object(feed,'request',wraps=feed.request) as requests:
        try:
            owner.cycle(state,feed)
        finally:
            urls=[call.args[0] for call in requests.call_args_list]
            print('LOAD',feed.now,'seconds',round(time.time()-start,3),'calls',feed.calls,
                  '429',feed.limited,'ETH_H1',sum('/kline/ETH_USDT?interval=Min60&' in u for u in urls),
                  'tickers',sum(u.endswith('/ticker') for u in urls),flush=True)
    assert not feed.limited and len(urls)==len(set(urls))
    assert sum('/kline/ETH_USDT?interval=Min60&' in u for u in urls)==1
    assert tuple(state['rows'])==C.SYMBOLS
    print('MEM',size(state),size({KEY:state[KEY]}),max(map(size,state[KEY].values())))
    for k in C.SYMBOLS[7:]:
        d=state['rows'][k]
        q=d['quote']
        tape=d.get('suite',{}).get('tape',{})
        dt=d.get('data_quality',{}).get('decision_timestamp')
        proof=evaluate(d,1,dt)['delta']
        calls=feed.calls
        bars=feed.bars(k)
        assert feed.calls==calls
        for u in 'DWM':
            window=periods(bars,u)[-1]
            vw=math.fsum(b.v*(b.h+b.l+b.c)/3 for b in window)/math.fsum(b.v for b in window)
            assert math.isclose(d['vwap']['anchors'][u],vw)
        profile=controls(bars,{})
        print('PAIR',k,{x:q[x] for x in ('contract','tick','step','min_qty','max_qty','max_lev','fee','enabled')},
              'feeFallback',k+':fee' in feed.fallback,'tape',tape.get('trades'),tape.get('coverage'),
              'strict',proof['status'],proof.get('reason'),'oi',d['oi'].get('valid'),
              'vwap',True,'coldProfile',all(profile[u]['developing']==d['profile'][u]['developing'] for u in 'DWM'),flush=True)


if __name__=='__main__':
    os.environ.update(MOON_PASSIVE_DATA_PROOF_ENABLED='1',BLOCK_SHORT_BTC_UP='1',
                      REQUIRE_CONFIRMED_M1_DELTA='1',BLOCK_SHORT_LONG_CLOSE='0')
    state=owner.fresh()
    scan(state)
    time.sleep(max(0,state['updated']+C.CYCLE_SECONDS-time.time()))
    scan(json.loads(json.dumps(state)))
