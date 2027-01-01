"""Dynamic-family scenario invalidation: actual observe and native final_plan."""
import os
from unittest import TestCase
from unittest.mock import patch
from zenalgo import fresh,cycle
from zenalgo_fixture import Fixture
from zenalgo_core import flow_review,final_plan,sequence
from zenalgo_delta import Bar
from zenalgo_v3 import observe
from test_trading_core import scenario

FLAG='MOON_DORMANT_SETUP_INVALIDATION'


def scan(st,side,bar,family='PBV',chosen=True,price=None,touch=True,valid=True,route='Orderflow'):
    _,d,_,q=scenario(side)
    at=bar+63
    z=dict(lo=100,hi=100,name='M15 POC')
    px=100 if price is None else price
    d.update(system=route, family=family, quote=dict(q,price=px,bid=px-.01,ask=px+.01,
             asof=at-1 if valid else at-100,received=at),trigger_bar=bar,setup_bar=bar,
             price=px,zone=z,trend=dict(regime='RANGE'),status='READY' if chosen else 'WAIT_AREA')
    suite=d['suite']
    suite.update(tape=dict(at=bar+60,valid=True,delta=side),candidates=[],mtf={
        tf:dict(valid=True,asof=bar+60) for tf in ('M1','M5','M15','H1','H4')})
    suite['modules'].update(Squeeze=dict(metrics={}),Waves=dict(metrics=dict(extreme=False)))
    engine=d['engine'];engine.update(tilt=0,flow=dict(basis=0),stable=1,long=55 if side>0 else 40,
                                    short=55 if side<0 else 40,ready=chosen)
    for key,x in engine['sides'].items():
        own=int(key)==side
        x.update(votes=dict(volume=True,stable=True,basis=True),regime=dict(allowed=True,risk=2.5),
                 veto=None,checks={},evidence=dict(trend=family=='PBV',steep_against=False),choices=[])
        suite['modules']['Engine']['metrics']['research_v2'][key].update(tape_delta_vote=own,tape_oi_vote=own)
        if own:
            x['checks'][route]=[dict(family=family,missing=[] if chosen else ['flow_zone'])]
            if chosen:
                x['evidence']['orderflow']=z
                x['choices']=[(route,family,z)]
                suite['candidates'].append(dict(system=route,family=family,side=side,zone=z,
                                                entry=px,risk_usdt=2.5,sl=d['sl'],tp=d['tp']))
    # A returning favorable candle need not retouch the old zone.
    candle=Bar(bar,100-side*.1,100.2,99.8,100,10) if touch else (
        Bar(bar,100.06,100.2,100.05,100.1,10) if side>0 else
        Bar(bar,99.94,99.95,99.8,99.9,10))
    f=dict(m1=[candle],m5=[Bar((bar+60)//300*300-300,100,100.2,99.8,100,10)],atr=1)
    st.setdefault('measurements',{}).setdefault('X',[]).append(suite['tape'])
    observe(st,'X',d,f,at)
    d['core']=flow_review(d)
    return d,at


def acquire(st,side):
    scan(st,side,300)
    d,at=scan(st,side,420)
    a=st['scenarios']['X'][f'Orderflow/PBV/{side}']
    assert a['watch_ready'] and sequence(a,d,d,at+.1)
    return a['setup_id'], a['expires_at']


class DormantSetup(TestCase):
    def test_valid_invalidation_does_not_reuse_sequence_after_family_returns(self):
        for s in (-1,1):
            for enabled in ('0','1'):
                with self.subTest(side=s,enabled=enabled),patch.dict(os.environ,{FLAG:enabled}):
                    st=dict(positions={},used={})
                    old,expiry=acquire(st,s)
                    key=f'Orderflow/PBV/{s}'
                    # This quote obeys normal quality. Only the PBV detector is absent;
                    # current CV branch has no route, so ordinary advance_setup skips it.
                    d,_=scan(st,s,480,family='CV',chosen=False,price=100-s*.6)
                    self.assertEqual(d['data_quality']['quality'],'OK')
                    if enabled=='1':
                        self.assertNotIn(key,st['scenarios']['X'])
                        self.assertEqual(st['scenario_log'][-1],[old,543,'INVALIDATED'])
                    else:
                        self.assertEqual(st['scenarios']['X'][key]['setup_id'],old)
                        self.assertEqual(st['scenarios']['X'][key]['expires_at'],expiry)
                        self.assertFalse(st['scenarios']['X'][key]['watch_ready'])
                    # A fresh native candidate after recovery still uses normal admission,
                    # but must never falsely certify a sequence invalidated in between.
                    px=100+s*.1
                    d,at=scan(st,s,540,price=px,touch=False)
                    a=st['scenarios']['X'][key]
                    self.assertEqual(a['setup_id']==old,enabled=='0')
                    self.assertEqual(sequence(a,d,d,at+.1),enabled=='0')
                    q=dict(d['quote'],asof=at+.1,received=at+.2)
                    p,reason=final_plan(st,'X',d,q,100,at+.3,px,1)
                    self.assertIsNone(reason)
                    self.assertTrue(p)
                    self.assertEqual(d['execution_review']['sequence'],old if enabled=='0' else None)
                    self.assertEqual((p['sl'],p['tp']),(d['sl'],d['tp']))
                    self.assertFalse(st['positions'])

    def test_missing_or_uncrossed_quote_does_not_retire_setup_or_reset_ttl(self):
        for s in (-1,1):
            for valid,price in ((False,100-s*.6),(True,100+s*.2)):
                with self.subTest(side=s,valid=valid),patch.dict(os.environ,{FLAG:'1'}):
                    st=dict(positions={},used={});old,expiry=acquire(st,s)
                    scan(st,s,480,family='CV',chosen=False,price=price,valid=valid)
                    a=st['scenarios']['X'][f'Orderflow/PBV/{s}']
                    self.assertEqual((a['setup_id'],a['expires_at']),(old,expiry))
                    self.assertFalse(a['watch_ready'])

    def test_exact_invalidation_edge_is_a_breach_for_both_sides(self):
        for s in (-1,1):
            with self.subTest(side=s),patch.dict(os.environ,{FLAG:'1'}):
                st=dict(positions={},used={});old,_=acquire(st,s)
                key=f'Orderflow/PBV/{s}'
                boundary=st['scenarios']['X'][key]['invalidation_level']
                scan(st,s,480,family='CV',chosen=False,price=boundary)
                self.assertNotIn(key,st['scenarios']['X'])
                self.assertEqual(st['scenario_log'][-1],[old,543,'INVALIDATED'])

    def test_unset_and_zero_fixture_equivalence(self):
        def run(value):
            with patch.dict(os.environ,{}):
                os.environ.pop(FLAG,None)
                if value is not None:os.environ[FLAG]=value
                st=fresh()
                for i in range(2):cycle(st,Fixture(1798462805+i*120))
                return {k:st[k] for k in ('rows','positions','closed','used','detectors','funnel_v3','stats')}
        self.assertEqual(run(None),run('0'))
        self.assertEqual(len(run('1')['rows']),7)
