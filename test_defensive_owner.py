"""Exercise the native PAPER owner and fast read-only preview, not a new owner."""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

import zenalgo as owner
import zenalgo_config as C
from zenalgo_core import flow_review
from zenalgo_fast import inspect_plan, preview
from zenalgo_fixture import Fixture
from test_core9b_owner import ready
from test_zenalgo_defensive import (make, FLAG_NAMES, BTC_FLAG, OI_FLAG,
                                    DELTA_FLAG, END, CYCLE, DECISION, AT)

ON=dict.fromkeys(FLAG_NAMES,'1')
OFF=dict.fromkeys(FLAG_NAMES,'0')


def case(side=-1,btc=1,oi_move=-1,oi_change=-1,delta_confirmed=True):
    st,d,a,q=ready('Starter',side)
    shift=END-360
    st['updated']=END
    for k in ('bar','trigger_bar','setup_bar'):
        d[k]+=shift
    for k in ('created_at','expires_at','last_bar','flow_close'):
        a[k]+=shift
    a['review_price']['setup_bar']+=shift
    for k in ('touch','reaction'):
        a['confirmation_timestamps'][k]+=shift
    for k in ('flow','oi'):
        a['confirmation_timestamps'][k]=DECISION
    a['updated_at']=a['verified_flow_at']=DECISION
    valid=make(btc,oi_move,oi_change)
    for key in ('macro','oi','defensive_btc','defensive_oi','entry_flow'):
        d[key]=valid[key]
    d['data_quality']['decision_timestamp']=DECISION
    d['suite']['tape'].update(valid['suite']['tape'])
    d['suite']['tape'].update(delta=60*side,buy=80 if side>0 else 20,sell=20 if side>0 else 80)
    if not delta_confirmed:
        # The native route remains valid: only the new source-clock proof is absent.
        d['suite']['tape'].pop('known_ms')
    d['suite']['mtf']['M1'].update(valid=True,asof=END)
    d['core']=flow_review(d)
    d['quote']=dict(q,**valid['quote'])
    q.update(asof=AT-.2,received=AT-.1)
    return st,d,a,q


def do_admit(st,q,enabled):
    feed=object.__new__(owner.Market)
    feed.now=CYCLE
    feed.limited=False
    with patch.dict(os.environ,enabled), patch('zenalgo.time.time',return_value=AT), patch('zenalgo.refresh',return_value=q):
        owner._admit(st,feed,st['rows'],{k:q for k in st['rows']},
                     {k:(100,1) for k in st['rows']},set(),False)


def fast_check(st,a,enabled):
    at=round(AT*1000)
    tick=[at-200,at-100,99.99,100.01]
    before=deepcopy(st)
    with patch.dict(os.environ,enabled):
        check=inspect_plan(st,'X',a,tick,at)
        proposal=preview(st,'X',a,tick,at)
    if st!=before:
        raise AssertionError('read-only fast observer mutated the native book')
    return check,proposal


class DefensiveOwner(unittest.TestCase):
    def test_all_hits_primary_once_and_fast_agreement(self):
        st,d,a,q=case(delta_confirmed=False)
        self.assertEqual(fast_check(st,a,ON),('SHORT_BTC_UP',None))
        do_admit(st,q,ON)
        self.assertEqual(d['reason'],'SHORT_BTC_UP')
        self.assertEqual(d['defensive_admission']['reasons'],
                         ['SHORT_BTC_UP','SHORT_LONG_CLOSE','M1_DELTA_UNCONFIRMED'])
        log=st['defensive_admissions_v1']
        self.assertEqual((log['evaluated'],log['rejected'],log['passed']),(1,1,0))
        self.assertEqual(log['primary'],{'SHORT_BTC_UP':1})
        self.assertEqual(sum(log['matched_nonadditive'].values()),3)
        self.assertFalse(st['positions'] or st['used'])

    def test_independent_switch_policy_and_owner_fast_paths(self):
        for key,name in ((BTC_FLAG,'SHORT_BTC_UP'),(OI_FLAG,'SHORT_LONG_CLOSE'),
                         (DELTA_FLAG,'M1_DELTA_UNCONFIRMED')):
            with self.subTest(key=key):
                switch=dict(OFF,**{key:'1'})
                st,d,a,q=case(delta_confirmed=False)
                check,proposal=fast_check(st,a,switch)
                self.assertEqual((check,proposal),(name,None))
                do_admit(st,q,switch)
                self.assertEqual(d['reason'],name)
                self.assertEqual(d['defensive_admission']['reasons'],[name])
                self.assertFalse(st['positions'] or st['used'])
                st,d,a,q=case(delta_confirmed=False)
                check,proposal=fast_check(st,a,OFF)
                self.assertEqual(check,'PRICE_OK')
                self.assertIsNotNone(proposal)
                do_admit(st,q,OFF)
                self.assertIn('X',st['positions'])
                self.assertNotIn('defensive_admissions_v1',st)
                self.assertNotIn('defensive_admission',d)
                self.assertNotIn('defensive_admission',st['positions']['X']['signal'])

    def test_long_exempt_btc_and_oi_but_delta_required(self):
        for confirmed in (True,False):
            st,d,a,q=case(side=1,delta_confirmed=confirmed)
            check,proposal=fast_check(st,a,ON)
            do_admit(st,q,ON)
            if confirmed:
                self.assertEqual(check,'PRICE_OK')
                self.assertIsNotNone(proposal)
                self.assertIn('X',st['positions'])
                proof=st['positions']['X']['signal']['defensive_admission']
                self.assertEqual(proof['side'],1)
                self.assertFalse(proof['reasons'])
            else:
                self.assertEqual((check,proposal),('M1_DELTA_UNCONFIRMED',None))
                self.assertEqual(d['reason'],'M1_DELTA_UNCONFIRMED')
                self.assertFalse(st['positions'])

    def test_short_confirmed_and_missing_macro_oi_diagnostic(self):
        for missing in (False,True):
            st,d,a,q=case(btc=-1,oi_change=1)
            if missing:
                d.pop('defensive_btc');d.pop('defensive_oi')
            check,proposal=fast_check(st,a,ON)
            self.assertEqual(check,'PRICE_OK')
            self.assertIsNotNone(proposal)
            do_admit(st,q,ON)
            self.assertIn('X',st['positions'])
            expected={'BTC_MISSING':1,'OI_MISSING':1} if missing else {}
            self.assertEqual(st['defensive_admissions_v1']['missing_diagnostics'],expected)
            self.assertEqual(st['defensive_admissions_v1']['passed'],1)
            self.assertEqual(st['positions']['X']['signal']['defensive_admission']['reasons'],[])

    def test_native_risk_and_slot_checks_precede_experiment(self):
        self.assertEqual(C.SLOTS,2)
        for n,expected in ((1,'RISK_CAP'),(2,'SLOTS')):
            with self.subTest(n=n):
                st,d,a,q=case(delta_confirmed=False)
                st['positions']={chr(89+i):dict(risk=3,margin=1,unrealized=0,entry_fee=0,funding=0)
                                 for i in range(n)}
                prior=deepcopy(st['positions'])
                do_admit(st,q,ON)
                self.assertEqual(d['reason'],expected)
                self.assertEqual(st['positions'],prior)
                self.assertNotIn('defensive_admissions_v1',st)

    def test_native_reject_cannot_be_promoted(self):
        st,d,a,q=case(btc=-1,oi_change=1)
        a['expires_at']=AT
        do_admit(st,q,ON)
        self.assertEqual(d['reason'],'SEQUENCE_EXPIRED')
        self.assertFalse(st['positions'])
        self.assertNotIn('defensive_admissions_v1',st)

    def test_cycle_uses_native_rows_without_additional_requests(self):
        initial=owner.fresh()
        with patch.dict(os.environ,OFF):
            first_off=owner.cycle(deepcopy(initial),Fixture())
            next_off=owner.cycle(deepcopy(first_off),Fixture(first_off['updated']+120))
        with patch.dict(os.environ,ON):
            first=owner.cycle(deepcopy(initial),Fixture())
            second=owner.cycle(deepcopy(first),Fixture(first['updated']+120))
            malformed=deepcopy(first)
            for k in C.SYMBOLS:
                malformed['prior'][k]['ts']-=1
            bad=owner.cycle(malformed,Fixture(first['updated']+120))
        self.assertEqual(first['health']['requests'],first_off['health']['requests'])
        self.assertEqual(second['health']['requests'],next_off['health']['requests'])
        self.assertFalse(first['health']['http429'] or second['health']['http429'])
        for k in C.SYMBOLS:
            self.assertEqual(first['rows'][k]['defensive_btc']['status'],'VERIFIED')
            self.assertEqual(first['rows'][k]['defensive_oi']['status'],'UNKNOWN')
            self.assertEqual(second['rows'][k]['defensive_oi']['status'],'OBSERVED_NATIVE_QUOTE_PAIR')
            self.assertEqual(bad['rows'][k]['defensive_oi']['status'],'UNKNOWN')
            self.assertNotIn('defensive_btc',first_off['rows'][k])
            self.assertNotIn('defensive_oi',first_off['rows'][k])


if __name__=='__main__':
    unittest.main()
