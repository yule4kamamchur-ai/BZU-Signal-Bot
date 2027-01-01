"""Synthetic M5 reachability under explicitly supplied M1 evidence, no fills."""
import unittest
from research.core15.routes import classify, movement

from zenalgo_suite import compute,extra_routes
from zenalgo_delta import Bar
from math import sin

def make_suite(side,n,bounce):
    series=[100+sin(i/6) for i in range(180)]
    series+=[series[-1]-side*i*.5 for i in range(1,n+1)]
    series.append(series[-1]+side*bounce)
    bars=[Bar(1798704000+300*i,o,max(o,c)+.05,min(o,c)-.05,c,100 if i==len(series)-2 else 1) for i,(o,c) in enumerate(zip(series,series[1:]))]
    end=bars[-1].t+300
    def context(step):
        return [Bar(t,100,101,99,100,1) for t in range(end//step*step-120*step,end//step*step,step)]
    hourly,four=context(3600),context(14400)
    f=dict(m5=bars,m15=[],m1=[],h1=hourly,h4=four,now=bars[-1].t+300,sd=1,mid=100,atr=1,stable=1,controls={},sessions={},profile={'POC':100})
    d=dict(price=series[-1],trend=dict(avg=100,squeeze='RELEASE'),oi=dict(tag='UNKNOWN',oi_pct=None,valid=False),
           macro=dict(breadth=0,ethbtc=0,btc=0,eth=0,sol=0),vwap=dict(history=[]))
    p=dict(flow=side,volume=1,basis=0,z=0,basis_samples=30,vector='NEUTRAL',cumulative=side,delta=side,spot=0,spike=False)
    return compute(d,f,p,dict(D=100),100,0,None)

def check(suite,side):
    x=dict(value=None,reversal=dict(name='test',lo=99,hi=101),pullback=False,trend=False,
           pressure=True,steep_against=False,shift=False,divergence=False)
    trace={}
    extra_routes(x,suite,side,dict(mode='BLOCK'),trace)
    return trace['Momentum Scalp'][0]['missing']


class GateTests(unittest.TestCase):
    def test_momentum_reachable_both_sides_with_actual_m5_math(self):
        for side,n,bounce in [(1,10,3),(-1,16,5)]:
            suite=make_suite(side,n,bounce)
            self.assertEqual(check(suite,side),[])
            suite['modules']['Waves']['metrics']['money']=0
            self.assertEqual(check(suite,side),['money'])

    def test_ordered_ma_direction_and_priority(self):
        d=dict(data_quality=dict(quality='OK'),trend=dict(ma=[4,3,2,1]),engine=dict(tilt=.02),
               suite=dict(modules={'Squeeze':dict(metrics=dict(research_v2={})), 'Waves':dict(metrics=dict(extreme=False))}))
        self.assertEqual(classify(d),('TREND_UP',True))
        d['engine']['tilt']=-.02
        self.assertEqual(classify(d),('RANGE',False))
        d['trend']['ma']=[1,2,3,4]
        self.assertEqual(classify(d),('TREND_DOWN',True))
        d['suite']['modules']['Squeeze']['metrics']['research_v2']=dict(compressed=True)
        self.assertEqual(classify(d),('SQUEEZE',True))
        d['data_quality']['quality']='UNKNOWN'
        self.assertEqual(classify(d),('UNKNOWN',False))

    def test_bbo_before_next_decision_and_horizon(self):
        def quote(t,v):
            return dict(quote=dict(bid=v-1,ask=v+1,asof=t-2,received=t-1),
                        data_quality=dict(quality='OK',decision_timestamp=t))
        a,b=quote(100,100),quote(220,101)
        self.assertAlmostEqual(movement(a,b,120),100)
        self.assertIsNone(movement(a,b,360))
        b['quote']['received']=221
        self.assertIsNone(movement(a,b,120))
        b['quote'].update(asof=100,received=102)
        self.assertIsNone(movement(a,b,120))

    def test_route_and_outcome_accounting(self):
        from pathlib import Path
        import json
        from research.core15.routes import BASE,LAST,REV,SYSTEMS
        data=json.loads(Path('research/core15/routes.json').read_text())
        self.assertEqual((data['start_exclusive'],data['end_inclusive'],data['revision']),(BASE,LAST,REV))
        self.assertEqual(sum(data['regimes'].values()),7*data['cycles'])
        self.assertEqual(set(data['routes']),set(SYSTEMS))
        for r in data['routes'].values():
            self.assertEqual(r['side_checks'],14*data['cycles'])
            self.assertEqual(r.get('choices',0),sum(v for k,v in r.items() if k.startswith('audit_')))
            # A plan can also fail the later BBO zone-side recheck.
            self.assertLessEqual(r.get('choices',0),r.get('plans',0)+r.get('audit_NO_STRUCTURE',0)+r.get('audit_ZONE_SIDE',0))
        for reason,b in data['blockers'].items():
            self.assertEqual(b['events'],sum(r.get('audit_'+reason,0) for r in data['routes'].values()))
            self.assertLessEqual(data['follow']['120/reason/'+reason]['n'],b['events'])
