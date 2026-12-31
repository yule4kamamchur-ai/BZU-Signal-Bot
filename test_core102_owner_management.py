"""CORE10.2 actual native advance + admission + local CAS; no network/live."""
from copy import deepcopy
from dataclasses import replace
import json
import os
import unittest
from unittest.mock import patch

import zenalgo as native
from zenalgo_delta import Bar
from zenalgo_engine import exit_value
from zenalgo_fast_owner import Lease,manage_account,process_batch,state_digest
from zenalgo_owner_management import FLAG,ReplayEvidence,OwnerReplayFeed
from zenalgo_owner_publish import publish_fixture,PublicationHold
import test_core101_fast_owner_runtime as base


def evidence(k,p,at,tick,*,bars=(),settlements=()):
    return ReplayEvidence(k,p['opened'],p['checked'],tuple(bars),at,tuple(settlements),at,tick[0]//1000,True)


def tick(row):return [row[x] for x in ('timestamp','received','bid1','ask1')]


def managed_lease(l,managed):
    return Lease(l.parent,l.revision,state_digest(managed),l.updated,l.acquired_ms)


def sample_with_held(side=1):
    st,_,_,_=base.sample(side)
    # Preserve the native frozen geometry; provide actual management context
    # for a later new X position as well.
    st['rows']['X'].update(vwap=dict(anchors={'D':90 if side>0 else 110}),atr=1.)
    y=base.row_book('Y')
    p=base.held(st,y)
    st['rows']['Y']['vwap']['anchors']['D']=90 if side>0 else 110
    # Make held symbol also have an otherwise valid setup; after actual
    # closure it must not reopen within this same scan.
    st['scenarios']['Y']={f'Starter/TV/{side}':deepcopy(next(iter(st['scenarios']['X'].values())))}
    next(iter(st['scenarios']['Y'].values()))['setup_id']='id-Y'
    return st,p


class SameOwner(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{'MOON_FAST_OWNER_ENABLED':'1',FLAG:'1',
                                          'MOON_CLOSE_CHRONOLOGY_TELEMETRY':'1',
                                          'MOON_USED_ROUTE_RETRY':'false'})
        self.flags.start();self.addCleanup(self.flags.stop)

    def test_actual_executable_stop_and_native_admission_atomic_candidate(self):
        for side in (1,-1):
            with self.subTest(side=side):
                st,p=sample_with_held(side);before=deepcopy(st);l=base.lease(st)
                y=base.row_book('Y',bid=p['sl']-.02,ask=p['sl']+.02)
                at=base.AT;raw={'X':base.row_book('X'),'Y':y}
                ev={'Y':evidence('Y',p,at,tick(y))}
                managed,account,info=manage_account(st,l,raw,ev,at,{},parent=l.parent,revision=l.revision)
                self.assertEqual(info['status'],'MANAGED_OWNER_CANDIDATE')
                self.assertEqual(st,before);self.assertNotIn('Y',managed['positions'])
                self.assertEqual(managed['fast_owner_scan']['closed_in_cycle'],['Y'])
                closed=managed['closed'][-1]
                self.assertEqual(closed['reason'],'STOP')
                self.assertEqual(closed['closed'],tick(y)[0]/1000.)
                self.assertEqual(closed['close_chronology']['basis'],'VERIFIED_BBO')
                self.assertEqual(closed['close_chronology']['quote_received_at'],tick(y)[1]/1000.)
                self.assertEqual(account.closed_in_cycle,('Y',))
                ml=managed_lease(l,managed)
                cand,out=process_batch(managed,base.feed(st),ml,account,raw,lambda:at,{},
                                       parent=l.parent,revision=l.revision)
                self.assertEqual(out['status'],'UNPUBLISHED_CANDIDATE')
                self.assertEqual(list(cand['positions']),['X'])
                self.assertEqual(len(cand['closed']),1)
                self.assertIn(dict(symbol='Y',code='JUST_CLOSED'),out['receipts'])
                self.assertEqual(cand['positions']['X']['checked'],360) # actual scan-admission anchor
                self.assertEqual(cand['updated'],360)

    def test_midpoint_only_tp_stays_held_with_real_cursor_and_mark(self):
        for side in (1,-1):
            st,p=sample_with_held(side);l=base.lease(st)
            bid,ask=((p['tp']-.01,p['tp']+.03) if side>0 else (p['tp']-.03,p['tp']+.01))
            y=base.row_book('Y',bid=bid,ask=ask);at=base.AT
            m,account,info=manage_account(st,l,{'Y':y},{'Y':evidence('Y',p,at,tick(y))},at,{},
                                          parent=l.parent,revision=l.revision)
            self.assertEqual(info['status'],'MANAGED_OWNER_CANDIDATE')
            current=m['positions']['Y'];self.assertFalse(m['closed'])
            self.assertEqual(current['checked'],363)
            self.assertEqual(current['owner_last_bbo_ms'],363800)
            self.assertEqual(current['owner_last_received_ms'],363900)
            q=dict(st['rows']['Y']['quote'],bid=bid,ask=ask)
            self.assertAlmostEqual(current['unrealized'],exit_value(current,(bid+ask)/2,q)[2])
            # The same genuine tick can certify this current mark for the
            # owner but cannot advance its position cursor a second time.
            ml=managed_lease(l,m)
            x,_,out=manage_account(m,ml,{'Y':y},{'Y':evidence('Y',current,at,tick(y))},at,{},
                                   parent=l.parent,revision=l.revision)
            self.assertIsNone(x);self.assertEqual(out['status'],'OWNER_MANAGEMENT_FRONTIER')

    def test_partial_protection_closes_good_symbol_no_mixed_equity_or_admission(self):
        from zenalgo_engine import size
        st,_=sample_with_held()
        d=st['rows']['Y'];q=d['quote']
        p=size(dict(d,risk_target=2.5),q,100.);p.update(symbol='Y',opened=350,checked=360)
        p['unrealized']=exit_value(p,q['price'],q)[2]
        other=size(dict(d,risk_target=2.25),q,100.);other.update(symbol='Z',opened=350,checked=360)
        other['unrealized']=exit_value(other,q['price'],q)[2]
        st['positions']={'Y':p,'Z':other};st['rows']['Z']=deepcopy(d)
        st['peak']=123.4;st['mdd']=4.5
        l=base.lease(st);at=base.AT
        y=base.row_book('Y',bid=p['sl']-.02,ask=p['sl']+.02)
        raw={'Y':y,'X':base.row_book('X')}
        m,account,info=manage_account(st,l,raw,{'Y':evidence('Y',p,at,tick(y))},at,{},
                                      parent=l.parent,revision=l.revision)
        self.assertEqual(info['status'],'PROTECTIVE_ONLY_PARTIAL');self.assertIsNone(account)
        self.assertEqual(m['positions'],{'Z':st['positions']['Z']})
        self.assertEqual(m['closed'][-1]['symbol'],'Y')
        self.assertEqual(m['fast_owner_scan']['closed_in_cycle'],['Y'])
        self.assertFalse(m['fast_owner_management']['complete'])
        self.assertEqual(m['fast_owner_management']['missing'],{'Z':'OWNER_MANAGEMENT_FRONTIER'})
        self.assertEqual(m['peak'],123.4);self.assertEqual(m['mdd'],4.5)
        for field in ('equity','free','pnl'):self.assertIsNone(m['stats'][field])
        expected=st['start']+m['closed'][-1]['net']-other['entry_fee']-other['funding']
        self.assertAlmostEqual(m['stats']['balance'],expected)
        self.assertEqual(m['stats']['risk'],other['risk'])
        c,reply=process_batch(m,base.feed(st),managed_lease(l,m),account,raw,lambda:at,{},
                              parent=l.parent,revision=l.revision)
        self.assertIsNone(c);self.assertEqual(reply['status'],'ACCOUNT_UNVERIFIED')

    def test_closed_m1_stop_before_later_current_target(self):
        st,p=sample_with_held();l=base.lease(st);p['checked']=350
        l=base.lease(st)
        at=424100
        y=base.row_book('Y',423800,423900,p['tp']+.1,p['tp']+.12)
        bar=Bar(360,p['entry'],p['entry']+1,p['sl']-.1,p['entry'],10.)
        m,_,info=manage_account(st,l,{'Y':y},{'Y':evidence('Y',p,at,tick(y),bars=(bar,))},at,{},
                                parent=l.parent,revision=l.revision)
        self.assertEqual(info['status'],'MANAGED_OWNER_CANDIDATE')
        c=m['closed'][-1];self.assertEqual(c['reason'],'STOP');self.assertEqual(c['closed'],360)
        self.assertEqual(c['close_chronology']['basis'],'M1_INTERVAL')
        self.assertEqual(c['close_chronology']['source_known_at'],at/1000.)

    def test_missing_bar_duplicate_funding_and_opening_tie_hold(self):
        st,p=sample_with_held();at=424100;y=base.row_book('Y',423800,423900)
        l=base.lease(st);before=deepcopy(st)
        cases=[
            (evidence('Y',p,at,tick(y)), 'OWNER_BAR_FRONTIER'),
            (replace(evidence('Y',p,at,tick(y),bars=(Bar(360,100,101,99,100,1),)),bars_known_ms=419999),'OWNER_BAR_FRONTIER'),
            (evidence('Y',p,at,tick(y),bars=(Bar(360,100,101,99,100,1),),settlements=((361,.001),(361,.001))),'OWNER_SETTLEMENT'),
            (replace(evidence('Y',p,at,tick(y),bars=(Bar(360,100,101,99,100,1),)),funding_complete=False),'OWNER_FUNDING_FRONTIER'),
        ]
        for ev,expected in cases:
            m,acc,info=manage_account(st,l,{'Y':y},{'Y':ev},at,{},parent=l.parent,revision=l.revision)
            self.assertIsNone(m);self.assertIsNone(acc);self.assertEqual(info['status'],expected)
            self.assertEqual(st,before)
        p['funding_events']=[dict(at=p['opened'],rate=.001,cost=.1)];p['funding']=.1;l=base.lease(st)
        m,acc,info=manage_account(st,l,{'Y':y},{'Y':evidence('Y',p,at,tick(y),bars=(Bar(360,100,101,99,100,1),))},
                                  at,{},parent=l.parent,revision=l.revision)
        self.assertIsNone(m);self.assertEqual(info['status'],'OWNER_FUNDING_HISTORY')

    def test_guarded_admission_uses_receipt_monotonicity_on_holds(self):
        st,_,_,_=base.sample();l=base.lease(st);seen={}
        first={'X':base.row_book('X',363900,364100)}
        m,info=process_batch(st,base.feed(st),l,None,first,lambda:364100,seen,parent=l.parent,revision=l.revision)
        self.assertIsNone(m);self.assertEqual(info['status'],'ACCOUNT_UNVERIFIED')
        newer_earlier_receipt={'X':base.row_book('X',364000,364050)}
        m,info=process_batch(st,base.feed(st),l,base.account(st,l,at=364200),newer_earlier_receipt,
                             lambda:364200,seen,parent=l.parent,revision=l.revision)
        self.assertIsNone(m);self.assertEqual(info['status'],'NO_ADMISSION')

    def test_management_requires_both_flags(self):
        st,p=sample_with_held();t=tick(base.row_book('Y'));at=base.AT
        with patch.dict(os.environ,{'MOON_FAST_OWNER_ENABLED':'0',FLAG:'1'}):
            with self.assertRaisesRegex(ValueError,'OWNER_REPLAY_EVIDENCE'):
                OwnerReplayFeed('Y',p,t,at,evidence('Y',p,at,t))
        l=base.lease(st)
        with patch.dict(os.environ,{FLAG:'0'}):
            m,acc,info=manage_account(st,l,{}, {},at,{},parent=l.parent,revision=l.revision)
            self.assertIsNone(m);self.assertEqual(info['status'],'MANAGEMENT_OFF')


class PublishedManagement(unittest.TestCase):
    def fixture(self):
        window=base.FixtureWindow()
        window.setUp()
        self.addCleanup(window.doCleanups)
        window.state,p=sample_with_held()
        for name,payload in window.payloads(window.state).items():(window.runtime/name).write_text(payload)
        window.ack=publish_fixture(window.runtime,window.transport,allow_local_fixture=True)
        return window,p

    def test_actual_same_owner_window_cas_close_then_admit_then_manage_new(self):
        w,p=self.fixture()
        def books(root):
            raw={'X':base.row_book('X',w.at-100,w.at-50)}
            if w.at<=365000:raw['Y']=base.row_book('Y',w.at-100,w.at-50,p['sl']-.02,p['sl']+.02)
            return raw
        def source(state,lease,at,raw):
            return {k:evidence(k,p,at,tick(raw[k])) for k,p in state['positions'].items() if k in raw}
        with patch.dict(os.environ,{'MOON_FAST_OWNER_ENABLED':'1',FLAG:'1','MOON_CLOSE_CHRONOLOGY_TELEMETRY':'1'}):
            result=w.run_owned(book_source=books,management_source=source,account_source=None,max_ticks=3)
        self.assertEqual(result['status'],'WINDOW_COMPLETE')
        committed=[x for x in result['receipts'] if x.get('status')=='COMMITTED_LOCAL_FIXTURE']
        self.assertEqual(len(committed),2)
        self.assertEqual(committed[0]['management']['management'][0]['code'],'STOP')
        self.assertEqual(committed[0]['fills'][0]['symbol'],'X')
        self.assertEqual(committed[1]['management']['management'][0]['code'],'HELD')
        current=json.loads((w.runtime/base.FILES[0]).read_text())
        self.assertEqual(len(current['closed']),1);self.assertEqual(current['closed'][0]['symbol'],'Y')
        self.assertEqual(list(current['positions']),['X']);self.assertEqual(current['positions']['X']['checked'],366)
        self.assertEqual(current['updated'],360)
        self.assertEqual(w.transport.head(),committed[-1]['publication']['child'])

    def test_lost_ack_after_actual_close_and_admission_recover_exact_child(self):
        w,p=self.fixture()
        def books(root):
            return {'X':base.row_book('X',w.at-100,w.at-50),
                    'Y':base.row_book('Y',w.at-100,w.at-50,p['sl']-.02,p['sl']+.02)}
        def source(state,l,at,raw):
            return {k:evidence(k,p,at,tick(raw[k])) for k,p in state['positions'].items()}
        original=w.transport.push
        def lost(parent,child):
            original(parent,child);raise PublicationHold('lost ACK')
        with patch.dict(os.environ,{'MOON_FAST_OWNER_ENABLED':'1',FLAG:'1'}),patch.object(w.transport,'push',side_effect=lost):
            result=w.run_owned(book_source=books,management_source=source,account_source=None,max_ticks=2)
        self.assertEqual(result['status'],'OWNER_OR_PUBLICATION_ERROR')
        self.assertFalse(any(x.get('status')=='COMMITTED_LOCAL_FIXTURE' for x in result['receipts']))
        child=w.transport.head()
        with patch.object(w.transport,'push',side_effect=AssertionError('duplicate push')):
            recovered=publish_fixture(w.runtime,w.transport,allow_local_fixture=True)
        self.assertEqual(recovered['child'],child)
        current=json.loads((w.runtime/base.FILES[0]).read_text())
        self.assertEqual(len(current['closed']),1);self.assertEqual(list(current['positions']),['X'])


if __name__=='__main__':unittest.main()
