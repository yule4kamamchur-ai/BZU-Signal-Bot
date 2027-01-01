import unittest
from copy import deepcopy
from research.core12.native_coverage import evaluate


def state():
    return {'rows':{'SOL_USDT':{'trigger_bar':60,'data_quality':{'decision_timestamp':121},'core':{'basis':'DEALS_14_OI'},'oi':{'valid':True},'suite':{'tape':{'at':120,'via':'REST','valid':True,'trades':12,'buy':5,'sell':2,'ohlcv':[1,1,1,1,7],'delta':3,'known_ms':120100},'windows':{'14':{'end':120,'minutes':14,'buy':15,'sell':12,'delta':3,'unmatched':0}},'modules':{'Five Elements':{'metrics':{'z':{k:1 for k in ('delta','volume','oi','basis','stable')}}}}}}}}


class Cover(unittest.TestCase):
    def test_separate_numeric_and_raw_receipt(self):
        r=evaluate(state())['SOL_USDT'];self.assertEqual(r['exact_m1'],1);self.assertEqual(r['five_numeric'],1);self.assertEqual(r['five_independent_exact_proof_present'],0)
    def test_not_infer_unknown_raw_flow_from_report(self):
        s=state();r=s['rows']['SOL_USDT'];r['suite']['tape']['known_ms']=121001;r['suite']['windows']['14']['reason']='COVERAGE';v=evaluate(s)['SOL_USDT'];self.assertEqual(v['exact_m1'],0);self.assertEqual(v['strict_m1'],0);self.assertEqual(v['reported_exact_aggregate14'],0);self.assertEqual(v['native_strict_delta14_oi'],1) # recorded witness not new verified raw proof
    def test_invalid_volume_refused(self):
        s=state();s['rows']['SOL_USDT']['suite']['tape']['buy']=999;self.assertEqual(evaluate(s)['SOL_USDT']['exact_m1'],0)

if __name__=='__main__':unittest.main()
