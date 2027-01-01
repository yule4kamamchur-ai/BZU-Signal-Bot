"""Independent local durable authority: actual native decisions, SQLite and Git."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import zenalgo as native
from zenalgo_owner_server import encode
from zenalgo_owner_publish import LocalGitTransport, FILES, REF, FIXTURE_MARKER, PublicationHold
from zenalgo_owner_journal import OwnerJournal, FLAG, JournalHold
from test_core102_owner_management import sample_with_held, evidence, tick, base


def complete_fixture(s):
    s.update(health={},interval=120,expected=7,stats=native.stats(s))
    for d in s['rows'].values():
        d.setdefault('status', 'READY')
        d['quote'].setdefault('tick',.01)
    return s


class JournalTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        (self.root/'.moon-owner-fixture').write_text(FIXTURE_MARKER)
        checkout=self.root/'checkout'
        checkout.mkdir()
        remote=self.root/'bare.git'
        import subprocess
        for args in (['git','init','-q',str(checkout)],['git','init','--bare','-q',str(remote)]):
            subprocess.run(args,check=True,capture_output=True)
        self.transport=LocalGitTransport(checkout,remote,fixture_root=self.root)
        g=self.transport._git
        g(['-c','user.name=test','-c','user.email=test@example.invalid','commit','--allow-empty','-qm','base'])
        parent=g(['rev-parse','HEAD']).decode().strip()
        self.state,self.position=sample_with_held()
        self.position["signal"]={"system":"Starter","family":"TV"}
        complete_fixture(self.state)
        self.data=encode(self.state)
        self.anchor=self.transport.build(parent,self.data)
        g(['push',str(remote),self.anchor+':'+REF])
        self.flags=patch.dict(os.environ,{FLAG:'1','MOON_FAST_OWNER_ENABLED':'1',
                  'MOON_FAST_OWNER_MANAGEMENT_ENABLED':'1','MOON_USED_ROUTE_RETRY':'false'})
        self.flags.start();self.addCleanup(self.flags.stop)
        self.now=363000
        self.journal=OwnerJournal(self.root,allow_local_fixture=True,clock_ms=lambda:self.now)
        self.journal.seed(self.transport,self.anchor)
        self.ticket=self.journal.claim(0,base.REV,360000)
        y=base.row_book('Y',bid=self.position['sl']-.02,ask=self.position['sl']+.02)
        self.raw={'X':base.row_book('X'),'Y':y}
        self.proof={'Y':evidence('Y',self.position,base.AT,tick(y))}
        self.now=base.AT

    def fresh_instance(self):
        return OwnerJournal(self.root,allow_local_fixture=True,clock_ms=lambda:self.now)

    def native_stop_admit(self,j=None):
        j=j or self.journal
        return j.tick(self.ticket,0,'stop-admit',base.feed(self.state),self.raw,self.proof,{},{})

    def test_actual_stop_and_admission_durable_before_publication(self):
        r=self.native_stop_admit()
        self.assertEqual(r['generation'],1)
        recovered=self.fresh_instance().load()
        s=json.loads(recovered['payloads'][FILES[0]])
        self.assertEqual(s['closed'][-1]['reason'],'STOP')
        self.assertEqual(list(s['positions']),['X'])
        self.assertEqual(len(s['closed']),1)
        self.assertEqual(self.transport.head(),self.anchor)
        self.assertEqual(recovered['pending'],1)
        with patch('zenalgo_owner_journal.decide',side_effect=AssertionError('duplicate computation')):
            self.assertEqual(self.native_stop_admit(self.fresh_instance()),r)
        self.assertEqual(self.fresh_instance().load()['generation'],1)
        self.assertEqual(self.journal.publish_next(self.transport)['generation'],1)
        self.assertEqual(self.journal.load()['pending'],0)
        self.assertIsNone(self.journal.publish_next(self.transport))

    def test_missing_funding_holds_no_commit(self):
        out=self.journal.tick(self.ticket,0,'missing-proof',base.feed(self.state),self.raw,{}, {},{})
        self.assertEqual(out['status'],'NO_COMMIT')
        self.assertEqual(self.journal.load()['generation'],0)
        self.assertEqual(self.transport.head(),self.anchor)

    def test_conflicting_retry_and_expired_lease_fail_closed(self):
        self.native_stop_admit()
        altered=deepcopy(self.raw)
        altered['X']['received']+=1
        with self.assertRaisesRegex(JournalHold,'EVENT_CONFLICT'):
            self.journal.tick(self.ticket,0,'stop-admit',base.feed(self.state),altered,self.proof,{}, {})
        self.now=480000
        with self.assertRaisesRegex(JournalHold,'LEASE_OR_FENCE'):
            self.journal.tick(self.ticket,1,'expired',base.feed(self.state),self.raw,self.proof,{}, {})
        self.assertEqual(self.journal.load()['generation'],1)

    def test_restart_cannot_reclaim_window_and_stale_writer_fenced(self):
        recovered=self.fresh_instance()
        with self.assertRaises(JournalHold):recovered.claim(0,base.REV,360000)
        self.now=480100
        next_ticket=recovered.claim(0,base.REV,480000)
        with self.assertRaisesRegex(JournalHold,'LEASE_OR_FENCE'):
            self.journal.tick(self.ticket,0,'stale',base.feed(self.state),self.raw,self.proof,{}, {})
        self.assertNotEqual(next_ticket.token,self.ticket.token)
        self.assertEqual(recovered.load()['generation'],0)

    def test_failed_transaction_rollback_no_financial_mutation(self):
        with patch.object(self.journal,'_insert_transition',side_effect=RuntimeError('power loss before commit')):
            with self.assertRaises(RuntimeError):self.native_stop_admit()
        self.assertEqual(self.fresh_instance().load()['generation'],0)
        self.assertEqual(self.fresh_instance().load()['pending'],0)
        self.assertEqual(self.native_stop_admit()['generation'],1)

    def test_lost_git_ack_recovers_same_child_not_second_event(self):
        saved=self.native_stop_admit()
        real_push=self.transport.push
        def lost(*a):
            real_push(*a)
            raise PublicationHold('ACK_LOST')
        with patch.object(self.transport,'push',side_effect=lost):
            with self.assertRaises(PublicationHold):self.journal.publish_next(self.transport)
        child=self.transport.head()
        self.assertNotEqual(child,self.anchor)
        self.assertEqual(self.fresh_instance().load()['pending'],1)
        with patch.object(self.transport,'push',side_effect=AssertionError('retry already-pushed child')):
            out=self.fresh_instance().publish_next(self.transport)
        self.assertEqual(out['child'],child)
        self.assertEqual(saved['generation'],out['generation'])
        self.assertEqual(self.fresh_instance().load()['pending'],0)

    def test_competing_same_generation_never_two_commits(self):
        import concurrent.futures
        gate=threading.Barrier(2)
        from zenalgo_owner_server import decide
        def coordinated(*a,**kw):
            val=decide(*a,**kw)
            gate.wait(timeout=5)
            return val
        def task(i):
            try:return self.journal.tick(self.ticket,0,'race-'+str(i),base.feed(self.state),self.raw,self.proof,{}, {})
            except JournalHold as e:return str(e)
        with patch('zenalgo_owner_journal.decide',side_effect=coordinated):
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                results=list(pool.map(task,(1,2)))
        self.assertEqual(sum(isinstance(r,dict) for r in results),1)
        self.assertIn('STALE_GENERATION',results)
        self.assertEqual(self.journal.load()['generation'],1)
        self.assertEqual(self.journal.load()['pending'],1)

    def test_next_scan_commits_before_git_and_projection_stays_ordered(self):
        self.native_stop_admit()
        self.now=480100
        t=self.journal.claim(1,base.REV,480000)
        s=json.loads(self.journal.load()['payloads'][FILES[0]])
        s['updated']=480
        s['fast_owner_scan']=dict(parent=480,revision=base.REV,closed_in_cycle=[])
        s.pop('fast_owner_management',None)
        self.assertEqual(self.journal._commit_precomputed_fixture(t,1,s,'next-scan')['generation'],2)
        self.assertEqual(self.transport.head(),self.anchor)
        p1=self.journal.publish_next(self.transport)
        p2=self.journal.publish_next(self.transport)
        self.assertEqual(p1['generation'],1)
        self.assertEqual(p2['generation'],2)
        self.assertEqual(p2['parent'],p1['child'])
        self.assertEqual(self.transport.head(),p2['child'])

    def test_abrupt_process_death_rolls_back_uncommitted_generation(self):
        import multiprocessing
        def crash():
            j=self.fresh_instance()
            insert=j._insert_transition
            def kill_after_insert(*a):
                insert(*a)
                os._exit(23)
            with patch.object(j,'_insert_transition',side_effect=kill_after_insert):
                self.native_stop_admit(j)
        p=multiprocessing.get_context('fork').Process(target=crash)
        p.start();p.join(8)
        self.assertEqual(p.exitcode,23)
        self.assertEqual(self.fresh_instance().load()['generation'],0)
        self.assertEqual(self.fresh_instance().load()['pending'],0)
        self.assertEqual(self.native_stop_admit()['generation'],1)

    def test_abrupt_death_after_commit_recovers_exact_event(self):
        import multiprocessing
        def crash():
            self.native_stop_admit(self.fresh_instance())
            os._exit(24)
        p=multiprocessing.get_context('fork').Process(target=crash)
        p.start();p.join(8)
        self.assertEqual(p.exitcode,24)
        self.assertEqual(self.fresh_instance().load()['generation'],1)
        with patch('zenalgo_owner_journal.decide',side_effect=AssertionError('duplicate after crash')):
            receipt=self.native_stop_admit(self.fresh_instance())
        self.assertEqual(receipt['generation'],1)
        self.assertEqual(self.transport.head(),self.anchor)

    def test_delayed_projection_does_not_hold_owner_write_transaction(self):
        import concurrent.futures,time
        self.native_stop_admit()
        entered=threading.Event();resume=threading.Event()
        push=self.transport.push
        def wait(*a):
            entered.set()
            if not resume.wait(8):raise AssertionError('owner blocked by projection')
            push(*a)
        with patch.object(self.transport,'push',side_effect=wait), concurrent.futures.ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.journal.publish_next,self.transport)
            try:
                self.assertTrue(entered.wait(5))
                self.now=480100
                t=self.journal.claim(1,base.REV,480000)
                s=json.loads(self.journal.load()['payloads'][FILES[0]])
                s['updated']=480
                s['fast_owner_scan']=dict(parent=480,revision=base.REV,closed_in_cycle=[])
                s.pop('fast_owner_management',None)
                start=time.monotonic()
                result=self.journal._commit_precomputed_fixture(t,1,s,'scan-during-projection')
                self.assertLess(time.monotonic()-start,3)
                self.assertEqual(result['generation'],2)
                self.assertEqual(self.transport.head(),self.anchor)
            finally:resume.set()
            self.assertEqual(future.result(8)['generation'],1)
        self.assertEqual(self.journal.publish_next(self.transport)['generation'],2)

    def test_delayed_decision_cannot_commit_after_deadline(self):
        from zenalgo_owner_server import decide
        def delayed(*a,**kw):
            result=decide(*a,**kw)
            self.now+=3000
            return result
        with patch('zenalgo_owner_journal.decide',side_effect=delayed):
            with self.assertRaisesRegex(JournalHold,'DECISION_COMMIT_DEADLINE'):
                self.native_stop_admit()
        self.assertEqual(self.journal.load()['generation'],0)

    def test_ordinary_candidate_rejects_lost_position_fake_balance_and_mutated_identity(self):
        self.native_stop_admit()
        self.now=480100
        t=self.journal.claim(1,base.REV,480000)
        s=json.loads(self.journal.load()['payloads'][FILES[0]])
        s['updated']=480
        s['fast_owner_scan']=dict(parent=480,revision=base.REV,closed_in_cycle=[])
        s.pop('fast_owner_management',None)
        with self.assertRaisesRegex(JournalHold,'ORDINARY_NATIVE_CYCLE_REQUIRED'):
            self.journal.commit_scan(t,1,s,'caller-built')
        def fake_mark(q):
            q['positions']['X']['unrealized']=500
            q['stats'].update(native.stats(deepcopy(q)))
        for name,mutate,reason in (
            ('peak',fake_mark,'PEAK_MDD_RECONCILIATION'),
            ('erase',lambda q:q['positions'].clear(),'MISSING_HELD_CLOSE'),
            ('cash',lambda q:q['stats'].__setitem__('balance',q['stats']['balance']+500),'ACCOUNT_RECONCILIATION'),
            ('qty',lambda q:q['positions']['X'].__setitem__('qty',3),'HELD_FINANCIAL_IDENTITY'),
            ('closure',lambda q:q['closed'].append(deepcopy(q['closed'][-1])),'DUPLICATE_CLOSE')):
            q=deepcopy(s);mutate(q)
            with self.subTest(name=name),self.assertRaisesRegex(JournalHold,reason):
                self.journal._commit_precomputed_fixture(t,1,q,'malformed-'+name)
            self.assertEqual(self.journal.load()['generation'],1)
        self.assertEqual(self.journal._commit_precomputed_fixture(t,1,s,'valid-next')['generation'],2)

    def test_actual_native_full_scan_from_durable_state(self):
        from zenalgo_fixture import Fixture
        import subprocess
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'GITHUB_SHA':base.REV}):
            root=Path(tmp);(root/'.moon-owner-fixture').write_text(FIXTURE_MARKER)
            checkout=root/'checkout';remote=root/'remote.git'
            subprocess.run(['git','init','-q',str(checkout)],check=True,capture_output=True)
            subprocess.run(['git','init','--bare','-q',str(remote)],check=True,capture_output=True)
            tran=LocalGitTransport(checkout,remote,fixture_root=root)
            g=tran._git
            g(['-c','user.name=test','-c','user.email=test@example.invalid','commit','--allow-empty','-qm','base'])
            parent=g(['rev-parse','HEAD']).decode().strip()
            start=1798462805
            st=native.fresh()
            native.cycle(st,Fixture(start))
            st['mode']='PAPER'
            payloads=encode(st)
            anchor=tran.build(parent,payloads)
            g(['push',str(remote),anchor+':'+REF])
            now=[start*1000]
            j=OwnerJournal(root,allow_local_fixture=True,clock_ms=lambda:now[0])
            j.seed(tran,anchor)
            now[0]=(start+120)*1000
            owner=j.claim(0,base.REV,now[0])
            feed=Fixture(start+120)
            with patch('zenalgo.cycle',wraps=native.cycle) as cycle:
                r=j.run_scan(owner,0,'native-ordinary',feed)
                cycle.assert_called_once()
                self.assertEqual(j.run_scan(owner,0,'native-ordinary',Fixture(start+120)),r)
                cycle.assert_called_once()
            self.assertEqual(j.load()['generation'],1)
            self.assertEqual(json.loads(j.load()['payloads'][FILES[0]])['updated'],start+120)
            self.assertEqual(tran.head(),anchor)
            self.assertEqual(j.publish_next(tran)['generation'],1)

    def test_off_and_untrusted_path_fail(self):
        with patch.dict(os.environ,{FLAG:'0'}):
            with self.assertRaisesRegex(JournalHold,'OFF'):self.fresh_instance()
        with self.assertRaisesRegex(JournalHold,'LOCAL_FIXTURE_REQUIRED'):
            OwnerJournal(self.root,allow_local_fixture=False)
        self.assertEqual(self.transport.head(),self.anchor)


if __name__=='__main__':unittest.main()
