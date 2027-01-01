"""Assertions over the compact, immutable read-only evidence, not market simulation."""
import json
from pathlib import Path
import unittest
from research.mike_core111.strategy import run


class FrozenStrategyReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=Path(__file__).parent/'research/mike_core111/strategy_evidence.json'
        cls.source=json.loads(path.read_text())
        cls.result=run(cls.source)

    def test_native_vs_sequence_receipts_are_distinct(self):
        rows={r['symbol']:r for r in self.result['native_loss_replay']}
        self.assertEqual(rows['LTC_USDT']['exact_touches'],[1798747440])
        self.assertEqual(rows['ORDI_USDT']['exact_touches'],[])
        for r in rows.values():
            self.assertTrue(r['reaction']);self.assertTrue(r['tolerant_touches'])
            self.assertFalse(r['post_creation_m1']);self.assertEqual(r['native_raw'][0]['missing'],[])

    def test_exact_fences_and_no_new_geometry(self):
        self.assertEqual(len(self.result['geometry_replay']),8)
        self.assertTrue(all(x['status']=='REPRODUCED' and x['all_earlier_eligible_pairs']==0 for x in self.result['geometry_replay']))
        self.assertTrue(all(x['legacy'] and x['causal'] for x in self.result['ob_replay']))

    def test_actual_reconciliation_and_no_assumed_missing_label(self):
        self.assertEqual(self.result['n'],self.source['close_count'])
        h6=self.result['hypotheses']['H6_NO_TOUCH_SEQUENCE']
        self.assertEqual(sum(x['n'] for x in h6.values()),38)
        self.assertEqual(h6['true']['wins'],5)
        self.assertEqual(h6['unknown']['n'],10)
        self.assertEqual(self.result['by_execution']['NATIVE_SEQUENCE']['n'],1)
        self.assertAlmostEqual(self.result['association_all_versions']['net'],-35.142913360259875)
