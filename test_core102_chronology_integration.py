"""Cross-PR58/59 and PR56 semantics: independent flags, no new owner."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
import os
from zenalgo import advance
from zenalgo_close_chronology import chronology,FLAG
from test_core10_close_chronology import Feed,pos,Q

GUARD='MOON_SNAPSHOT_BBO_PROTECTION'


class TestCombinedChronology(TestCase):
    def test_both_side_snapshot_terminal_preserves_detailed_source(self):
        for s in (-1,1):
            for target in (False,True):
                with self.subTest(side=s,target=target):
                    p=pos(s,opened=62,checked=120)
                    px=(p['tp']+.02*s) if target else (p['sl']-.02*s)
                    q=dict(Q,price=px,bid=px-.01,ask=px+.01,asof=124.5,received=124.7)
                    only=deepcopy(p);both=deepcopy(p)
                    with patch.dict(os.environ,{GUARD:'1',FLAG:'0'}):
                        self.assertTrue(advance(only,'X',q,Feed(125),None,False))
                    with patch.dict(os.environ,{GUARD:'1',FLAG:'1'}):
                        self.assertTrue(advance(both,'X',q,Feed(125),None,False))
                    r=both.pop('close_chronology')
                    self.assertEqual(only,both)
                    self.assertEqual(r['basis'],'SNAPSHOT_BBO')
                    self.assertEqual(r['time_quality'],'EXECUTABLE_SNAPSHOT_QUOTE_CLOCK')
                    self.assertEqual(r['quote_exchange_at'],124.5)
                    self.assertEqual(r['quote_received_at'],124.7)
                    self.assertIsNone(r['actual_exchange_fill_at'])
                    self.assertIsNone(r['remote_published_at'])
                    for key,val in [('trigger','BAD'),('quote_side','BAD'),('observed_at',126),('executable_price',0),('bid',1)]:
                        corrupt=deepcopy(both);corrupt['snapshot_exit_receipt'][key]=val
                        self.assertEqual(chronology(corrupt,'SNAPSHOT_BBO',125,quote=q)['basis'],'UNKNOWN')

    def test_legacy_snapshot_guard_off_or_ineligible(self):
        for s in (-1,1):
            p=pos(s,opened=62,checked=120)
            px=p['sl']-.1*s
            valid=dict(Q,price=px,bid=px-.01,ask=px+.01,asof=124.5,received=124.7)
            for flag,q in [('0',valid),('1',dict(valid,asof=119))]:
                copy=deepcopy(p)
                with patch.dict(os.environ,{GUARD:flag,FLAG:'1'}):
                    self.assertTrue(advance(copy,'X',q,Feed(125),None,False))
                self.assertNotIn('snapshot_exit_receipt',copy)
                self.assertEqual(copy['close_chronology']['basis'],'SNAPSHOT_MARK')
