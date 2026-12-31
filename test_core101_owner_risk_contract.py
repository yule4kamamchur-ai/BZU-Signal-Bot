"""Executable adversarial native owner invariants; no exchange calls or runtime writes."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch
from test_core9b_owner import ready
from test_zenalgo import Q
from zenalgo_engine import size
from zenalgo_delta import Bar
from research.mike_core101.owner_risk_contract import (
    BASE,AtomicBatchFixture,accounting,evaluate_batch,native_rank_admit,valid_entry_account,make_intent,bbo
)

AT=364100
TICK=[363800,363900,99.99,100.01]


def fixture(*candidates):
    st,_,_,_=ready('Starter',1)
    st['revision_sha']=BASE;st['rows']={};st['scenarios']={}
    for k,rank,side in candidates:
        _,d,a,q=ready('Starter',side)
        a['setup_id']='id-'+k
        d['engine'].update(long=rank if side>0 else 20,short=rank if side<0 else 20)
        st['rows'][k]=d;st['scenarios'][k]={f'Starter/TV/{side}':a}
    accounting(st)
    return st


def intents(st,*ks):return {k:make_intent(st,k,'id-'+k) for k in ks}


def held(st,k='Y',side=1,*,opened=300,checked=360):
    p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
    p.update(symbol=k,opened=opened,checked=checked,mae=0.,mfe=0.)
    st['positions'][k]=p
    if k not in st['rows']:
        _,d,_,_=ready('Starter',side);st['rows'][k]=d
    accounting(st);return p


def loss(st,net):
    st['closed']=[dict(symbol='HISTORY',opened=10,closed=20,side=1,net=net)]
    accounting(st)


def batch(st,requests,ticks,**kwargs):
    return evaluate_batch(st,requests,ticks,kwargs.pop('at',AT),generation=0,expected_generation=0,**kwargs)


class TestCore101OwnerRisk(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{'MOON_USED_ROUTE_RETRY':'false','MOON_CLOSE_CHRONOLOGY_TELEMETRY':'0','MOON_CAUSAL_INTERMEDIATE_FLOW':'0'})
        self.flags.start();self.addCleanup(self.flags.stop)
        self.network=patch('zenalgo_market.Market.get',side_effect=AssertionError('Network forbidden'))
        self.network.start();self.addCleanup(self.network.stop)

    def test_simultaneous_ready_native_rank_not_socket_arrival_and_slots(self):
        st=fixture(('low',60,1),('top',95,-1),('middle',80,1))
        before=deepcopy(st);requests=intents(st,'low','middle','top')
        for order in [requests,dict(reversed(list(requests.items())))]:
            work,r=batch(st,order,{k:TICK for k in order})
            self.assertEqual(r['opened'],['top','middle'])
            self.assertEqual(r['rejected']['low'],'SLOTS')
            self.assertEqual(len(work['positions']),2)
            self.assertTrue(valid_entry_account(work));self.assertLessEqual(work['stats']['risk'],5)
            self.assertEqual(work['positions']['top']['side'],-1)
        self.assertEqual(st,before)

    def test_equal_readiness_preserves_native_row_order_across_envelope(self):
        st=fixture(('Z',90,1),('A',90,-1),('M',90,1))
        req=intents(st,'M','A','Z')
        with AtomicBatchFixture(st) as f:
            self.assertEqual(list(f.read()['state']['rows']),['Z','A','M'])
            out=f.offer(req,{k:TICK for k in req},AT,expected_generation=0)
            self.assertEqual(out['opened'],['Z','A'])
            self.assertEqual(out['rejected']['M'],'SLOTS')

    def test_opposite_held_risk_does_not_discount_portfolio_cap(self):
        for side in (-1,1):
            with self.subTest(side=side):
                st=fixture(('X',95,-side));held(st,'Y',side)
                q=dict(Q,contract=.01)
                p=size(dict(side=side,sl=100-2*side,tp=100+8*side,risk_target=3.),q,100)
                p.update(symbol='Y',opened=300,checked=360,mae=0.,mfe=0.)
                st['positions']['Y']=p;accounting(st)
                self.assertGreater(p['risk'],2.65)
                work,r=batch(st,intents(st,'X'),{'X':TICK,'Y':TICK},settlements={'Y':[]})
                self.assertFalse(r['opened']);self.assertEqual(r['rejected']['X'],'RISK_CAP')
                self.assertTrue(valid_entry_account(work));self.assertLessEqual(work['stats']['risk'],3.)

    def test_two_candidates_cannot_both_spend_same_free_margin(self):
        st=fixture(('lower',60,1),('higher',90,-1));loss(st,-58.9)
        work,r=batch(st,intents(st,'lower','higher'),{'lower':TICK,'higher':TICK})
        self.assertEqual(r['opened'],['higher'])
        self.assertEqual(r['rejected']['lower'],'SIZE')
        self.assertTrue(valid_entry_account(work));self.assertLessEqual(work['stats']['margin'],41.1)
        self.assertEqual(work['closed'],st['closed'])

    def test_inconsistent_existing_margin_cannot_create_artificial_free(self):
        st=fixture(('X',95,-1));p=held(st,'Y',1);loss(st,-59.5)
        self.assertTrue(valid_entry_account(st));p['margin']=1.;accounting(st)
        work,r=batch(st,intents(st,'X'),{'X':TICK,'Y':TICK},settlements={'Y':[]})
        self.assertEqual(r['code'],'ACCOUNT_RISK_HOLD');self.assertFalse(r['opened'])
        self.assertFalse(valid_entry_account(work))

    def test_held_missing_stale_future_and_unknown_settlement_do_not_use_old_mark(self):
        st=fixture(('X',90,1));held(st,'Y',-1);before=deepcopy(st)
        models=[({'X':TICK},{}),({'X':TICK,'Y':[361000,361100,99.99,100.01]}, {'Y':[]}),
                ({'X':TICK,'Y':[364000,364200,99.99,100.01]}, {'Y':[]})]
        for ticks,settle in models:
            with self.subTest(ticks=ticks):
                work,r=batch(st,intents(st,'X'),ticks,settlements=settle)
                self.assertIsNone(work);self.assertEqual(r['code'],'HELD_BBO_UNKNOWN')
        work,r=batch(st,intents(st,'X'),{'X':TICK,'Y':TICK},settlements={})
        self.assertIsNone(work);self.assertEqual(r['code'],'ACCOUNT_UNKNOWN')
        self.assertEqual(st,before)

    def test_fresh_adverse_held_mark_blocks_stale_margin_admission(self):
        for side in (-1,1):
            with self.subTest(side=side):
                st=fixture(('X',90,-side));held(st,'Y',side);loss(st,-57.2)
                # Same native admission alone admits on stale mark, proving the
                # engineering reason for reconciling ALL existing positions.
                untreated=deepcopy(st);d=untreated['rows']['X'];d['_risk_contract_setup']='id-X'
                native_rank_admit(untreated,{'X':d},{'X':bbo(d['quote'],TICK)},AT,())
                self.assertIn('X',untreated['positions'])
                px=100-.9*side;held_tick=[363800,363900,px-.01,px+.01]
                work,r=batch(st,intents(st,'X'),{'X':TICK,'Y':held_tick},settlements={'Y':[]})
                self.assertEqual(r['opened'],[]);self.assertEqual(r['rejected']['X'],'SIZE')
                self.assertLess(work['stats']['free'],st['stats']['free'])
                self.assertTrue(valid_entry_account(work));self.assertEqual(work['closed'],st['closed'])

    def test_executable_side_protection_precedes_admission_and_just_closed(self):
        for side in (-1,1):
            with self.subTest(side=side):
                st=fixture(('Y',95,side),('X',90,-side));p=held(st,'Y',side);loss(st,-57.2)
                # Bid hits long stop or ask hits short stop, but midpoint has
                # not crossed. Using last/mid alone would keep stale margin.
                sl=p['sl'];tick=[363800,363900,sl-.01,sl+.05] if side>0 else [363800,363900,sl-.05,sl+.01]
                work,r=batch(st,intents(st,'Y','X'),{'Y':tick,'X':TICK},settlements={'Y':[]})
                self.assertEqual(r['new_closed'],['Y']);self.assertEqual(r['rejected']['Y'],'JUST_CLOSED')
                self.assertEqual(r['opened'],['X']);self.assertNotIn('Y',work['positions'])
                pclosed=work['closed'][-1];self.assertEqual(pclosed['reason'],'STOP')
                self.assertEqual(pclosed['fast_events'][-1]['tick'],tick)
                self.assertEqual(work['closed'][:-1],st['closed'])
                self.assertTrue(valid_entry_account(work))

    def test_hour_rollover_charges_once_and_holds_old_parent(self):
        for side in(-1,1):
            with self.subTest(side=side):
                st=fixture(('X',95,1));st['updated']=3599;p=held(st,'Y',side,opened=3540,checked=3599)
                tick=[3600500,3600550,99.99,100.01]
                work,r=batch(st,intents(st,'X'),{'Y':tick,'X':tick},at=3600600,
                             bars={'Y':[Bar(3540,100,100,100,100,1)]},settlements={'Y':[(3600,.001)]})
                self.assertEqual(r['code'],'FUNDING_BOUNDARY_HOLD');self.assertFalse(r['opened'])
                self.assertEqual(len(work['positions']['Y']['funding_events']),1)
                self.assertAlmostEqual(work['positions']['Y']['funding'],side*p['qty']*100*.001)
                # Another check before new scan uses the existing owner cursor,
                # cannot charge the same settlement twice and cannot admit stale plan.
                nxt,r2=batch(work,intents(work,'X'),{'Y':[3602600,3602700,99.99,100.01],'X':[3602600,3602700,99.99,100.01]},at=3602800,
                             bars={'Y':[]},settlements={'Y':[(3600,.001)]})
                self.assertEqual(r2['code'],'FUNDING_BOUNDARY_HOLD')
                self.assertEqual(nxt['positions']['Y']['funding_events'],work['positions']['Y']['funding_events'])

    def test_duplicate_or_conflicting_settlement_frontier_is_unknown(self):
        st=fixture(('X',95,1));st['updated']=3599;held(st,'Y',1,opened=3540,checked=3599)
        tick=[3600500,3600550,99.99,100.01]
        for rates in [[(3600,.001),(3600,.001)],[(3600,.001),(3600,-.001)]]:
            with self.subTest(rates=rates):
                work,r=batch(st,intents(st,'X'),{'Y':tick,'X':tick},at=3600600,
                             bars={'Y':[Bar(3540,100,100,100,100,1)]},settlements={'Y':rates})
                self.assertIsNone(work);self.assertEqual(r['code'],'ACCOUNT_UNKNOWN')
                self.assertEqual(st['positions']['Y']['funding'],0)

    def test_generation_atomic_failure_retry_and_same_cycle_closed_persist(self):
        st=fixture(('Y',95,1),('X',90,-1));p=held(st,'Y',1)
        tick=[363800,363900,p['sl']-.01,p['sl']+.05]
        req=intents(st,'Y','X');ticks={'Y':tick,'X':TICK}
        with AtomicBatchFixture(st) as f:
            saved=f.file.read_bytes()
            with patch('research.mike_core101.owner_risk_contract.os.replace',side_effect=OSError('before replace')):
                with self.assertRaises(OSError):f.offer(req,ticks,AT,expected_generation=0,settlements={'Y':[]})
            self.assertEqual(f.file.read_bytes(),saved)
            commit=f._commit
            def lost_ack(doc):commit(doc);raise RuntimeError('lost reply')
            with patch.object(f,'_commit',side_effect=lost_ack):
                with self.assertRaises(RuntimeError):f.offer(req,ticks,AT,expected_generation=0,settlements={'Y':[]})
            persisted=f.read();self.assertEqual(persisted['generation'],1)
            again=f.offer(req,ticks,AT,expected_generation=0,settlements={'Y':[]})
            self.assertEqual(again['opened'],['X']);self.assertEqual(f.read(),persisted)
            fresh_ticks={'Y':[365900,366000,99.99,100.01],'X':[365900,366000,99.99,100.01]}
            self.assertEqual(f.offer(req,fresh_ticks,366100,expected_generation=0,settlements={'X':[]})['code'],'STALE_GENERATION')
            # Just-closed Y persists even after successful transaction/ack;
            # new X is managed from a fresh post-entry quote before planning.
            nxt=f.offer(req,fresh_ticks,366100,expected_generation=1,settlements={'X':[]})
            self.assertEqual(nxt['rejected']['Y'],'JUST_CLOSED');self.assertFalse(nxt['opened'])
            self.assertEqual(f.read()['closed_in_cycle'],['Y'])
            self.assertEqual(len(f.read()['state']['closed']),1)

    def test_handoff_no_admission_even_when_protective_exit_frees_slot(self):
        st=fixture(('X',90,1));p=held(st,'Y',1)
        tick=[363800,363900,p['sl']-.01,p['sl']+.05]
        work,r=batch(st,intents(st,'X'),{'Y':tick,'X':TICK},settlements={'Y':[]},handoff=True)
        self.assertEqual(r['code'],'HANDOFF_HOLD');self.assertEqual(r['new_closed'],['Y'])
        self.assertFalse(r['opened']);self.assertFalse(work['positions'])
        self.assertEqual(work['closed'][-1]['reason'],'STOP')


if __name__=='__main__':unittest.main()
