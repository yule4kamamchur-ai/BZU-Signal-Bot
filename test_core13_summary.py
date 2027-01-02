import copy
import unittest
from zenalgo_adapter import paper_summary, export
from zenalgo import cycle, fresh
from zenalgo_fixture import Fixture


class Summary(unittest.TestCase):
    def test_open_costs_and_closed_net_are_distinct(self):
        closed = dict(net=-4, entry_fee=.1, exit_fee=.2, funding=-.15)
        active = dict(unrealized=2, entry_fee=.3, funding=.1)
        s = dict(closed=[closed], positions={'A':active}, stats=dict(trades=1, pnl=-2),
                 paper_credit_20270101={'amount':35})
        before = copy.deepcopy(s)
        got = paper_summary(s)
        self.assertEqual(s, before)
        self.assertEqual((got['realized'], got['open_net']), (-4, 2))
        self.assertAlmostEqual(got['booked_fees'], .6)
        self.assertAlmostEqual(got['booked_funding'], -.05)
        active['funding_recovery'] = {'overflow':True}
        self.assertTrue(paper_summary(s)['funding_uncertain'])
        del closed['exit_fee']
        self.assertIsNone(paper_summary(s)['booked_fees'])
        s['stats']['trades'] = 2
        self.assertIsNone(paper_summary(s)['realized'])
        s['stats'].update(trades=1,pnl=0)
        self.assertIsNone(paper_summary(s)['open_net'])

    def test_projection_has_no_assumed_flags_or_private_proof(self):
        state = cycle(fresh(), Fixture())
        state.update(mode='FIXTURE', moon_passive_data_proof_v1={'private':True})
        projected, _ = export(state)
        summary = projected['zen']['paper_summary']
        self.assertEqual(summary['realized'], 0)
        self.assertIsNone(summary['last_flags'])
        self.assertNotIn('moon_passive_data_proof_v1',projected['zen'])
