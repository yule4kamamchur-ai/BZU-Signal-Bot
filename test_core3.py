import unittest
from unittest.mock import patch

from research.retests import Returns
from test_trading_core import scenario
from zenalgo_core import final_plan,sequence
from zenalgo_delta import Bar
from zenalgo_events import after_timing,momentum
from zenalgo_five import review,same_watch
from zenalgo_systems import geometry,triggers
from zenalgo_timeline import account
from zenalgo_v3 import observe


def scan(st,side,family,bar,route,level=100):
    _,d,_,q=scenario(side)
    now=bar+63
    z=dict(lo=level,hi=level,name='M5' if family=='TV' else 'D VWAP')
    d.update(quote=dict(q,asof=now-1,received=now),bar=0,trigger_bar=bar,price=100,zone=z,
             family=family,trend=dict(regime='RANGE'),status='READY' if route else 'WAIT_AREA')
    suite=d['suite']
    suite.update(tape=dict(at=bar+60,valid=True,delta=side),candidates=[],mtf={
        tf:dict(valid=True,asof=bar+60) for tf in ('M1','M5','M15','H1','H4')})
    suite['modules'].update(Squeeze=dict(metrics={}),Waves=dict(metrics=dict(extreme=False)))
    engine=d['engine']
    engine.update(tilt=0,flow=dict(basis=0),stable=1,long=55,short=40,ready=route)
    for key,x in engine['sides'].items():
        active=int(key)==side
        x.update(votes=dict(volume=True,stable=True,basis=True),regime=dict(allowed=True),veto=None,
                 checks={},evidence=dict(trend=True,steep_against=False),choices=[])
        suite['modules']['Engine']['metrics']['research_v2'][key].update(tape_delta_vote=active,tape_oi_vote=active)
        if active:
            loc='break' if family=='TV' else 'reversal'
            x['evidence']['watch_'+loc]=z
            x['checks']['Five Elements']=[dict(family=family,missing=[] if route else [loc])]
            if route:
                x['evidence'][loc]=z
                x['choices']=[('Five Elements',family,z)]
                suite['candidates'].append(dict(system='Five Elements',family=family,side=side,zone=z,
                                                entry=100,risk_usdt=2.5,sl=d['sl'],tp=d['tp']))
    f=dict(m1=[Bar(bar,100-side*.1,100.2,99.8,100,10)],
           m5=[Bar((bar+60)//300*300-300,100,100.2,99.8,100,10)],atr=1)
    st.setdefault('measurements',{}).setdefault('X',[]).append(suite['tape'])
    observe(st,'X',d,f,now)
    return d,st['scenarios']['X'][f'Five Elements/{family}/{side}']


class Five(unittest.TestCase):
    def test_watch_is_not_a_route(self):
        for s in (1,-1):
            bars=[Bar(i*300,100,100.1,99.9,100,2) for i in range(12)]
            bars.append(Bar(3600,100,100.5,99.5,100+.4*s,5))
            edge=100+.1*s
            m=[Bar(i*60,edge+.05*s,edge+.1,edge-.1,edge,1) for i in range(65)]
            z=dict(name='D VWAP',lo=edge,hi=edge,fresh=False)
            f=dict(m1=m,m5=bars,mid=edge,sd=0,sessions={},atr=.4,profile=dict(POC=edge,VAH=edge,VAL=edge))
            p=dict(flow=s,delta=s,cumulative=s,z=0,wave=s,volume=2,cross=s,vector='UP' if s==1 else 'DOWN')
            with patch('zenalgo_systems.zones',return_value=[z]):
                choices,_,ev=triggers(dict(price=edge,vwap=dict(anchors={})),f,p,s,True,.1,0)
            self.assertTrue(ev['watch_break'] and ev['watch_reversal'])
            self.assertFalse(ev['break'] or ev['reversal'] or choices)

    def test_observed_then_confirmed_both_families(self):
        for s in (-1,1):
            for family in ('TV','CV'):
                st={}
                _,first=scan(st,s,family,300,False)
                self.assertFalse(first['watch_ready'] or first['confirmation_timestamps'])
                self.assertTrue(first['provisional'])
                self.assertEqual(first['five']['next'],'TOUCH')
                d,a=scan(st,s,family,420,True)
                self.assertEqual(a['setup_id'],first['setup_id'])
                self.assertFalse(a['provisional'])
                self.assertTrue(sequence(a,d,d,484))
                self.assertEqual(a['five']['next'],'PRICE_REVIEW')
                self.assertEqual(a['five']['observed'],5)
                self.assertFalse(sequence(dict(a,provisional=True),d,d,484))
                self.assertFalse(sequence(dict(a,flow_close=420),d,d,484))
                d['suite']['tape']['disputed']=True
                self.assertFalse(sequence(a,d,d,484))

    def test_recheck_and_per_bar_counters(self):
        from zenalgo_evidence import record
        st={}
        d,a=scan(st,1,'CV',300,False)
        d['suite']['windows']={'1':dict(reason='GAP')}
        for _ in range(2):record(st,{'X':d},363)
        stats=st['flow_audit']['five']['branches']['CV/1']
        self.assertEqual((stats['samples'],stats['provisional'],stats['next']),(1,1,{'TOUCH':1}))
        d,a=scan(st,1,'CV',420,True)
        self.assertTrue(sequence(a,d,d,485))
        self.assertFalse(sequence(dict(a,flow_close=None),d,d,485))
        d['suite']['modules']['Engine']['metrics']['research_v2']['1']['tape_oi_vote']=None
        self.assertFalse(sequence(a,d,d,485))

    def test_no_carry_between_legs_or_changed_levels(self):
        for s in (-1,1):
            for family,bar,level in [('TV',540,100),('CV',420,100-.3*s)]:
                st={}
                _,first=scan(st,s,family,300,False)
                _,a=scan(st,s,family,bar,True,level)
                self.assertNotEqual(first['setup_id'],a['setup_id'])
                self.assertFalse(a['watch_ready'])
                self.assertFalse(same_watch(first,dict(a['zone'],name='unrelated'),first['watch_leg']))

    def test_unverified_data_and_frozen_proof(self):
        for s in (-1,1):
            st,d,a,q=scenario(s)
            votes=d['suite']['modules']['Engine']['metrics']['research_v2'][str(s)]
            votes.update(tape_delta_vote=True,tape_oi_vote=True)
            self.assertIsNone(review(a,d,d,364)['factors']['stable'])
            p,why=final_plan(st,'X',d,q,100,364,100,1)
            self.assertIsNone(why)
            self.assertEqual(p['sl'],d['sl'])
            d['suite']['tape']['at']+=60
            self.assertIsNone(review(a,d,d,364)['factors']['delta'])
            self.assertTrue(d['execution_review']['five']['factors']['delta'])


class History(unittest.TestCase):
    def test_after_m5_only_and_deduplicated(self):
        for s in (-1,1):
            for window in (1,2,3,5):
                a={}
                for t in (300,600):momentum(a,t,s,0,-60*s,0,0,0,40,40,window)
                momentum(a,900,s,0,0,s,s,s,40+s,40,window)
                self.assertFalse(after_timing(a,window,900,[]))
                row,=after_timing(a,window,960,['cross','money','reverse'])
                self.assertEqual(row['pending'],['money','reverse'])
                self.assertFalse(row['native'] or row['reacted'])
                self.assertFalse(after_timing(a,window,1200,[]))
                self.assertFalse(after_timing(dict(a,last=900+window*300),window,960+window*300,[]))

    def test_refusal_deadline_never_renewed(self):
        _,d,a,_=scenario()
        r=Returns()
        for at in (350,400):
            r.refuse('X','k',a,d['zone'],at,'ZONE_SIDE')
        r.check('X',{'k':a},650)
        self.assertTrue(r.pending)
        r.check('X',{'k':a},651)
        self.assertFalse(r.pending)
        r.refuse('X','k',a,d['zone'],655,'ZONE_SIDE')
        r.check('X',{'k':dict(a,setup_id='other')},660)
        c=r.counts['ZONE_SIDE']
        self.assertEqual([c[i] for i in ('observations','episodes','retired','timeout')],[3,2,1,1])

    def test_recovery_needs_same_identity_and_later_quote(self):
        _,d,a,q=scenario()
        d['quote']=q
        d['engine']['sides']['1'].update(regime=dict(allowed=True,risk=2.5),veto=None)
        r=Returns()
        r.rows.append(dict(refused=[]))
        r.refuse('X','k',a,d['zone'],350,'ZONE_SIDE')
        for stamp,who in [(350,a),(364,dict(a,setup_id='other'))]:
            r.recover('X','k',who,d['zone'],stamp,d,d,False)
        self.assertFalse(r.events)
        r.recover('X','k',a,d['zone'],364,d,d,False)
        self.assertEqual(r.events[0]['delay'],14)
        self.assertEqual(r.counts['ZONE_SIDE']['common_and_fresh'],1)

    def test_distinct_geometry_causes_and_record(self):
        for piv,code in [([], 'NO_PIVOT_PAIR'),([(0,1,'L'),(1,2,'H')],'ZONE_OUTSIDE_IMPULSE')]:
            z=dict(name='VWAP',lo=3,hi=3)
            detail={}
            with patch('zenalgo_systems.swings',return_value=piv):
                self.assertIsNone(geometry(dict(price=3),dict(m15=[]),z,1,'Starter',audit=detail))
            self.assertEqual(detail['cause'],code)
            row=dict(system='Starter',family='PBV',zone=z,side=1,reason='NO_STRUCTURE',**detail)
            x=dict(choices=[('Starter','PBV',z)])
            st=dict(positions={})
            d=dict(price=3,bar=1,suite=dict(candidates=[],geometry_rejections=[row]),engine=dict(sides={'1':x}))
            account(st,{'X':d},65)
            saved=st['execution_audit']['recent'][0]
            self.assertEqual(saved['cause'],code)
            self.assertNotIn('setup_id',saved)

    def test_open_marks_separate_from_closed_net(self):
        from research.refusals import outcomes
        _,d,_,q=scenario()
        row=dict(k='X',q=q,bar=300,t=364,anchor=100,atr=1,refused=[('ZONE_SIDE',d)])
        bars={'X':{420:Bar(420,100,100.7,99.9,100.5,20)}}
        rates={'X':{}}
        def run(end,details=True):
            return outcomes([row],bars,rates,end,include_open=details)['ZONE_SIDE']
        self.assertNotIn('floating',run(480,False))
        self.assertIsNone(run(420)['floating'])
        marked=run(480)
        self.assertEqual(marked['counts']['unresolved'],1)
        self.assertEqual(marked['summary']['net'],0)
        self.assertGreater(marked['floating'],0)
        bars['X'][480]=Bar(480,100,108,99,107,20)
        closed=run(540)
        self.assertEqual(closed['floating'],0)
        self.assertEqual(closed['summary']['trades'],1)
        self.assertGreater(closed['summary']['net'],0)
