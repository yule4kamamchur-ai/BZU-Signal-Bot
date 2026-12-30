import unittest
from research.core5_coverage import audit,classify


class Coverage(unittest.TestCase):
    def test_exact_is_research_only(self):
        r=dict(reason='LOW_COUNT',trades=2,buy=2,sell=1,ohlcv=[3],valid=False)
        self.assertEqual(classify(r),'thin_exact')
        for change in [dict(disputed=True),dict(buy=1),dict(buy=1.5,sell=1.5),dict(trades=0),dict(reason='CONFLICT_ID')]:
            self.assertNotEqual(classify(dict(r,**change)),'thin_exact')
        rows=[dict(r,at=i*60) for i in range(15)]
        self.assertEqual(audit(rows)[6:8],[0,2])
        self.assertEqual(audit(rows[:7]+rows[8:])[6:8],[0,0])
        with self.assertRaises(ValueError):audit(rows+rows)
        self.assertFalse(r['valid'])
