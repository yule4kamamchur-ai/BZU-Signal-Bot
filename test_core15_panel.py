import copy
import json
import os
import unittest
from unittest.mock import patch

from zenalgo_paper_cohort import START, LEDGER, FLAG_NAMES, project, attach

BTC=dict(zip(FLAG_NAMES,[True,False,False]))


def entry(at=START+10):
    return dict(symbol='SOL_USDT',opened=at,side=1,signal=dict(defensive_admission=dict(
        evaluated_at=at-.4,side=1,reasons=[],flags=BTC.copy())))


def state():
    return dict(ledger=LEDGER,mode='PAPER',updated=START+120,stats=dict(trades=2),
                closed=[dict(entry(START-60),closed=START+21,net=-50.),
                        dict(entry(),closed=START+80,net=-.75)],
                positions={'SOL_USDT':dict(entry(START+95),unrealized=4)})


class Cohorts(unittest.TestCase):
    def test_scope_and_restarts(self):
        s=state()
        before=copy.deepcopy(s)
        display={'zen':{}}
        attach(display,s,BTC)
        self.assertEqual(s,before)
        x=display['zen']['paper_cohort']
        self.assertEqual(project(json.loads(json.dumps(s)),BTC),x)
        self.assertEqual((x['opened'],x['closed'],x['net'],x['unknown']),(1,1,-.75,0))
        self.assertNotIn('signal',json.dumps(x))

    def test_other_and_unknown_do_not_mix(self):
        for change in [dict(flags=None),dict(flags=dict(BTC,BLOCK_SHORT_BTC_UP=1)),
                       dict(reasons=['BLOCK']),dict(side=-1),dict(evaluated_at=START-1)]:
            s=state()
            s['closed'][1]['signal']['defensive_admission'].update(change)
            x=project(s,{})
            self.assertEqual((x['closed'],x['net'],x['unknown'],x['flags']),(0,None,1,None))
        s=state()
        s['closed'][1]['signal']['defensive_admission']['flags'][FLAG_NAMES[2]]=True
        self.assertEqual(project(s,BTC)['other'],1)

    def test_ledger_guard_and_bad_numbers(self):
        for change in [dict(mode='FIXTURE'),dict(ledger='other'),dict(updated=START-1),
                       dict(stats=dict(trades=0))]:
            self.assertIsNone(project(dict(state(),**change),BTC))
        s=state()
        s['closed'][1]['net']=float('nan')
        self.assertIsNone(project(s,BTC)['net'])
        s['closed'].append(s['closed'][0])
        s['stats']['trades']+=1
        self.assertIsNone(project(s,BTC))
        display={'zen':{}}
        attach(display,dict(s,closed=None),BTC)
        self.assertEqual(display,{'zen':{}})

    def test_cycle_flags_without_terminal_receipt(self):
        import zenalgo
        from zenalgo_fixture import Fixture
        from zenalgo_adapter import export
        env={k:str(int(v)) for k,v in BTC.items()}
        def run(flags):
            with patch.dict(os.environ,env,clear=True):
                feed=Fixture()
                with patch.object(feed,'request',wraps=feed.request) as calls:
                    s=zenalgo.cycle(zenalgo.fresh(),feed,report_flags=flags)
                    s['mode']='FIXTURE'
                    return s,export(s),calls.call_args_list
        settings={}
        self.assertEqual(run(settings),run(None))
        self.assertEqual(settings,BTC)
