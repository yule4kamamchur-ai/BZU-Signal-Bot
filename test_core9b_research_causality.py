"""Causal research clocks and bar-open quote use, no live PAPER changes."""
import copy
import gzip
import json
import unittest
from unittest.mock import patch,Mock
from zenalgo_config import LEDGER
from zenalgo_delta import Bar
from research.paired import eligible,simulate

def frame():
    return dict(k='X',t=61,cycle=61,decision=64.5,bar=0,
                q=dict(asof=62,received=64,bid=99,ask=100,contract=1,oi=1,price=99.5,tick=.1),
                oi=dict(valid=True,oi=1,tag='LONG_ENTER'),
                tape=dict(at=60,trades=20,valid=True,volume=10,buy=6,sell=4,delta=2,quote_time=61,oi=1))

class BookProbe:
    calls=[]
    opens=[]
    def __init__(self):self.open={};self.closed=[]
    def enter(self,k,t,p,q):
        self.open[k]=dict(opened=t,side=p['side'])
        self.opens.append(t);return True
    def advance(self,k,bar,q,rate,trail,seconds):self.calls.append((bar if isinstance(bar,int) else bar.t,q['asof']))
    def mark(self):pass
    def block(self,*_):return False
    def stats(self):return dict.fromkeys(('executed','open','trades','net','wr','pf','mdd','costs','rejected','mae','mfe','expectancy','average_win','average_loss'),0)

class CausalResearch(unittest.TestCase):
    def setUp(self):
        BookProbe.calls=[];BookProbe.opens=[]
    def test_nominal_future_not_eligible(self):
        r=frame();b=Bar(0,100,101,99,100,10)
        # Old code admitted t=61 even though BBO is received at 64.
        self.assertEqual(eligible(r,b),'decision_time')
        r['t']=65
        self.assertIsNone(eligible(r,b))
        late=copy.deepcopy(r);late['tape']['known_ms']=64501
        self.assertEqual(eligible(late,b),'future_tape')
        missing=copy.deepcopy(r);missing.pop('decision')
        self.assertEqual(eligible(missing,b),'unknown_availability')
        future=copy.deepcopy(r);future['q']['received']=65
        self.assertEqual(eligible(future,b),'quote_time')
        from research.causal_time import timing
        self.assertEqual(timing(r,tape=r['tape']),(65,'LEGACY_FROZEN_PROXY'))
        r['tape']['known_ms']=64000
        self.assertEqual(timing(r,tape=r['tape']),(65,'TAPE_KNOWN'))
        for field in ('known_ms','first_verified_ms','flow_received_ms'):
            for bad in (0,-1,False,'invalid'):
                v=dict(r['tape']);v[field]=bad
                self.assertEqual(timing(r,tape=v),(None,'UNKNOWN_AVAILABILITY'))
        self.assertEqual(timing(r,tape=dict(r['tape'],known_ms=59999)),(None,'UNKNOWN_AVAILABILITY'))
        for field in ('cycle','decision'):
            self.assertEqual(timing(dict(r,**{field:0})),(None,'UNKNOWN_AVAILABILITY'))
        for field in ('asof','received'):
            self.assertEqual(timing(dict(r,q=dict(r['q'],**{field:0}))),(None,'UNKNOWN_AVAILABILITY'))

    def test_paired_old_book_at_bar_open(self):
        plan=dict(system='Starter',side=1,family='TV',zone={'name':'H1'})
        rows=[dict(k='X',t=t,cycle=t,decision=t,bar=t//60*60-60,q=dict(asof=t,received=t),
                   sides={'1':{'regime':{'risk':2.5}}},anchor=100,atr=1,tape={'delta':1},
                   plans=[(plan,False)] if t==1 else []) for t in (1,69)]
        with patch.multiple('research.paired',Book=BookProbe,SYSTEMS=('Starter',),VARIANTS=('common',),permits=lambda *_:True):
            simulate(rows,{'X':{60:60,120:120}},{'X':{}},0,180)
        self.assertEqual(BookProbe.calls,[(60,1),(120,69)])
        self.assertEqual(BookProbe.opens,[1])
        # Even a direct caller cannot pass a pre-built plan with future tape.
        rows[0]['tape']['known_ms']=1001
        BookProbe.opens=[];BookProbe.calls=[]
        with patch.multiple('research.paired',Book=BookProbe,SYSTEMS=('Starter',),VARIANTS=('common',),permits=lambda *_:True):
            simulate(rows,{'X':{60:60,120:120}},{'X':{}},0,180)
        self.assertFalse(BookProbe.opens)

    def test_exports_preserve_actual_decision(self):
        from research.synchronized import collect
        from research.snapshots import collect as compact
        r=frame()
        side=dict(score=60,veto=None,regime={'risk':2.5},choices=[],evidence={'reversal':None,'value':None})
        d=dict(quote=r['q'],trigger_bar=0,engine=dict(long=60,short=50,sides={'1':side,'-1':side}),
               suite=dict(tape=dict(r['tape'],known_ms=64000),candidates=[]),
               oi=r['oi'],atr=1,vwap=dict(anchors={'D':100}),data_quality=dict(decision_timestamp=64.5,quality='OK'),
               status='WAIT',trend=dict(regime='RANGE'))
        s=dict(mode='PAPER',ledger=LEDGER,updated=61,rows={'X':d},health={})
        f=Mock()
        with patch('research.synchronized.git',side_effect=[b'abc',json.dumps(s).encode()]),patch('research.synchronized.routes',return_value=[]),patch('research.synchronized.extra_routes',return_value=[]):
            collect('ref',f,1)
        exported=json.loads(gzip.decompress(f.write_bytes.call_args.args[0]))['rows'][0]
        self.assertEqual((exported['cycle'],exported['decision'],exported['t']),(61,64.5,65))
        self.assertEqual(exported['tape_time_basis'],'TAPE_KNOWN')
        f=Mock()
        with patch('research.snapshots.git',side_effect=[b'abc',json.dumps(s).encode()]):
            compact('ref',f)
        exported=json.loads(gzip.decompress(f.write_bytes.call_args.args[0]))[0]['rows']['X']
        self.assertEqual((exported['cycle'],exported['decision'],exported['available_at']),(61,64.5,65))
        self.assertEqual((exported['candidate_at'],exported['candidate_time_basis']),(65,'TAPE_KNOWN'))

    def test_regime_uses_only_bar_open_input(self):
        import research.regime_v3 as regime
        from unittest.mock import MagicMock
        side=dict(score=60,regime={'risk':2.5,'mode':'ALIGNED'},trace={'Momentum Scalp':[{'missing':[]}]})
        p=dict(system='Starter',family='TV',side=1,support=1,zone={'name':'H1'})
        rows=[dict(k='X',t=t,cycle=t,decision=t,bar=t//60*60-60,
                   q=dict(asof=t,received=t,price=100,tick=.1),
                   sides={'1':side,'-1':side},anchor=100,atr=1,tape={},candidates=[p] if t==1 else [])
              for t in (1,69,181)]
        root=MagicMock()
        root.__truediv__.side_effect=lambda _:root
        root.read_bytes.return_value=gzip.compress(json.dumps(dict(rows=rows,ref='test')).encode())
        root.read_text.return_value='{"-86400":0.0}'
        raw=[[t,100,101,99,100,1] for t in range(-86400,180,60)]
        with patch.multiple(regime,Book=BookProbe,load=lambda *_:(raw,dict(missing=0,duplicates=0)),
                           eligible=lambda *_:None,permits=lambda *_:True,roll=lambda x,_:x,
                           channel=lambda _:{'slope':0},atr=lambda _:1,
                           oscillators=lambda _:({'wave':0,'cross':0},{'cross':0}),
                           money_flow=lambda _:[(0,0),(1,0)],rsi=lambda *_:[50],ema=lambda *_:[50],
                           momentum=lambda *_:None),patch.object(regime.C,'SYMBOLS',('X',)):
            regime.compare(root)
        self.assertEqual(set(BookProbe.calls),{(60,1),(120,69)})
        # A row with a still-open trigger M1 must not reach indicator code or enter.
        rows[0]['bar']=0
        root.read_bytes.return_value=gzip.compress(json.dumps(dict(rows=rows,ref='test')).encode())
        BookProbe.opens=[];BookProbe.calls=[]
        with patch.multiple(regime,Book=BookProbe,load=lambda *_:(raw,dict(missing=0,duplicates=0)),
                           eligible=lambda *_:None,permits=lambda *_:True,roll=lambda x,_:x,
                           channel=lambda _:{'slope':0},atr=lambda _:1,
                           oscillators=lambda _:({'wave':0,'cross':0},{'cross':0}),
                           money_flow=lambda _:[(0,0),(1,0)],rsi=lambda *_:[50],ema=lambda *_:[50],
                           momentum=lambda *_:None),patch.object(regime.C,'SYMBOLS',('X',)):
            result=regime.compare(root)
        self.assertEqual(result['events']['excluded_future_bar'],1)
        self.assertFalse(BookProbe.opens)

    def test_grouped_replay_opens_at_decision_not_receipt(self):
        import research.replay as replay
        p=dict(system='Starter',family='TV',side=1,trigger_bar=0,support=1)
        def row(t,decision,cand):
            return dict(cycle=t,decision=decision,q=dict(asof=t,received=t+3),atr=1,vwap=100,cand=cand,
                        long=60,short=20,sides={'1':{'regime':{'risk':2.5,'allowed':True},'veto':None}},
                        reason=None,status='WAIT')
        data=[dict(ts=61,rev='a',rows={'X':row(61,69,[p])}),dict(ts=181,rev='b',rows={'X':row(181,185,[])})]
        from unittest.mock import MagicMock
        root=MagicMock()
        root.__truediv__.side_effect=lambda _: root
        root.read_bytes.return_value=gzip.compress(json.dumps(data).encode())
        root.read_text.return_value='{"-3600":0.0}'
        raw=[[t,100,101,99,100,1] for t in range(-3600,180,60)]
        with patch.multiple(replay,Book=BookProbe,load=lambda *_:(raw,dict(missing=0,duplicates=0))),patch.object(replay.C,'SYMBOLS',('X',)):
            replay.run(root)
        self.assertTrue(BookProbe.opens)
        self.assertEqual(set(BookProbe.opens),{69})
        self.assertTrue(all(q<=bar for bar,q in BookProbe.calls))
        # A trailing row with no decision must not truncate known future OHLC.
        data[-1]['rows']['X'].pop('decision')
        root.read_bytes.return_value=gzip.compress(json.dumps(data).encode())
        BookProbe.opens=[];BookProbe.calls=[]
        with patch.multiple(replay,Book=BookProbe,load=lambda *_:(raw,dict(missing=0,duplicates=0))),patch.object(replay.C,'SYMBOLS',('X',)):
            replay.run(root)
        self.assertEqual(set(BookProbe.calls),{(120,61)})
        p['trigger_bar']=60 # closes at 120, later than decision 69
        root.read_bytes.return_value=gzip.compress(json.dumps(data).encode())
        BookProbe.opens=[];BookProbe.calls=[]
        with patch.multiple(replay,Book=BookProbe,load=lambda *_:(raw,dict(missing=0,duplicates=0))),patch.object(replay.C,'SYMBOLS',('X',)):
            result=replay.run(root)
        self.assertEqual(result['candidate_availability']['FUTURE_BAR'],1)
        self.assertFalse(BookProbe.opens)

if __name__=='__main__':unittest.main()
