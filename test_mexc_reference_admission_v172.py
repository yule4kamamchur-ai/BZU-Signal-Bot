"""Legacy financial admission is independent of real PAPER capital and risk."""
import copy
import unittest
from unittest.mock import patch
import mexc_profit_v168 as p
import mexc_asset_dna_v171 as dna
from test_mexc_profit_v168 import candidate, T, CONTRACT
from test_mexc_portfolio_v172 import book, pool, diagnostics
import mexc_multi_scanner as sc


class ReferenceAdmission(unittest.TestCase):
    def test_actual_ordi_geometry_rejected_at_reference_notional(self):
        # From the archived ORDI trade on 2026-12-07: 2185 contracts, 0.1 size,
        # entry 2.288, stop 2.317, TP 2.233. Recover the planned unit costs
        # from the archived planned risk and net TP, not from a later quote.
        c=candidate(-1,symbol='ORDI_USDT')
        c.update(entry=2.288,stop=2.317,tp=2.233,risk=2.317-2.288,tick=.001,
                 contract_spec={'contractSize':.1,'volUnit':1,'minVol':1,'maxLeverage':5},
                 v167_route='SMC_ORDER_BLOCK',v171_runner=True,order_type='LIMIT',
                 target_kind='V1684_CONFIRMED_ZONE',model_schema='MEXC_V1711_ALT_SMC_ORDER_BLOCK_BASE')
        q=218.5
        loss=7.514602799300724/q-c['risk']
        gain=(c['entry']-c['tp'])-10.862801453846068/q
        with patch.object(p,'price_cost',side_effect=lambda c,x,f:loss if x==c['stop'] else gain):
            ref=p.reference_size(c,research=True)
            self.assertAlmostEqual(ref['position_usdt'],332.4464,places=3)
            self.assertAlmostEqual(ref['v168_net_tp_usd'],7.223,places=2)
            self.assertGreater(ref['portfolio_reserved_risk_usd'],4.5)
            self.assertLess(ref['v168_net_tp_usd'],8.)
            actual_without_gate=p._size(c,book())
            self.assertAlmostEqual(actual_without_gate['portfolio_reserved_risk_usd'],7.514602799300724)
            self.assertGreater(actual_without_gate['v168_net_tp_usd'],8.)
            self.assertIsNone(p.size(c,book()))
            self.assertEqual(c['alpha_execution_reason'],'V171_NET_TP_LT_8')
    def test_reference_risk_and_target_both_required(self):
        c=dna.tag(p.tag_target(candidate(dist=.705,rr=4.)))
        ref=p.reference_size(c,research=True)
        self.assertLess(ref['portfolio_reserved_risk_usd'],4.5)
        self.assertGreater(ref['v168_net_tp_usd'],8)
        self.assertIsNotNone(p._size(c,book()))
        self.assertIsNone(p.size(c,book()))
        self.assertEqual(c['alpha_execution_reason'],'V171_FULL_RISK_UNAVAILABLE')
    def test_scaled_size_does_not_move_levels_and_respects_caps(self):
        c=dna.tag(p.tag_target(candidate(dist=4.,rr=3.)))
        before={k:c[k] for k in ('entry','stop','tp','side','risk','rr')}
        ref=p.reference_size(c);b=book();original=copy.deepcopy(b)
        self.assertIsNotNone(ref)
        z=p.size(c,b);self.assertIsNotNone(z)
        self.assertLessEqual(ref['portfolio_reserved_risk_usd'],5.)
        self.assertGreater(z['portfolio_reserved_risk_usd'],14.9)
        self.assertLessEqual(z['portfolio_reserved_risk_usd'],15.)
        self.assertLessEqual(z['v168_margin_usd'],100.)
        self.assertLessEqual(z['position_usdt'],500.)
        self.assertEqual(z['reference_planned_loss_usd'],ref['portfolio_reserved_risk_usd'])
        self.assertEqual(z['reference_net_tp_usd'],ref['v168_net_tp_usd'])
        self.assertEqual({k:c[k] for k in before},before)
        self.assertEqual(b,original)
        self.assertIsInstance(z['v168_leverage'],int)
    def test_final_execution_rechecks_gate_and_does_not_consume_rejected_signal(self):
        c=pool(1)[0]
        c.update(side=1,entry=100.,stop=98.5,tp=102.7,risk=1.5,rr=1.8,v171_runner=True,
                 v167_expected={'v171_rank':10.},sizing={'v168_net_tp_usd':999.})
        b=book();d=diagnostics()
        self.assertIsNotNone(p._size(c,b))
        self.assertFalse(p.admit_ranked(sc,b,[c],d,T))
        self.assertEqual(p.positions(b),[])
        self.assertNotIn(c['signal_id'],b.get('consumed_signals',{}))
        self.assertEqual(c['alpha_execution_reason'],'V171_NET_TP_LT_8')
    def test_reference_research_never_reserves_real_balance(self):
        c=dna.tag(p.tag_target(candidate(dist=.705,rr=4.)))
        self.assertIsNotNone(p.reference_size(c,research=True))
        self.assertIsNone(p.reference_size(c))
        b=book();before=copy.deepcopy(b)
        self.assertIsNotNone(p.size(c,b,research=True))
        self.assertEqual(b,before)

if __name__=='__main__': unittest.main()
