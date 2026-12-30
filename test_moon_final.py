import json
import unittest
from copy import deepcopy
import zenalgo_config as C
from test_zenalgo import Q
from zenalgo_data import reconcile, observed_flow
from zenalgo_delta import Bar
from zenalgo_fast import inspect_plan, observe
from zenalgo_v3 import advance_setup, setup
from research.momentum_history import study


class Final(unittest.TestCase):
    def test_overlap_and_conflict(self):
        b=Bar(60,10,11,9,10,10)
        rows=[dict(T=1 if i<7 else 2,t=60001,v=2,i=str(i)) for i in range(10)]
        rest=observed_flow(rows,b,.5)
        ws=dict(buy=14,sell=6,n=10)
        self.assertEqual(reconcile(rest,ws,b,.5)['delta'],4)
        self.assertEqual(reconcile(observed_flow(rows[:2],b,.5),ws,b,.5)['via'],'WS')
        self.assertEqual(reconcile(None,ws,b,.5)['reason'],'CONFLICT_ID')
        self.assertEqual(reconcile(rest,dict(buy=6,sell=14,n=10),b,.5)['reason'],'SOURCE_DISAGREEMENT')
        self.assertIsNone(reconcile(observed_flow([],b,.5),dict(ws,n=9),b,.5)['delta'])
        self.assertFalse(reconcile(observed_flow([],b,.5),dict(ws,sell=-2),b,.5)['valid'])

    def test_no_legacy_flow_or_partial_ready(self):
        d=dict(market_state='RANGE',data_quality={'quality':'OK'})
        a=setup('K','Starter','PBV',1,dict(name='VWAP',lo=99,hi=101),60,d,2)
        def step(t,flow,oi):
            advance_setup(a,t,t-60,100,True,True,flow,oi,[],True,True)
        step(120,True,None)
        self.assertEqual(a['current_state'],'CONFIRMATION_PENDING')
        a.pop('verified_flow_at')
        step(180,None,True)
        self.assertFalse(a['sequence_confirmed'])
        step(240,True,True)
        self.assertTrue(a['sequence_confirmed'])
        step(300,False,True)
        self.assertFalse(a['sequence_confirmed'])

    def test_fast_price_is_not_a_fill(self):
        for side in (1,-1):
            a=dict(watch_ready=True,setup_id='test',expires_at=190,updated_at=121,last_bar=60,
                   zone=dict(lo=99.9,hi=100.1,center=100),buffer=.2,direction=side,
                   entry_plan=dict(sl=100-2*side,tp=100+7*side))
            d=dict(quote=Q,confirmation_source='DEALS',trigger_bar=60,
                   data_quality=dict(quality='OK',decision_timestamp=121),
                   engine=dict(sides={str(side):dict(regime=dict(risk=2.5))}))
            state=dict(mode='PAPER',ledger=C.LEDGER,updated=120,positions={},rows={'K':d},
                       scenarios={'K':{'key':a}},stats={'free':100})
            tick=[122000,122100,99.99,100.01]
            before=deepcopy(state)
            msgs=list(observe(state,[json.dumps(['K',tick])]*2,lambda:122110))
            self.assertEqual([x['check'] for x in msgs],['PRICE_OK'])
            self.assertEqual(state,before)
            self.assertEqual(inspect_plan(state,'K',a,tick,125000),'STALE')
            self.assertEqual(inspect_plan(state,'K',dict(a,expires_at=122),tick,122110),'INACTIVE')
            self.assertEqual(inspect_plan(state,'K',dict(a,entry_plan=dict(a['entry_plan'],tp=100+side)),tick,122110),'NET_RR')
            d['confirmation_source']='OHLCV_PROXY'
            self.assertEqual(inspect_plan(state,'K',a,tick,122110),'DATA')
            state['mode']='LIVE'
            self.assertEqual(list(observe(state,[json.dumps(['K',tick])],lambda:122110)),[])

    def test_timing_warmup_and_boundaries(self):
        end=2*86400
        bars=[Bar(i*300,10,11,9,10,100) for i in range(576)]
        self.assertEqual(study(bars,end)[30],{'m5':289})
