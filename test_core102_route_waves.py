"""Ten native route isolation: missing Waves only denies Momentum."""
import os
from unittest import TestCase
from unittest.mock import patch
from zenalgo_systems import routes
from zenalgo_suite import CATALOG, SYSTEMS, extra_routes, route_support
from zenalgo import fresh,cycle
from zenalgo_fixture import Fixture

FLAG='MOON_ROUTE_WAVES_AVAILABILITY'


def route_case(side):
    z=dict(name='level',lo=100,hi=100)
    x=dict(level=z,swing=z,orderflow=z,value=z,reversal=z,trend=True,pullback=True,
           pressure=True,shift=True,steep_against=False,divergence=True,
           stack=True,break_=z,release=z,sniper=z,detector=True,vector=True,wave=True)
    x['break']=x.pop('break_')
    modules={name:dict(side=side,available=True,metrics={}) for name in CATALOG}
    modules['ADX']['metrics']=dict(strong=True,rising=True)
    modules['Waves']['metrics']=dict(cross=side,low=-70,high=70,money=side)
    return x,dict(modules=modules),dict(mode='ALIGNED')


def evaluate(side,enabled,change=None):
    x,suite,regime=route_case(side)
    if change:change(suite['modules']['Waves'])
    trace={}
    with patch.dict(os.environ,{FLAG:enabled}):
        choices=routes(x,trace)+extra_routes(x,suite,side,regime,trace)
    return choices,trace


class RouteIsolation(TestCase):
    def test_valid_input_all_ten_routes_unchanged_both_directions(self):
        for s in (-1,1):
            old=evaluate(s,'0');new=evaluate(s,'1')
            self.assertEqual(old,new)
            self.assertEqual(set(SYSTEMS),{x[0] for x in old[0]})

    def test_unavailable_stale_and_missing_waves_do_not_contaminate_others(self):
        for s in (-1,1):
            baseline,btrace=evaluate(s,'0')
            expected=[x for x in baseline if x[0]!='Momentum Scalp']
            for change in (lambda w:w.update(available=False),
                           lambda w:w.update(available=False,metrics={}),
                           lambda w:w.update(available=True,metrics=None),
                           lambda w:w.update(available=True,metrics={})):
                with self.subTest(side=s,change=change):
                    chosen,trace=evaluate(s,'1',change)
                    self.assertEqual(chosen,expected)
                    self.assertEqual(set(trace['Momentum Scalp'][0]['missing']),{'cross','extreme','money'})
                    self.assertEqual({k:v for k,v in trace.items() if k!='Momentum Scalp'},
                                     {k:v for k,v in btrace.items() if k!='Momentum Scalp'})

    def test_nonfinite_wrong_type_or_missing_wave_fields_fail_only_own_predicate(self):
        for s in (-1,1):
            baseline,btrace=evaluate(s,'0');expected=[x for x in baseline if x[0]!='Momentum Scalp']
            extreme='low' if s>0 else 'high'
            for key,reason in (('cross','cross'),(extreme,'extreme'),('money','money')):
                for value in (None,False,True,'invalid',float('nan'),float('inf'),-float('inf'),10**1000):
                    with self.subTest(side=s,key=key,value=value):
                        chosen,trace=evaluate(s,'1',lambda w:w['metrics'].update({key:value}))
                        self.assertEqual(chosen,expected)
                        self.assertEqual(trace['Momentum Scalp'][0]['missing'],[reason])
                        self.assertEqual({k:v for k,v in trace.items() if k!='Momentum Scalp'},
                                         {k:v for k,v in btrace.items() if k!='Momentum Scalp'})

    def test_absent_or_non_mapping_waves_module_is_local_and_has_no_rank_vote(self):
        for s in (-1,1):
            baseline,btrace=evaluate(s,'0');expected=[x for x in baseline if x[0]!='Momentum Scalp']
            _,normal,_=route_case(s)
            with patch.dict(os.environ,{FLAG:'1'}):
                for value in (None,[], 'broken', {'available':True,'metrics':{}},
                              {'available':True,'side':True,'metrics':{}}):
                    x,suite,regime=route_case(s);suite['modules']['Waves']=value
                    trace={};chosen=routes(x,trace)+extra_routes(x,suite,s,regime,trace)
                    self.assertEqual(chosen,expected)
                    self.assertEqual(set(trace['Momentum Scalp'][0]['missing']),{'cross','extreme','money'})
                    self.assertNotIn('Waves',route_support(suite,'Momentum Scalp',s)['evidence'])
                    for other in set(SYSTEMS)-{'Momentum Scalp'}:
                        self.assertEqual(route_support(suite,other,s),route_support(normal,other,s))
                x,suite,regime=route_case(s);del suite['modules']['Waves']
                trace={};chosen=routes(x,trace)+extra_routes(x,suite,s,regime,trace)
                self.assertEqual(chosen,expected)
                self.assertNotIn('Waves',route_support(suite,'Momentum Scalp',s)['evidence'])

    def test_unset_and_zero_fixture_identical_on_normal_data(self):
        def run(value):
            with patch.dict(os.environ,{}):
                os.environ.pop(FLAG,None)
                if value is not None:os.environ[FLAG]=value
                st=fresh()
                for i in range(2):cycle(st,Fixture(1798462805+i*120))
                return {k:st[k] for k in ('rows','positions','closed','detectors','funnel_v3','stats','scenarios')}
        self.assertEqual(run(None),run('0'))
        self.assertEqual(run('0'),run('1'))
