import unittest
from copy import deepcopy
from research.delta_gate import compare,gate,audit


class DeltaGate(unittest.TestCase):
    def row(self):
        return dict(q='OK',t=840,w=dict(minutes=14,end=840,delta=15,thin=1,reason=None),
            m=dict(minutes=1,end=840,buy=5,sell=2,unmatched=0,reason='LOW_COUNT'),
            v=[[40,False],[56,True]],plans=[-1])

    def test_attribution(self):
        row=self.row()
        before=deepcopy(row)
        self.assertEqual(compare(row),(-1,1))
        self.assertEqual(before,row)
        row['w']['delta']=-15
        self.assertEqual(compare(row),(-1,0))
        self.assertEqual(gate(50,42),1)
        self.assertEqual(gate(50,43),0)

    def test_missing_and_ambiguous(self):
        for field,value in [('reason','CONFLICT_ID'),('end',780),('unmatched',3),('sell',5)]:
            r=self.row()
            r['m'][field]=value
            self.assertIsNone(compare(r))
        r=self.row()
        r['w']['reason']='GAP'
        self.assertIsNone(compare(r))

    def test_no_future_or_duplicates(self):
        snap=dict(at=841,rows={'X':self.row()})
        self.assertEqual(audit([snap,snap]),dict(total=1,paired=1,thin=1,changed=1,
            reversed=1,old_side_has_plan=1))
        self.assertEqual(audit([dict(snap,at=839)]),dict(total=1))
