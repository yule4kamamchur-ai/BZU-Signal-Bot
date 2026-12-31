import unittest,json
from unittest.mock import patch
from copy import deepcopy
from test_zenalgo import trade,Q
from zenalgo_engine import manage
from zenalgo_delta import Bar
from zenalgo_adapter import export
from zenalgo_fast import apply
from zenalgo import fresh
from zenalgo_data import update_history
from zenalgo_evidence import window
from research.portfolio_core import portfolio
from research.flow_audit import frames
import zenalgo_config as C


class Proof(unittest.TestCase):
    def test_gap_tp_and_terminal(self):
        for b in [Bar(120,90,120,80,100,10),Bar(120,100,150,100,109,10)]:
            p=trade()
            self.assertTrue(manage(p,Q,b))
            gross=(p['exit']-p['entry'])*p['side']*p['qty']
            self.assertEqual((p['mae'],p['mfe']),(min(0,gross),max(0,gross)))
            self.assertEqual(p['excursion_basis'],'OBSERVED_INCLUDING_EXIT')

    def test_fast_gap(self):
        p=dict(trade(),opened=1)
        self.assertTrue(apply(p,Q,[120100,120120,88,89],None)['terminal'])
        self.assertAlmostEqual(p['mae'],(p['exit']-p['entry'])*p['qty'])

    def test_closed_dashboard(self):
        p=dict(trade(),symbol='X',opened=1,signal={},unrealized=81)
        manage(p,Q,Bar(120,90,120,80,100,10))
        s=dict(fresh(),mode='PAPER',interval=120,expected=1,rows={'X':dict(quote=Q,status='WAIT',price=90)},
               closed=[p],stats={},health={})
        old=deepcopy(s)
        display,idx=export(s)
        for r in [display['closed_history'][0],idx['closed'][0]]:
            self.assertEqual((r['pnl_usd'],r['current_price']),(p['net'],p['exit']))
        self.assertEqual(old,s)

    def test_corrected_volume_never_backdated(self):
        h={}
        for now,volume in ((62,8),(182,10)):
            raw=[dict(t=1000+i,i=i+1,T=2,v=1) for i in range(10)]
            update_history(h,[Bar(0,1,1,1,1,volume)],raw,[],'X',1,now,rest_ms=now*1000)
        r=h[60]
        self.assertEqual(r['first_observed_ms'],62000)
        self.assertEqual(r['first_verified_ms'],182000)
        self.assertEqual(window(h.values(),60,1,cutoff_ms=181999)['reason'],'NOT_YET_KNOWN')
        self.assertEqual(window(h.values(),60,1,cutoff_ms=182000)['delta'],-10)

    def test_invalid_then_valid_then_duplicate(self):
        def frame(t,ok):
            d=dict(trigger_bar=0,suite=dict(tape=dict(at=60,quote_time=t,oi=1),candidates=[]),
                   engine=dict(long=60,short=30),quote=dict(asof=t,oi=1),oi=dict(valid=ok),
                   vwap=dict(anchors={'D':1}),atr=1,data_quality=dict(quality='OK',decision_timestamp=t))
            return json.dumps(dict(mode='PAPER',ledger=C.LEDGER,updated=t,rows={'X':d})).encode()
        with patch('research.flow_audit.git',side_effect=[b'a b c',frame(61,False),frame(62,True),frame(63,True)]):
            self.assertEqual([x['t'] for x in frames('test',3)[0]],[62])

    def test_bbo_at_bar_open(self):
        calls=[]
        class Book:
            def __init__(self):self.open={};self.closed=[]
            def enter(self,k,t,p,q):self.open[k]=dict(opened=t,side=1);return True
            def advance(self,k,bar,q,*_):calls.append((bar,q['asof']))
            def mark(self):pass
            def stats(self):return {}
        p=dict(side=1,system='Starter',support=1,grid_match=1,abc=[0,0,100],zone=dict(name='H1'))
        rows=[dict(t=t,cycle=t,k='X',q=dict(price=100,asof=t),bar=0,atr=1,anchor=100,score=80,
                   plans=[(p,{'common'})] if t==1 else []) for t in (1,69)]
        with patch('research.portfolio_core.Book',Book):
            portfolio(rows,{'X':{60:60,120:120}},{'X':{}},0,180)
        self.assertEqual(set(calls),{(60,1),(120,69)})
