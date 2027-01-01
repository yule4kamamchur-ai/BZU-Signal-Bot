"""Dense proof and byte-bound fixtures; no network or real execution."""
from copy import deepcopy
import math
import os
from statistics import mean,pstdev
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zenalgo_config as C
from zenalgo_delta import Bar
from zenalgo_passive_clocks import TICKER_URL
from zenalgo_passive_market_proof import futures_url,spot_url
from zenalgo_passive_data import (FLAG,KEY,MAX_TOTAL_BYTES,MAX_SYMBOL_BYTES,FIELDS,
                                  attach,size,_verified,_five)

BASE=1798782000
SYMBOL=C.SYMBOLS[0]


def row_for(i):
    end=BASE+i*60
    v=20+i%7
    close=100+(i%5)*.125
    basis=close/(100+(i%4)*.25)-1
    stable=1+(i%3)*.001
    return dict(at=end,ohlcv=[close,close,close,close,v],volume=v,basis=basis,stable=stable,
                delta=v-4,buy=v-2,sell=2,trades=10,valid=True,reason=None,via='REST',
                flow_received_ms=end*1000+80,known_ms=end*1000+90,
                oi=1000+i,exchange_time=end+.02,received=end+.05)


def dense_inputs(i, symbol, history):
    end=BASE+i*60
    cut=end+.9
    row=row_for(i)
    # Native historical rows stay immutable; only current raw inputs collected.
    history.append(row)
    history[:]=history[-C.OBSERVATIONS:]
    allrows=[row_for(j) for j in range(i-C.SPIKE_LOOKBACK,i+1)]
    bars=[Bar(r['at']-60,*r['ohlcv']) for r in allrows]
    current=bars[-1]
    spot=100+(i%4)*.25
    cash=Bar(end-60,spot,spot,spot,spot,22)
    q=dict(asof=row['exchange_time'],received=row['received'],price=current.c,
           oi=row['oi'],bid=current.c-.01,ask=current.c+.01,contract=1)
    raw={k:[] for k in ("time","open","high","low","close","vol")}
    for b in bars:
        for k,v in zip(raw,[b.t,b.o,b.h,b.l,b.c,b.v]):
            raw[k].append(v)
    ticker=[dict(symbol=symbol,timestamp=round(q['asof']*1000),lastPrice=q['price'],
                 holdVol=q['oi'],bid1=q['bid'],ask1=q['ask'])]
    deals=[]
    for b in bars[-18:]:
        # Independent exact native volume, opaque distinct ids, ten prints.
        for j in range(10):
            deals.append(dict(i=str(10000000000000000000+b.t*100+j),
                              t=(b.t+j+3)*1000,T=1 if j<9 else 2,p=b.c,
                              v=b.v-10 if j==0 else 1 if j<9 else 2))
    url='https://api.mexc.com/api/v1/contract/deals/'+symbol+'?limit=1000'
    cache={futures_url(symbol,end):raw,
           spot_url(symbol,end):[[cash.t*1000,cash.o,cash.h,cash.l,cash.c,cash.v]],
           spot_url('USDC_USDT',end):[[(end-60)*1000,row['stable'],row['stable'],row['stable'],row['stable'],10]],
           TICKER_URL:ticker,url:deals}
    receipts={k:end*1000+70 for k in cache};receipts[TICKER_URL]=end*1000+30
    feed=SimpleNamespace(now=end,cache=cache,receipts_ms=receipts)
    z={}
    for field in FIELDS:
        vals=[r[field] for r in history[:-1]][-C.BASIS_WINDOW:]
        sd=pstdev(vals) if len(vals)>=C.MIN_BASIS_SAMPLES else None
        z[field]=(row[field]-mean(vals))/sd if sd else None
    d=dict(trigger_bar=end-60,quote=q,engine=dict(stable=row['stable'],
            flow=dict(volume=current.v/mean(b.v for b in bars[:-1]),basis=row['basis'])),
            suite=dict(tape=dict(row),modules={'Five Elements':{'metrics':{'z':z}}}))
    frame=dict(contract=1,now=end,m1=bars,spot={cash.t:cash},stable=row['stable'])
    return d,frame,feed,cut


class PassiveData(unittest.TestCase):
    def test_dense_full_distribution_fits_without_native_edits(self):
        state={"measurements":{SYMBOL:[row_for(i) for i in range(-30,0)]},"closed":[{"proof":"native"}]}
        with patch.dict(os.environ,{FLAG:'1'},clear=True):
            for i in range(35):
                d,frame,feed,cut=dense_inputs(i,SYMBOL,state["measurements"][SYMBOL])
                before=deepcopy((state["measurements"],state["closed"],d))
                attach(state,SYMBOL,d,frame,feed,cut)
                self.assertEqual((state["measurements"],state["closed"],d),before)
                self.assertLessEqual(size({KEY:state[KEY]}),MAX_TOTAL_BYTES)
        final=state[KEY][SYMBOL]
        self.assertLessEqual(size(final),MAX_SYMBOL_BYTES)
        self.assertEqual(len(final['five']),C.BASIS_WINDOW+1)
        five=final['latest']['five']
        self.assertEqual(five['bound_current_count'],5,five)
        self.assertEqual(five['full_native_z_count'],5,five)
        self.assertEqual(five['independent_five_sequence'],'UNKNOWN')
        self.assertEqual(five['independent_exact_oi_flow'],'UNKNOWN')

    def test_causal_value_clock_tampering_removes_only_proof(self):
        state={"measurements":{SYMBOL:[row_for(i) for i in range(-30,0)]}}
        with patch.dict(os.environ,{FLAG:'1'},clear=True):
            for i in range(33):
                d,f,feed,cut=dense_inputs(i,SYMBOL,state["measurements"][SYMBOL])
                attach(state,SYMBOL,d,f,feed,cut)
            rec=state[KEY][SYMBOL]['five']
            h=state['measurements'][SYMBOL]
            r=h[-2];idx=len(h)-2
            self.assertTrue(_verified(SYMBOL,r,h[:idx],'volume',rec[str(r['at'])],int(cut*1000)))
            r['volume']+=1
            self.assertFalse(_verified(SYMBOL,r,h[:idx],'volume',rec[str(r['at'])],int(cut*1000)))
            self.assertFalse(_verified(SYMBOL,r,h[:idx],'stable',rec[str(r['at'])],r['at']*1000-1))

    def test_fail_safe_off_and_corrupt_owned_namespace(self):
        state={"measurements":{SYMBOL:[row_for(i) for i in range(-30,0)]},"closed":[{"native":1}],"positions":{"foo":"native"}}
        d,f,feed,cut=dense_inputs(0,SYMBOL,state["measurements"][SYMBOL])
        state[KEY]={"foreign":"é"*1_000_000,SYMBOL:{"huge":"x"*100000}}
        before=deepcopy(state)
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(attach(state,SYMBOL,d,f,feed,cut))
        self.assertEqual(state,before)
        with patch.dict(os.environ,{FLAG:'1'},clear=True),patch(
                'zenalgo_passive_data._five',side_effect=RuntimeError("fixture")):
            self.assertTrue(attach(state,SYMBOL,d,f,feed,cut))
        self.assertEqual(state[KEY][SYMBOL]['latest']['reason'],'DIAGNOSTIC_ERROR')
        self.assertNotIn('foreign',state[KEY])
        self.assertLessEqual(size({KEY:state[KEY]}),MAX_TOTAL_BYTES)
        for k in ('measurements','closed','positions'):
            self.assertEqual(state[k],before[k])


if __name__=='__main__':
    unittest.main()
