from unittest import TestCase
from zenalgo_receipts import oi_state,participation
from zenalgo_core import final_plan
from zenalgo_data import update_history
from zenalgo_evidence import window
from zenalgo_math import heavy_averages,oscillators
from zenalgo_delta import Bar
from test_trading_core import scenario


class Receipts(TestCase):
    def test_price_oi_is_not_new_short_confirmation(self):
        for side in (1,-1):
            st,d,a,q=scenario(side)
            d['oi'].update(price_pct=side,oi_pct=-1)
            r=participation(d,side)
            self.assertEqual(r['role'],'CLOSING')
            self.assertFalse(r['opening_with_flow'])
            d['oi']['oi_pct']=1
            self.assertTrue(participation(d,side)['opening_with_flow'])
            d['suite']['tape']['disputed']=True
            self.assertFalse(participation(d,side)['opening_with_flow'])
            self.assertEqual(participation(d,-side)['role'],'OPPOSED')
        self.assertEqual(oi_state(-1,-1),'LONG_CLOSE')
        self.assertEqual(oi_state(0,1),'NEUTRAL')
        self.assertEqual(oi_state(float('nan'),1),'UNKNOWN')

    def test_near_second_slot_receipt(self):
        st,d,a,q=scenario()
        st['scenarios'].clear()
        d.update(zone=dict(lo=2.61,hi=2.615,name='D dVAL'),sl=2.591465,tp=2.679,risk_target=2.5)
        q.update(ask=2.615,bid=2.614,price=2.6145,contract=1,tick=.001,step=1,
                 min_qty=1,max_qty=520000,max_lev=200,fee=0)
        self.assertEqual(final_plan(st,'X',d,q,34.42483527,364,2.615,.01243),(None,'SIZE'))
        receipt=d['plan_checks'][0]['size_receipt']
        self.assertEqual((receipt['contracts'],receipt['minimum'],receipt['cause']),(65,75,'FREE_MARGIN'))
        self.assertAlmostEqual(receipt['required'],39.24)
        self.assertIsNotNone(final_plan(st,'X',d,q,39.25,364,2.615,.01243)[0])

    def test_recover_old_socket_and_thin_without_promotion(self):
        bars=[Bar(i*60,1,1,1,1,14) for i in range(14)]
        ws=[dict(src='perp',k='X',at=b.t,buy=11,sell=3,n=7 if b.t==60 else 14) for b in bars]
        hist={}
        recovered=update_history(hist,bars,[],ws,'X',1,840)
        self.assertIn(60,recovered)
        self.assertFalse(hist[120]['valid'])
        self.assertIsNone(hist[120]['delta'])
        self.assertEqual(window(hist.values(),840,14)['delta'],112)
        ws[0]['conflict']=True
        update_history(hist,bars,[],ws,'X',1,840)
        self.assertFalse(hist[60]['valid'])
        self.assertIsNone(window(hist.values(),840,14)['delta'])

    def test_m5_gap_reset_and_mars(self):
        bars=[Bar(i*300,1,3,1,2,1) for i in range(201)]
        data=heavy_averages([Bar(-600,1,100,1,99,1)]+bars)
        self.assertEqual(data['EMA200'][-1][1],2)
        self.assertFalse(heavy_averages(bars[:50]+bars[51:])['EMA200'])
        wave,mars=oscillators(bars)
        self.assertEqual(mars['histogram'],0)
