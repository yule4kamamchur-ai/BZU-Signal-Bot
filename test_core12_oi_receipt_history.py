"""Original cache clocks, retained exact thin raw IDs, no change to trade votes."""
from copy import deepcopy
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import zenalgo_config as C
from zenalgo_delta import Bar
from zenalgo_oi_receipt_history import (FLAG,KEY,OUTPUT,MAX_SYMBOL_BYTES,attach,
    quote_proof,raw_page,retained_minutes,interval,observed_delta14)
from zenalgo_fast_source import TICKER_URL
from zenalgo_five_market_proof import futures_url

SYMBOL='SOL_USDT'
BASE=1798782000 # minute aligned
DURL='https://api.mexc.com/api/v1/contract/deals/'+SYMBOL+'?limit=1000'


def inputs(cycle, rest_range=None, *, count=2):
    # Scan observed 30.5 seconds beyond nominal minute; actual provider quote
    # falls within that very minute. Every closed minute has a distinct opaque
    # ID beyond the JS safe numeric range and exact volume.
    end=BASE+cycle*120
    scan=end+30
    cut=scan*1000+900
    bars=[Bar(t,1,1,1,1,count) for t in range(end-18*60,end,60)]
    h=[dict(at=b.t+60,ohlcv=[1,1,1,1,count],valid=count>=10,
             trades=count,buy=count-1,sell=1,delta=count-2 if count>=10 else None,
             via='REST',reason=None if count>=10 else 'LOW_COUNT',known_ms=cut,
             flow_received_ms=cut-100) for b in bars]
    raw=[]
    for b in bars:
        for j in range(count):
            i=10000000000000000000+b.t*100+j
            raw.append(dict(i=str(i),t=(b.t+5+2*j)*1000,T=1 if j<count-1 else 2,p=1,v=1))
    if rest_range: raw=[x for x in raw if rest_range[0]*1000<=x['t']<rest_range[1]*1000]
    exchange=scan*1000+500
    received=exchange+10
    q=dict(asof=exchange/1000,received=(received+50)/1000,price=100+cycle,oi=1000+cycle,bid=99,ask=101,contract=1)
    ticker=[dict(symbol=SYMBOL,timestamp=exchange,lastPrice=q['price'],holdVol=q['oi'],bid1=99,ask1=101)]
    m1={k:[] for k in ('time','open','high','low','close','vol')}
    for b in bars:
        for k,v in zip(m1,(b.t,b.o,b.h,b.l,b.c,b.v)):m1[k].append(v)
    url=futures_url(SYMBOL,end)
    feed=SimpleNamespace(now=scan,cache={DURL:raw,TICKER_URL:ticker,url:m1},receipts_ms={
        DURL:cut-100,TICKER_URL:received,url:cut-50})
    return bars,h,q,feed,cut


def step(state,i,rest_range=None,count=2):
    b,h,q,f,cut=inputs(i,rest_range,count=count)
    suite={}
    with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,suite,b,h,q,f,cut)
    return suite[OUTPUT]


class Receipts(unittest.TestCase):
    def test_actual_previous_pair_from_two_disjoint_complete_pages(self):
        state={}
        # q0 at BASE+30.5, q1 at BASE+150.5; boundaries [BASE, +60, +120].
        self.assertEqual(step(state,0)['reason'],'NEED_TWO_PRIOR_QUOTES')
        step(state,1,(BASE,BASE+120))
        receipt=step(state,2,(BASE+120,BASE+240))
        self.assertEqual(receipt['status'],'EXACT_OBSERVED_INTERVAL')
        self.assertEqual(receipt['count_class'],'THIN_OR_BALANCED_RESEARCH_ONLY')
        self.assertEqual((receipt['matched_m1'],receipt['trades'],receipt['delta']),(3,4,0))
        # Source receive is original cache response, not native quote call clock.
        self.assertEqual(receipt['start']['received_ms'],BASE*1000+30510)
        self.assertEqual(receipt['authority'],'RESEARCH_ONLY_NO_TRADING_VOTE')
        self.assertEqual(receipt['oi_clock'],'TICKER_PAYLOAD_TIMESTAMP_ONLY')
        self.assertLessEqual(receipt['source_known_ms'],receipt['known_ms'])
        self.assertEqual(receipt['observed_delta14']['status'],'EXACT_OBSERVED_DELTA14')

    def test_thin_native_threshold_unchanged_and_raw_14(self):
        state={}
        r=step(state,0)
        self.assertEqual(r['observed_delta14']['native_strict_minutes'],0)
        self.assertEqual(r['observed_delta14']['trades'],28)
        self.assertEqual(r['observed_delta14']['delta'],0)
        self.assertEqual(step({},0,count=10)['observed_delta14']['native_strict_minutes'],14)

    def test_never_union_partial_pages(self):
        state={};step(state,0)
        b,h,q,f,cut=inputs(1)
        f.cache[DURL]=[x for x in f.cache[DURL] if int(x['i'])%100==0] # one of two per minute
        suite={}
        with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,suite,b,h,q,f,cut)
        b,h,q,f,cut=inputs(2)
        f.cache[DURL]=[x for x in f.cache[DURL] if int(x['i'])%100==1] # complementary
        with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,suite,b,h,q,f,cut)
        self.assertEqual(suite[OUTPUT]['reason'],'RAW_MINUTE_UNPROVEN')

    def test_newer_conflicting_or_malformed_print_poison(self):
        for variant in ('changed','new_id','cross_minute','malformed'):
            with self.subTest(variant=variant):
                state={};step(state,0);step(state,1)
                b,h,q,f,cut=inputs(2)
                x=next(x for x in f.cache[DURL] if BASE*1000<=x['t']<(BASE+60)*1000)
                if variant=='changed':x['T']=3-x['T']
                if variant=='new_id':x['i']+='new'
                if variant=='cross_minute':x['t']+=60*1000
                if variant=='malformed':x['p']='nan'
                suite={}
                with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,suite,b,h,q,f,cut)
                self.assertEqual(suite[OUTPUT]['reason'],'CONFLICT_ID')
                self.assertEqual(state[KEY][SYMBOL]['minutes'][str(BASE)]['status'],'CONFLICT')
                # Cannot heal a conflict by an apparently valid later page.
                step(state,3)
                self.assertEqual(state[KEY][SYMBOL]['minutes'][str(BASE)]['status'],'CONFLICT')

    def test_conflicting_id_outside_retention_invalidates_wanted(self):
        t=BASE*1000+5000
        row=dict(i='opaque',t=t,T=1,p=1,v=1)
        outside=dict(row,t=t-20*60000)
        for other in (outside,dict(outside,p='nan'),dict(outside,v=2)):
            page,conflicts,_=raw_page([other,row],t+60000,t+60000,{BASE},1)
            self.assertIn(BASE,conflicts)

    def test_later_page_id_outside_window_poison_retained_exact(self):
        for malformed in (False,True):
            state={};step(state,0);step(state,1)
            old=state[KEY][SYMBOL]['minutes'][str(BASE)]['prints'][0]
            b,h,q,f,cut=inputs(2,rest_range=(BASE+120,BASE+240))
            f.cache[DURL].append(dict(i=old[0],t=(b[0].t-60)*1000+5000,
                                     T=old[2],p='nan' if malformed else old[4],v=old[3]))
            suite={}
            with patch.dict(os.environ,{FLAG:'1'},clear=True):
                attach(state,SYMBOL,suite,b,h,q,f,cut)
            self.assertEqual(suite[OUTPUT]['reason'],'CONFLICT_ID')
            self.assertEqual(state[KEY][SYMBOL]['minutes'][str(BASE)]['status'],'CONFLICT')

    def test_skipped_ordinary_cycles_cannot_reuse_pregap_pair(self):
        state={};step(state,0);step(state,1)
        self.assertEqual(step(state,4)['reason'],'SCAN_GAP')
        self.assertEqual(step(state,5)['reason'],'NEED_TWO_PRIOR_QUOTES')
        self.assertEqual(step(state,6)['status'],'EXACT_OBSERVED_INTERVAL')

    def test_quote_identity_rebind_and_corruption(self):
        for field,value in [('symbol','LTC_USDT'),('scan',BASE-60),('oi',9999)]:
            state={};step(state,0);step(state,1)
            state[KEY][SYMBOL]['quotes'][0]['proof'][field]=value
            self.assertEqual(step(state,2)['reason'],'QUOTE_RECEIPT_CHANGED')
        state={KEY:{SYMBOL:{'quotes':'invalid','minutes':{}}}}
        self.assertEqual(step(state,0)['reason'],'CORRUPT_HISTORY_RESET')
        self.assertEqual(state[KEY][SYMBOL],{'quotes':[],'minutes':{}})

    def test_original_clock_not_restamped_and_forged_cache_rejected(self):
        b,h,q,f,cut=inputs(0)
        original=quote_proof(f,SYMBOL,q,cut)
        q['received']+=.1
        self.assertEqual(quote_proof(f,SYMBOL,q,cut),original)
        for variant in ('future','qprice','duplicates','future_native','bool','quote_timestamp'):
            b,h,q,f,cut=inputs(0)
            if variant=='future':f.receipts_ms[TICKER_URL]=cut+1
            if variant=='qprice':q['price']+=1
            if variant=='duplicates':f.cache[TICKER_URL]*=2
            if variant=='future_native':q['received']=cut/1000+1
            if variant=='bool':f.cache[TICKER_URL][0]['holdVol']=True
            if variant=='quote_timestamp':q['asof']+=.0001
            self.assertIsNone(quote_proof(f,SYMBOL,q,cut),variant)

    def test_no_price_or_clocks_backfilled_and_no_cherrypicking(self):
        state={};step(state,0)
        b,h,q,f,cut=inputs(1);del f.receipts_ms[TICKER_URL]
        with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,{},b,h,q,f,cut)
        self.assertEqual(step(state,2)['reason'],'QUOTE_PROOF_MISSING')
        self.assertEqual(step(state,3)['reason'],'QUOTE_PROOF_MISSING')

    def test_future_or_missing_m1_cache_cannot_create_witness(self):
        for variant in ('missing','future','volume','trade_before_close','native_future'):
            b,h,q,f,cut=inputs(0)
            end=b[-1].t+60
            if variant=='missing':del f.receipts_ms[futures_url(SYMBOL,end)]
            if variant=='future':f.receipts_ms[futures_url(SYMBOL,end)]=cut+1
            if variant=='volume':f.cache[futures_url(SYMBOL,end)]['vol'][-1]+=1
            if variant=='trade_before_close':f.receipts_ms[DURL]=end*1000-1
            if variant=='native_future':h[-1]['known_ms']=cut+1
            suite={}; state={}
            with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,suite,b,h,q,f,cut)
            self.assertEqual(suite[OUTPUT]['observed_delta14']['status'],'UNKNOWN')

    def test_opaque_id_boundary_tie_and_digest_tamper(self):
        b,h,q,f,cut=inputs(0)
        state={};step(state,0);step(state,1)
        state[KEY][SYMBOL]['quotes'][0]['proof']['price']+=99
        self.assertEqual(step(state,2)['reason'],'QUOTE_RECEIPT_CHANGED')
        state={};step(state,0)
        b,h,q,f,cut=inputs(1)
        exact_time=BASE*1000+30500
        x=next(x for x in f.cache[DURL] if BASE*1000<=x['t']<(BASE+60)*1000)
        x['t']=exact_time
        suite={}
        with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,suite,b,h,q,f,cut)
        b,h,q,f,cut=inputs(2,rest_range=(BASE+120,BASE+240))
        with patch.dict(os.environ,{FLAG:'1'},clear=True):attach(state,SYMBOL,suite,b,h,q,f,cut)
        self.assertEqual(suite[OUTPUT]['reason'],'BOUNDARY_TIE')
        ids=[x[0] for x in state[KEY][SYMBOL]['minutes'][str(BASE)]['prints']]
        self.assertTrue(all(int(x)>2**53 for x in ids))

    def test_size_cap_not_partial_promoted_and_off_noop(self):
        b,h,q,f,cut=inputs(0,count=55)
        self.assertLessEqual(len(f.cache[DURL]),1000)
        state={};suite={}
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(attach(state,SYMBOL,suite,b,h,q,f,cut))
        self.assertEqual((state,suite),({},{}))
        with patch.dict(os.environ,{FLAG:'1'},clear=True):
            attach(state,SYMBOL,suite,b,h,q,f,cut)
        minutes=state[KEY][SYMBOL]['minutes']
        self.assertLessEqual(len(json.dumps(minutes,separators=(',', ':')).encode()),MAX_SYMBOL_BYTES)
        self.assertTrue(any(r.get('status')=='CAP' for r in minutes.values()))
        self.assertEqual(suite[OUTPUT]['observed_delta14']['status'],'UNKNOWN')

    def test_native_fixture_on_off_same_calls_rows_finance(self):
        from zenalgo import cycle,fresh
        from zenalgo_fixture import Fixture
        a=fresh(); b=deepcopy(a)
        fa,fb=Fixture(),Fixture()
        with patch.dict(os.environ,{},clear=True):cycle(a,fa)
        with patch.dict(os.environ,{FLAG:'1'},clear=True):cycle(b,fb)
        self.assertEqual(fa.calls,fb.calls)
        self.assertEqual(a['positions'],b['positions']);self.assertEqual(a['closed'],b['closed']);self.assertEqual(a['stats'],b['stats']);self.assertEqual(a['used'],b['used'])
        b.pop(KEY,None)
        for d in b['rows'].values():d.get('suite',{}).pop(OUTPUT,None)
        self.assertEqual(a['rows'],b['rows'])
        self.assertEqual(a['measurements'],b['measurements'])


if __name__=='__main__':unittest.main()
