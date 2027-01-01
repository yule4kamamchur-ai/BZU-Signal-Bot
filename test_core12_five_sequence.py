"""CORE12 regressions: prospective decision-bound source observations only."""
from copy import deepcopy
import os
from statistics import mean,pstdev
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zenalgo_config as C
from zenalgo_delta import Bar
from zenalgo_five_market_proof import FLAG as MARKET,attach,spot_url,futures_url
from zenalgo_five_sequence import FLAG,METRIC,RECEIPT
from test_core111_five_market_proof import proof_inputs


def run(d,h,now,f,feed,flags=None):
    with patch.dict(os.environ,flags if flags is not None else {MARKET:'1',FLAG:'1'},clear=True):
        attach(dict(measurements={'SOL_USDT':h}),'SOL_USDT',d,f,feed,now)
    return d['suite']['modules']['Five Elements']['metrics']


def rows(n):
    base=1800000000
    out=[]
    for i in range(n):
        t=base+60*i;b,s=60+i,40
        # Match economic receipt from original closed observed M1.
        out.append(dict(at=t,valid=True,reason=None,via='REST',buy=b,sell=s,delta=b-s,
            trades=20,ohlcv=[100,101,99,100,b+s],volume=b+s,oi=1000+i,basis=.001+i*.00001,
            stable=1+i*.00001,flow_received_ms=t*1000+50,known_ms=t*1000+100,
            first_verified_ms=t*1000+100,first_observed_ms=t*1000+100,quote_time=t,
            exchange_time=t+.2,received=t+.5))
    return out


def decision_at(h):
    r=h[-1];prior=h[:-1];end=r['at'];now=end+2
    spot=100/(1+r['basis']);r['basis']=100/spot-1
    z={}
    for k in ('delta','volume','oi','basis','stable'):
        v=[x[k] for x in prior][-C.BASIS_WINDOW:]
        z[k]=(r[k]-mean(v))/pstdev(v) if len(v)>=C.MIN_BASIS_SAMPLES and pstdev(v)>0 else None
    ratio=r['volume']/mean(x['volume'] for x in prior[-C.SPIKE_LOOKBACK:])
    tape=dict(r,source='DEALS')
    d=dict(trigger_bar=end-60,engine=dict(flow=dict(volume=ratio,basis=r['basis']),stable=r['stable'],
       sides={str(s):dict(votes={k:s==1 for k in z}) for s in (-1,1)}),
       quote=dict(asof=r['exchange_time'],received=r['received'],oi=r['oi']),
       oi=dict(valid=True,oi=r['oi'],previous_oi=prior[-1]['oi']),
       suite=dict(tape=tape,modules={'Five Elements':{'metrics':{'z':z}}}))
    frame=dict(now=now,contract=1,m1=[Bar(x['at']-60,*x['ohlcv']) for x in h],
        spot={end-60:Bar(end-60,100,101,99,spot,100)},stable=r['stable'])
    raw={k:[] for k in ('time','open','high','low','close','vol')}
    for b in frame['m1'][-C.SPIKE_LOOKBACK-1:]:
        for k,v in zip(raw,[b.t,b.o,b.h,b.l,b.c,b.v]):raw[k].append(v)
    c=frame['spot'][end-60]
    cache={futures_url('SOL_USDT',end):raw,
           spot_url('SOL_USDT',end):[[c.t*1000,c.o,c.h,c.l,c.c,c.v]],
           spot_url('USDC_USDT',end):[[(end-60)*1000,*([r['stable']]*4),10]]}
    feed=SimpleNamespace(now=now,cache=cache,receipts_ms={k:end*1000+120+i*50 for i,k in enumerate(cache)})
    return run(d,h,now,frame,feed)


class FiveSequenceTests(unittest.TestCase):
    def test_duplicate_prior_reproduces_v6_false_full_distribution_and_v7_refuses(self):
        d,h,decision,f,feed=proof_inputs()
        p=h[-2];p['five_market_receipt']={'stable':dict(status='CLOCKED_USDC_USDT_PROXY_NOT_FIAT',
               actual_known_ms=p['at']*1000+200,nominal_close=p['at'],value=p['stable'],
               source=spot_url('USDC_USDT',p['at']),sha256='a'*64)}
        h[:]=[deepcopy(p) for _ in range(24)]+[h[-1]]
        v6=run(deepcopy(d),deepcopy(h),decision,f,feed,{MARKET:'1'})['research_v6_market_sources']
        self.assertEqual(v6['z_provenance']['stable']['clocked_n'],24)
        self.assertTrue(v6['z_provenance']['stable']['entire_native_distribution_clocked'])
        got=run(d,h,decision,f,feed)
        self.assertEqual(got[METRIC]['status'],'INVALID_HISTORY_ORDER')
        self.assertNotIn('five_market_receipt',h[-1]);self.assertNotIn(RECEIPT,h[-1])
        self.assertEqual(got['research_v6_market_sources']['status'],'INVALID_HISTORY_ORDER')

    def test_reordered_current_duplicate_and_malformed_fail_closed(self):
        for name in ['reorder','current duplicate','malformed']:
            d,h,decision,f,feed=proof_inputs()
            if name=='reorder':h[1],h[2]=h[2],h[1]
            if name=='current duplicate':h.append(deepcopy(h[-1]))
            if name=='malformed':h[0]['at']=True
            got=run(d,h,decision,f,feed)
            self.assertNotEqual(got[METRIC]['status'],'OBSERVED_NOT_ADMISSION')

    def test_market_and_clock_only_flag_dependencies_and_unchanged_payload(self):
        d,h,decision,f,feed=proof_inputs();before=deepcopy((d,h))
        self.assertNotIn(METRIC,run(d,h,decision,f,feed,{FLAG:'1'}));self.assertEqual((d,h),before)
        got=run(d,h,decision,f,feed)
        r=got.pop(METRIC);got.pop('research_v6_market_sources')
        self.assertEqual(r['bound_current_count'],5)
        self.assertEqual(r['recorded_full_native_z_count'],0)
        self.assertEqual(r['independent_five_sequence'],'UNKNOWN')
        self.assertEqual(r['independent_exact_oi_flow'],'UNKNOWN')
        self.assertEqual(r['raw_historical_source_authentication'],'UNKNOWN')
        h[-1].pop(RECEIPT);h[-1].pop('five_market_receipt')
        self.assertEqual((d,h),before)

    def test_prospective_full_native_distributions_not_independent_exact_five(self):
        h=rows(61)
        for i in range(30,len(h)):
            got=decision_at(h[:i+1]);self.assertEqual(got[METRIC]['bound_current_count'],5)
        r=got[METRIC];self.assertEqual(r['recorded_full_native_z_count'],5)
        self.assertTrue(all(p['decision_bound_n']==30 and p['matches_reported'] and
                            p['verified_native_z'] is not None for p in r['z_provenance'].values()))
        self.assertEqual(r['independent_five_sequence'],'UNKNOWN')
        self.assertEqual(r['independent_exact_oi_flow'],'UNKNOWN')
        # A prior source digest may be syntactically plausible but if it has
        # changed since capture the recorded decision binding no longer verifies.
        h[-2]['five_market_receipt']['stable']['sha256']='b'*64
        got=decision_at(h)[METRIC];p=got['z_provenance']['stable']
        self.assertEqual(p['decision_bound_n'],29)
        self.assertIsNone(p['verified_native_z']);self.assertEqual(got['recorded_full_native_z_count'],4)

    def test_original_decision_late_correction_no_backfill(self):
        h=rows(61)
        for i in range(30,len(h)):decision_at(h[:i+1])
        prior=h[-2];prior['five_market_receipt']['stable']['actual_known_ms']=h[-1]['at']*1000
        # Provider known by *current* decision but after the previous decision;
        # a later observed receipt must not rewrite the old factor proof.
        got=decision_at(h)[METRIC]
        self.assertEqual(got['z_provenance']['stable']['decision_bound_n'],29)
        prior['five_market_receipt']['stable']['actual_known_ms']=prior['at']*1000+220
        prior['delta']+=1;prior['buy']+=1;prior['sell']-=1
        got=decision_at(h)[METRIC]
        self.assertLess(got['z_provenance']['delta']['decision_bound_n'],30)
        self.assertIsNone(got['z_provenance']['delta']['verified_native_z'])

    def test_future_valid_rows_do_not_change_eligible_prefix(self):
        d,h,decision,f,feed=proof_inputs()
        a=deepcopy(run(deepcopy(d),deepcopy(h),decision,f,feed)[METRIC])
        future=dict(h[-1],at=h[-1]['at']+60)
        b=run(d,h+[future,deepcopy(future),dict(future,at=future['at']+1)],decision,f,feed)[METRIC]
        self.assertEqual(a,b)

    def test_strict_window_binds_earlier_minute_and_latest_known_clock(self):
        d,h,decision,f,feed=proof_inputs()
        # Earlier M1 completed source proof after current minute proof but
        # before decision. The 14-minute source claim cannot use earlier clock.
        late=h[-5];late['known_ms']=late['first_verified_ms']=int(decision*1000)-1
        got=run(d,h,decision,f,feed)[METRIC]
        self.assertEqual(got['bound_current_count'],5)
        self.assertEqual(h[-1][RECEIPT]['fields']['delta']['known_ms'],int(decision*1000)-1)
        # A later dispute of an earlier constituent invalidates the frozen
        # strict-window fingerprint, not just the final minute's own receipt.
        from zenalgo_five_sequence import _verified
        late['disputed']=True
        self.assertIsNone(_verified('SOL_USDT',h[-1],'delta',h[:-1],int(decision*1000)))

    def test_stale_sources_unknown_and_no_current_backfill(self):
        d,h,decision,f,feed=proof_inputs()
        got=run(d,h,decision,f,feed)[METRIC];self.assertEqual(got['bound_current_count'],5)
        feed.receipts_ms={}
        got=run(d,h,decision,f,feed)[METRIC]
        self.assertEqual(got['bound_current_count'],2)
        self.assertEqual(set(h[-1][RECEIPT]['fields']),{'delta','oi'})
        self.assertNotIn('five_market_receipt',h[-1])

    def test_actual_fixture_ordinary_cycle_zero_additional_calls_off_parity(self):
        from zenalgo import fresh,cycle
        from zenalgo_fixture import Fixture
        from urllib.parse import urlencode
        class ReceiptFixture(Fixture):
            def get(self,path,**params):
                data=super().get(path,**params)
                url='https://api.mexc.com/api/'+('v3/' if path=='klines' else 'v1/contract/')+path
                if params:url+='?'+urlencode(params)
                self.receipts_ms[url]=self.now*1000
                return data
        a,b=fresh(),fresh();fa,fb=ReceiptFixture(),ReceiptFixture()
        with patch.dict(os.environ,{},clear=True):a=cycle(a,fa)
        with patch.dict(os.environ,{MARKET:'1',FLAG:'1'},clear=True):b=cycle(b,fb)
        self.assertEqual(fa.calls,fb.calls);self.assertEqual(a['positions'],b['positions']);self.assertEqual(a['closed'],b['closed'])
        bound=0
        for k,d in b['rows'].items():
            if 'suite' not in d:continue
            metrics=d['suite']['modules']['Five Elements']['metrics']
            v7=metrics.pop(METRIC);metrics.pop('research_v6_market_sources')
            bound+=v7.get('bound_current_count',0)
            for r in b['measurements'][k]:r.pop(RECEIPT,None);r.pop('five_market_receipt',None)
        self.assertGreater(bound,0)
        self.assertEqual(a['rows'],b['rows']);self.assertEqual(a['measurements'],b['measurements'])

if __name__=='__main__':unittest.main()
