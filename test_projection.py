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
        self.assertEqual(len(display["instruments"]),12)
        self.assertEqual(display["zen"]["stats"]["balance"],100)
        self.assertEqual(index["active"],[])

    def test_buffer(self):
        hit = Bar(1,10,11,9,10,1)
        near = Bar(2,10.1,11,10.01,10.5,1)
        far = Bar(3,12,13,11,12,1)
        for b,n in [(near,1),(far,2)]:
            self.assertEqual(historical('VWAP',10,[hit,b,hit,hit])['touch_count'],n)

    def test_journal_once(self):
        from zenalgo_adapter import journal
        p=dict(symbol="SOL_USDT",opened=1,side=-1,entry=10,sl=11,initial_sl=11)
        s=dict(updated=1,positions={"SOL_USDT":p},closed=[])
        journal(s)
        p.update(sl=9.9,stop_reason="BE_STOP")
        s.update(updated=2)
        journal(s)
        p.update(sl=9.8,stop_reason="PROFIT_LOCK_STOP")
        s.update(updated=3)
        journal(s)
        p.update(closed=4,reason="PROFIT_LOCK_STOP",net=.1)
        s.update(positions={},closed=[p],updated=4)
        journal(s)
        journal(s)
        self.assertEqual([e["kind"] for e in s["notifications"]],["entry","action","action","win"])
