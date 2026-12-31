"""Run the actual cycle admission loop against deterministic PAPER inputs."""
import unittest
from unittest.mock import patch
from copy import deepcopy

import zenalgo as owner
import zenalgo_config as C
from zenalgo_fast import preview
from zenalgo_suite import SYSTEMS
from test_core4 import verified_case


def ready(system,side):
    state,d,a,q=verified_case(side)
    a.update(strategy_id=system,state_history=[])
    d.update(system=system,price=100,bar=300,market_state='RANGE')
    d['suite']['mtf']={tf:dict(valid=True,asof=360) for tf in ('M1','M5','M15','H1','H4')}
    d['suite']['modules'].update({'Waves':dict(metrics=dict(divergence={})),
        'Heavy Delta':dict(metrics={}), 'Advanced Open Interest':dict(metrics={})})
    for x in d['engine']['sides'].values():
        x.update(votes=dict(structure=False),choices=[],regime=dict(risk=2.5,allowed=True))
    state['scenarios']['X']={f'{system}/TV/{side}':a}
    state=dict(owner.fresh(),**state)
    return state,d,a,q


def admit(st,q,closed=(),handoff=False,now=364.1):
    feed=object.__new__(owner.Market)
    feed.now=360
    feed.limited=False
    with patch('zenalgo.time.time',return_value=now),patch('zenalgo.refresh',return_value=q):
        owner._admit(st,feed,st['rows'],{k:q for k in st['rows']},
                     {k:(100,1) for k in st['rows']},set(closed),handoff)


class Owner(unittest.TestCase):
    def test_all_routes_final_stage(self):
        self.assertEqual(len(set(SYSTEMS)),10)
        for system in SYSTEMS:
            for s in (-1,1):
                with self.subTest(route=system,side=s):
                    st,d,a,q=ready(system,s)
                    before=deepcopy(st)
                    proposal=preview(st,'X',a,[363800,363900,99.99,100.01],364100)
                    self.assertEqual(st,before)
                    self.assertIsNotNone(proposal)
                    admit(st,q)
                    p=st['positions']['X']
                    self.assertEqual(proposal['model'],{k:p[k] for k in proposal['model']})
                    self.assertEqual(p['scenario']['current_state'],'MANAGING')
                    self.assertEqual(p['signal']['execution_review']['sequence'],'id')
                    self.assertEqual(p['signal']['execution_review']['decision_to_fill_ms'],1100)
                    timing=p['signal']['execution_review']['owner_timing']
                    self.assertEqual(timing['queue_ms'],1100)
                    self.assertGreaterEqual(timing['refresh_ms'],0)
                    self.assertEqual((p['signal']['system'],p['side']),(system,s))
                    self.assertEqual(st['used']['X'],300)
                    self.assertLessEqual(p['risk'],C.RISK_MAX)
                    self.assertEqual(p['leverage'],5)
                    saved=deepcopy(p)
                    st['rows']=before['rows']
                    admit(st,q)
                    self.assertEqual(saved,st['positions']['X'])

    def test_withdrawn_after_preview(self):
        for why in ('HANDOFF','USED','BBO_UNAVAILABLE','SEQUENCE_EXPIRED','RISK_CAP'):
            with self.subTest(why=why):
                st,d,a,q=ready('Starter',1)
                self.assertIsNotNone(preview(st,'X',a,[363800,363900,99.99,100.01],364100))
                if why=='BBO_UNAVAILABLE':q=dict(q,asof=362)
                if why=='SEQUENCE_EXPIRED':a['expires_at']=364.1
                if why=='RISK_CAP':
                    st['positions']['Y']=dict(risk=3,margin=1,unrealized=0,entry_fee=0,funding=0)
                admit(st,q,closed=('X',) if why=='USED' else (),handoff=why=='HANDOFF')
                self.assertEqual(d['reason'],why)
                self.assertNotIn('X',st['positions'])
                self.assertFalse(st['used'])

    def test_same_symbol_competing_plans(self):
        st,d,a,q=ready('Starter',-1)
        other=deepcopy(a)
        other.update(strategy_id='Avenger Flow',setup_id='second')
        st['scenarios']['X']['Avenger Flow/TV/-1']=other
        d['alternatives']=[dict(d,system='Avenger Flow')]
        a['expires_at']=364
        admit(st,q)
        self.assertEqual(list(st['positions']),['X'])
        self.assertEqual(st['positions']['X']['signal']['system'],'Avenger Flow')
        self.assertEqual(st['positions']['X']['scenario']['setup_id'],'second')
        self.assertEqual(d['plan_checks'][0]['reason'],'SEQUENCE_EXPIRED')
        self.assertEqual(a['current_state'],'READY')
