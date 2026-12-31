"""CORE10 immutable economic proof vs subsequent source corroboration."""
import copy
import math
import os
import unittest
from unittest.mock import patch

from zenalgo_data import update_history
from zenalgo_delta import Bar
from zenalgo_evidence import window
from zenalgo_flow_clock import economic_proof, retain
from zenalgo import cycle, fresh
from zenalgo_fixture import Fixture


FLAG = 'MOON_CAUSAL_ECONOMICS_DIAGNOSTICS'


def minute(side=1, btc=60):
    return [dict(i=i+1,t=(btc-60)*1000+i+1,T=1 if (i<8)==(side>0) else 2,v=10,p=1)
            for i in range(10)]


def frozen(side=1):
    h={}
    b=Bar(0,1,1,1,1,100)
    update_history(h,[b],minute(side),[],'X',1,62,rest_ms=62000)
    return h,b


class MarketClock(unittest.TestCase):
    def test_source_upgrade_does_not_backdate_strict_source(self):
        for side in (1,-1):
            with self.subTest(side=side),patch.dict(os.environ,{FLAG:'1'}):
                h,b=frozen(side)
                original=copy.deepcopy(h[60])
                rolling={('X',0):dict(k='X',at=0,buy=80 if side>0 else 20,
                                       sell=20 if side>0 else 80,n=10,lastReceived=59000)}
                update_history(h,[b],[],[],'X',1,182,rolling=rolling,observed_ms=182000)
                r=h[60]
                self.assertEqual((r['via'],r['stream'],r['known_ms']),('WS','continuous',182000))
                self.assertEqual(r['economic_receipt']['via'],'REST')
                self.assertEqual(r['economic_receipt']['known_ms'],original['known_ms'])
                self.assertEqual(window(h.values(),60,1,cutoff_ms=62000)['reason'],'NOT_YET_KNOWN')
                self.assertEqual(window(h.values(),60,1,cutoff_ms=62000,economics=True)['delta'],side*60)
                self.assertEqual(window(h.values(),60,1,cutoff_ms=61999,economics=True)['reason'],'NOT_YET_KNOWN')

    def test_ulp_equivalence_and_substantive_change(self):
        with patch.dict(os.environ,{FLAG:'1'}):
            h,_=frozen()
            a=h[60]
            newer=dict(a,known_ms=182000,via='WS',stream='continuous',
                       buy=math.nextafter(a['buy'],math.inf),flow_received_ms=59000)
            newer['delta']=newer['buy']-newer['sell']
            self.assertEqual(retain(a,newer)['known_ms'],62000)
            # Exact native SOL 1798745340 (REST→continuous). One operand ULP
            # produces eight delta ULPs via cancellation, no quantity change.
            common=dict(at=1798745340,ohlcv=[59.33,59.34,59.31,59.33,450.6],
                        trades=12,valid=True,reason=None)
            x=dict(common,buy=236.50000000000003,sell=214.10000000000002,
                   delta=22.400000000000006,via='REST',known_ms=1798745441966)
            y=dict(common,buy=236.5,sell=214.10000000000002,delta=22.399999999999977,
                   via='WS',stream='continuous',known_ms=1798745681798)
            self.assertEqual(retain(x,y)['known_ms'],x['known_ms'])
            # A material delta change cannot hide in the rounding bound.
            self.assertEqual(retain(x,dict(y,delta=y['delta']+1e-10))['known_ms'],y['known_ms'])
            for changes in (dict(buy=79,sell=21,delta=58),
                            dict(ohlcv=[1,2,1,1,100]),
                            dict(trades=11)):
                with self.subTest(changes=changes):
                    revised=dict(newer,**changes)
                    self.assertEqual(retain(a,revised)['known_ms'],182000)
            self.assertIsNone(retain(a,dict(newer,disputed=True)))
            self.assertIsNone(retain(a,dict(newer,reason='SOURCE_DISAGREEMENT',valid=False,delta=None)))

    def test_anchor_prevents_cumulative_rounding_drift(self):
        with patch.dict(os.environ,{FLAG:'1'}):
            h,_=frozen(); a=h[60]
            def step(v,n):
                for _ in range(n):v=math.nextafter(v,math.inf)
                return v
            def row(buy,known):
                return dict(a,buy=buy,delta=buy-a['sell'],known_ms=known)
            b=row(step(a['buy'],4),182000)
            b['economic_receipt']=retain(a,b)
            self.assertEqual(b['economic_receipt']['known_ms'],62000)
            c=row(step(b['buy'],4),302000)
            c['economic_receipt']=retain(b,c)
            self.assertEqual(c['economic_receipt']['known_ms'],302000)

    def test_low_count_does_not_upgrade_eligibility(self):
        b=Bar(0,1,1,1,1,6)
        raw=[dict(i=i+1,t=i+1,v=1,p=1,T=1) for i in range(6)]
        with patch.dict(os.environ,{FLAG:'1'}):
            h={}
            update_history(h,[b],raw,[],'X',1,62,rest_ms=62000)
            self.assertFalse(h[60]['valid'])
            self.assertFalse(h[60]['economic_receipt']['strict'])
            self.assertEqual(window(h.values(),60,1,cutoff_ms=62000,economics=True)['reason'],'LOW_COUNT')
            rolling={('X',0):dict(k='X',at=0,n=12,buy=6,sell=0,lastReceived=59000)}
            update_history(h,[b],[],[],'X',1,182,rolling=rolling)
            self.assertTrue(h[60]['valid'])
            self.assertTrue(h[60]['economic_receipt']['strict'])
            self.assertEqual(h[60]['economic_receipt']['known_ms'],182000)
            self.assertEqual(window(h.values(),60,1,cutoff_ms=62000,economics=True)['reason'],'NOT_YET_KNOWN')

    def test_conflict_quarantines_old_exact_receipt(self):
        with patch.dict(os.environ,{FLAG:'1'}):
            h,b=frozen()
            rolling={('X',0):dict(k='X',at=0,buy=20,sell=80,n=10,lastReceived=59000)}
            update_history(h,[b],minute(),[],'X',1,182,rolling=rolling,rest_ms=182000)
            self.assertEqual(h[60]['reason'],'SOURCE_DISAGREEMENT')
            self.assertNotIn('economic_receipt',h[60])
            self.assertEqual(window(h.values(),60,1,cutoff_ms=190000,economics=True)['reason'],'SOURCE_DISAGREEMENT')

    def test_unknown_invalid_or_tampered_clock_fails_closed(self):
        with patch.dict(os.environ,{FLAG:'1'}):
            h,_=frozen(); r=h[60]
            for value in (None,0,-1,True,float('nan'),float('inf'),'62000'):
                self.assertEqual(window([dict(r,known_ms=value)],60,1,cutoff_ms=62000)['reason'],'UNKNOWN_AVAILABILITY')
            self.assertEqual(window([r],60,1,cutoff_ms=float('nan'))['reason'],'UNKNOWN_AVAILABILITY')
            self.assertEqual(window([r],60,1,economics=True)['reason'],'UNKNOWN_AVAILABILITY')
            stale=dict(r,known_ms=182000,buy=79,sell=21,delta=58)
            self.assertEqual(economic_proof(stale)['known_ms'],182000)
            self.assertEqual(window([stale],60,1,cutoff_ms=62000,economics=True)['reason'],'NOT_YET_KNOWN')
            no_clock=dict(r,known_ms=None)
            self.assertIsNone(economic_proof(no_clock))
            forged=dict(r,known_ms=182000,economic_receipt=dict(r['economic_receipt'],known_ms=60001))
            self.assertEqual(economic_proof(forged)['known_ms'],182000)
            for bad in ('bad',10**1000,float('nan'),True):
                corrupt=copy.deepcopy(forged);corrupt['economic_receipt']['anchor'][5]=bad
                self.assertEqual(economic_proof(corrupt)['known_ms'],182000)

    def test_off_keeps_native_cycle_and_windows_identical(self):
        with patch.dict(os.environ,{FLAG:'0'}):
            off=cycle(fresh(),Fixture())
            h,_=frozen();self.assertNotIn('economic_receipt',h[60])
        with patch.dict(os.environ,{FLAG:'1'}):
            on=cycle(fresh(),Fixture())
        for field in ('positions','closed','stats','used','limits','health'):
            # Local wall-clock timings may differ, but endpoint request count and
            # trading state must not.
            if field=='health':self.assertEqual(off[field]['requests'],on[field]['requests'])
            else:self.assertEqual(off[field],on[field])
        for k in on['rows']:
            a,b=off['rows'][k],on['rows'][k]
            for field in ('core','status','reason','system','side','sl','tp'):
                self.assertEqual(a.get(field),b.get(field))
            self.assertEqual(a['suite']['windows'],b['suite']['windows'])
            self.assertNotIn('economic_windows',a['suite'])
            self.assertEqual(set(b['suite']['economic_windows']),{'1','2','3','5','14'})


if __name__=='__main__':unittest.main()
