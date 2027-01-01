"""Network-free checks on the pinned PAPER study and its fail-closed rules."""
import json
from pathlib import Path
import unittest

from research.core15.trades import (CHECK, FLAGS, START, TIP, SYSTEMS, ledger,
                                    next_bbo, phase, stats, threshold)


class Study(unittest.TestCase):
    def test_entry_time_and_receipt_both_required(self):
        p=dict(side=-1,opened=START,signal=dict(data_quality=dict(execution_timestamp=START),
            defensive_admission=dict(reasons=[],flags=FLAGS,side=-1,evaluated_at=START)))
        self.assertEqual(phase(p),'btc_only')
        self.assertEqual(phase(dict(p,opened=START-1)),'inherited_or_prior')
        p['signal']['defensive_admission']['reasons']=['SHORT_BTC_UP']
        self.assertEqual(phase(p),'unverified')

    def test_threshold_not_equity(self):
        self.assertFalse(threshold([dict(net=-44.999,unrealized=-8)]))
        self.assertTrue(threshold([dict(net=-45)]))
        self.assertTrue(threshold([dict(net=1)]*50))

    def test_accounting(self):
        p=dict(opened=1,entry=100,exit=90,side=-1,qty=1,symbol='A',closed=3,
               funding_events=[dict(at=2,cost=2)],funding=2,entry_fee=1,exit_fee=1,net=6)
        s=dict(closed=[p],positions={},updated=4,start=90,slots=2,mode='PAPER',
               paper_credit_20270101=dict(amount=10),stats=dict(balance=106,equity=106,mdd=0))
        self.assertEqual(ledger(s)['realized']['net'],6)
        p['funding_events']*=2
        with self.assertRaises(ValueError):ledger(s)

    def test_time_order_and_sensitivity(self):
        self.assertIsNone(stats([])['net'])
        out=stats([dict(closed=t,net=x) for t,x in [(3,-3),(1,-1),(2,5)]])
        self.assertEqual((out['net'],out['closed_dd'],out['without_best']),(1,3,-4))

    def test_next_quote_and_funding(self):
        p=dict(opened=1,symbol='A',closed=200,side=1,entry=100,qty=1,net=2,
               entry_fee=.1,funding_events=[dict(at=11,cost=.2),dict(at=80,cost=.3)])
        q=dict(asof=12,received=13,bid=101,ask=102,tick=.01,fee=.001)
        s=dict(positions={'A':p},rows={'A':dict(quote=q)})
        result=next_bbo(p,10,s)
        self.assertTrue(result['winner'])
        self.assertAlmostEqual(result['model_net'],.97-.1-.10097-.2)
        self.assertAlmostEqual(next_bbo(dict(p,side=-1),10,s)['model_net'],-2.03-.1-.10203-.2)
        for field,x in [('received',200),('asof',10),('ask',99)]:
            with self.subTest(field=field):
                bad=dict(s,rows={'A':dict(quote=dict(q,**{field:x}))})
                self.assertIsNone(next_bbo(p,10,bad))
        self.assertIsNone(next_bbo(p,10,dict(s,positions={})))

    def test_snapshot_consistency(self):
        r=json.loads(Path('research/core15/trades.json').read_text())
        self.assertEqual(set(r['systems']),set(SYSTEMS))
        for key,sha in [('all',TIP),('at_43',CHECK)]:
            summary=r['ledgers'][sha]['realized']
            self.assertEqual(sum(d[key]['n'] for d in r['systems'].values()),summary['n'])
            self.assertAlmostEqual(sum(d[key]['net'] or 0 for d in r['systems'].values()),summary['net'])
        self.assertEqual(r['phases']['btc_only']['n'],3)
        self.assertEqual(r['ledgers'][TIP]['gates']['evaluated'],4)
        self.assertEqual([e['replay']['delta']['status'] for e in r['entries']],
                         ['UNKNOWN','UNKNOWN','CONFIRMED','CONFIRMED','UNKNOWN','CONFIRMED'])
        self.assertIsNone(r['invalidated'][0]['result'])
