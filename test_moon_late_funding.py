"""Delayed funding is accounting only; native lifecycle remains authoritative."""
import json
import os
import unittest
from unittest.mock import patch
from zenalgo import advance
from zenalgo_delta import Bar
from zenalgo_engine import size
from zenalgo_fast import apply
from zenalgo_market import Market
from test_core9b_funding_chronology import Q

FLAG = 'MOON_LATE_FUNDING_RECONCILIATION_ENABLED'


class Feed:
    def __init__(self, now, rows=(), missing=False):
        self.now, self.rows, self.missing = now, rows, missing
        self.since_calls = []
        self.bar_calls = []

    def settlements(self, k, since):
        self.since_calls.append(since)
        return [(at, rate) for at, rate in self.rows if since < at <= self.now]

    def bars(self, k, seconds, count):
        self.bar_calls.append(count)
        end = self.now//60*60
        result=[]
        for t in range(end-count*60,end,60):
            if t == 3600 and self.missing:
                continue
            px = 101 if t == 3600 else 99.5
            result.append(Bar(t,px,px,px,px,1))
        return result


def position(side=1, opened=3599, checked=3599):
    p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
    p.update(opened=opened,checked=checked)
    return p


class LateFunding(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{FLAG:'1'})
        env.start()
        self.addCleanup(env.stop)

    def test_late_settlement_after_cursor_charged_once(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=position(side)
                self.assertFalse(advance(p,'X',Q,Feed(3602),None,False))
                self.assertEqual(p['checked'],3602)
                # Restart round trip and capture the same event twice in page.
                p=json.loads(json.dumps(p))
                f=Feed(3721,[(3600,.001),(3600,.001)])
                self.assertFalse(advance(p,'X',Q,f,None,False))
                self.assertLess(f.since_calls[0],3600)
                self.assertEqual(len(p['funding_events']),1)
                event=p['funding_events'][0]
                self.assertEqual(event['at'],3600)
                self.assertTrue(event['late'])
                self.assertAlmostEqual(event['cost'],side*p['qty']*101*.001)
                self.assertAlmostEqual(p['funding'],event['cost'])
                p=json.loads(json.dumps(p))
                self.assertFalse(advance(p,'X',Q,Feed(3781,[(3600,.001)]),None,False))
                self.assertEqual(p['funding_events'],[event])

    def test_late_settlement_before_opened_ignored(self):
        p=position(opened=3603,checked=3603)
        self.assertFalse(advance(p,'X',Q,Feed(3721,[(3600,.001)]),None,False))
        self.assertEqual(p['funding_events'],[])
        self.assertEqual(p['funding'],0)

    def test_late_missing_minute_no_current_price_retry(self):
        p=position(checked=3662)
        f=Feed(3781,[(3600,.001)],missing=True)
        self.assertFalse(advance(p,'X',Q,f,None,False))
        self.assertEqual(p['funding'],0)
        self.assertEqual(p['funding_events'],[])
        self.assertEqual(p['funding_recovery']['pending'][0]['at'],3600)
        self.assertEqual(p['funding_recovery']['pending'][0]['reason'],'PRICE_UNKNOWN')
        self.assertEqual(p['checked'],f.now)
        p=json.loads(json.dumps(p))
        # Source no longer reports it; known pending receipt remains.
        self.assertFalse(advance(p,'X',Q,Feed(3841),None,False))
        self.assertAlmostEqual(p['funding'],p['qty']*101*.001)
        self.assertEqual(len(p['funding_events']),1)
        self.assertNotIn('funding_recovery',p)

    def test_conflicting_duplicate_not_charged(self):
        p=position(checked=3662)
        self.assertFalse(advance(p,'X',Q,Feed(3781,[(3600,.001),(3600,.002)]),None,False))
        self.assertEqual(p['funding'],0)
        self.assertEqual(p['funding_recovery']['pending'][0]['reason'],'RATE_CONFLICT')
        p=json.loads(json.dumps(p))
        self.assertFalse(advance(p,'X',Q,Feed(3841,[(3600,.001)]),None,False))
        self.assertEqual(p['funding'],0)

    def test_timely_duplicate_and_future_not_charged_after_close(self):
        p=position(checked=3599)
        # Stop on first replay bar, future settlement must not count.
        f=Feed(3721,[(3600,.001),(3600,.001),(3660,.002)])
        p['sl']=101.5
        self.assertTrue(advance(p,'X',Q,f,None,False))
        self.assertEqual(p['closed'],3600)
        self.assertEqual(len(p['funding_events']),1)
        self.assertEqual(p['funding_events'][0]['at'],3600)
        self.assertAlmostEqual(p['funding'],p['qty']*101*.001)

    def test_fast_close_keeps_late_funding_before_exit(self):
        p=position(checked=3662)
        # Fast exits are verified against the old book; no price/stop changes in this patch.
        old=json.loads(json.dumps(p))
        tick=[3663000,3663000,97.0,97.01]
        event=apply(old,Q,tick,None)
        self.assertTrue(event['terminal'])
        f=Feed(3664,[(3600,.001)])
        self.assertTrue(advance(p,'X',Q,f,None,False,[event],None))
        self.assertEqual(p['closed'],3663)
        self.assertEqual(p['funding_events'][0]['at'],3600)
        self.assertAlmostEqual(p['funding'],p['qty']*101*.001)
        self.assertAlmostEqual(p['net'],old['net']-p['funding'])

    def test_market_cached_history_no_new_get_and_partial_overlap(self):
        p=position(opened=1,checked=3662)
        f=Market(3781)
        f.funding_ms={}
        f.minute_batches['X',3780]=tuple(
            Bar(t,101 if t==3600 else 99.5,101 if t==3600 else 99.5,
                101 if t==3600 else 99.5,101 if t==3600 else 99.5,1)
            for t in range(3480,3780,60))
        # The endpoint covers the original cursor but not the full optional overlap.
        history={'resultList':[dict(settleTime=3540000,fundingRate=0),
                               dict(settleTime=3600000,fundingRate=.001)]}
        with patch.object(f,'get',return_value=history) as get:
            self.assertFalse(advance(p,'X',Q,f,None,False))
            self.assertEqual(get.call_count,1)
            self.assertEqual(get.call_args.args[0],'funding_rate/history')
            self.assertEqual([e['at'] for e in p['funding_events']],[3540,3600])
        self.assertIn('X:funding_overlap_truncated',f.fallback)

    def test_rate_unknown_must_obtain_fresh_valid_receipt(self):
        p=position(checked=3662)
        self.assertFalse(advance(p,'X',Q,Feed(3781,[(3600,.001),(3600,float('nan'))]),None,False))
        self.assertEqual(p['funding_recovery']['pending'][0]['reason'],'RATE_UNKNOWN')
        self.assertFalse(advance(p,'X',Q,Feed(3841),None,False))
        self.assertEqual(p['funding_events'],[])
        self.assertFalse(advance(p,'X',Q,Feed(3901,[(3600,.001)]),None,False))
        self.assertEqual(len(p['funding_events']),1)

    def test_booked_rate_conflict_preserves_original_history(self):
        p=position(checked=3662)
        old=dict(at=3600,rate=.001,cost=p['qty']*100*.001)
        p['funding_events']=[old.copy()]
        p['funding']=old['cost']
        self.assertFalse(advance(p,'X',Q,Feed(3781,[(3600,.002)]),None,False))
        self.assertEqual(p['funding_events'],[old])
        self.assertEqual(p['funding'],old['cost'])
        self.assertEqual(p['funding_recovery']['pending'][0]['reason'],'BOOKED_RATE_CONFLICT')

    def test_late_exact_at_opened_inclusive(self):
        p=position(opened=3600,checked=3600)
        self.assertFalse(advance(p,'X',Q,Feed(3721,[(3600,.001)]),None,False))
        self.assertEqual(len(p['funding_events']),1)
        self.assertEqual(p['funding_events'][0]['at'],3600)

    def test_native_market_missing_cached_minute_no_extra_get(self):
        p=position(checked=3662)
        f=Market(3781)
        f.funding_ms={}
        f.minute_batches['X',3780]=tuple(Bar(t,99.5,99.5,99.5,99.5,1)
                                            for t in range(3660,3780,60))
        history={'resultList':[dict(settleTime=3540000,fundingRate=0),
                               dict(settleTime=3600000,fundingRate=.001)]}
        with patch.object(f,'get',return_value=history) as get:
            self.assertFalse(advance(p,'X',Q,f,None,False))
            self.assertEqual(get.call_count,1)
        self.assertEqual(p['funding_events'],[])
        self.assertEqual(p['funding_recovery']['pending'][0]['reason'],'PRICE_UNKNOWN')

    def test_late_accounting_does_not_redecide_native_lifecycle(self):
        class Rise(Feed):
            def bars(self,k,seconds,count):
                return [Bar(b.t,b.o,b.h,b.l,b.c,b.v) if b.t<3660 else
                        Bar(b.t,103,103,103,103,1) for b in super().bars(k,seconds,count)]
        native=position(checked=3662)
        revised=json.loads(json.dumps(native))
        quote=dict(Q,price=103,bid=102.99,ask=103.01)
        with patch.dict(os.environ,{FLAG:'0'}):
            self.assertFalse(advance(native,'X',quote,Rise(3781,[(3600,.02)]),None,False))
        self.assertFalse(advance(revised,'X',quote,Rise(3781,[(3600,.02)]),None,False))
        self.assertEqual(native['sl'],revised['sl'])
        self.assertEqual(native['stop_reason'],revised['stop_reason'])
        self.assertEqual(native['checked'],revised['checked'])
        self.assertAlmostEqual(revised['unrealized'],native['unrealized']-revised['funding'])

    def test_valid_timely_and_no_funding_exact_off_on_parity(self):
        for events in ([], [(3600,.001)]):
            for side in (1,-1):
                with self.subTest(events=events,side=side):
                    native=position(side)
                    revised=json.loads(json.dumps(native))
                    with patch.dict(os.environ,{FLAG:'0'}):
                        self.assertFalse(advance(native,'X',Q,Feed(3721,events),None,False))
                    self.assertFalse(advance(revised,'X',Q,Feed(3721,events),None,False))
                    self.assertEqual(native,revised)

    def test_unset_or_empty_action_variable_defaults_on(self):
        for env in ({},{FLAG:''}):
            with self.subTest(env=env), patch.dict(os.environ,env,clear=True):
                p=position(checked=3662)
                self.assertFalse(advance(p,'X',Q,Feed(3781,[(3600,.001)]),None,False))
                self.assertEqual(len(p['funding_events']),1)
                self.assertTrue(p['funding_events'][0]['late'])

    def test_flag_off_is_native(self):
        with patch.dict(os.environ,{FLAG:'0'}):
            p=position(checked=3662)
            f=Feed(3781,[(3600,.001)])
            self.assertFalse(advance(p,'X',Q,f,None,False))
            self.assertEqual(f.since_calls,[3662])
            self.assertEqual(p['funding_events'],[])
            self.assertNotIn('funding_recovery',p)


if __name__=='__main__':
    unittest.main()
