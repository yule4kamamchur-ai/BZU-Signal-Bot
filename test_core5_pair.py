import unittest
from research.core5_pair import scores,thin_chain
from zenalgo_config import WEIGHTS


class TestPair(unittest.TestCase):
    def test_no_reconstruction(self):
        rows=[dict(at=60*i,valid=False,reason='LOW_COUNT',trades=2,buy=2,sell=1,ohlcv=[1,1,1,1,3]) for i in range(1,15)]
        self.assertEqual(thin_chain(rows,840,845),(1,14))
        for patch in [dict(recovered_at=846),dict(disputed=True),dict(buy=3),dict(at=900),dict(at=120)]:
            self.assertIsNone(thin_chain([dict(rows[0],**patch)]+rows[1:],840,845))
        self.assertIsNone(thin_chain(rows[1:],840,845))
        self.assertIsNone(thin_chain(rows+rows[:1],840,845))
        self.assertIsNone(thin_chain(rows,840,839))
        self.assertIsNone(thin_chain([dict(r,valid=True,reason=None) for r in rows],840,845))

    def test_vote_only(self):
        sides={'1':dict(score=50,votes=dict(delta=False)),'-1':dict(score=30,votes=dict(delta=True))}
        w=WEIGHTS['delta']
        self.assertEqual(scores(sides,(1,2)),{'1':50+w,'-1':30-w})
        self.assertEqual(scores(sides,(1,-2)),{'1':50,'-1':30-w})
        self.assertEqual(sides['1']['score'],50)
