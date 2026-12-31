"""CORE10.1 delayed OI co-timestamp receipt + same-minute spot revalidation."""
import copy
import math
import os
import unittest
from unittest.mock import patch

from zenalgo import cycle,fresh
from zenalgo_delta import Bar
from zenalgo_fixture import Fixture
from zenalgo_market_receipts import exact_oi_interval,verified_spot


OI_FLAG='MOON_EXACT_OI_ALIGNMENT_DIAGNOSTICS'
SPOT_FLAG='MOON_SPOT_REVALIDATION_ENABLED'


def inputs():
    bars=[Bar(t,1,1,1,1,10) for t in (60,120,180)]
    history=[dict(at=60,exchange_time=90.5,received=91.001,quote_time=99,oi=100,ticker_price=100)]
    raw=[]
    for j,b in enumerate(bars):
        buys=2 if j==1 else 8
        history.append(dict(at=b.t+60,ohlcv=[1,1,1,1,10],valid=True,
                            trades=10,buy=buys,sell=10-buys,delta=2*buys-10,
                            via='REST',reason=None,known_ms=(b.t+60)*1000+1))
        for i in range(10):
            raw.append(dict(i=f'{j}/{i}',t=(b.t+5+5*i)*1000,T=1 if i<buys else 2,v=1,p=1))
    history[2].update(exchange_time=215.5,received=216.01,quote_time=219,oi=110,ticker_price=102)
    history[3].update(exchange_time=245,received=246,quote_time=249,oi=111,ticker_price=103)
    return history,bars,raw


class Alignment(unittest.TestCase):
    def run_proof(self,history,bars,raw,rest=241000,cut=250000):
        return exact_oi_interval(history,bars,raw,1,rest,cut)

    def test_exact_interval_and_off_grid_quote(self):
        h,b,r=inputs()
        original=copy.deepcopy((h,b,r))
        v=self.run_proof(h,b,r)
        self.assertEqual(v['status'],'EXACT_HISTORICAL_INTERVAL')
        self.assertEqual((v['start']['exchange_ms'],v['end']['exchange_ms']),(90500,215500))
        self.assertEqual((v['matched_m1'],v['trades'],v['buy'],v['sell'],v['delta']),(3,21,11,10,1))
        self.assertEqual(v['tag'],'LONG_ENTER')
        self.assertEqual(v['authority'],'HISTORICAL_DIAGNOSTIC_ONLY')
        self.assertEqual((h,b,r),original)
        # Full nominal start/stop minute volume would instead give zero.
        self.assertEqual(sum(x['delta'] for x in h[1:3]),0)
        self.assertEqual(self.run_proof(h,b,r+[r[0]])['delta'],1)

    def test_non_exact_boundary_and_source_conflict(self):
        for action,reason in (
            ('before_closed','BOUNDARY_NOT_CLOSED_WHEN_RECEIVED'),
            ('partial','REST_NOT_EXACT_STRICT'),('side_disagreement','REST_NOT_EXACT_STRICT'),
            ('cross_minute_id','CONFLICT_ID'),('same_id_conflict','CONFLICT_ID'),
            ('boundary_tie','BOUNDARY_TIE'),('native_conflict','MINUTE_NOT_STRICT'),
            ('low_count','MINUTE_NOT_STRICT'),('malformed_print','MALFORMED_REST_PRINT'),
            ('future_minute_clock','MINUTE_CLOCK_UNKNOWN')):
            with self.subTest(action=action):
                h,b,r=inputs();rest=241000
                if action=='before_closed':rest=239999
                if action=='partial':r.pop(0)
                if action=='side_disagreement':r[0]['T']=2
                if action=='cross_minute_id':r[10]['i']=r[0]['i']
                if action=='same_id_conflict':r.append(dict(r[0],T=2))
                if action=='boundary_tie':h[0]['exchange_time']=90
                if action=='native_conflict':h[1]['disputed']=True
                if action=='low_count':h[1].update(valid=False,reason='LOW_COUNT',trades=9,delta=None)
                if action=='malformed_print':r[0]['p']='nan'
                if action=='future_minute_clock':h[1]['known_ms']=250001
                v=self.run_proof(h,b,r,rest)
                self.assertEqual(v['reason'],reason);self.assertIsNone(v['delta'])

    def test_unknown_adjacent_quote_clock_not_bypassed(self):
        for change in (dict(exchange_time=None),dict(received=215),dict(ticker_price=None),
                       dict(exchange_time=215.500123),dict(oi=True)):
            with self.subTest(change=change):
                h,b,r=inputs()
                h[2].update(change)
                self.assertEqual(self.run_proof(h,b,r)['reason'],'QUOTE_PROOF_MISSING')
        h,b,r=inputs()
        self.assertEqual(self.run_proof(h,b,r,rest=250001)['reason'],'UNKNOWN_RECEIPT_CLOCK')
        self.assertEqual(self.run_proof([h[2],h[0],h[1],h[3]],b,r)['reason'],'QUOTE_ORDER')
        self.assertEqual(self.run_proof([h[0],h[0],*h[1:]],b,r)['reason'],'QUOTE_ORDER')
        h,b,r=inputs()
        h[2]['exchange_time']=239.999;h[2]['received']=240.001
        self.assertEqual(self.run_proof(h,b,r,rest=239999)['reason'],'BOUNDARY_NOT_CLOSED_WHEN_RECEIVED')

    def test_native_strict_counts_not_downgraded(self):
        h,b,r=inputs()
        # Even if each full minute is strict, selected part may contain <10.
        h[2].update(exchange_time=100.5,received=101.001)
        self.assertEqual(self.run_proof(h,b,r)['reason'],'INTERVAL_LOW_COUNT')


class Spot(unittest.TestCase):
    def test_spot_receipt_bad_source_or_clock(self):
        cash=Bar(60,1,1,1,1,10)
        spot=dict(src='spot',at=60,buy=7,sell=3,n=10,lastReceived=119999)
        v=verified_spot(spot,cash,60,140000)
        self.assertEqual((v['spot_delta'],v['spot_coverage']),(4,1))
        for changed in (dict(conflict=True),dict(n=9),dict(n=True),dict(buy=-1),
                        dict(buy=10**1000),dict(lastReceived=140001),dict(lastReceived=None),
                        dict(sell=1),dict(src='perp'),dict(at=120)):
            with self.subTest(changed=str(changed)[:60]):
                self.assertIsNone(verified_spot(dict(spot,**changed),cash,60,140000))

    def test_actual_enrich_same_minute_stale_alias_off_vs_on(self):
        now=1798462805
        with patch.dict(os.environ,{OI_FLAG:'0',SPOT_FLAG:'0'}):
            state=cycle(fresh(),Fixture(now))
            k='SOL_USDT';end=state['rows'][k]['trigger_bar']+60
            current=next(r for r in state['measurements'][k] if r['at']==end)
            current.update(spot_ratio_actual=.4,spot_delta=4,
                           spot_receipt={'source':'WS_SPOT'},spot_buy=7,spot_sell=3)
            state['watch']={'tape':[dict(k=k,src='spot',at=end-60,buy=7,sell=3,n=10,
                                           conflict=True,lastReceived=end*1000-1)]}
            red=cycle(copy.deepcopy(state),Fixture(now+1))
        with patch.dict(os.environ,{OI_FLAG:'1',SPOT_FLAG:'1'}):
            green=cycle(copy.deepcopy(state),Fixture(now+1))
        self.assertEqual(red['rows'][k]['suite']['tape']['spot_delta'],4)
        self.assertNotIn('spot_receipt',red['rows'][k]['suite']['tape'])
        self.assertNotIn('spot_buy',red['rows'][k]['suite']['tape'])
        self.assertNotIn('spot_delta',green['rows'][k]['suite']['tape'])
        self.assertNotIn('spot_ratio_actual',green['rows'][k]['suite']['tape'])
        for f in ('positions','closed','used','stats'):
            self.assertEqual(red[f],green[f])
        for symbol in red['rows']:
            old,new=red['rows'][symbol],green['rows'][symbol]
            for f in ('core','reason','status','side','sl','tp','oi'):
                self.assertEqual(old.get(f),new.get(f))
            self.assertEqual(old['suite']['windows'],new['suite']['windows'])
        self.assertEqual(red['health']['requests'],green['health']['requests'])
        self.assertIn('oi_trade_alignment',green['rows'][k]['suite'])
        self.assertNotIn('oi_trade_alignment',red['rows'][k]['suite'])


if __name__=='__main__':unittest.main()
