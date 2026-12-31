"""Frozen post-CORE7 examples. No remote data or PAPER state required."""
from unittest import TestCase

from research.study8 import accept, changes
from test_trading_core import scenario
from zenalgo_config import NEAR_ATR
from zenalgo_core import final_plan, within_drift
from zenalgo_systems import in_zone_range


class Holdout(TestCase):
    def test_apt_long_orderflow_cv_before_activation(self):
        st,d,a,q=scenario(1)
        st['scenarios'].clear()
        zone=dict(name='Swing POC',lo=.33446875000000004,hi=.33446875000000004)
        d.update(system='Orderflow',family='CV',sl=.3318,tp=.3408,zone=zone)
        q.update(price=.33525,bid=.3352,ask=.3353,tick=.0001)
        atr=.0011214285714285907
        self.assertTrue(in_zone_range(zone,NEAR_ATR*atr,.335))
        self.assertTrue(within_drift(q['price'],q['ask'],.335,atr))
        self.assertEqual(final_plan(st,'X',d,q,100,364,.335,atr),(None,'DISTANCE'))
        self.assertAlmostEqual(d['plan_checks'][0]['distance_atr'],.7412420382165033)

    def test_short_gate_cannot_bypass_common(self):
        self.assertFalse(accept({'short','both'},'gateS_both'))
        self.assertFalse(accept({'common','short','h1'},'gateS_both'))
        self.assertTrue(accept({'common','short','both'},'gateS_both'))
        self.assertTrue(accept({'common','long'},'gateS_both'))
        self.assertFalse(accept({'common','tape'},'delta_oi'))
        self.assertFalse(accept({'common','closing'},'opening'))

    def test_alternatives_and_changed_net_are_separate(self):
        def trade(k,net):
            return dict(symbol=k,opened=1,side=1,signal=dict(system='S',family='F'),closed=2,net=net)
        d=changes(dict(closed=[trade('A',1),trade('B',2)]),dict(closed=[trade('B',1),trade('C',2)]))
        self.assertEqual([x[0] for x in d['added']],['C'])
        self.assertEqual([x[0] for x in d['removed']],['A'])
        self.assertEqual([x[0][0] for x in d['resized']],['B'])

    def test_margin_at_scan_is_distinct_from_risk_and_geometry(self):
        from research.capacity8 import capacity
        d=dict(quote=dict(ask=2.615,bid=2.614,contract=1,tick=.001,step=1,min_qty=1,
               max_qty=520000,max_lev=200,fee=0),risk_target=2.5,sl=2.591465,tp=2.679,side=1)
        c=capacity(d,34.42483526974014)
        self.assertEqual(c['result'],'MARGIN_AT_SCAN')
        self.assertAlmostEqual(c['required'],39.24)
        self.assertEqual((c['contracts'],c['minimum']),(65,75))
        self.assertEqual(capacity(d,40)['result'],'OK')
        self.assertEqual(capacity(dict(d,sl=3),40)['result'],'SL')
        self.assertEqual(capacity(dict(d,risk_target=1),40)['result'],'OTHER_SIZE')
