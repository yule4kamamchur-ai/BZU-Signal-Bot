"""Independent offline fixture acceptance command:
python3 -m unittest research.mike_core10.fast_owner_test -v
No real orders, public exchange calls, production paths or ledger writes.
"""
from copy import deepcopy
from pathlib import Path
import fcntl
import os
import unittest
from unittest.mock import patch

import zenalgo_config as C
from test_core9b_owner import ready
from research.mike_core10.fast_owner_prototype import (
    OfflineOwner,REVISION,FIXTURE_ONLY,make_intent,account_certificate,evaluate
)


def sample(side=1,system='Starter'):
    state,d,a,q=ready(system,side)
    state['revision_sha']=REVISION
    return state,d,a,q


TICK=[363800,363900,99.99,100.01]
AT=364100


class FastOwner(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{'MOON_USED_ROUTE_RETRY':'false',
                                          'MOON_CAUSAL_INTERMEDIATE_FLOW':'0'})
        self.flags.start();self.addCleanup(self.flags.stop)

    def test_real_owner_both_sides_and_idempotence(self):
        for side in (1,-1):
            with self.subTest(side=side):
                st,_,_,_=sample(side)
                initial=deepcopy(st)
                with OfflineOwner(st) as executor:
                    intent=make_intent(st,'X','id')
                    result=executor.offer(intent,TICK,AT)
                    self.assertEqual(result['code'],'OPENED_FIXTURE')
                    self.assertEqual(result['fixture'],FIXTURE_ONLY)
                    self.assertEqual(result['refresh_calls'],1)
                    state=executor.read()['state']
                    p=state['positions']['X']
                    self.assertEqual(p['side'],side)
                    self.assertEqual(p['scenario']['setup_id'],'id')
                    self.assertEqual(p['signal']['execution_review']['sequence'],'id')
                    self.assertEqual(state['used']['X'],300)
                    self.assertEqual(p['leverage'],C.LEVERAGE)
                    self.assertLessEqual(p['risk'],C.RISK_MAX)
                    self.assertGreaterEqual(p['net_rr'],C.MIN_NET_RR)
                    self.assertEqual(p['opened'],365)
                    self.assertEqual(p['entry_cycle'],360)
                    self.assertEqual(p['signal']['execution_review']['decision_to_fill_ms'],1100)
                    self.assertEqual(state['closed'],initial['closed'])
                    saved=executor.read()
                    # A lost result/ack or restart is an exact replay of the
                    # durable receipt, not another portfolio entry.
                    self.assertEqual(executor.offer(intent,TICK,AT+2000),result)
                    self.assertEqual(executor.read(),saved)
                    other=[365800,365900,99.99,100.01]
                    self.assertEqual(executor.offer(intent,other,366100)['code'],'SYMBOL_BUSY')
                    self.assertEqual(executor.read()['state']['positions'],saved['state']['positions'])
                    self.assertEqual(st,initial)

    def test_2s_tick_expired_quote_then_fresh(self):
        st,_,_,_=sample()
        with OfflineOwner(st) as executor:
            intent=make_intent(st,'X','id')
            self.assertEqual(executor.offer(intent,[361000,361100,99.99,100.01],364100)['code'],'BBO_UNAVAILABLE')
            self.assertFalse(executor.read()['state']['positions'])
            result=executor.offer(intent,[365900,366000,99.99,100.01],366100)
            self.assertEqual(result['code'],'OPENED_FIXTURE')
            self.assertEqual(result['decision_to_fill_ms'],3100)

    def test_refusal_matrix_no_state_mutation(self):
        for case,expected in (
            ('handoff','HANDOFF'),('stale_parent','STALE_SNAPSHOT'),('stale_revision','STALE_SNAPSHOT'),
            ('changed_proof','STALE_SETUP'),('expired_schedule','STALE_SNAPSHOT'),
            ('expired_sequence','SEQUENCE_EXPIRED'),('wrong_sequence','SEQUENCE_EXPIRED'),
            ('just_closed','JUST_CLOSED'),('used','USED'),('busy','SYMBOL_BUSY'),
            ('slots','SLOTS'),('unreconciled','ACCOUNT_UNVERIFIED'),
            ('unmatched_certificate','ACCOUNT_UNVERIFIED'),('portfolio_risk','RISK_CAP'),
            ('expired_signal','STALE_SIGNAL'),('hour_boundary','FUNDING_BOUNDARY'),
            ('old_receipt','BBO_UNAVAILABLE'),('future_receipt','BBO_UNAVAILABLE'),
        ):
            with self.subTest(case=case):
                st,d,a,q=sample()
                closed=();reconcile=None;tick=TICK;at=AT
                if case=='handoff':st['handoff']=True
                if case in ('busy','slots','unreconciled','unmatched_certificate','portfolio_risk'):
                    occupied=dict(risk=3,margin=1,unrealized=0,entry_fee=0,funding=0)
                    if case=='busy':st['positions']['X']=occupied
                    else:st['positions']['Y']=occupied
                    if case=='slots':st['positions']['Z']=deepcopy(occupied)
                    if case=='portfolio_risk':reconcile=account_certificate
                    if case=='unmatched_certificate':
                        reconcile=lambda state,at:dict(account_certificate(state,at),at=at-1)
                if case=='just_closed':closed=('X',)
                if case=='used':st['used']['X']=300
                if case=='expired_sequence':a['expires_at']=AT/1000.
                if case=='wrong_sequence':a['confirmation_timestamps']['reaction']=130
                if case=='expired_schedule':tick=[480000,480000,99.99,100.01];at=480100
                if case=='expired_signal':tick=[420000,420000,99.99,100.01];at=420100
                if case=='hour_boundary':st['updated']=3599;tick=[3600000,3600000,99.99,100.01];at=3600100
                if case=='old_receipt':tick=[361000,361100,99.99,100.01]
                if case=='future_receipt':tick=[364000,364200,99.99,100.01]
                intent=make_intent(st,'X','id')
                if case=='stale_parent':intent['parent']-=120
                if case=='stale_revision':intent['revision']='old'
                if case=='changed_proof':intent['proof']='wrong'
                with OfflineOwner(st,closed_in_cycle=closed,account_review=reconcile) as executor:
                    result=executor.offer(intent,tick,at)
                    self.assertEqual(result['code'],expected)
                    self.assertEqual(executor.read()['state'],st)

    def test_nonmonotonic_bbo_after_rejected_better_quote(self):
        st,_,_,_=sample()
        with OfflineOwner(st) as executor:
            intent=make_intent(st,'X','id')
            result=executor.offer(intent,[364000,364010,99.0,99.01],364100)
            self.assertNotEqual(result['code'],'OPENED_FIXTURE')
            self.assertEqual(executor.offer(intent,[363990,364020,99.99,100.01],364200)['code'],
                             'NON_MONOTONIC_BBO')
            self.assertFalse(executor.read()['state']['positions'])
            # A genuinely new observation can still enter.
            self.assertEqual(executor.offer(intent,[365900,366000,99.99,100.01],366100)['code'],
                             'OPENED_FIXTURE')

    def test_atomic_failure_and_lost_ack_recovery(self):
        st,_,_,_=sample()
        with OfflineOwner(st) as executor:
            intent=make_intent(st,'X','id')
            before=executor._file.read_bytes()
            with patch('research.mike_core10.fast_owner_prototype.os.replace',side_effect=OSError('before replace')):
                with self.assertRaises(OSError):executor.offer(intent,TICK,AT)
            self.assertEqual(executor._file.read_bytes(),before)
            self.assertEqual(executor.read()['generation'],0)
            # Simulate losing the reply after a successful durable commit.
            commit=executor._commit
            def lose_ack(doc):
                commit(doc)
                raise RuntimeError('reply lost')
            with patch.object(executor,'_commit',side_effect=lose_ack):
                with self.assertRaises(RuntimeError):executor.offer(intent,TICK,AT)
            saved=executor.read()
            again=executor.offer(intent,TICK,AT+2000)
            self.assertEqual(again['code'],'OPENED_FIXTURE')
            self.assertEqual(executor.read(),saved)
            self.assertEqual(saved['generation'],1)
            self.assertEqual(len(saved['state']['positions']),1)

    def test_lock_conflict_no_second_owner(self):
        st,_,_,_=sample()
        with OfflineOwner(st) as executor:
            with executor._lock.open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                result=executor.offer(make_intent(st,'X','id'),TICK,AT)
                self.assertEqual(result['code'],'OWNER_BUSY')
                self.assertEqual(executor.read()['generation'],0)
            self.assertEqual(executor.offer(make_intent(st,'X','id'),TICK,AT)['code'],'OPENED_FIXTURE')

    def test_full_owner_not_preview_only_and_no_network(self):
        st,_,_,_=sample()
        with OfflineOwner(st) as executor:
            with patch('zenalgo_market.Market.get',side_effect=AssertionError('unexpected exchange request')):
                # A pure preview can pass, but the real owner's final gate
                # may withdraw it. No candidate state is persisted.
                with patch('zenalgo._admit',side_effect=lambda s,f,r,q,b,c,h:r['X'].update(reason='FINAL_OWNER_WITHDRAWN')) as actual:
                    out=executor.offer(make_intent(st,'X','id'),TICK,AT)
                    actual.assert_called_once()
                self.assertEqual(out['code'],'FINAL_OWNER_WITHDRAWN')
                self.assertFalse(executor.read()['state']['positions'])
                self.assertEqual(executor.offer(make_intent(st,'X','id'),[365800,365900,99.99,100.01],366100)['code'],
                                 'OPENED_FIXTURE')


if __name__=='__main__':unittest.main()
