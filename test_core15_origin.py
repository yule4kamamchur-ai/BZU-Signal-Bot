"""Offline regressions for first-seen aggregate evidence."""
import copy
import json
import os
from statistics import mean,pstdev
from unittest import TestCase
from unittest.mock import patch

import zenalgo_passive_data as base
from test_zenalgo_passive_data import row_for,dense_inputs,SYMBOL,BASE

FLAG='MOON_M1_ORIGIN_ENABLED'
KEY='m1_origin_v1'


def point(i,source='REST'):
    r=row_for(i)
    r['first_observed_ms']=r['first_verified_ms']=r['known_ms']
    r['via']=source
    if source=='WS':
        r['stream']='continuous'
    return r


def z(rows):
    values=[r['delta'] for r in rows[:-1] if r.get('delta') is not None][-30:]
    return (rows[-1]['delta']-mean(values))/pstdev(values) if len(values)>=24 and pstdev(values) else None


def advance(h,prev=None,reported='auto',limit=5000):
    from zenalgo_m1_origin import collect
    return collect(SYMBOL,h,h[-1]['at']*1000+900,1,
                   z(h) if reported=='auto' else reported,prev,limit,{})


class Origin(TestCase):
    def test_integration_off_on_and_rollback(self):
        def step(i,flag,s):
            h=s.setdefault('measurements',{}).setdefault(SYMBOL,[])
            d,frame,feed,cut=dense_inputs(i,SYMBOL,h)
            h[-1].update(first_verified_ms=h[-1]['known_ms'],first_observed_ms=h[-1]['known_ms'])
            before=copy.deepcopy((h,d))
            with patch.dict(os.environ,{base.FLAG:'1',FLAG:flag},clear=True):
                base.attach(s,SYMBOL,d,frame,feed,cut)
            self.assertEqual((h,d),before)
            return s[base.KEY][SYMBOL]
        plain={}
        active={}
        for i in range(4):
            expected=step(i,'0',plain)
            actual=copy.deepcopy(step(i,'1',active))
            self.assertIn(KEY,actual)
            self.assertEqual(actual.pop(KEY)['bound'],i+1)
            self.assertEqual(actual,expected)
        self.assertEqual(step(4,'0',active),step(4,'0',plain))

    def test_intervening_no_retroactive_decision(self):
        from zenalgo_m1_origin import unpack
        h=[point(i) for i in range(-8,2)]
        for r in h[-2:]:
            r.update(first_observed_ms=h[-1]['known_ms'],first_verified_ms=h[-1]['known_ms'],
                     known_ms=h[-1]['known_ms'])
        out=advance(h)
        end,cut,records=unpack(SYMBOL,out)
        self.assertEqual(len(records),2)
        self.assertEqual(records[str(BASE)][3],cut)
        self.assertGreater(cut,(BASE+60)*1000)
        self.assertEqual(end,BASE+60)
        self.assertEqual(out['status'],'UNKNOWN')

    def test_revisions_restart_and_24_point_minimum(self):
        from zenalgo_m1_origin import unpack
        h=[]
        old=None
        for i in range(34):
            h.append(point(i))
            if i==1:
                when=h[-1]['known_ms']
                h[0].update(via='WS',stream='continuous',known_ms=when,revised_ms=when)
            out=advance(h,old)
            self.assertEqual(out['status'],'UNKNOWN' if i<24 else 'OBSERVED_M1_Z')
            if i>=24:self.assertAlmostEqual(out['z'],z(h))
            if i==24:
                rec=unpack(SYMBOL,out)[2][str(BASE)]
                self.assertEqual(rec[0],'REST')
                self.assertEqual(rec[2],point(0)['known_ms'])
                self.assertEqual(rec[5][0],'WS/continuous')
                self.assertEqual(rec[5][2],point(1)['known_ms'])
                for bad in (999,None,True,float('nan')):
                    self.assertIsNone(advance(h,old,bad)['z'])
            old=json.loads(json.dumps(out))
        self.assertEqual(old['bound'],31)
        self.assertNotIn(str(BASE),unpack(SYMBOL,old)[2])

    def test_contradiction_sticky_even_if_values_return(self):
        from zenalgo_m1_origin import unpack,collect
        for case in ('side','count','ohlcv','raw','contract','disputed','clock'):
            h=[point(0)]
            old=advance(h)
            h.append(point(1))
            minutes={}
            if case=='side':h[0].update(buy=2,sell=18,delta=-16)
            if case=='count':h[0]['trades']+=1
            if case=='ohlcv':h[0]['ohlcv'][1]+=1
            if case=='raw':minutes[str(BASE-60)]={'status':'CONFLICT'}
            if case=='disputed':h[0]['disputed']=True
            if case=='clock':h[0]['flow_received_ms']-=1
            new=collect(SYMBOL,h,(BASE+60)*1000+900,2 if case=='contract' else 1,None,old,5000,minutes)
            restored=advance([point(i) for i in range(3)],json.loads(json.dumps(new)))
            self.assertEqual(unpack(SYMBOL,restored)[2][str(BASE)][-1],'CONFLICT',case)

    def test_no_late_rebinding_or_clock_fabrication(self):
        for change in (dict(known_ms=BASE*1000+901),dict(first_verified_ms=None),
                       dict(flow_received_ms=BASE*1000-1),dict(flow_received_ms=True),
                       dict(first_observed_ms=BASE*1000-1),dict(revised_ms=BASE*1000+90),
                       dict(via='OTHER'),dict(delta=None),dict(valid=False)):
            out=advance([dict(point(0),**change)])
            self.assertEqual(out['bound'],0,change)
            self.assertEqual(advance([point(0),point(1)],out)['bound'],1)
        with self.assertRaises(ValueError):advance([point(0),point(0)])
        with self.assertRaises(ValueError):advance([point(0)],advance([point(0)]))

    def test_caps_checksum_and_recovery(self):
        import base64,zlib
        from zenalgo_m1_origin import unpack,add,wire
        h=[point(i) for i in range(8)]
        x=advance(h)
        self.assertIsNone(advance(h,limit=20))
        short=advance(h,limit=260)
        self.assertEqual(short['reason'],'BYTE_CAP')
        self.assertLessEqual(len(wire(short)),260)
        with self.assertRaises(ValueError):unpack('OTHER',x)
        for bad in (dict(x,digest='changed'),dict(x,data='!'),
                    dict(x,data=base64.b64encode(zlib.compress(b'0'*50000)).decode())):
            v={'oi':{'minutes':{}}}
            add(SYMBOL,v,{KEY:bad},h,1,None,h[-1]['known_ms']+1,36864)
            self.assertEqual(v[KEY]['status'],'UNKNOWN')
            self.assertEqual(advance(h+[point(8)],v[KEY])['bound'],1)

    def test_same_full_cycle_requests_and_public_state(self):
        import zenalgo
        from zenalgo_fixture import Fixture
        from zenalgo_adapter import export
        def one(value):
            feed=Fixture()
            with patch.dict(os.environ,{base.FLAG:'1',FLAG:value},clear=True), \
                    patch.object(feed,'request',wraps=feed.request) as calls:
                s=zenalgo.cycle(zenalgo.fresh(),feed)
                s['mode']='FIXTURE'
                public=export(s)
                self.assertNotIn(KEY,json.dumps(public))
                s.pop(base.KEY)
            return calls.call_args_list,s,public
        self.assertEqual(one('0'),one('1'))

    def test_first_conflict_or_backdated_correction(self):
        h=[point(i) for i in range(26)]
        prev=None
        for n in range(1,26):
            prev=advance(h[:n],prev)
        self.assertEqual(prev['status'],'OBSERVED_M1_Z')
        for change in [dict(conflict=True),
                       dict(via='WS',stream='continuous',known_ms=h[0]['known_ms']+1),
                       dict(via='WS',stream='continuous',known_ms=h[0]['known_ms']+1,
                            revised_ms=h[0]['known_ms']+1),
                       dict(via='WS',stream='continuous',known_ms=h[-1]['known_ms'])]:
            with self.subTest(change=change):
                rows=[dict(h[0],**change)]+h[1:]
                self.assertEqual(advance(rows,prev)['status'],'UNKNOWN')
