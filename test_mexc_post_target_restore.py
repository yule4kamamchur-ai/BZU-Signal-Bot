import copy, unittest
from unittest.mock import patch
import mexc_lifecycle as life
import mexc_runner_v1713 as r
import mexc_multi_scanner as sc
from test_mexc_hybrid_v15 import active,item,packed,T

class PostTarget(unittest.TestCase):
    def pos(self,s=1):
        return active(s,opened=T,phase='OPEN',v171_runner=True,fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0004,sizing={'position_usdt':200.,'v168_funding_reserve_rate':.0006},initial_stop=100-s)
    def bar(self,i,o,h,l,c,s=1):
        if s==-1:o,h,l,c=200-o,200-l,200-h,200-c
        return packed(T+i*60000,o,h,l,c)
    def advance(self,a,rows,now,**kw):return life.advance(a,item(rows,**kw),now,round_price=sc.round_price)
    def test_pre_target_unchanged(self):
        a=self.pos();self.advance(a,[self.bar(0,100,101.7,99.9,101.6)],T+60000)
        self.assertNotIn('v1713_runner_state',a);self.assertTrue(a['be_armed']);self.assertNotIn('v1713_policy',a)
    def test_post_target_both_directions_and_next_scan(self):
        for s in (1,-1):
            a=self.pos(s);rows=[self.bar(0,100,103,99.5,102.8,s)]
            self.assertIsNone(self.advance(a,rows,T+60000));self.assertNotIn('v1713_policy',a)
            self.assertEqual(a['v1712_post_target_policy'],r.POST_TARGET_POLICY);self.assertEqual(a['tp'],100+2*s)
            self.assertTrue(a['v1713_runner_state']['initial_target_reached']);self.assertGreaterEqual(a['v1713_runner_state']['retention_actual_pct'],49.9)
            stop=a['stop'];rows.append(self.bar(1,102.8,104,102.6,103.8,s));self.assertIsNone(self.advance(a,rows,T+120000));self.assertGreater(s*(a['stop']-stop),0);self.assertEqual(a['stop_effective_ts'],T+120000)
    def test_old_stop_first(self):
        a=self.pos();v=self.advance(a,[self.bar(0,100,103,98,102.5)],T+60000);self.assertEqual(v['reason'],'STOP');self.assertNotIn('v1713_runner_state',a)
    def test_retention_by_impulse(self):
        for state,pct in [('STRONG',60),('CONTINUATION',60),('WEAKENING',70),('REVERSAL_RISK',70),('DATA_INSUFFICIENT',50)]:
            a=self.pos()
            with patch.object(r.Context,'impulse',return_value=(state,None,None)):
                self.advance(a,[self.bar(0,100,103,99.5,102.8)],T+60000)
            z=a['v1713_runner_state'];self.assertEqual(z['retention_target_pct'],pct);self.assertGreaterEqual(z['retention_actual_pct'],pct-.1)
    def test_exhaustion_after_target_fresh_quote_only(self):
        a=self.pos();rows=[self.bar(0,100,103,99.5,102.8)]
        with patch.object(r.Context,'impulse',return_value=('EXHAUSTED',101,-.7)):
            self.assertIsNone(self.advance(a,rows,T+60000));self.assertTrue(a['v1713_runner_state']['exit_pending'])
            v=self.advance(a,rows,T+61000,quote=102.8,ts=T+61000,valid=True)
        self.assertEqual(v['reason'],'V1713_IMPULSE_EXHAUSTED');self.assertEqual(v['closed_ts'],T+61000)
    def test_no_retroactive_stop_or_retrace_chase(self):
        a=self.pos();a.update(stop=100.2,peak_r=4.,be_armed=True,v171_locked=True)
        self.advance(a,[self.bar(0,101,101.2,100.6,100.8)],T+60000)
        self.assertTrue(a['v1713_runner_state']['retention_shortfall']);self.assertLess(a['stop'],100.8);self.assertNotEqual(a['stop'],100.79)
    def test_old_runner_policy_untouched(self):
        a=self.pos();a['v1713_policy']=r.POLICY;self.advance(a,[self.bar(0,100,103,99.5,102.8)],T+60000);self.assertNotIn('v1712_post_target_policy',a)

if __name__=='__main__':unittest.main()
