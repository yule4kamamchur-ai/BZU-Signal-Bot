import os
import unittest
from unittest.mock import patch
from copy import deepcopy
from zenalgo import advance
from zenalgo_close_chronology import FLAG,chronology
from zenalgo_delta import Bar
from zenalgo_engine import size
from zenalgo_fast import apply

Q=dict(price=100,ask=100.01,bid=99.99,fee=.0004,tick=.001,contract=.1,step=1,min_qty=1,max_qty=100000,max_lev=10)


class Feed:
    def __init__(self,now,bars=()):self.now=now;self._bars=bars
    def settlements(self,k,since):return []
    def bars(self,k,seconds,count):return list(self._bars)[-count:]


def pos(side=1,opened=60,checked=120):
    p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
    p.update(opened=opened,checked=checked,mae=0.,mfe=0.)
    return p


class TestCloseChronology(unittest.TestCase):
    def compare(self,p,q,feed,*,fast=(),expected,manual=False,reason=None):
        off=deepcopy(p);on=deepcopy(p);explicit_off=deepcopy(p)
        with patch.dict(os.environ,{},clear=True):
            self.assertTrue(advance(off,'X',q,feed,None,manual,fast))
        with patch.dict(os.environ,{FLAG:'0'},clear=True):
            self.assertTrue(advance(explicit_off,'X',q,feed,None,manual,fast))
        self.assertEqual(explicit_off,off)
        self.assertNotIn('close_chronology',off)
        with patch.dict(os.environ,{FLAG:'1'},clear=True):
            self.assertTrue(advance(on,'X',q,feed,None,manual,fast))
        c=on.pop('close_chronology');self.assertEqual(on,off)
        self.assertEqual(c['basis'],expected)
        if reason:self.assertEqual(off['reason'],reason)
        self.assertIsNone(c['actual_exchange_fill_at']);self.assertIsNone(c['remote_published_at'])
        self.assertEqual(c['legacy_closed_label'],off['closed'])
        return c

    def test_m1_interval_both_sides_with_off_exact(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=pos(side)
                b=Bar(120,100,103 if side<0 else 100,97 if side>0 else 100,100,1)
                c=self.compare(p,Q,Feed(185,[b]),expected='M1_INTERVAL')
                self.assertEqual(c['bar_start'],120);self.assertEqual(c['bar_end'],180)
                self.assertEqual(c['source_known_at'],185);self.assertEqual(c['owner_detected_at'],185)
                self.assertEqual(c['time_quality'],'BAR_INTERVAL');self.assertEqual(c['source_known_basis'],'OWNER_BARS_RETURN')
                self.assertIsNone(c['quote_exchange_at'])

    def test_snapshot_mark_retains_existing_fees_and_outcome(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=pos(side);px=100-3*side
                q=dict(Q,price=px,bid=px-.01,ask=px+.01,asof=124.5,received=124.7)
                c=self.compare(p,q,Feed(125),expected='SNAPSHOT_MARK')
                self.assertEqual(c['time_quality'],'SNAPSHOT_QUOTE_CLOCK');self.assertEqual(c['source_known_basis'],'OWNER_TICKER_RECEIPT')
                self.assertEqual(c['quote_exchange_at'],124.5);self.assertEqual(c['quote_received_at'],124.7)
                self.assertIsNone(c['bar_end'])

    def test_fast_terminal_receipt_exact_bbo_clock_and_no_execution_claim(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=pos(side,opened=62,checked=60);px=100-3*side
                event=apply(deepcopy(p),Q,[100000,100020,px-.01,px+.01],None)
                self.assertTrue(event['terminal'])
                c=self.compare(p,Q,Feed(125),fast=[event],expected='VERIFIED_BBO')
                self.assertEqual(c['quote_exchange_at'],100.0);self.assertEqual(c['quote_received_at'],100.02)
                self.assertEqual(c['owner_detected_at'],125);self.assertEqual(c['time_quality'],'VERIFIED_QUOTE_CLOCK');self.assertEqual(c['source_known_basis'],'COLLECTOR_RECEIPT')

    def test_closed_minute_fast_terminal_uses_bbo_not_bar_label(self):
        p=pos();event=apply(deepcopy(p),Q,[140000,140020,97.99,98.01],None)
        self.assertTrue(event['terminal'])
        c=self.compare(p,Q,Feed(185,[Bar(120,100,100,97,98,1)]),fast=[event],expected='VERIFIED_BBO')
        self.assertEqual(c['quote_exchange_at'],140.0);self.assertEqual(c['legacy_closed_label'],140.0)

    def test_target_manual_be_and_profit_lock_keep_exact_outcomes(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=pos(side)
                target=100+9*side
                b=Bar(120,100,max(100,target),min(100,target),target,1)
                self.compare(p,Q,Feed(185,[b]),expected='M1_INTERVAL',reason='TAKE_PROFIT')
                q=dict(Q,asof=124.8,received=124.9)
                self.compare(p,q,Feed(125),expected='SNAPSHOT_MARK',manual=True,reason='MANUAL')
                for reason in ('BE_STOP','PROFIT_LOCK_STOP'):
                    protected=dict(p,sl=p['entry']+side*.5,stop_reason=reason)
                    self.compare(protected,q,Feed(125),expected='SNAPSHOT_MARK',reason=reason)

    def test_optional_diagnostic_failure_cannot_prevent_existing_stop(self):
        p=pos();q=dict(Q,price=97,bid=96.99,ask=97.01)
        off=deepcopy(p);on=deepcopy(p)
        with patch.dict(os.environ,{},clear=True):
            self.assertTrue(advance(off,'X',q,Feed(125),None,False))
        with patch.dict(os.environ,{FLAG:'1'},clear=True),patch('zenalgo_close_chronology.chronology',side_effect=ValueError('bad clock')):
            self.assertTrue(advance(on,'X',q,Feed(125),None,False))
        self.assertEqual(on,off)

    def test_invalid_clock_unknown_and_existing_record_unchanged(self):
        from zenalgo_close_chronology import record
        p=dict(pos(),closed=120,reason='STOP')
        bad=chronology(p,'M1_INTERVAL',125,bar=Bar(120,100,100,97,99,1),bars_known_at=125)
        self.assertEqual(bad['basis'],'UNKNOWN');self.assertIsNone(bad['source_known_at'])
        tied=dict(p,opened=120);event=dict(terminal=True,opened=120,action='STOP',tick=[120000,120010,1,2])
        self.assertEqual(chronology(tied,'VERIFIED_BBO',125,event=event)['basis'],'UNKNOWN')
        q=chronology(p,'SNAPSHOT_MARK',125,quote=dict(asof=126,received=127))
        self.assertEqual(q['time_quality'],'UNKNOWN');self.assertIsNone(q['quote_received_at'])
        with patch.dict(os.environ,{FLAG:'1'},clear=True):
            old=dict(p,close_chronology={'keep':'immutable'})
            record(old,'SNAPSHOT_MARK',125,quote=Q)
            self.assertEqual(old['close_chronology'],{'keep':'immutable'})


if __name__=='__main__':unittest.main()
