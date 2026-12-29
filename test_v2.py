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

class Runtime(unittest.TestCase):
    def test_intermediate_no_future(self):
        from zenalgo_timeline import between
        from unittest.mock import patch
        h=[Bar(0,1,2,1,1,1)]
        d=dict(engine={"long":100},trend={},macro={},vwap={},channel=None,fvg=[],profile={},quote_tick=.01,atr=1,bar=0)
        f=dict(m1=[Bar(t,1,2,1,t,1) for t in range(3600,3900,60)],now=3902,spot={},calendar={},
               symbol="X",contract=1,market_breadth=dict(returns={}))
        with patch('zenalgo_timeline.evaluate',return_value={}) as fn:
            missed=between(h,d,f,3785)
            self.assertEqual(len(missed),1)
            _,context,frame=fn.call_args.args
            self.assertEqual(frame['now'],3840)
            self.assertEqual(context['price'],3780)
            self.assertFalse(context['oi']['valid'])
            self.assertTrue(all(b.t<3840 for b in frame['m1']))
            self.assertFalse(between(h,d,f,3841))
    def test_execution_attributed_once(self):
        from zenalgo_timeline import account
        z=dict(name='FVG',lo=1,hi=2)
        x=dict(choices=[('Starter','PBV',z)]*2)
        d=dict(bar=0,trigger_bar=60,engine=dict(sides={'1':x}),suite=dict(candidates=[]))
        s=dict(positions={'X':dict(opened=123,side=1,signal=dict(system='Starter',family='PBV'))})
        for _ in range(2):account(s,{'X':d},123)
        self.assertEqual(s['execution_audit']['counts']['Starter']['executed'],1)
        self.assertEqual(s['execution_audit']['recent'][0]['lag'],3)
    def test_no_research_orderflow_when_delta_contradicts(self):
        z=dict(name='Order Block',lo=99,hi=100)
        d=dict(bar=0,engine=dict(sessions={},sides={'-1':dict(regime={'mode':'ALIGNED'},choices=[('Orderflow','CV',z)])}),
               suite=dict(tape=dict(valid=True,delta=12),candidates=[]))
        self.assertEqual(lifecycle(d,'X',120)[0]['reason'],'FLOW_CONFLICT')
    def test_indicator_numeric_invariants(self):
        s=cycle(fresh(),Fixture())
        for k,d in s['rows'].items():
            mods=d['suite']['modules'];m=lambda name:mods[name]['metrics']
            self.assertEqual(len(mods),35)
            for name,mod in mods.items():
                if not mod['available']:
                    self.assertEqual(mod['side'],0)
                    continue
                self.assertTrue(mod['metrics'],name)
                self.assertTrue(-1<=mod['side']<=1)
            for name,key in [('ADX','adx'),('Advanced RSI','rsi'),('Q','rsi'),('Mars','ma')]:
                self.assertTrue(0<=m(name)[key]<=100)
            for name in ['Ranger','Boxer']:
                a,b,c=m(name)['W'];self.assertAlmostEqual(a+c,2*b)
            self.assertAlmostEqual(m("Golden Vein")['value'],sum(m('Multiverse')['anchors'].values())/len(m('Multiverse')['anchors']))
            self.assertEqual(m('Engine')['LONG'],m('Five Elements')['LONG'])
            self.assertEqual(m('Zen')['anchor'],m('Multiverse')['anchors']['D'])
            self.assertAlmostEqual(m('Avenger')['avg'],d['trend']['avg'])
            self.assertEqual(m('ABC')['pivots'],m('Grid')['pivots'])
            self.assertAlmostEqual(m('Waves')['money'],m('Heavy Delta')['delta'])
            self.assertTrue(m('Swing Volume Profile')['VAL']<=m('Swing Volume Profile')['POC']<=m('Swing Volume Profile')['VAH'])
            self.assertEqual(m('Ultimate')['mtf']['M1'],m('Delta')['cumulative'])
            self.assertEqual(m('Dominator')['relative_pct'],m('Coin X')['relative_pct'])

if __name__=='__main__':unittest.main()
