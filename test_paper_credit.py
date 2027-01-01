import json
from unittest import TestCase
from zenalgo import fresh, stats
from zenalgo_credit import KEY, reconcile


class Credit(TestCase):
    def setUp(self):
        self.s = fresh()
        self.s.update(mode="PAPER",updated=1798783975,closed=[dict(net=-35.),dict(net=1.)],
                      positions={"A":dict(entry_fee=.1,funding=.2,margin=22.,unrealized=-2.)})

    def test_retry_and_future_loss(self):
        s=self.s
        before=stats(s)
        reconcile(s,s['updated']+120,before['balance'])
        s=json.loads(json.dumps(s))
        reconcile(s,s['updated']+240,stats(s)['balance'])
        after=stats(s)
        self.assertEqual(after['balance'],100.)
        for k in ('pnl','mdd','wr','pf','trades'):
            self.assertEqual(before[k],after[k])
        for k in ('equity','free'):
            self.assertAlmostEqual(after[k]-before[k],34.3)
        s['closed'].append(dict(net=-3.))
        reconcile(s,s['updated']+360,stats(s)['balance'])
        self.assertAlmostEqual(stats(s)['balance'],97.)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            reconcile(dict(self.s,mode='FIXTURE'),1798784095,65.)
        reconcile(self.s,1798784095,65.)
        self.s[KEY]['amount']=42.
        with self.assertRaises(ValueError):
            stats(self.s)

    def test_no_withdrawal(self):
        reconcile(self.s,1798784095,110.)
        reconcile(self.s,1798784215,80.)
        self.assertEqual(self.s[KEY]['amount'],0.)
