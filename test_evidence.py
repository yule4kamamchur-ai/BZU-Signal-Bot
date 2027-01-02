import json, unittest
from pathlib import Path
import zenalgo_config as C
from zenalgo import cycle, fresh, advance
from zenalgo_delta import Bar
from zenalgo_fast import observe, verified, quote
from zenalgo_fixture import Fixture
from zenalgo_math import efficiency, seasonality, oscillators, adaptive, zscore
from test_zenalgo import Q,trade
from research.paired import eligible,permits

class Evidence(unittest.TestCase):
    def test_extensions(self):
        s=cycle(fresh(),Fixture())
        partial={x['name'] for x in json.loads(Path('docs/modernization/FIDELITY_MATRIX.json').read_text())['indicators'] if x['status']=='PARTIAL'}
        self.assertEqual(len(partial),21)
        for k,d in s['rows'].items():
            mods=d['suite']['modules']
            data={k:v['metrics']['research_v2'] for k,v in mods.items() if 'research_v2' in v['metrics']}
            self.assertEqual(set(data),partial)
            json.dumps(data,allow_nan=False)
            self.assertIsNone(data['Delta']['actual14'])
            self.assertIsNone(data['Advanced Open Interest']['tag_by_tape'])
            self.assertIsNone(data['Doji']['flow_side'])
            self.assertEqual(data['Detector']['state'],'NO_PAIR')
            self.assertEqual(data['Waves']['frames']['M5']['wave'],mods['Waves']['metrics']['wave'])
            self.assertEqual(data['Mars']['frames']['M5']['ma'],mods['Mars']['metrics']['ma'])
            self.assertEqual(data['Dominator']['peer_count'],11)
            self.assertLessEqual(abs(data['Platinum']['score']),1)
            self.assertEqual(len(data['Avenger']['ribbon']),6)
            self.assertEqual(len(s['measurements'][k][-1]['ohlcv']),5)
    def test_no_lookahead_or_flat_zeros(self):
        self.assertEqual(efficiency([1,2,3]),1)
        self.assertEqual(efficiency([1,2,1]),0)
        self.assertEqual(adaptive([3]*20),[3]*20)
        self.assertIsNone(zscore(1,[2]*30))
        self.assertAlmostEqual(zscore(3,[0,2]*15),2)
        bars=[Bar(i*604800,10,12,9,11,100) for i in range(25)]
        t=bars[-1].t
        self.assertEqual(seasonality(bars,t),seasonality(bars[:-1],t))
        self.assertEqual(oscillators(bars)[0]['spread'],0)
    def test_join(self):
        b=Bar(120,1,1,1,1,100)
        r=dict(t=186,cycle=183,decision=185.1,bar=120,q=dict(asof=184,received=184.5,bid=.99,ask=1,contract=.1,oi=1),
               oi=dict(valid=True,oi=1),tape=dict(at=180,trades=20,valid=True,volume=10,buy=6,sell=4,delta=2,quote_time=183,oi=1))
        self.assertIsNone(eligible(r,b))
        self.assertEqual(eligible(dict(r,q=dict(r['q'],asof=249)),b),'quote_time')
        self.assertEqual(eligible(dict(r,tape=dict(r['tape'],at=240)),b),'bar')
        self.assertEqual(eligible(dict(r,oi=dict(valid=False)),b),'oi')
        self.assertEqual(eligible(dict(r,tape=dict(r['tape'],volume=99)),b),'volume')
    def test_gate(self):
        a=dict(score=49,veto=None,regime=dict(allowed=True))
        r=dict(sides={'1':a,'-1':dict(a,score=53)},tape=dict(delta=-1))
        self.assertFalse(permits(r,1,'common'))
        self.assertTrue(permits(r,1,'independent'))
        self.assertFalse(permits(r,1,'independent_flow'))
        a['regime']['allowed']=False
        self.assertFalse(permits(r,1,'independent'))

class Fast(unittest.TestCase):
    def make(self,side=1,parent=610,anchor=99):
        p=dict(trade(side),symbol='K',opened=parent,checked=parent)
        return dict(mode='PAPER',ledger=C.LEDGER,updated=parent,positions={'K':p},
          rows={'K':dict(quote=Q,vwap={'anchors':{'D':anchor}},atr=1)},watch=dict(parent=parent,fast=[]))
    def record(self,state,points):
        lines=[json.dumps(['K',[t*1000,t*1000+100,x-.01,x+.01]]) for t,x in points]
        times=iter(t*1000+110 for t,x in points)
        state['watch']['fast']=[r for r in observe(state,lines,lambda:next(times)) if r['event']]
        return verified(state,'K',730)
    def replay(self,state,events,trail=None,bar=None):
        feed=Fixture(730);feed.settlements=lambda *_:[]
        feed.bars=lambda *_:[bar or Bar(660,100,101,99,100,1)]
        return advance(state['positions']['K'],'K',Q,feed,None,False,events,trail)
    def test_long_and_short(self):
        for side in (1,-1):
            for step,reason in [(9,'TAKE_PROFIT'),(-3,'STOP')]:
                state=self.make(side)
                events=self.record(state,[(611,100+side*step)])
                self.assertTrue(self.replay(state,events))
                p=state['positions']['K']
                self.assertEqual((p['closed'],p['reason']),(611,reason))
                self.assertEqual(len(p['fast_events']),1)
    def test_be_lock(self):
        for anchor,reason in [(99,'BE_STOP'),(102,'PROFIT_LOCK_STOP')]:
            s=self.make(anchor=anchor)
            actions=self.record(s,[(615,103),(623,100)])
            self.assertEqual(len(actions),2)
            self.assertTrue(self.replay(s,actions,anchor-C.ATR_BUFFER))
            self.assertEqual(s['positions']['K']['reason'],reason)
    def test_old_stop_wins_ambiguous_bar(self):
        s=self.make();actions=self.record(s,[(670,110)])
        self.assertTrue(self.replay(s,actions,bar=Bar(660,100,110,97,99,1)))
        self.assertEqual(s['positions']['K']['reason'],'STOP')
    def test_validation(self):
        self.assertFalse(quote([0,2100,1,2],2101))
        self.assertFalse(quote([0,100,2,1],101))
        s=self.make()
        self.assertEqual(len(self.record(s,[(609,97),(615,97),(615,97)])),1)
        s['watch']['fast'][0]['event']['action']='TAKE_PROFIT'
        self.assertEqual(verified(s,'K',730),[])
        self.record(s,[(615,97)])
        s['positions']['K']['opened']+=1
        self.assertEqual(verified(s,'K',730),[])
        s=self.make();self.record(s,[(615,97)])
        s['updated']+=120
        self.assertEqual(verified(s,'K',800),[])
        s=self.make();s['mode']='FIXTURE'
        self.assertEqual(self.record(s,[(615,97)]),[])
        s=self.make(parent=3550)
        self.assertFalse(list(observe(s,[json.dumps(['K',[3600000,3600001,90,91]])],lambda:3600002)))
    def test_quote_total_age(self):
        self.assertFalse(quote([500,2450,1,2],2501))
        self.assertTrue(quote([500,2450,1,2],2500))
    def test_entry_minute_and_later_bar(self):
        s=self.make()
        actions=self.record(s,[(625,103),(681,99.8)])
        self.assertTrue(self.replay(s,actions))
        self.assertEqual(s['positions']['K']['reason'],'BE_STOP')
        self.assertEqual(len(s['positions']['K']['fast_events']),2)
    def test_no_retroactive_stop(self):
        s=self.make()
        actions=self.record(s,[(693,103)])
        p=s['positions']['K']
        feed=Fixture(720);feed.settlements=lambda *_:[]
        feed.bars=lambda *_:[Bar(660,99,104,99,103,1)]
        self.assertFalse(advance(p,'K',dict(Q,price=103),feed,None,False,actions))
        self.assertEqual(p['stop_reason'],'BE_STOP')
    def test_insufficient_samples_never_promoted(self):
        report=json.loads(Path('docs/modernization/PAIRED.json').read_text())
        self.assertEqual(report['approved'],[])
        self.assertEqual(len(report['systems']),10)
        self.assertEqual(report['accepted']+sum(report['excluded'].values()),report['total'])
        for name,x in report['selections'].items():
            if not any(s['window_closes'][0]>=C.MIN_CALIBRATION_CLOSES[0] for s in report['systems'][name].values()):
                self.assertIsNone(x['train_choice'])

class HourBoundary(unittest.TestCase):
    def test_continuous_hour_has_no_authority(self):
        from copy import deepcopy
        from zenalgo_fast import continuous
        from tempfile import TemporaryDirectory
        for s in (1,-1):
            state=Fast().make(s,parent=3550)
            initial=deepcopy(state)
            def line(t,x):return json.dumps(['K',[t,t+1,x-.01,x+.01]])
            messages=[line(3600000,100),line(3600000,110),line(3600010,100-5*s),
                      line(3600020,100+10*s),line(3600030,100),line(3671000,100)]
            with TemporaryDirectory() as folder:
                times=iter([3600000,3600000,3600002,3600003,3600012,3600022,3603000,3671002])
                records=list(continuous(state,messages,lambda:next(times),folder+'/window'))
            self.assertEqual(state,initial)
            self.assertEqual([r['pending_hour'] for r in records],['INSIDE','STOP','TARGET'])
            self.assertTrue(all('event' not in r for r in records))
            self.assertEqual(records[0]['price'],100-.01*s)
            state['watch']['fast']=records
            self.assertFalse(verified(state,'K',3670))
