"""Adversarial checks against the actual CORE10.1 same-owner adapter.

Uses independently constructed risk fixtures and the native manager; no live
paths. This is in addition to, not a substitute for, the owner's own tests.
"""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

import zenalgo as native
from zenalgo_engine import exit_value,size
from zenalgo_fast import apply
from zenalgo_fast_owner import (FLAG,Lease,AccountReceipt,state_digest,process_batch)
from test_zenalgo import Q
from test_core101_owner_risk_contract import fixture,held,loss,AT,TICK
from research.mike_core101.owner_risk_contract import BASE,bbo,accounting,valid_entry_account,FixtureReplay

PARENT='a'*40


def raw_book(ticks):
    return {k:dict(symbol=k,via='push.depth.full',timestamp=t[0],received=t[1],bid1=t[2],ask1=t[3]) for k,t in ticks.items()}


def mark_held(st,k,tick,*,use_native=True):
    p=st['positions'][k];d=st['rows'][k]
    d.update(vwap=dict(anchors={'D':100.}),atr=1.)
    q=bbo(d['quote'],tick)
    if use_native:
        # Independent fixture knows the parent closed-bar/funding cursor was
        # already resolved. Current executable BBO proof updates only mark.
        event=apply(p,q,tick,100-p['side']*.55)
        if event:raise ValueError('pending protective event; fixture cannot certify')
    else:p['unrealized']=exit_value(p,q['price'],q)[2]
    accounting(st)


def setup(st,ticks,*,closed=(),at=AT,acquired=363500):
    st['fast_owner_scan']=dict(parent=st['updated'],revision=BASE,closed_in_cycle=list(closed))
    lease=Lease(PARENT,BASE,state_digest(st),st['updated'],acquired)
    account=AccountReceipt(PARENT,BASE,lease.state_digest,at,at//3600000,True,True,True,
                           {k:(p['opened'],ticks[k]) for k,p in st['positions'].items() if k in ticks},tuple(closed))
    return lease,account


def run(st,ticks,*,closed=(),at=AT,acquired=363500,account_patch=None,lease_patch=None):
    lease,account=setup(st,ticks,closed=closed,at=at,acquired=acquired)
    if account_patch:account=account_patch(account)
    if lease_patch:lease=lease_patch(lease)
    feed=object.__new__(native.Market);feed.now=st['updated'];feed.limited=0
    feed.get=lambda *a,**kw: (_ for _ in ()).throw(AssertionError('No network allowed'))
    return process_batch(st,feed,lease,account,raw_book(ticks),lambda:at,{},parent=PARENT,revision=BASE)


class TestCore101ActualAdapterRisk(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{FLAG:'1','MOON_USED_ROUTE_RETRY':'false','MOON_CAUSAL_INTERMEDIATE_FLOW':'0','MOON_CLOSE_CHRONOLOGY_TELEMETRY':'0'})
        self.flags.start();self.addCleanup(self.flags.stop)
        self.network=patch('zenalgo_market.Market.get',side_effect=AssertionError('Network forbidden'))
        self.network.start();self.addCleanup(self.network.stop)

    def test_actual_adapter_rank_and_equal_readiness_native_order(self):
        for candidates,expected in [([('low',60,1),('top',95,-1),('middle',80,1)],['top','middle']),
                                    ([('Z',90,1),('A',90,-1),('M',90,1)],['Z','A'])]:
            with self.subTest(expected=expected):
                st=fixture(*candidates);before=deepcopy(st)
                ticks={k:TICK for k in reversed(st['rows'])}
                work,r=run(st,ticks)
                self.assertEqual(r['status'],'UNPUBLISHED_CANDIDATE')
                self.assertEqual([x['symbol'] for x in r['fills']],expected)
                self.assertEqual(work['closed'],before['closed']);self.assertTrue(valid_entry_account(work))

    def test_actual_adapter_sequential_margin_and_no_hedge_discount(self):
        st=fixture(('lower',60,1),('higher',90,-1));loss(st,-58.9)
        work,r=run(st,{'lower':TICK,'higher':TICK})
        self.assertEqual([x['symbol'] for x in r['fills']],['higher'])
        self.assertEqual([x['code'] for x in r['receipts'] if x['symbol']=='lower'],['SIZE'])
        self.assertTrue(valid_entry_account(work))
        st=fixture(('X',95,-1));held(st,'Y',1)
        q=dict(Q,contract=.01)
        p=size(dict(side=1,sl=98,tp=108,risk_target=3.),q,100);p.update(symbol='Y',opened=300,checked=360,mae=0.,mfe=0.)
        st['positions']['Y']=p;mark_held(st,'Y',TICK)
        work,r=run(st,{'X':TICK,'Y':TICK})
        self.assertIsNone(work);self.assertEqual(r['status'],'NO_ADMISSION')
        self.assertIn(dict(symbol='X',code='RISK_CAP'),r['receipts'])

    def test_actual_adapter_bad_held_mark_or_unknown_quote_blocks_all(self):
        st=fixture(('X',95,-1));held(st,'Y',1);mark_held(st,'Y',TICK)
        work,r=run(st,{'X':TICK,'Y':[361000,361100,99.99,100.01]})
        self.assertIsNone(work);self.assertIn(r['status'],('ACCOUNT_UNVERIFIED','ACCOUNT_MARK'))
        work,r=run(st,{'X':TICK})
        self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_UNVERIFIED')
        st['positions']['Y']['unrealized']=999
        work,r=run(st,{'X':TICK,'Y':TICK})
        self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_MARK')

    def test_actual_adapter_current_mark_blocks_real_adverse_margin(self):
        for side in(-1,1):
            with self.subTest(side=side):
                st=fixture(('X',90,-side));held(st,'Y',side);loss(st,-57.2)
                px=100-.9*side;current=[363800,363900,px-.01,px+.01]
                mark_held(st,'Y',current)
                work,r=run(st,{'Y':current,'X':TICK})
                self.assertIsNone(work);self.assertEqual(r['status'],'NO_ADMISSION')
                self.assertIn(dict(symbol='X',code='SIZE'),r['receipts'])

    def test_actual_adapter_pending_executable_side_stop_and_just_closed(self):
        for side in(-1,1):
            with self.subTest(side=side):
                st=fixture(('Y',95,side),('X',90,-side));p=held(st,'Y',side)
                # Native link consumes the executed same-symbol scenario; do
                # not conflate a second, unexecuted setup invalidation with an
                # already held position's executable-side protection.
                st['scenarios']['Y']={}
                sl=p['sl'];tick=[363800,363900,sl-.01,sl+.05] if side>0 else [363800,363900,sl-.05,sl+.01]
                mark_held(st,'Y',tick,use_native=False)
                work,r=run(st,{'Y':tick,'X':TICK})
                self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_PENDING_PROTECTION')
                q=bbo(st['rows']['Y']['quote'],tick);e=apply(deepcopy(p),q,tick,None)
                self.assertTrue(native.advance(p,'Y',q,FixtureReplay(364,{}, {'Y':[]}),None,False,[e]))
                st['closed'].append(st['positions'].pop('Y'));accounting(st)
                work,r=run(st,{'Y':tick,'X':TICK},closed=('Y',))
                self.assertEqual([x['symbol'] for x in r['fills']],['X'])
                self.assertIn(dict(symbol='Y',code='JUST_CLOSED'),r['receipts'])
                self.assertEqual(work['closed'],st['closed'])

    def test_actual_adapter_cannot_admit_against_false_existing_margin(self):
        st=fixture(('X',90,-1));held(st,'Y',1);loss(st,-59.5);mark_held(st,'Y',TICK)
        work,r=run(st,{'X':TICK,'Y':TICK})
        self.assertIsNone(work);self.assertIn(dict(symbol='X',code='SIZE'),r['receipts'])
        st['positions']['Y']['margin']=1.;accounting(st)
        work,r=run(st,{'X':TICK,'Y':TICK})
        self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_LIMITS')

    def test_actual_adapter_rejects_corrupted_existing_limits(self):
        for field,bad in [('risk',1),('leverage',10)]:
            with self.subTest(field=field):
                st=fixture(('X',90,-1));p=held(st,'Y',1);p[field]=bad;mark_held(st,'Y',TICK)
                work,r=run(st,{'X':TICK,'Y':TICK})
                self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_LIMITS')

    def test_actual_adapter_rejects_funding_after_held_bbo_or_owner_cursor(self):
        for stamp in (361.,363.85):
            st=fixture(('X',95,1));p=held(st,'Y',-1)
            p['funding_events']=[dict(at=stamp,cost=.01,rate=.0001)];p['funding']=.01
            mark_held(st,'Y',TICK)
            work,r=run(st,{'X':TICK,'Y':TICK})
            self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_SETTLEMENT')

    def test_actual_adapter_lease_binds_native_tie_order(self):
        st=fixture(('Z',90,1),('A',90,-1),('M',90,1));ticks={k:TICK for k in st['rows']}
        lease,account=setup(st,ticks)
        st['rows']=dict(reversed(list(st['rows'].items())))
        feed=object.__new__(native.Market);feed.now=st['updated'];feed.limited=0
        work,r=process_batch(st,feed,lease,account,raw_book(ticks),lambda:AT,{},parent=PARENT,revision=BASE)
        self.assertIsNone(work);self.assertEqual(r['status'],'LEASE_OR_HANDOFF')

    def test_actual_native_management_cursor_requires_new_authoritative_handoff(self):
        # A true full owner advance changes checked=at floor. The adapter must
        # not silently pretend it was still the old published parent cursor.
        st=fixture(('X',95,-1));p=held(st,'Y',1);mark_held(st,'Y',TICK)
        self.assertFalse(native.advance(p,'Y',bbo(st['rows']['Y']['quote'],TICK),FixtureReplay(364,{}, {'Y':[]}),None,False))
        self.assertEqual(p['checked'],364);self.assertEqual(st['updated'],360)
        accounting(st)
        work,r=run(st,{'Y':TICK,'X':TICK})
        self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_MARK')

    def test_actual_adapter_closed_set_cannot_erase_same_cycle_exit(self):
        from dataclasses import replace
        st=fixture(('X',90,1),('Y',95,-1))
        work,r=run(st,{'Y':TICK,'X':TICK},closed=('Y',),account_patch=lambda a:replace(a,closed_in_cycle=()))
        self.assertIsNone(work);self.assertEqual(r['status'],'CLOSED_SET_UNVERIFIED')

    def test_actual_adapter_duplicate_settlements_and_hour_boundary(self):
        st=fixture(('X',95,1));p=held(st,'Y',-1)
        p['funding_events']=[dict(at=350,cost=.1,rate=.001),dict(at=350,cost=.1,rate=.001)];p['funding']=.2
        mark_held(st,'Y',TICK)
        work,r=run(st,{'Y':TICK,'X':TICK})
        self.assertIsNone(work);self.assertEqual(r['status'],'ACCOUNT_SETTLEMENT')
        st=fixture(('X',95,1));st['updated']=3599
        work,r=run(st,{},at=3600600,acquired=3599500)
        self.assertIsNone(work);self.assertEqual(r['status'],'FUNDING_BOUNDARY')


if __name__=='__main__':unittest.main()
