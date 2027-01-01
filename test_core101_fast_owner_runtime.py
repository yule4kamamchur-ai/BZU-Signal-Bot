"""Actual native owner injection + local Git CAS, entirely offline fixtures."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import fcntl
import json
import os
import subprocess
import unittest
from unittest.mock import patch

import zenalgo as native
import zenalgo_config as C
from zenalgo_engine import exit_value,size
from zenalgo_fast_owner import (AccountReceipt,Lease,FLAG,FILES,FIXTURE_MARKER,
                                state_digest,process_batch,after_fixture_ack)
from zenalgo_owner_publish import LocalGitTransport,PublicationHold,publish_fixture,REF
from test_core9b_owner import ready

REV='198f1d863521f8be855269e6cdfd3ca7fd69f36a'
PARENT='a'*40
AT=364100


def sample(side=1):
    st,d,a,q=ready('Starter',side)
    st['revision_sha']=REV
    st['fast_owner_scan']=dict(parent=st['updated'],revision=REV,closed_in_cycle=[])
    d['engine']['long']=70;d['engine']['short']=60
    return st,d,a,q


def row_book(k,t=363800,r=363900,bid=99.99,ask=100.01):
    return dict(symbol=k,via='push.depth.full',timestamp=t,received=r,bid1=bid,ask1=ask)


def feed(state):
    f=object.__new__(native.Market);f.now=state['updated'];f.limited=False
    def no_fetch(*a,**kw):raise AssertionError('network forbidden')
    f.get=no_fetch
    return f


def lease(state,acquired=363000):
    return Lease(PARENT,REV,state_digest(state),state['updated'],acquired)


def account(state,l,at=AT,marks=None,closed=(),**changes):
    data=dict(parent=l.parent,revision=l.revision,state_digest=l.state_digest,at_ms=at,
              funding_hour=at//3600000,managed=True,settled=True,closed_complete=True,
              marks={} if marks is None else marks,closed_in_cycle=tuple(closed))
    return AccountReceipt(**dict(data,**changes))


def two_symbols():
    st,d,a,_=sample()
    alias=deepcopy(d);alias['engine']['long']=60
    st['rows']['Y']=alias
    a2=deepcopy(a);a2['setup_id']='id-Y'
    st['scenarios']['Y']={'Starter/TV/1':a2}
    return st


def held(state,book,*,target_risk=3.):
    d=deepcopy(state['rows']['X'])
    d['vwap']=dict(anchors={'D':90});d['atr']=1.
    state['rows']['Y']=d
    q=dict(d['quote'],bid=book['bid1'],ask=book['ask1'],
           price=(book['bid1']+book['ask1'])/2)
    p=size(dict(d,risk_target=target_risk),d['quote'],100.)
    p.update(symbol='Y',opened=350,checked=state['updated'])
    p['unrealized']=exit_value(p,q['price'],q)[2]
    state['positions']['Y']=p
    return p


class Adapter(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{FLAG:'1','MOON_USED_ROUTE_RETRY':'false'})
        self.flags.start();self.addCleanup(self.flags.stop)

    def test_default_off_exact_no_owner_mutation(self):
        st,d,a,q=sample()
        before=deepcopy(st)
        with patch.dict(os.environ,{FLAG:'0'}):
            result=native.run_fast_owner(Path('/does-not-exist'),fixture_root=None,initial_receipt=None,
                     revision=REV,feed=None,account_source=None,transport=None,payload_builder=None,current_revision=None)
            self.assertEqual(result['status'],'OFF')
            self.assertEqual(native.run_fast_owner(Path('/does-not-exist'))['status'],'OFF')
            l=lease(st)
            with patch('zenalgo._admit',side_effect=AssertionError('OFF must not enter')):
                out,info=process_batch(st,feed(st),l,account(st,l),{'X':row_book('X')},lambda:AT,{},
                                       parent=PARENT,revision=REV)
            self.assertIsNone(out);self.assertEqual(info['status'],'OFF')
            with self.assertRaisesRegex(ValueError,'not authorized'):
                native._admit(st,feed(st),st['rows'],{'X':q},{'X':(100,1)},set(),False,
                              owner_clock=lambda:AT/1000,owner_book=lambda *a,**k:q)
        self.assertEqual(st,before)

    def test_actual_native_both_sides_no_network_and_idempotent_clock(self):
        for side in (-1,1):
            with self.subTest(side=side):
                st,_,_,_=sample(side);before=deepcopy(st);l=lease(st);seen={}
                with patch('zenalgo.refresh',side_effect=AssertionError('no network refresh')),patch(
                        'zenalgo._admit',wraps=native._admit) as call:
                    candidate,info=process_batch(st,feed(st),l,account(st,l),{'X':row_book('X')},lambda:AT,seen,
                                                 parent=PARENT,revision=REV)
                self.assertEqual(info['status'],'UNPUBLISHED_CANDIDATE')
                call.assert_called_once()
                self.assertEqual(st,before)
                p=candidate['positions']['X']
                self.assertEqual(p['side'],side);self.assertEqual(p['scenario']['setup_id'],'id')
                self.assertEqual(p['entry_cycle'],360);self.assertEqual(p['checked'],360);self.assertEqual(p['opened'],365)
                self.assertEqual(p['signal']['execution_review']['decision_to_fill_ms'],1100)
                self.assertEqual(candidate['used']['X'],300)
                self.assertEqual(candidate['closed'],before['closed'])
                self.assertLessEqual(p['risk'],C.RISK_MAX)
                second,again=process_batch(st,feed(st),l,account(st,l),{'X':row_book('X')},lambda:AT,seen,
                                           parent=PARENT,revision=REV)
                self.assertIsNone(second);self.assertEqual(again['status'],'NO_ADMISSION')

    def test_account_hold_consumes_fresh_observations(self):
        st,_,_,_=sample();l=lease(st);seen={}
        bad=account(st,l,managed=False)
        c,info=process_batch(st,feed(st),l,bad,{'X':row_book('X',363900,363950)},lambda:AT,seen,
                             parent=PARENT,revision=REV)
        self.assertIsNone(c);self.assertEqual(info['status'],'ACCOUNT_UNVERIFIED');self.assertEqual(seen,{'X':363900})
        c,info=process_batch(st,feed(st),l,account(st,l,at=364200),{'X':row_book('X',363850,363950)},lambda:364200,seen,
                             parent=PARENT,revision=REV)
        self.assertIsNone(c);self.assertEqual(info['status'],'NO_ADMISSION')
        c,info=process_batch(st,feed(st),l,account(st,l,at=364200),{'X':row_book('X',364000,364050)},lambda:364200,seen,
                             parent=PARENT,revision=REV)
        self.assertEqual(info['status'],'UNPUBLISHED_CANDIDATE')

    def test_invalidation_during_account_hold_blocks_same_scan_reclaim(self):
        st,_,_,_=sample();l=lease(st);seen={}
        bad=account(st,l,managed=False)
        invalid,info=process_batch(st,feed(st),l,bad,{'X':row_book('X',363800,363900,99.39,99.41)},
                                   lambda:AT,seen,parent=PARENT,revision=REV)
        self.assertEqual(info['status'],'UNPUBLISHED_RETIREMENT')
        self.assertFalse(invalid['positions'])
        l2=Lease('b'*40,REV,state_digest(invalid),invalid['updated'],AT)
        c,info=process_batch(invalid,feed(invalid),l2,account(invalid,l2,at=364300),
                             {'X':row_book('X',364200,364220)},lambda:364300,{},parent=l2.parent,revision=REV)
        self.assertIsNone(c);self.assertEqual(info['status'],'SCAN_INVALIDATED')

    def test_rank_order_and_new_position_mark_expires_before_second(self):
        st=two_symbols();l=lease(st);raw={'Y':row_book('Y',364050,364060),'X':row_book('X',363600,363650)}
        candidate,info=process_batch(st,feed(st),l,account(st,l),raw,lambda:AT,{},parent=PARENT,revision=REV)
        self.assertEqual([x['symbol'] for x in info['fills']],['X','Y'])
        # The second quote is still valid but the mark of the newly filled X
        # has become stale, so the next admission must not reuse stale free.
        for clock_values,code in (([AT]*5+[366000],'ACCOUNT_MARK'),
                                  ([AT]*5+[365100,365100,365200,365650],'OWNER_INVARIANT')):
            times=iter(clock_values);current=[AT]
            def clock():
                current[0]=next(times,current[0]);return current[0]
            c,info=process_batch(st,feed(st),l,account(st,l),raw,clock,{},parent=PARENT,revision=REV)
            self.assertEqual(list(c['positions']),['X'])
            self.assertEqual(info['receipts'][-1]['code'],code)

    def test_lease_binds_original_rank_tie_order_and_closed_set(self):
        st=two_symbols();st['rows']['Y']['engine']['long']=70;l=lease(st)
        changed=deepcopy(st);changed['rows']={k:changed['rows'][k] for k in ('Y','X')}
        out,info=process_batch(changed,feed(changed),l,account(changed,l),{},lambda:AT,{},parent=PARENT,revision=REV)
        self.assertIsNone(out);self.assertEqual(info['status'],'LEASE_OR_HANDOFF')
        st['fast_owner_scan']['closed_in_cycle']=['X'];l=lease(st)
        out,info=process_batch(st,feed(st),l,account(st,l),{'X':row_book('X')},lambda:AT,{},parent=PARENT,revision=REV)
        self.assertIsNone(out);self.assertEqual(info['status'],'CLOSED_SET_UNVERIFIED')
        out,info=process_batch(st,feed(st),l,account(st,l,closed=('X',)),{'X':row_book('X')},lambda:AT,{},parent=PARENT,revision=REV)
        self.assertIsNone(out);self.assertEqual(info['receipts'][0]['code'],'JUST_CLOSED')

    def test_active_account_limits_marks_pending_and_duplicate_funding(self):
        for case,code in (('risk_cap','RISK_CAP'),('risk_invalid','ACCOUNT_LIMITS'),('leverage','ACCOUNT_LIMITS'),('margin','ACCOUNT_LIMITS'),
                          ('stale_mark','ACCOUNT_MARK'),('crossed_stop','ACCOUNT_PENDING_PROTECTION'),
                          ('duplicate_funding','ACCOUNT_SETTLEMENT'),('future_funding','ACCOUNT_SETTLEMENT')):
            with self.subTest(case=case):
                st,_,_,_=sample();yb=row_book('Y')
                p=held(st,yb)
                if case=='risk_invalid':p['risk']=1
                if case=='leverage':p['leverage']=10
                if case=='margin':p['margin']=1
                if case=='stale_mark':p['unrealized']+=30
                if case=='crossed_stop':
                    yb=row_book('Y',bid=p['sl']-.01,ask=p['sl']+.02)
                    q=dict(st['rows']['Y']['quote'],bid=yb['bid1'],ask=yb['ask1'])
                    p['unrealized']=exit_value(p,(yb['bid1']+yb['ask1'])/2,q)[2]
                if case in ('duplicate_funding','future_funding'):
                    stamp=355 if case=='duplicate_funding' else 363
                    r=dict(at=stamp,cost=.1,rate=.001)
                    p['funding_events']=[r,r] if case=='duplicate_funding' else [r]
                    p['funding']=len(p['funding_events'])*.1
                    q=dict(st['rows']['Y']['quote'],bid=yb['bid1'],ask=yb['ask1'])
                    p['unrealized']=exit_value(p,(yb['bid1']+yb['ask1'])/2,q)[2]
                l=lease(st);marks={'Y':(p['opened'],[yb[x] for x in ('timestamp','received','bid1','ask1')])}
                before=deepcopy(st)
                out,info=process_batch(st,feed(st),l,account(st,l,marks=marks),{'X':row_book('X'),'Y':yb},
                                      lambda:AT,{},parent=PARENT,revision=REV)
                self.assertIsNone(out);self.assertEqual(st,before)
                result=info['receipts'][0]['code'] if case=='risk_cap' else info['status']
                self.assertEqual(result,code)


class FixtureWindow(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{FLAG:'1','MOON_USED_ROUTE_RETRY':'false'})
        self.flags.start();self.addCleanup(self.flags.stop)
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.repo=self.root/'repo';self.remote=self.root/'remote.git'
        self.runtime=self.root/'runtime';self.repo.mkdir();self.runtime.mkdir()
        (self.root/'.moon-owner-fixture').write_text(FIXTURE_MARKER)
        self.git('init','-q',str(self.repo));self.git('init','-q','--bare',str(self.remote))
        self.git('-C',str(self.repo),'-c','user.name=fixture','-c','user.email=fixture@example.invalid',
                 'commit','--allow-empty','-qm','base')
        parent=self.git('-C',str(self.repo),'rev-parse','HEAD').strip()
        self.git('-C',str(self.repo),'push','-q',str(self.remote),f'{parent}:{REF}')
        (self.runtime/'parent').write_text(parent+'\n')
        self.state,_,_,_=sample()
        for name,payload in self.payloads(self.state).items():(self.runtime/name).write_text(payload)
        self.transport=LocalGitTransport(self.repo,self.remote,fixture_root=self.root)
        self.ack=publish_fixture(self.runtime,self.transport,allow_local_fixture=True)
        self.at=363000
    def git(self,*args):
        return subprocess.check_output(['git',*args],text=True,stderr=subprocess.STDOUT)
    def payloads(self,state):
        return {FILES[0]:json.dumps(state,allow_nan=False),FILES[1]:json.dumps({'fixture':True,'positions':list(state['positions'])}),
                FILES[2]:json.dumps({'fixture':True,'events':state.get('fast_owner',{}).get('fills',[])})}
    def sleep(self,seconds):self.at+=round(seconds*1000)
    def books(self,root):
        return {'X':row_book('X',self.at-100,self.at-50)}
    def mark(self,st,l,now,raw):
        # Empty-account fixture: actual normal manage/settlement stage has no
        # positions to update. Never manufacture a held-position mark.
        return account(st,l,at=now)
    def run_owned(self,**changes):
        args=dict(fixture_root=self.root,initial_receipt=self.ack,revision=REV,feed=feed(self.state),
                  account_source=self.mark,transport=self.transport,payload_builder=self.payloads,
                  current_revision=lambda:REV,book_source=self.books,clock_ms=lambda:self.at,
                  sleep=self.sleep,max_ticks=2)
        args.update(changes)
        return native.run_fast_owner(self.runtime,**args)
    def test_real_local_git_commit_only_after_native_owner_and_exact_parent(self):
        before=self.transport.head()
        with patch('zenalgo.refresh',side_effect=AssertionError('no exchange refresh')):
            r=self.run_owned()
        self.assertEqual(r['status'],'WINDOW_COMPLETE')
        self.assertEqual(r['check_at_ms'],[363000,365000])
        self.assertEqual(r['receipts'][0]['status'],'NO_ADMISSION')
        committed=r['receipts'][1];self.assertEqual(committed['status'],'COMMITTED_LOCAL_FIXTURE')
        ack=committed['publication'];self.assertEqual(ack['parent'],before)
        self.assertEqual(self.transport.head(),ack['child'])
        state=json.loads((self.runtime/FILES[0]).read_text())
        self.assertEqual(list(state['positions']),['X']);self.assertEqual(state['closed'],self.state['closed'])
        remote=json.loads(self.git('-C',str(self.repo),'show',ack['child']+':'+FILES[0]))
        self.assertEqual(state,remote);self.assertEqual(state['fast_owner']['previous_parent'],before)
        self.ack=ack;self.state=state
        # Exact new opening remains authoritative after a runner restart.
        # No active management receipt exists in this fixture, so hold.
        next_window=self.run_owned(max_ticks=1)
        self.assertEqual(next_window['status'],'WINDOW_ALREADY_CLAIMED')
        self.assertEqual(self.transport.head(),ack['child'])

    def test_durable_invalidation_and_same_scan_restart_hold(self):
        def invalid_book(root):
            return {'X':row_book('X',self.at-100,self.at-50,99.39,99.41)}
        before=self.transport.head()
        r=self.run_owned(book_source=invalid_book)
        self.assertEqual(r['status'],'SCAN_INVALIDATED')
        self.assertEqual(r['receipts'][-1]['status'],'COMMITTED_LOCAL_FIXTURE')
        ack=r['receipts'][-1]['publication']
        self.assertNotEqual(ack['child'],before)
        current=json.loads((self.runtime/FILES[0]).read_text())
        self.assertTrue(current['fast_owner']['blocked_scan']);self.assertFalse(current['positions'])
        self.ack=ack;self.state=current
        result=self.run_owned(max_ticks=1)
        self.assertEqual(result['status'],'WINDOW_ALREADY_CLAIMED')
        self.assertEqual(self.transport.head(),ack['child'])

    def test_lost_ack_recovery_no_duplicate_remote_commit(self):
        push=self.transport.push
        def lost(parent,child):
            push(parent,child);raise PublicationHold('lost ack')
        with patch.object(self.transport,'push',side_effect=lost):
            result=self.run_owned()
        self.assertEqual(result['status'],'OWNER_OR_PUBLICATION_ERROR')
        self.assertFalse(any(x.get('status')=='COMMITTED_LOCAL_FIXTURE' for x in result['receipts']))
        child=self.transport.head();self.assertNotEqual(child,self.ack['child'])
        with patch.object(self.transport,'push',side_effect=AssertionError('duplicate push')):
            recovered=publish_fixture(self.runtime,self.transport,allow_local_fixture=True)
        self.assertEqual(recovered['child'],child)
        state=json.loads((self.runtime/FILES[0]).read_text());self.assertEqual(len(state['positions']),1)
        self.ack=recovered;self.state=state
        self.run_owned(max_ticks=1)
        self.assertEqual(self.transport.head(),child)
    def test_forged_ack_handoff_and_lock_hold(self):
        before=self.transport.head()
        bad=dict(self.ack,child='f'*40)
        self.assertEqual(self.run_owned(initial_receipt=bad,max_ticks=1)['status'],'PUBLICATION_LEASE')
        self.assertEqual(self.run_owned(current_revision=lambda:'b'*40,max_ticks=1)['status'],'LEASE_OR_HANDOFF')
        with (self.runtime/'.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(self.run_owned(max_ticks=1)['status'],'OWNER_BUSY')
        self.assertEqual(self.transport.head(),before)
    def test_symlink_fixture_rejected(self):
        lock=self.runtime/'.lock'
        target=self.root/'target';target.write_text('do not touch')
        lock.symlink_to(target)
        self.assertEqual(self.run_owned(max_ticks=1)['status'],'FIXTURE_AUTHORITY')
        self.assertEqual(target.read_text(),'do not touch')


if __name__=='__main__':unittest.main()
