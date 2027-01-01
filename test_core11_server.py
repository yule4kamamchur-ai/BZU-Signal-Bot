import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from zenalgo_owner_server import Origin, FILES, SCAN, MAIN, REF, PublicationHold, clock, decide, continue_scan
from test_core102_owner_management import base, sample_with_held, evidence, tick


class GitRace(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        prev=os.getcwd()
        self.addCleanup(os.chdir,prev)
        os.chdir(tmp.name)
        self.repo=Origin('0'*40)
        git=self.repo.git
        git('init','-q')
        git('config','user.email','owner@example.invalid')
        git('config','user.name','test')
        git('init','--bare','-q','remote.git')
        git('remote','add','origin',str(Path('remote.git').resolve()))
        git('commit','-qm','initial','--allow-empty')
        self.repo.revision=git('rev-parse','HEAD').decode().strip()
        self.data={k:b'{}' for k in FILES}
        self.scan=self.repo.prepare(self.repo.revision,self.data,SCAN)
        git('push','origin','HEAD:'+MAIN,self.scan+':'+REF)
        self.limit=clock()+60000

    def test_race_recovery_and_new_scan(self):
        r=self.repo
        claimed=r.claim(self.scan,self.data,self.limit)
        with self.assertRaisesRegex(PublicationHold,'FENCED'):
            r.claim(self.scan,self.data,self.limit)
        with self.assertRaisesRegex(PublicationHold,'ALREADY_CLAIMED'):
            r.claim(claimed,self.data,self.limit)
        child=r.prepare(claimed,self.data,'first event')
        push=r.push
        def lost(*args):
            push(*args)
            raise PublicationHold('LOST_ACK')
        with patch.object(r,'push',side_effect=lost) as op:
            self.assertEqual(r.publish(claimed,child,self.limit),child)
            self.assertEqual(r.publish(claimed,child,self.limit),child)
            self.assertEqual(op.call_count,1)
        next_scan=r.prepare(child,self.data,SCAN)
        r.publish(child,next_scan,self.limit)
        stale=r.prepare(child,self.data,'late')
        with self.assertRaisesRegex(PublicationHold,'FENCED'):
            r.publish(child,stale,self.limit)
        self.assertEqual(r.head(),next_scan)

    def test_mismatch_and_expiry(self):
        with self.assertRaisesRegex(PublicationHold,'SCAN_MISMATCH'):
            self.repo.claim(self.scan,dict.fromkeys(FILES,b'bad'),self.limit)
        with self.assertRaisesRegex(PublicationHold,'LEASE_EXPIRED'):
            self.repo.claim(self.scan,self.data,0)
        self.assertEqual(self.repo.head(),self.scan)


    def test_window_real_ref_no_reclaim_after_restart(self):
        import json
        from zenalgo_market import Market
        from zenalgo import fresh
        r=self.repo
        st=fresh()
        st.update(updated=360,mode='PAPER',rows={},scenarios={},revision_sha=r.revision,
                  fast_owner_scan=dict(parent=360,revision=r.revision,closed_in_cycle=[]))
        data=dict(self.data)
        data[FILES[0]]=json.dumps(st).encode()
        scan=r.prepare(self.scan,data,SCAN)
        r.publish(self.scan,scan,self.limit)
        root=Path('runtime')
        root.mkdir()
        for k,v in data.items():(root/k).write_bytes(v)
        (root/'parent').write_text(scan)
        now=[474000]
        def advance(seconds):
            now[0]+=round(seconds*1000)
        repo='yule4kamamchur-ai/BZU-Signal-Bot'
        git=r.git
        def guarded(*args,**kwargs):
            if args[0]=='remote':return ('https://github.com/'+repo).encode()
            return git(*args,**kwargs)  # actual origin remains a temporary local bare repo
        env=dict(MOON_HOSTED_OWNER='1',MOON_FAST_OWNER_ENABLED='1',MOON_FAST_OWNER_MANAGEMENT_ENABLED='1',
                 GITHUB_REF=MAIN,GITHUB_JOB='continue-paper',GITHUB_REPOSITORY=repo,GITHUB_SHA=r.revision)
        with (patch.dict(os.environ,env),patch('zenalgo_owner_server.Origin',return_value=r),
              patch.object(r,'git',side_effect=guarded),
              patch('zenalgo_owner_server.clock',lambda:now[0]),
              patch('zenalgo_owner_server.time.sleep',advance)):
            result=continue_scan(root,Market(360),lambda *args:{})
            self.assertEqual(result['checks'],[474000,476000,478000])
            self.assertEqual(result['parent'],r.head())
            self.assertEqual(result['acknowledgements'],[])
            now[0]=479000
            with self.assertRaisesRegex(PublicationHold,'ALREADY_CLAIMED'):
                continue_scan(root,Market(360),lambda *args:{})


class Native(unittest.TestCase):
    def test_default_off(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(continue_scan(None,None,None),{'status':'OFF'})

    @patch.dict(os.environ,MOON_FAST_OWNER_ENABLED='1',MOON_FAST_OWNER_MANAGEMENT_ENABLED='1')
    def test_stop_admit_and_missing_funding(self):
        s,p=sample_with_held()
        y=base.row_book('Y',bid=p['sl']-.02,ask=p['sl']+.02)
        raw={'X':base.row_book('X'),'Y':y}
        def run(proof):
            return decide(s,base.lease(s),base.feed(s),raw,proof,{},{},base.AT,lambda:base.AT)[0]
        self.assertIsNone(run({}))
        candidate=run({'Y':evidence('Y',p,base.AT,tick(y))})
        self.assertEqual(list(candidate['positions']),['X'])
        self.assertEqual(candidate['closed'][-1]['reason'],'STOP')
        self.assertEqual(list(s['positions']),['Y'])

    def test_distinct_stop_actions(self):
        from zenalgo_adapter import journal
        p=dict(symbol='SOL_USDT',opened=100,side=1,announced=True,initial_sl=90,sl=100,
               owner_last_bbo_ms=124500,stop_reason='BE_STOP')
        s=dict(updated=120,positions={'SOL_USDT':p},closed=[])
        journal(s,owner_tick=True)
        p.update(sl=105,stop_reason='PROFIT_LOCK_STOP',owner_last_bbo_ms=126000)
        journal(s,owner_tick=True)
        journal(s,owner_tick=True)
        self.assertEqual([r['when'] for r in s['notifications']],[124500,126000])
        self.assertEqual(len(set(r['id'] for r in s['notifications'])),2)
