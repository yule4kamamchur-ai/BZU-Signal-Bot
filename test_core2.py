import unittest
from copy import deepcopy
from zenalgo_data import reconcile
from zenalgo_delta import Bar
from zenalgo_evidence import record,window
from zenalgo_math import verified_chain
from zenalgo_events import momentum
from zenalgo_v3 import setup,intermediate,advance_setup
from zenalgo_core import flow_review,final_plan
from zenalgo_fast import inspect_plan
from test_trading_core import scenario
from research.core2 import measured


class Core2(unittest.TestCase):
    def test_disagreement_even_with_same_direction(self):
        b=Bar(0,2,2,1,1,100)
        rest=dict(at=60,buy=70,sell=30,coverage=1,trades=15,delta=40,valid=True)
        for buy in (51,69,72,100):
            x=reconcile(rest,dict(buy=buy,sell=100-buy,n=15),b,1)
            self.assertEqual(x['reason'],'SOURCE_DISAGREEMENT')
            self.assertIsNone(x['delta'])
        self.assertEqual(reconcile(rest,dict(buy=70,sell=30,n=15),b,1)['delta'],40)
        stale=dict(rest,disputed=True,ohlcv=[2,2,1,1,100])
        self.assertFalse(verified_chain([stale],[b],60))
        self.assertIsNone(window([stale],60,1)['delta'])

    def test_exchange_time_not_analysis_time(self):
        for side in (1,-1):
            a=setup('K','Five Elements','TV',side,dict(name='M5',lo=100,hi=100),100,
                    dict(market_state='RANGE',data_quality=dict(quality='OK')),3)
            a['fast_touch']=119.5
            b=Bar(180,100+side,102 if side>0 else 99,101 if side>0 else 98,100+2*side,20)
            intermediate(a,b,240,301,dict(valid=True,at=240,delta=side,flow_received_ms=239990,known_ms=240000))
            self.assertEqual(a['confirmation_timestamps'],dict(touch=119.5,reaction=240,flow=240))
            self.assertEqual(a['flow_close'],240)
            advance_setup(a,303,240,100,False,True,True,True,[],True,True)
            self.assertTrue(a['sequence_confirmed'])
            self.assertEqual(a['flow_close'],300)
            advance_setup(a,420,360,100,False,True,True,True,[],True,True)
            self.assertFalse(a['sequence_confirmed'])
            self.assertNotIn('flow_close',a)

    def test_fast_retires_even_when_full_delta_missing(self):
        for s in (1,-1):
            st,d,a,q=scenario(s)
            st.update(updated=360,rows={'X':d})
            d.update(quote=q,confirmation_source='DEALS')
            d['core']['basis']='OHLCV_PROXY'
            def check(x):
                return inspect_plan(st,'X',a,[364000,364010,x-.01,x+.01],364100)
            self.assertEqual(check(100),'FLOW_UNVERIFIED')
            self.assertEqual(check(100-s),'INVALIDATED')

    def test_proof_does_not_change_with_scenario(self):
        st,d,a,q=scenario()
        position,reason=final_plan(st,'X',d,q,100,364,100,1)
        self.assertIsNone(reason)
        a['confirmation_timestamps'].clear()
        self.assertEqual(d['execution_review']['marks']['touch'],180)
        for key in ('net_rr','cost_r','risk'):
            self.assertEqual(position[key],d['execution_review'][key])

    def test_missing_reason_separate_from_native_scores(self):
        _,d,_,_=scenario()
        self.assertIsNone(flow_review(d)['fallback_reason'])
        d['suite']['modules']['Engine']['metrics']['research_v2']['1']['tape_score']=None
        self.assertEqual(flow_review(d)['fallback_reason'],'SHORT_CHAIN')
        d['suite']['tape'].update(valid=False,reason='LOW_COUNT')
        self.assertEqual(flow_review(d)['fallback_reason'],'LOW_COUNT')
        self.assertEqual(flow_review(d)['scores'],{'1':55,'-1':40})

    def test_repriced_fill_survives_initial_reject(self):
        st,d,a,_=scenario()
        p=dict(system=d['system'],family=d['family'],side=1,zone=d['zone'],reject='NET_RR',
               confirmation=dict(ready=False,reasons=['PLAN']))
        d['suite'].update(windows={'1':dict(reason='LOW_COUNT')},candidates=[p])
        d['engine']['sides']['1'].update(veto=None,regime=dict(allowed=True))
        pos=dict(side=1,entry_cycle=360,signal=deepcopy(p))
        st.update(positions={'X':pos},execution_audit=dict(recent=[]))
        record(st,{'X':d},360)
        record(st,{'X':d},360)
        self.assertEqual(len(st['flow_audit']['recent']),1)
        event=st['flow_audit']['recent'][0]
        self.assertEqual((event['initial_reject'],event['execution']),('NET_RR','EXECUTED'))
        self.assertFalse(event['ready'])
        self.assertEqual(p,pos['signal'])

    def test_overlapping_extremes_both_directions(self):
        for s in (-1,1):
            for window_size in (1,2,3,5):
                a={}
                for i in range(1,7):
                    momentum(a,i*300,s,0,-60*s,0,0,0,40,40,window_size)
                momentum(a,2100,s,0,0,s,s,s,40+s,40,window_size)
                self.assertEqual(a['timing'],2100)
                self.assertEqual(a['extreme'],1800)
                self.assertLessEqual(len(a['paths']),window_size+1)
                saved=deepcopy(a)
                momentum(a,2100,s,0,0,-s,0,0,None,None,window_size)
                self.assertEqual(a,saved)
                momentum(a,2700,s,0,0,0,0,0,None,None,window_size)
                self.assertNotIn('timing',a)

    def test_counterfactual_is_causal_and_keeps_spot(self):
        m=dict(end=900,minutes=1,buy=8,sell=2,reason=None,unmatched=0)
        w=dict(end=900,minutes=14,buy=80,sell=20,delta=60,reason=None,unmatched=0)
        d=dict(trigger_bar=840,suite=dict(windows={'14':w,'1':m}),
               engine=dict(flow=dict(spot=True,flow=.2,cumulative=-20)))
        self.assertAlmostEqual(measured(d)[2],.6)
        m['end']+=60
        self.assertIsNone(measured(d))

    def test_reconstructed_levels_and_native_votes(self):
        from research.core2 import frame,evaluate
        from zenalgo import fresh,cycle
        from zenalgo_fixture import Fixture
        st=cycle(fresh(),Fixture())
        for k,d in st['rows'].items():
            f=frame(st,k,d)
            self.assertIsNotNone(f)
            v=evaluate(d,f)
            self.assertIsNotNone(v)
            flow=d['engine']['flow']
            self.assertEqual(v,evaluate(d,f,(flow['delta'],flow['cumulative'],flow['flow'])))
            d['suite']['visual']['tail']['M1'][-1][0]+=60
            self.assertIsNone(frame(st,k,d))

    def test_invalidation_survives_next_scan(self):
        import json
        from zenalgo_fast import observe as watch
        from zenalgo_v3 import observe as scan
        import zenalgo_config as C
        for s in (-1,1):
            st,d,a,q=scenario(s)
            st.update(updated=360,rows={'X':d},mode='PAPER',ledger=C.LEDGER)
            a["state_history"]=[]
            d.update(quote=q,confirmation_source='DEALS')
            tick=[364000,364010,100-s,100-s]
            ack,=watch(st,[json.dumps(['X',tick])],lambda:364020)
            self.assertEqual(ack['book'],tick)
            st['watch']=dict(events=[dict(k='X',status='ZONE_INVALID',src='BBO',
                t=tick[0],x=tick[2],setup_id=ack['setup'])])
            scan(st,'X',dict(quote=q),{},370)
            self.assertEqual(st['scenarios']['X'],{})
            self.assertEqual(st['scenario_log'][-1],['id',370,'INVALIDATED'])
