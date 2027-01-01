import copy
import unittest
from research.mike_core10.runtime_audit import audit

def state(t=1):
    return {"ledger":"PAPER-test","schema":"zenalgo-paper-1","start":100,"updated":t,
            "limits":{"cap":5,"target":2.5},"slots":2,"closed":[],"positions":{},
            "rows":{str(i):{} for i in range(7)},"revision_sha":"rev",
            "stats":{"balance":100,"risk":0},"health":{"http429":0,"scan_seconds":4},
            "watch":{"stats":{"unbufferedGapMs":{"n":3,"max":5000}}}}

class TestRuntimeAudit(unittest.TestCase):
    def test_separates_observations_from_execution(self):
        a,b=state(),state(2)
        b["positions"]["A"]={"symbol":"A","opened":2,"side":1,"risk":2.5,"entry":10}
        c=state(3); c["closed"]=[{"symbol":"A","opened":2,"closed":3,"side":1,"net":-2.5,"reason":"STOP"}]
        report=audit([("a",a),("b",b),("c",c)],"rev")
        self.assertEqual(report["observations"]["plan_sample_sum"],0)
        self.assertEqual(report["observations"]["unbuffered_sample_sum"],9)
        self.assertEqual(len(report["new_observed_positions"]),1)
        self.assertEqual(report["new_native_closures"][0]["net"],-2.5)
        self.assertIn("NOT_PROVEN",report["fast_execution_acceptance"])
    def test_history_rewrite_is_not_silent(self):
        a=state()
        a["closed"]=[{"symbol":"A","opened":1,"closed":1,"side":1,"net":-1,"reason":"STOP"}]
        b=copy.deepcopy(a);b["updated"]=2;b["closed"][0]["net"]=0
        with self.assertRaisesRegex(ValueError,"closed ledger rewrite"):audit([("a",a),("b",b)],"rev")
    def test_reject_duplicate_snapshot(self):
        a=state()
        with self.assertRaisesRegex(ValueError,"duplicate snapshot SHA"):audit([("a",a),("a",a)],"rev")
    def test_fail_on_limit_change_or_time_inversion(self):
        a,b=state(),state(2);b["limits"]["cap"]=10
        with self.assertRaisesRegex(ValueError,"limits changed"):audit([("a",a),("b",b)],"rev")
        a,b=state(2),state(1)
        with self.assertRaisesRegex(ValueError,"nonmonotonic"):audit([("a",a),("b",b)],"rev")

if __name__=="__main__":unittest.main()
