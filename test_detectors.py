import json,unittest
from zenalgo_checks import accumulate,record,LABELS
from zenalgo import cycle,fresh
from zenalgo_fixture import Fixture
from zenalgo_adapter import export
from zenalgo_suite import SYSTEMS

class DetectorTests(unittest.TestCase):
    def test_alternatives_overlap_and_sole(self):
        x={}
        accumulate(x,{'A':[dict(family='TV',missing=['x','y']),dict(family='CV',missing=[])]})
        accumulate(x,{'A':[dict(family='TV',missing=['x']),dict(family='CV',missing=['z'])]})
        self.assertEqual((x['A']['checked'],x['A']['passed']),(2,1))
        self.assertEqual(x['A']['branches']['TV']['missing'],dict(x=2,y=1))
        self.assertEqual(x['A']['branches']['TV']['sole'],dict(x=1))
    def test_trace_is_the_trigger_and_survives_restart(self):
        s=cycle(fresh(),Fixture())
        trace=json.loads(json.dumps(s['detectors']))
        for row in s['rows'].values():
            for side in row['engine']['sides'].values():
                self.assertEqual(set(side['checks']),set(SYSTEMS))
                expected={(name,b['family']) for name,branches in side['checks'].items() for b in branches if not b['missing']}
                self.assertEqual(expected,{(name,family) for name,family,z in side['choices']})
                for branches in side['checks'].values():
                    for b in branches:self.assertTrue(set(b['missing'])<=set(LABELS))
        for counts in trace['counts'].values():
            for name in SYSTEMS:self.assertEqual(counts[name]['checked'],12)
        s['detectors']=json.loads(json.dumps(trace))
        record(s,s['rows'],s['updated']+1)
        self.assertEqual(s['detectors'],trace)
        view=export(dict(s,mode='FIXTURE'))[0]['zen']['detectors']
        self.assertEqual(view['counts'],trace['counts'])
        self.assertEqual(view['labels'],LABELS)
    def test_missing_is_not_a_rejection(self):
        s={}
        record(s,{'SOL':{}},10)
        self.assertEqual(s['detectors']['unavailable'],1)
        self.assertEqual(s['detectors']['counts'],{})
