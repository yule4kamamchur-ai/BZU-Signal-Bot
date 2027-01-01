"""Offline native funding parser and owner regressions. Default OFF exact."""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch
from zenalgo_market import Market,SETTLEMENT_DEDUP_FLAG,normalized_settlements
from zenalgo import advance
from zenalgo_engine import size
from zenalgo_delta import Bar
from test_zenalgo import Q


def raw(t,rate):return dict(settleTime=t,fundingRate=rate)


def market(rows,now=3601):
    feed=object.__new__(Market);feed.now=now;feed.funding_ms={};feed.calls=0
    def get(path,**params):
        if path!='funding_rate/history':raise AssertionError('No exchange request')
        feed.calls+=1
        return dict(resultList=deepcopy(rows))
    feed.get=get
    feed.bars=lambda k,seconds,count:[Bar(t,100,100,100,100,1) for t in range(feed.now//60*60-count*60,feed.now//60*60,60)]
    return feed


def position(side):
    p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
    p.update(opened=3540,checked=3599,mae=0.,mfe=0.)
    return p


class SettlementDedup(unittest.TestCase):
    def test_off_identical_native_parser_and_on_dedup_both_sides(self):
        rows=[raw(3540000,'0.001'),raw(3600000,'0.001'),raw('3600000','0.0010')]
        for side in(-1,1):
            with self.subTest(side=side):
                old=position(side);off=deepcopy(old);on=deepcopy(old);single=deepcopy(old)
                with patch.dict(os.environ,{},clear=True):
                    f=market(rows);self.assertEqual(f.settlements('X',3599),[(3600,.001),(3600,.001)])
                    f=market(rows);self.assertFalse(advance(old,'X',Q,f,None,False))
                with patch.dict(os.environ,{SETTLEMENT_DEDUP_FLAG:'0'},clear=True):
                    f=market(rows);self.assertFalse(advance(off,'X',Q,f,None,False))
                    self.assertEqual(old,off)
                    f=market(rows[:2]);self.assertFalse(advance(single,'X',Q,f,None,False))
                with patch.dict(os.environ,{SETTLEMENT_DEDUP_FLAG:'1'},clear=True):
                    f=market(rows);self.assertEqual(f.settlements('X',3599),[(3600,.001)])
                    f=market(rows);self.assertFalse(advance(on,'X',Q,f,None,False))
                    self.assertEqual(f.calls,1)
                    self.assertEqual(on,single)
                    self.assertEqual(len(on['funding_events']),1)
                    self.assertAlmostEqual(on['funding'],side*on['qty']*100*.001)
                    self.assertAlmostEqual(old['funding'],2*on['funding'])

    def test_repeated_owner_cycle_and_reload_cursor_not_double_charge(self):
        rows=[raw(3540000,'0.001'),raw(3600000,'0.001'),raw(3600000,'0.001')]
        for side in(-1,1):
            with self.subTest(side=side),patch.dict(os.environ,{SETTLEMENT_DEDUP_FLAG:'1'},clear=True):
                p=position(side);f=market(rows)
                self.assertFalse(advance(p,'X',Q,f,None,False));saved=deepcopy(p)
                restored=deepcopy(p);f.now=3603
                self.assertFalse(advance(restored,'X',Q,f,None,False))
                self.assertEqual(saved['funding_events'],restored['funding_events'])
                self.assertEqual(saved['funding'],restored['funding'])
                self.assertEqual(restored['checked'],3603)

    def test_conflicting_or_colliding_timestamp_stops_before_ledger_mutation(self):
        for extra in (raw(3600000,'-0.001'),raw(3600010,'0.001'),raw(3600000,'NaN')):
            for side in(-1,1):
                with self.subTest(extra=extra,side=side),patch.dict(os.environ,{SETTLEMENT_DEDUP_FLAG:'1'},clear=True):
                    p=position(side);before=deepcopy(p);f=market([raw(3540000,'.001'),raw(3600000,'.001'),extra])
                    with self.assertRaises(ValueError):advance(p,'X',Q,f,None,False)
                    # Exact fail-closed path same class as missing history:
                    # no partial funding, no invented close or risk release.
                    self.assertEqual(p,before);self.assertEqual(f.calls,1)
                    # A later clean read can safely retry the prior owner cursor.
                    clean=market([raw(3540000,'.001'),raw(3600000,'.001')])
                    self.assertFalse(advance(p,'X',Q,clean,None,False));self.assertEqual(len(p['funding_events']),1)

    def test_only_relevant_cursor_window_and_valid_numeric_rates(self):
        # Earlier and later timestamp labels cannot enter current pending set.
        rows=[raw(3540000,'.001'),raw(3600000,'.001'),raw(3600000,'0.0010'),raw(7200000,'-.001')]
        self.assertEqual(normalized_settlements(rows,3599,3601),[(3600,.001)])
        self.assertEqual(normalized_settlements(rows,3600,3601),[])
        self.assertEqual(normalized_settlements(rows,3601,7201),[(7200,-.001)])
        for unknown in ('Infinity','NaN','n/a'):
            with self.assertRaises(ValueError):normalized_settlements([raw(3600000,unknown)],3599,3601)


if __name__=='__main__':unittest.main()
