"""Regression for actual-scan Runner activation and evidence, LONG and SHORT."""
import os,unittest
from unittest.mock import patch
import mexc_lifecycle as life
import mexc_multi_scanner as sc
from test_mexc_runner_v1713 import a,bar,NOW
from test_mexc_hybrid_v15 import item,packed

class ActualScan(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BZU_V1713_RETENTION':'true'})
        env.start();self.addCleanup(env.stop)
    def test_catchup_not_stopped_by_invented_past_stop(self):
        for side in (1,-1):
            with self.subTest(side=side):
                x=a(side);rows=[bar(0,100,103,99.5,102.8,side),bar(1,102.8,103,100.9,102.5,side)]
                ts=NOW+135000;quote=100+side*2.5
                self.assertIsNone(life.advance(x,item(rows,quote,NOW+130000,True),ts,round_price=sc.round_price))
                stop=x['stop'];self.assertGreater(side*(stop-100),1.)
                self.assertEqual(x['stop_effective_ts'],ts)
                self.assertEqual(x['v1714_stop_change']['bar_end_ts'],NOW+120000)
                self.assertEqual(x['v1714_stop_change']['decision_ts'],ts)
                rows.append(bar(2,102.5,102.8,100.9,102.5,side))
                self.assertIsNone(life.advance(x,item(rows),NOW+180000,round_price=sc.round_price))
                self.assertEqual(x['v1714_partial_stop_touch']['stop_effective_ts'],ts)
                self.assertEqual(x['stop'],stop)
                rows.append(bar(3,102.5,102.8,100+side*(stop-100)-.01,102.2,side))
                res=life.advance(x,item(rows),NOW+240000,round_price=sc.round_price)
                self.assertEqual(res['reason'],'PROFIT_LOCK_STOP');self.assertEqual(res['exit'],stop)
                ev=x['v1714_exit_evidence'];self.assertEqual(ev['bar_start_ts'],NOW+180000);self.assertEqual(ev['applied_stop'],stop);self.assertEqual(ev['stop_effective_ts'],ts)
    def test_existing_stop_remains_effective_during_outage(self):
        x=a();rows=[bar(0,100,103,99.5,102.8),bar(1,102.8,103,98.9,102.5)]
        res=life.advance(x,item(rows,102.5,NOW+130000,True),NOW+135000,round_price=sc.round_price)
        self.assertEqual(res['reason'],'STOP');self.assertEqual(res['exit'],99.)
        self.assertEqual(x['v1714_exit_evidence']['applied_stop'],99.)
        self.assertNotIn('v1714_stop_change',x)
    def test_old_stop_on_fresh_quote_before_new_decision(self):
        x=a();res=life.advance(x,item([bar(0,100,103,99.5,102.8)],98.8,NOW+65000,True),NOW+70000,round_price=sc.round_price)
        self.assertEqual(res['reason'],'STOP');self.assertEqual(res['exit'],98.8);self.assertEqual(x['v1714_exit_evidence']['source'],'QUOTE');self.assertNotIn('v1714_stop_change',x)
    def test_no_delayed_stop_update_without_fresh_quote(self):
        x=a();self.assertIsNone(life.advance(x,item([bar(0,100,103,99.5,102.8)]),NOW+70000,round_price=sc.round_price));self.assertEqual(x['stop'],99.);self.assertNotIn('v1714_stop_change',x)
    def test_ordi_observed_minute_touches_active_stop(self):
        t=1796238720000
        x=a();x.update(entry=2.640,risk=.057,stop=2.695,tp=2.746,tick=.001,opened_ts=1796203680000,processed_until_ts=t,stop_effective_ts=t+24558,peak_r=(2.76-2.64)/.057,be_armed=True,v171_locked=True)
        data=item([packed(t,2.696,2.698,2.696,2.696),packed(t+60000,2.696,2.697,2.695,2.696)],2.696,t+170083,True);data['tick']=.001
        res=life.advance(x,data,t+174856,round_price=sc.round_price)
        self.assertEqual(res['reason'],'PROFIT_LOCK_STOP');self.assertEqual(res['exit'],2.695);self.assertEqual(res['closed_ts'],t+120000);self.assertEqual(x['v1714_exit_evidence']['low'],2.695)

if __name__=='__main__':unittest.main()
