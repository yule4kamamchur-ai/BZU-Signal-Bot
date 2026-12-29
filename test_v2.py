import json, unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from zenalgo_data import observed_flow,by_frame,heikin,load_watch
from zenalgo_delta import Bar
from zenalgo_audit import lifecycle,summary,research
from zenalgo_fixture import Fixture
from zenalgo import cycle,fresh,run
from zenalgo_suite import CATALOG,SYSTEMS
from research.replay import Book
from test_zenalgo import Q
import zenalgo_config as C

class V2(unittest.TestCase):
    def test_ha_causal(self):
        seq=[Bar(0,2,5,1,4,10),Bar(60,4,10,3,8,20),Bar(120,8,9,2,3,10)]
        a=heikin(seq)
        self.assertEqual(a[:2],heikin(seq[:2]))
        self.assertEqual(a[0].c,3)
        self.assertEqual(a[1].o,3)
        self.assertEqual(a[1].c,6.25)
        self.assertEqual(seq[1].c,8)
    def test_week_starts_monday(self):
        now=11*86400
        h=[Bar(t,1,2,1,2,1) for t in range(0,now+3600,3600)]
        self.assertEqual(by_frame([],h,now)['W1']['asof'],now)
        self.assertNotIn('W1',by_frame([],h,now-1))
    def test_tape_dedupe_and_quality(self):
        b=Bar(60,10,11,9,10,10)
        rows=[dict(T=1 if i<7 else 2,t=60001,v=2,i=str(i)) for i in range(10)]
        good=observed_flow(rows+rows+[dict(rows[0],t=120000,i="next")],b,.5)
        self.assertEqual((good['buy'],good['sell'],good['delta'],good['trades']),(7,3,4,10))
        self.assertIsNone(observed_flow(rows[:4],b,.5)['delta'])
        self.assertIsNone(observed_flow(rows+[dict(rows[0],T=2)],b,.5))
    def test_nine_frames_and_isolation(self):
        s=cycle(fresh(),Fixture())
        self.assertEqual(len(s['research']['stats']),10)
        d=s['rows']['SOL_USDT']['suite']
        self.assertEqual(set(d['mtf']),set('M1 M3 M5 M15 M30 H1 H4 D1 W1'.split()))
        for x in d['mtf'].values():self.assertLessEqual(x['asof'],s['updated'])
        for name in CATALOG:
            m=d['modules'][name]
            self.assertEqual(m['asof'],s['updated'])
            self.assertIn(m['quality'],('PARTIAL','ADAPTED','MISSING'))
            json.dumps(m,allow_nan=False)
        self.assertIsNone(d['tape']['cvd'])
        self.assertEqual(s['limits']['rr'],1.2)
        self.assertEqual(s['stats']['risk'],0)
    def test_no_ledger_reset(self):
        with TemporaryDirectory() as r:
            f=Path(r)/'zenalgo_state.json'
            obj=fresh();del obj['ledger'];obj['closed']=[{'net':3}]
            f.write_text(json.dumps(obj))
            with self.assertRaisesRegex(ValueError,'preserving'):run(Path(r))
            self.assertEqual(json.loads(f.read_text()),obj)
    def test_watch_parent(self):
        s={'updated':10}
        with TemporaryDirectory() as r:
            f=Path(r)/'.watch'
            f.write_text(json.dumps(dict(parent=9,tape=[])))
            load_watch(Path(r),s);self.assertNotIn('watch',s)
            f.write_text(json.dumps(dict(parent=10,tape=[])))
            load_watch(Path(r),s);self.assertEqual(s['watch']['parent'],10)
    def test_research_replay_risk(self):
        b=Book();q=dict(Q,price=100)
        p=dict(side=1,sl=98,tp=108,system='A',family='TV')
        self.assertTrue(b.enter('A',0,p,q))
        self.assertFalse(b.enter('A',0,p,q))
        self.assertTrue(b.enter('B',0,p,q))
        self.assertFalse(b.enter('C',0,p,q))
        self.assertLessEqual(sum(x['risk'] for x in b.open.values()),5)
        b.advance('A',Bar(60,100,110,90,100,1),q,.0001,None,60)
        self.assertEqual(b.closed[0]['reason'],'STOP')
        self.assertGreater(b.closed[0]['funding'],0)
        self.assertAlmostEqual(b.stats()['gross']-b.stats()['costs'],b.stats()['net'])
    def test_independent_no_proxy_orderflow(self):
        zone=dict(name='POC',lo=99,hi=99)
        d=dict(bar=60,engine=dict(sessions={},sides={'1':dict(choices=[(name,'TV',zone) for name in SYSTEMS],regime=dict(mode='ALIGNED'))}),
               suite=dict(candidates=[dict(system=n,family='TV',side=1,zone=zone,entry=100,sl=98,tp=108) for n in SYSTEMS]))
        self.assertEqual(len(lifecycle(d,'A',120)),10)
        self.assertEqual(lifecycle(d,'A',120)[-1]['reason'],'NO_TAPE')
        state=fresh();q=dict(Q,price=100);d['quote']=q
        for _ in range(2):research(state,{'A':d},{'A':[]},Fixture(120))
        self.assertEqual(len(state['research']['open']),9)
        self.assertEqual(len(state['research']['recent']),10)
        self.assertFalse(state['positions'])
        self.assertFalse(state['closed'])
    def test_realized_attribution(self):
        r=summary([dict(net=x,risk=2,closed=i+1,opened=i,reason='STOP') for i,x in enumerate((1,2,-2,-1,2))])
        self.assertEqual((r['trades'],r['net'],r['wr'],r['realized_mdd'],r['best_streak'],r['worst_streak']),(5,2,60,3,2,2))
if __name__=='__main__':unittest.main()
