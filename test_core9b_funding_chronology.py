import unittest, os, json
from unittest.mock import patch
from copy import deepcopy
from zenalgo import advance
from zenalgo_delta import Bar
from zenalgo_engine import size

Q=dict(price=100,ask=100.01,bid=99.99,fee=.0004,tick=.001,contract=.1,step=1,min_qty=1,max_qty=100000,max_lev=10)

class FundingFeed:
    # A scheduled settlement at 01:00:00 with an in-flight 00:59:58 scan.
    now=3721
    def settlements(self,k,since):
        return [(3600,.001)] if since<3600<=self.now else []
    def bars(self,k,seconds,count):
        end=self.now//60*60
        return [Bar(t,100,100,100,100,1) for t in range(end-count*60,end,60)]

def position(side, opened):
    p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
    p.update(checked=3598,opened=opened)
    return p

class FundingChronology(unittest.TestCase):
    def test_settlement_before_actual_entry_not_charged(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=position(side,3603)
                f=FundingFeed()
                self.assertFalse(advance(p,'X',Q,f,None,False))
                self.assertEqual(p['funding'],0)
                self.assertEqual(p['funding_events'],[])
                self.assertEqual(p['checked'],f.now)

    def test_held_settlement_once_and_restart_cursor(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=position(side,3599)
                f=FundingFeed()
                self.assertFalse(advance(p,'X',Q,f,None,False))
                expected=side*p['qty']*100*.001
                self.assertAlmostEqual(p['funding'],expected)
                self.assertEqual(len(p['funding_events']),1)
                self.assertEqual(p['funding_events'][0]['at'],3600)
                self.assertAlmostEqual(p['funding_events'][0]['cost'],expected)
                previous=deepcopy(p)
                # Reload persisted position into the next cycle.
                restored=deepcopy(previous)
                f=FundingFeed()
                f.now=3781
                self.assertFalse(advance(restored,'X',Q,f,None,False))
                self.assertEqual(restored['checked'],f.now)
                self.assertEqual(restored['funding'],previous['funding'])
                self.assertEqual(restored['funding_events'],previous['funding_events'])


    def test_late_settlement_after_cursor_charged_once(self):
        class Delayed(FundingFeed):
            now=3602
            def settlements(self,k,since):
                return [(3600,.001)] if since<3600 and self.now>=3721 else []
            def bars(self,k,seconds,count):
                return [Bar(b.t,101,101,101,101,1) if b.t==3600 else b
                        for b in super().bars(k,seconds,count)]
        # Default ON, including the empty workflow-variable interpolation.
        with patch.dict(os.environ,{},clear=True):
            for side in (1,-1):
                with self.subTest(side=side):
                    f=Delayed()
                    p=position(side,3599)
                    self.assertFalse(advance(p,'X',Q,f,None,False))
                    self.assertEqual(p['checked'],3602)
                    p=json.loads(json.dumps(p))
                    f.now=3721
                    self.assertFalse(advance(p,'X',Q,f,None,False))
                    self.assertEqual(len(p['funding_events']),1)
                    event=p['funding_events'][0]
                    self.assertEqual(event['at'],3600)
                    self.assertTrue(event['late'])
                    self.assertAlmostEqual(event['cost'],side*p['qty']*101*.001)
                    p=json.loads(json.dumps(p))
                    f.now=3781
                    self.assertFalse(advance(p,'X',Q,f,None,False))
                    self.assertEqual(p['funding_events'],[event])

    def test_late_settlement_before_opened_ignored(self):
        class Delayed(FundingFeed):
            def settlements(self,k,since):
                # Defensive parser should reject out-of-hold rows even if
                # a custom or malformed source ignores its cutoff.
                return [(3600,.001)]
        with patch.dict(os.environ,{},clear=True):
            p=position(1,3603)
            p['checked']=3662
            self.assertFalse(advance(p,'X',Q,Delayed(),None,False))
            self.assertEqual(p['funding_events'],[])
            self.assertEqual(p['funding'],0)

if __name__=='__main__':unittest.main()
