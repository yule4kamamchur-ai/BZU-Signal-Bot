import json
import unittest
from copy import deepcopy
from zenalgo_delta import Bar
from zenalgo_systems import aligned_oi
from zenalgo_v3 import advance_setup,setup,quality,manage_thesis
from zenalgo import cycle,fresh
from zenalgo_fixture import Fixture


class MoonV3(unittest.TestCase):
    def test_zone_side_audit(self):
        from zenalgo_systems import zone_side_ok,missing_plan
        from zenalgo_audit import lifecycle
        from zenalgo_timeline import account
        for price,edge in ((39.55,39.525),(2.149,2.14753125),(.5459,.5458125),(39.59,39.575208333333336)):
            z=dict(name='test',lo=edge,hi=edge)
            self.assertFalse(zone_side_ok(price,z,-1))
            self.assertTrue(zone_side_ok(edge,z,-1))
            self.assertTrue(zone_side_ok(price,z,1))
            self.assertEqual(missing_plan(dict(price=edge),z,-1),'NO_STRUCTURE')
            self.assertEqual(missing_plan(dict(price=edge-.001),z,1),'ZONE_SIDE')
            x=dict(choices=[('Avenger Flow','PBV',z)],regime=dict(mode='ALIGNED'))
            d=dict(price=price,bar=0,trigger_bar=0,suite=dict(candidates=[]),engine=dict(sessions={},sides={'-1':x}))
            state=dict(positions={})
            account(state,{'X':d},100)
            self.assertEqual(state['execution_audit']['recent'][0]['reason'],'ZONE_SIDE')
            self.assertEqual(lifecycle(d,'X',100)[0]['stage'],'LOCATION')

    def test_event_math(self):
        from zenalgo_events import money_flow,residual,oi_changes,momentum
        bars=[Bar(i*300,v,v,v,v,1) for i,v in enumerate((10,11,12,11))]
        self.assertEqual(money_flow(bars,2)[0],[900,100])
        self.assertAlmostEqual(money_flow(bars,2)[1][1],1200/23)
        self.assertIsNone(money_flow([bars[0]]*3,2)[0][1])
        gap=residual(bars,dict(start=900,lo=8,hi=12,side=1))
        self.assertEqual((gap['remaining_hi'],gap['mitigation']),(11,.25))
        h=[dict(exchange_time=t,oi=v) for t,v in ((1,100),(121,105),(241,1000))]
        self.assertEqual(oi_changes(h,122)['120']['change'],5)
        self.assertFalse(oi_changes(h,240))
        for s in (1,-1):
            seq={}
            momentum(seq,300,s,0,-55*s,0,0,0,40,40,3)
            momentum(seq,600,s,0,-52*s,s,0,0,40+s,40,3)
            momentum(seq,900,s,0,-40*s,0,s,s,40+s,40,3)
            self.assertEqual(seq['timing'],900)
            momentum(seq,1500,s,0,0,0,0,0,None,None,3)
            self.assertNotIn('timing',seq)

    def test_separate_entry_clock(self):
        from zenalgo_timeline import account
        p=dict(entry_cycle=100,opened=111,side=1,signal=dict(system='Starter',family='PBV'))
        state={'positions':{'X':p}}
        x=dict(choices=[('Starter','PBV',{})])
        account(state,{'X':dict(bar=0,trigger_bar=0,suite=dict(candidates=[]),engine=dict(sides={'1':x}))},100)
        self.assertEqual(state['execution_audit']['counts']['Starter']['executed'],1)

    def test_sequence_reset_and_ttl(self):
        for side in (-1,1):
            d=dict(market_state="RANGE",data_quality={'quality':'OK'})
            a=setup('K','Avenger Flow','PBV',side,dict(name='VWAP',lo=100,hi=100),60,d,2)
            def step(t,hit=False,reaction=False,flow=False,oi=None,missing=(),ready=False,px=100):
                advance_setup(a,t,t-60,px,hit,reaction,flow,oi,missing,ready,True)
            step(120,True,flow=True)
            self.assertNotIn('flow',a['confirmation_timestamps'])
            step(180,True,True,missing=['flow'])
            step(240,True,flow=True,missing=['oi'])
            a=json.loads(json.dumps(a))
            step(300,True,flow=True,oi=True,ready=True)
            self.assertEqual(a['current_state'],'STRONG')
            self.assertEqual(a['zone']['tests'],1)
            before=deepcopy(a)
            step(300,px=100-10*side)
            self.assertEqual(a,before)
            step(660)
            self.assertNotIn('flow',a['confirmation_timestamps'])
            step(720,px=100-10*side)
            self.assertEqual(a['current_state'],'INVALIDATED')
            a=before
            step(a['expires_at'])
            self.assertEqual(a['current_state'],'EXPIRED')

    def test_time_and_gap(self):
        d=dict(quote=dict(asof=181,received=182,bid=1,ask=2),trigger_bar=120,
               suite=dict(mtf={k:dict(valid=True,asof=180) for k in ('M1','M5','M15','H1','H4')}))
        self.assertEqual(quality(d,183)['quality'],'OK')
        for now in (179,181,300):
            self.assertEqual(quality(d,now)['quality'],'UNKNOWN')
        d['suite']['mtf']['H4']['asof']=184
        self.assertEqual(quality(d,183)['quality'],'UNKNOWN')
        f=dict(now=241,m1=[Bar(t,1,2,1,2,20) for t in (60,180,240)])
        r=aligned_oi(dict(price=2,oi=101),dict(price=1,oi=100,ts=61),f)
        self.assertFalse(r['valid'])
        self.assertEqual(r['tag'],'UNKNOWN')

    def test_review_only(self):
        s=cycle(fresh(),Fixture())
        d=next(iter(s['rows'].values()))
        self.assertEqual(d['data_quality']['quality'],'OK')
        self.assertIn('direction_audit',d['engine'])
        for side in (-1,1):
            p=dict(side=side,entry=100,initial_sl=100-2*side,sl=100-side,tp=100+4*side,
                   signal=dict(zone=dict(lo=99,hi=101),engine=deepcopy(d['engine'])))
            initial=deepcopy(p)
            manage_thesis(p,d,1)
            original=deepcopy(p['entry_thesis'])
            manage_thesis(p,{},2)
            self.assertEqual(p['health'],'UNKNOWN')
            manage_thesis(p,dict(d,price=100-3*side),3)
            self.assertEqual(p['health'],'INVALIDATED')
            self.assertEqual(original,p['entry_thesis'])
            self.assertEqual({k:p[k] for k in initial},initial)
            self.assertNotIn('closed',p)
