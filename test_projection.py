import unittest
from zenalgo import cycle, fresh
from zenalgo_adapter import export
from zenalgo_fixture import Fixture
from zenalgo_delta import Bar
from zenalgo_profile import historical


class DashboardTest(unittest.TestCase):
    def test_ledger_projection(self):
        s = cycle(fresh(),Fixture())
        display, index = export(dict(s,mode="FIXTURE"))
        self.assertEqual(index["revision"],s["updated"]*1000)
        self.assertEqual(len(display["instruments"]),7)
        self.assertEqual(display["zen"]["stats"]["balance"],100)
        self.assertEqual(index["active"],[])

    def test_buffer(self):
        hit = Bar(1,10,11,9,10,1)
        near = Bar(2,10.1,11,10.01,10.5,1)
        far = Bar(3,12,13,11,12,1)
        for b,n in [(near,1),(far,2)]:
            self.assertEqual(historical('VWAP',10,[hit,b,hit,hit])['touch_count'],n)
