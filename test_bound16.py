import os
from unittest import TestCase
from unittest.mock import patch
from zenalgo import advance
from zenalgo_delta import Bar
from test_core9b_funding_chronology import position,Q,FundingFeed


class Bounds(TestCase):
    def test_nonterminal_and_exit(self):
        for side in (-1,1):
            for terminal in (False,True):
                for flag in ('0','1'):
                    p=position(side,3599)
                    f=FundingFeed()
                    f.now=3661
                    f.bars=lambda *args:[Bar(3600,100,101,99,100+side,1)]
                    def upgrade(pos,*args):
                        pos.update(sl=100+side*(1.2 if terminal else .1),stop_reason='BE_STOP')
                        return False
                    with patch.dict(os.environ,MOON_EXCURSION_BOUND_ENABLED=flag),patch('zenalgo.reconcile',upgrade):
                        closed=advance(p,'X',dict(Q,price=100+side),f,None,False,[dict(tick=[3601000])])
                    self.assertEqual(closed,terminal)
                    self.assertEqual('excursion_bound' in p,not terminal and flag=='1')
                    if not terminal and flag=='1':
                        self.assertAlmostEqual(p['mae'],side*(100-side-p['entry'])*p['qty'])
