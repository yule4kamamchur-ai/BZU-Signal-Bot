import unittest
from copy import deepcopy
from research.core111.regime_sensitivity import measure,summarize


def row(large=False):
    bars=[[300*i,100,101,99,100] for i in range(16)]
    if large:bars[-1]=[4500,100,140,99,130]
    return dict(symbol='SOL_USDT',bars=bars,quality='OK',valid=True,asof=4800,decision=4801,tick=.01,volume=2)


class RegimeSensitivity(unittest.TestCase):
    def test_constant_no_flip(self):
        out=measure(row());self.assertEqual(out['native'],out['prior']);self.assertTrue(out['prior']['compressed'])
    def test_breakout_denominator_only(self):
        out=measure(row(True));self.assertGreater(out['atr_now'],out['atr_prior']);self.assertEqual(out['prior']['width_atr'],1.0);self.assertEqual(out['prior']['expansion'],1)
    def test_missing_and_future(self):
        for key,value in [('valid',False),('quality','UNKNOWN'),('decision',4799),('asof',4799),('tick',True),('volume',float('nan'))]:
            r=row();r[key]=value;self.assertIsNone(measure(r))
        r=row();r['bars'][2][0]+=300;self.assertIsNone(measure(r))
        r=row();r['bars'][3][2]=float('inf');self.assertIsNone(measure(r))
    def test_no_mismatch_count_as_verified(self):
        r=row();r['squeeze']=measure(r)['native'];q=deepcopy(r);q['squeeze']['width_atr']=99
        out=summarize([{'ts':1,'rows':[r,q]},{'ts':2,'rows':[r]}]);self.assertEqual(out['total']['verified'],2);self.assertEqual(out['total']['native_mismatch'],1);self.assertEqual(out['unique_first_symbol_m5']['verified'],1)

if __name__=='__main__':unittest.main()
