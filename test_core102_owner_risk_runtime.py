"""Independent actual CORE10.2 owner management/admission/publication fixtures.

No caller-supplied AccountReceipt; the real owner derives it after native
position replay. All data and local Git repos are deterministic disposable
fixtures, never Active PAPER.
"""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import os
import subprocess

import zenalgo as native
from zenalgo_engine import exit_value
from zenalgo_fast_owner import Lease,state_digest,manage_account,process_batch,FILES,FIXTURE_MARKER
from zenalgo_owner_publish import LocalGitTransport,PublicationHold,publish_fixture,REF
from test_core101_owner_risk_contract import fixture,held,loss
from research.mike_core101.owner_risk_contract import accounting,valid_entry_account,bbo
from test_core102_native_risk import replay_evidence

REV='a8da0ab290e26c1f0f56d768497b71b02e800835';PARENT='a'*40
HELD='SOL_USDT';CANDIDATE='LINK_USDT'
FLAGS={'MOON_FAST_OWNER_ENABLED':'1','MOON_FAST_OWNER_MANAGEMENT_ENABLED':'1',
       'MOON_CLOSE_CHRONOLOGY_TELEMETRY':'1','MOON_POSITION_REVIEW_V2':'0','MOON_SNAPSHOT_BBO_PROTECTION':'0',
       'MOON_USED_ROUTE_RETRY':'false'}


def book(k,t,r,bid,ask):return dict(symbol=k,via='push.depth.full',timestamp=t,received=r,bid1=bid,ask1=ask)


def tick(raw):return [raw['timestamp'],raw['received'],raw['bid1'],raw['ask1']]


def managed_fixture(side=1):
    st=fixture((CANDIDATE,90,-side));st['revision_sha']=REV
    p=held(st,HELD,side)
    # Real held identity and executed scenario rather than a stray ready
    # scenario on the same symbol. Existing executed plan was already consumed.
    p['signal']=dict(system='Starter',family='TV',regime='ALIGNED',session='US')
    p['scenario']=dict(setup_id='prior-holding',current_state='MANAGING',state_history=[])
    st['scenarios'][HELD]={};st['used'][HELD]=300
    for d in st['rows'].values():d.update(vwap=dict(anchors={'D':100.}),atr=1.)
    loss(st,-57.2);st['closed'][0]['signal']=dict(system='History',family='TV',regime='ALIGNED',session='US')
    st['fast_owner_scan']=dict(parent=st['updated'],revision=REV,closed_in_cycle=[])
    return st


def raw_pair(side,at,*,stop=False):
    if stop:
        sl=100-2*side;mid=sl+.005*side # executable side crosses, not mid
    else:mid=100-.9*side
    t=at-100;r=at-50
    return {HELD:book(HELD,t,r,mid-.01,mid+.01),
            CANDIDATE:book(CANDIDATE,t,r,99.99,100.01)}


def exact_source(state,raw,at):
    return {k:replay_evidence(p,tick(raw[k]),at) for k,p in state['positions'].items() if k in raw}


def lease(st,acquired,parent=PARENT):return Lease(parent,REV,state_digest(st),st['updated'],acquired)


def feed(st):
    f=object.__new__(native.Market);f.now=st['updated'];f.limited=0
    f.get=lambda *_,**__: (_ for _ in ()).throw(AssertionError('no network'))
    return f


def owner_step(st,l,raw,at,*,management_seen=None,admission_seen=None,evidence=None):
    sm={} if management_seen is None else management_seen
    sa={} if admission_seen is None else admission_seen
    if evidence is None:evidence=exact_source(st,raw,at)
    managed,account,info=manage_account(st,l,raw,evidence,at,sm,parent=l.parent,revision=REV)
    if managed is None:return None,info,None
    post=Lease(l.parent,l.revision,state_digest(managed),l.updated,l.acquired_ms)
    cand,admit=process_batch(managed,feed(st),post,account,raw,lambda:at,sa,parent=l.parent,revision=REV)
    return (cand if cand is not None else managed),info,admit


class TestCore102ManagedAccount(TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,FLAGS);self.flags.start();self.addCleanup(self.flags.stop)
        self.no_network=patch('zenalgo_market.Market.get',side_effect=AssertionError('network forbidden'));self.no_network.start();self.addCleanup(self.no_network.stop)

    def test_actual_moving_adverse_position_blocks_size_then_stop_releases_only_once(self):
        for side in(-1,1):
            with self.subTest(side=side):
                st=managed_fixture(side);before=deepcopy(st);l=lease(st,363500)
                sm={};sa={};raw=raw_pair(side,364100)
                work,management,admit=owner_step(st,l,raw,364100,management_seen=sm,admission_seen=sa)
                self.assertEqual(management['status'],'MANAGED_OWNER_CANDIDATE')
                self.assertEqual(admit['status'],'NO_ADMISSION');self.assertIn(dict(symbol=CANDIDATE,code='SIZE'),admit['receipts'])
                self.assertEqual(st,before);self.assertEqual(work['closed'],st['closed'])
                p=work['positions'][HELD];self.assertEqual(p['checked'],364)
                self.assertEqual(p['owner_last_bbo_ms'],364000);self.assertEqual(work['updated'],360)
                self.assertLess(work['stats']['free'],st['stats']['free'])
                q=bbo(st['rows'][HELD]['quote'],tick(raw[HELD]));self.assertAlmostEqual(p['unrealized'],exit_value(p,q['price'],q)[2])
                self.assertTrue(valid_entry_account(work))
                # Treat this detached state as the next acknowledged fixture
                # generation; the local CAS case below proves actual commit.
                l2=lease(work,364100,'b'*40);raw2=raw_pair(side,366100,stop=True)
                final,managed2,admit2=owner_step(work,l2,raw2,366100,management_seen=sm,admission_seen=sa)
                self.assertEqual(managed2['management'][0]['code'],'STOP')
                self.assertEqual(admit2['status'],'UNPUBLISHED_CANDIDATE')
                self.assertIn(dict(symbol=HELD,code='JUST_CLOSED'),admit2['receipts'])
                self.assertEqual([p['symbol'] for p in final['closed'][len(st['closed']):]],[HELD])
                self.assertEqual(list(final['positions']),[CANDIDATE]);self.assertEqual(final['closed'][:-1],before['closed'])
                self.assertEqual(final['fast_owner_scan']['closed_in_cycle'],[HELD]);self.assertEqual(final['closed'][-1]['scenario']['current_state'],'CLOSED')
                self.assertEqual(final['closed'][-1]['close_chronology']['basis'],'VERIFIED_BBO')
                self.assertTrue(valid_entry_account(final))
                close=final['closed'][-1]
                self.assertAlmostEqual(close['net'],side*(close['exit']-close['entry'])*close['qty']-close['entry_fee']-close['exit_fee']-close['funding'])
                # A subsequent same-scan fresh held observation cannot reopen
                # SOL, cannot duplicate close and manages newly opened LINK.
                l3=lease(final,366100,'c'*40)
                raw3={HELD:book(HELD,368000,368050,99.99,100.01),CANDIDATE:book(CANDIDATE,368000,368050,99.99,100.01)}
                nxt,managed3,admit3=owner_step(final,l3,raw3,368100,management_seen=sm,admission_seen=sa)
                self.assertEqual(managed3['status'],'MANAGED_OWNER_CANDIDATE')
                self.assertIn(dict(symbol=HELD,code='JUST_CLOSED'),admit3['receipts'])
                self.assertEqual(nxt['closed'],final['closed']);self.assertEqual(nxt['positions'][CANDIDATE]['checked'],368)
                self.assertEqual(nxt['fast_owner_scan']['closed_in_cycle'],[HELD])

    def test_verified_stop_persists_partial_when_second_quote_or_funding_missing(self):
        for missing_funding in (False,True):
            with self.subTest(missing_funding=missing_funding):
                st=managed_fixture(1);p=held(st,'SUI_USDT',-1)
                p['signal']=dict(system='Starter',family='TV',regime='ALIGNED',session='US')
                st['rows']['SUI_USDT'].update(vwap=dict(anchors={'D':100.}),atr=1.)
                loss(st,-45.);st['closed'][0]['signal']=dict(system='History',family='TV',regime='ALIGNED',session='US')
                before=deepcopy(st);l=lease(st,363500);raw=raw_pair(1,364100,stop=True)
                if missing_funding:raw['SUI_USDT']=book('SUI_USDT',364000,364050,99.99,100.01)
                evidence=exact_source(st,raw,364100)
                if missing_funding:evidence['SUI_USDT']=replace(evidence['SUI_USDT'],funding_complete=False)
                partial,account,info=manage_account(st,l,raw,evidence,364100,{},parent=PARENT,revision=REV)
                self.assertEqual(info['status'],'PROTECTIVE_ONLY_PARTIAL');self.assertIsNone(account)
                self.assertEqual(info['missing']['SUI_USDT'],'OWNER_FUNDING_FRONTIER' if missing_funding else 'OWNER_MANAGEMENT_FRONTIER')
                self.assertNotIn(HELD,partial['positions']);self.assertEqual(partial['positions']['SUI_USDT'],before['positions']['SUI_USDT'])
                self.assertEqual(partial['closed'][:-1],before['closed']);self.assertEqual(partial['closed'][-1]['reason'],'STOP')
                self.assertEqual(partial['fast_owner_scan']['closed_in_cycle'],[HELD])
                self.assertFalse(partial['fast_owner_management']['complete']);self.assertEqual(partial['fast_owner_management']['equity_mark_quality'],'PARTIAL')
                for k in ('equity','pnl','free'):self.assertIsNone(partial['stats'][k])
                self.assertEqual(partial['stats']['equity_mark_quality'],'PARTIAL')
                self.assertEqual((partial['peak'],partial['mdd']),(before['peak'],before['mdd']))
                self.assertEqual(partial.get('attribution'),before.get('attribution'));self.assertEqual(st,before)
                detached=lease(partial,l.acquired_ms)
                admitted,r=process_batch(partial,feed(st),detached,None,raw,lambda:364100,{},parent=PARENT,revision=REV)
                self.assertIsNone(admitted);self.assertEqual(r['status'],'ACCOUNT_UNVERIFIED')
                # Only a later full fresh witness can reuse real released risk.
                raw2=raw_pair(1,366100,stop=True);raw2['SUI_USDT']=book('SUI_USDT',366000,366050,99.99,100.01)
                work,complete,after=owner_step(partial,lease(partial,364100,'b'*40),raw2,366100)
                self.assertEqual(complete['status'],'MANAGED_OWNER_CANDIDATE')
                self.assertTrue(work['fast_owner_management']['complete']);self.assertIsNotNone(work['stats']['equity'])
                self.assertEqual(after['status'],'UNPUBLISHED_CANDIDATE');self.assertIn(CANDIDATE,work['positions'])
                self.assertEqual(work['positions']['SUI_USDT']['checked'],366)
                self.assertEqual(work['closed'],partial['closed']);self.assertIn(dict(symbol=HELD,code='JUST_CLOSED'),after['receipts'])

    def test_verified_be_upgrade_persists_partial_without_account_authorization(self):
        for side in(-1,1):
            with self.subTest(side=side):
                st=managed_fixture(side);p=held(st,'SUI_USDT',-side)
                p['signal']=dict(system='Starter',family='TV',regime='ALIGNED',session='US')
                st['rows']['SUI_USDT'].update(vwap=dict(anchors={'D':100.}),atr=1.)
                before=deepcopy(st);mid=100+3*side
                raw=raw_pair(side,364100);raw[HELD]=book(HELD,364000,364050,mid-.01,mid+.01)
                partial,account,info=manage_account(st,lease(st,363500),raw,exact_source(st,raw,364100),364100,{},parent=PARENT,revision=REV)
                self.assertEqual(info['status'],'PROTECTIVE_ONLY_PARTIAL');self.assertIsNone(account)
                self.assertEqual(partial['positions'][HELD]['stop_reason'],'BE_STOP')
                self.assertGreater(side*(partial['positions'][HELD]['sl']-before['positions'][HELD]['sl']),0)
                self.assertEqual(partial['positions']['SUI_USDT'],before['positions']['SUI_USDT'])
                self.assertEqual(partial['closed'],before['closed']);self.assertIsNone(partial['stats']['free'])
                self.assertEqual((partial['peak'],partial['mdd']),(before['peak'],before['mdd']))

    def test_duplicate_settlement_receipt_and_old_book_do_not_advance_state(self):
        st=managed_fixture(-1);l=lease(st,363500);raw=raw_pair(-1,364100)
        evidence=exact_source(st,raw,364100);evidence[HELD]=replace(evidence[HELD],settlements=((363,.001),(363,.001)))
        before=deepcopy(st);seen={}
        managed,account,info=manage_account(st,l,raw,evidence,364100,seen,parent=PARENT,revision=REV)
        self.assertIsNone(managed);self.assertIsNone(account);self.assertEqual(info['status'],'OWNER_SETTLEMENT');self.assertEqual(st,before)
        # Failed but genuine received quote stays consumed. Replacing with
        # older clock cannot create a later favorable risk admission.
        old=deepcopy(raw);old[HELD]['timestamp']-=20
        managed,account,info=manage_account(st,l,old,exact_source(st,old,364200),364200,seen,parent=PARENT,revision=REV)
        self.assertIsNone(managed);self.assertEqual(info['status'],'OWNER_MANAGEMENT_FRONTIER');self.assertEqual(st,before)


class TestCore102LocalManagedWindow(TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,FLAGS);self.flags.start();self.addCleanup(self.flags.stop)
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.repo=self.root/'repo';self.remote=self.root/'remote.git';self.runtime=self.root/'runtime'
        self.repo.mkdir();self.runtime.mkdir();(self.root/'.moon-owner-fixture').write_text(FIXTURE_MARKER)
        self.git('init','-q',str(self.repo));self.git('init','-q','--bare',str(self.remote))
        self.git('-C',str(self.repo),'-c','user.name=fixture','-c','user.email=fixture@example.invalid','commit','--allow-empty','-qm','base')
        parent=self.git('-C',str(self.repo),'rev-parse','HEAD').strip()
        self.git('-C',str(self.repo),'push','-q',str(self.remote),f'{parent}:{REF}')
        (self.runtime/'parent').write_text(parent+'\n')
        self.state=managed_fixture(1);self.side=1;self.at=363000
        for name,payload in self.payloads(self.state).items():(self.runtime/name).write_text(payload)
        self.transport=LocalGitTransport(self.repo,self.remote,fixture_root=self.root)
        self.ack=publish_fixture(self.runtime,self.transport,allow_local_fixture=True)
    def git(self,*args):return subprocess.check_output(['git',*args],text=True,stderr=subprocess.STDOUT)
    def payloads(self,state):
        # Explicit fixture projections only; verify exact three blobs through
        # LocalGitTransport. Do not claim production dashboard projection.
        return {FILES[0]:json.dumps(state,allow_nan=False),FILES[1]:json.dumps(dict(positions=list(state['positions']),stats=state['stats'])),
                FILES[2]:json.dumps(dict(closed=[(p['symbol'],p['closed']) for p in state['closed']]))}
    def books(self,root):return raw_pair(self.side,self.at,stop=self.at>=367000)
    def management(self,state,lease_,at,raw):return exact_source(state,raw,at)
    def sleep(self,seconds):self.at+=round(seconds*1000)
    def run_owned(self,**changes):
        args=dict(fixture_root=self.root,initial_receipt=self.ack,revision=REV,feed=feed(self.state),account_source=None,
                  transport=self.transport,payload_builder=self.payloads,current_revision=lambda:REV,
                  book_source=self.books,clock_ms=lambda:self.at,sleep=self.sleep,max_ticks=3,management_source=self.management)
        return native.run_fast_owner(self.runtime,**dict(args,**changes))
    def remote_state(self,sha=None):return json.loads(self.git('-C',str(self.repo),'show',(sha or self.transport.head())+':'+FILES[0]))

    def test_real_local_owner_management_then_close_and_admission_ack(self):
        old=self.transport.head();r=self.run_owned()
        self.assertEqual(r['status'],'WINDOW_COMPLETE');self.assertEqual(r['check_at_ms'],[363000,365000,367000])
        committed=[v for v in r['receipts'] if v['status']=='COMMITTED_LOCAL_FIXTURE'];self.assertEqual(len(committed),2)
        mark,terminal=committed
        self.assertEqual(mark['publication']['parent'],old);self.assertEqual(terminal['publication']['parent'],mark['publication']['child'])
        intermediate=self.remote_state(mark['publication']['child'])
        self.assertEqual(list(intermediate['positions']),[HELD]);self.assertEqual(intermediate['positions'][HELD]['checked'],364)
        self.assertEqual(intermediate['closed'],self.state['closed']);self.assertLess(intermediate['stats']['free'],self.state['stats']['free'])
        final=self.remote_state();self.assertEqual(final,json.loads((self.runtime/FILES[0]).read_text()))
        self.assertEqual(list(final['positions']),[CANDIDATE]);self.assertEqual(len(final['closed']),len(self.state['closed'])+1)
        self.assertEqual(final['fast_owner_scan']['closed_in_cycle'],[HELD]);self.assertEqual(final['closed'][-1]['reason'],'STOP')
        self.assertEqual(final['closed'][:-1],self.state['closed']);self.assertTrue(valid_entry_account(final))

    def test_real_partial_protection_commit_keeps_other_position_and_unknown_equity(self):
        p=held(self.state,'SUI_USDT',-1);p['signal']=dict(system='Starter',family='TV',regime='ALIGNED',session='US')
        self.state['rows']['SUI_USDT'].update(vwap=dict(anchors={'D':100.}),atr=1.)
        # Stage complete canonical two-position fixture before starting window.
        for name,payload in self.payloads(self.state).items():(self.runtime/name).write_text(payload)
        self.ack=publish_fixture(self.runtime,self.transport,allow_local_fixture=True)
        before=deepcopy(self.state);old=self.ack['child']
        result=self.run_owned(max_ticks=2,book_source=lambda root:raw_pair(1,self.at,stop=True))
        self.assertEqual(result['status'],'WINDOW_COMPLETE')
        committed=[v for v in result['receipts'] if v['status']=='COMMITTED_LOCAL_FIXTURE'];self.assertEqual(len(committed),1)
        self.assertEqual(committed[0]['management']['status'],'PROTECTIVE_ONLY_PARTIAL');self.assertEqual(committed[0]['publication']['parent'],old)
        final=self.remote_state();self.assertEqual(list(final['positions']),['SUI_USDT'])
        self.assertEqual(final['positions']['SUI_USDT'],before['positions']['SUI_USDT'])
        self.assertEqual(final['closed'][:-1],before['closed']);self.assertEqual(final['closed'][-1]['symbol'],HELD)
        self.assertEqual((final['peak'],final['mdd']),(before['peak'],before['mdd']))
        self.assertIsNone(final['stats']['equity']);self.assertIsNone(final['stats']['free'])
        self.assertEqual(final['fast_owner_management']['equity_mark_quality'],'PARTIAL')

    def test_lost_ack_after_terminal_and_admission_recovery_no_duplicate_transition(self):
        push=self.transport.push;calls=[]
        def lose_second(parent,child):
            calls.append((parent,child));push(parent,child)
            if len(calls)==2:raise PublicationHold('fixture lost acknowledgement')
        with patch.object(self.transport,'push',side_effect=lose_second):r=self.run_owned()
        self.assertEqual(r['status'],'OWNER_OR_PUBLICATION_ERROR');self.assertEqual(len(calls),2)
        visible=[v for v in r['receipts'] if v['status']=='COMMITTED_LOCAL_FIXTURE'];self.assertEqual(len(visible),1)
        self.assertEqual(self.transport.head(),calls[1][1]);final=self.remote_state()
        self.assertEqual(len(final['closed']),len(self.state['closed'])+1);self.assertEqual(list(final['positions']),[CANDIDATE])
        with patch.object(self.transport,'push',side_effect=AssertionError('duplicate push')):
            recovered=publish_fixture(self.runtime,self.transport,allow_local_fixture=True)
        self.assertEqual(recovered['child'],calls[1][1]);self.assertEqual(self.remote_state(),final)
        self.ack=recovered;self.state=final
        restarted=self.run_owned(max_ticks=1)
        self.assertEqual(restarted['status'],'WINDOW_ALREADY_CLAIMED');self.assertEqual(self.transport.head(),recovered['child'])
        self.assertEqual(self.remote_state(),final)

    def test_failed_terminal_publication_does_not_claim_risk_release(self):
        push=self.transport.push;calls=[]
        def fail_second(parent,child):
            calls.append((parent,child))
            if len(calls)==2:raise PublicationHold('fixture pre-push failure')
            push(parent,child)
        with patch.object(self.transport,'push',side_effect=fail_second):r=self.run_owned()
        self.assertEqual(r['status'],'OWNER_OR_PUBLICATION_ERROR');self.assertEqual(len(calls),2)
        self.assertEqual(self.transport.head(),calls[0][1]);canonical=self.remote_state()
        self.assertEqual(list(canonical['positions']),[HELD]);self.assertEqual(canonical['closed'],self.state['closed'])
        self.assertEqual(len([v for v in r['receipts'] if v['status']=='COMMITTED_LOCAL_FIXTURE']),1)
        # Staged candidate is not authoritative before acknowledgement.
        self.assertTrue((self.runtime/'.owner_pending_publication.json').exists())


if __name__=='__main__':unittest.main()
