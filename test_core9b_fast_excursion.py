import unittest
from copy import deepcopy
from zenalgo_engine import size
from zenalgo_fast import apply,reconcile

Q=dict(price=100,ask=100.01,bid=99.99,fee=.0004,tick=.001,contract=.1,step=1,min_qty=1,max_qty=100000,max_lev=10)

class FastExcursionRegression(unittest.TestCase):
    def test_verified_upgrade_bbo_persists_if_same_minute_closes(self):
        for side in (1,-1):
            with self.subTest(side=side):
                p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
                p.update(opened=1,mae=0,mfe=0)
                original=deepcopy(p)
                peak=100+4*side
                e1=apply(p,Q,[10000,10001,peak-.01,peak+.01],100+2*side)
                pullback=100+1.9*side
                e2=apply(p,Q,[11000,11001,pullback-.01,pullback+.01],100+2*side)
                self.assertTrue(e1 and not e1['terminal'])
                self.assertTrue(e2 and e2['terminal'])
                self.assertTrue(reconcile(original,Q,[e1,e2],100+2*side))
                expected=side*(peak-original['entry'])*original['qty']
                self.assertAlmostEqual(original['mfe'],expected)
                self.assertEqual(original['reason'],'PROFIT_LOCK_STOP')
                expected_net=side*(original['exit']-original['entry'])*original['qty']-original['entry_fee']-original['exit_fee']-original['funding']
                self.assertAlmostEqual(original['net'],expected_net)
                self.assertEqual(original['fast_events'],[e1,e2])

if __name__=='__main__':unittest.main()
