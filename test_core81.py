import unittest
from zenalgo_math import oi_intervals
from zenalgo_receipts import comparisons,exact_minute
from zenalgo_profile import historical,touch_distances
from zenalgo_delta import Bar


class Core81(unittest.TestCase):
    def test_exact_low_count_strictly_separate(self):
        t=dict(at=60,via='REST',trades=5,buy=2,sell=5,ohlcv=[1,1,1,1,7],
               reason='LOW_COUNT',valid=False,delta=None)
        self.assertEqual(exact_minute(t,60),-3)
        self.assertFalse(t['valid'])
        for patch in [dict(disputed=True),dict(at=0),dict(buy=1.9),dict(sell=-2),
                      dict(via='PROXY'),dict(reason='CONFLICT_ID'),dict(trades=0),
                      dict(trades=True),dict(buy=float('nan')),dict(trades=10)]:
            self.assertIsNone(exact_minute(dict(t,**patch),60))

    def test_missing_not_against(self):
        r=dict(role='CLOSING',m1_signed=None,opening_with_flow=False)
        self.assertEqual(comparisons(-1,{},r),dict(delta_oi=None,short_trend=None,short_no_unwind=False,opening_flow=None))
        self.assertTrue(comparisons(1,{},r)['short_no_unwind'])
        self.assertFalse(comparisons(-1,dict(H1=-1,H4=1),r)['short_trend'])
        r.update(role='OPENING',m1_signed=2,opening_with_flow=True)
        self.assertTrue(all(comparisons(-1,dict(H1=-1,H4=-1),r,True).values()))

    def test_oi_backfill_and_gaps(self):
        prior=[dict(at=0,oi=10),dict(at=60),dict(at=120,oi=15),dict(at=360,oi=16)]
        self.assertEqual(oi_intervals(prior),[.5])

    def test_shared_distances(self):
        bars=[Bar(i*60,1,2,0,1,10) for i in range(32)]
        distances=list(touch_distances(bars))
        self.assertEqual(len(distances),31)
        for level in (-1,0,1,2,3):
            self.assertEqual(historical('x',level,bars,distances),historical('x',level,bars))

    def test_slot_reopens_and_cap_remains(self):
        from research.core81 import replay
        rows=[dict(opened=a,closed=b,risk=r,net=n,side=1,signal={})
              for a,b,r,n in [(1,4,2.5,1),(2,5,2.6,-2),(3,6,2.5,2),(4,7,2.5,3)]]
        self.assertEqual(replay(rows,1)['net'],4)
        self.assertEqual(replay(rows,2)['net'],6)
        self.assertEqual(replay(rows,2)['peak_risk'],5)
