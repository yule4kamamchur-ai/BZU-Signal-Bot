"""Regression for funded portfolio collateral vs the fixed per-trade allocation.
All operations are offline PAPER; no network, account reset, or real orders.
"""
import copy
import os
import unittest
from unittest.mock import patch

import mexc_asset_dna_v171 as dna
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_supertrend_v166 as st
from test_mexc_profit_v168 import candidate, fixture, hist, select, protected, T
from test_mexc_profit_lock_release import active_open, item, PREV

SNAPSHOT_TS = 1797020079004


def funded(balance=1000., now=T):
    return {p.CAPITAL_KEY: {'starting_balance_usdt': balance,
                            'pre_upgrade_realised_usdt': 0.},
            '_v167_slots': [p.slot(s) for s in p.universe.ACTIVE_SYMBOLS],
            '_v168_asof': now}


def apt_snapshot():
    """Minimal observed APT state at 2026-12-11 22:14 Kyiv, not live data."""
    b = funded(934.93, SNAPSHOT_TS)
    a = dict(symbol='APT_USDT', phase='OPEN', side=-1, entry=.343,
             stop=.3405, initial_stop=.3472, tp=.3339, risk=.0041999999999999815,
             v168_checked_ts=SNAPSHOT_TS, v168_checked_quote_ts=1797020076417,
             v168_checked_quote=.3359, funding_status=p.GOOD_FUND, funding_r=0.,
             quality='OBSERVED_M1', be_armed=True, tp1_hit=False,
             opened_ts=1797012287384, stop_effective_ts=1797019500000,
             processed_until_ts=1797020040000, fee_rate=.0002,
             slippage_rate=.0001, entry_fee_rate=.0002, exit_fee_rate=.0002,
             entry_slip_rate=.0001, exit_slip_rate=.0001,
             spread_cost_rate=.0005457725947521705, pnl_usd=9.68,
             sizing=dict(position_usdt=494.6403, v168_leverage=5.,
                         portfolio_reserved_risk_usd=7.125751020367339,
                         v168_funding_reserve_rate=.0006))
    b[p.slot(a['symbol'])+'_active'] = a
    return b, a


def ordi_candidate():
    # Saved best ORDI geometry, costs reconstructed from its quote and policy.
    # Contract unit and step from saved history; minVol=1 and maxLeverage=5
    # assumptions reproduce the recorded standalone sizing exactly.
    return dna.tag(dict(symbol='ORDI_USDT', side=-1, entry=2.159, stop=2.190,
                        tp=2.097, risk=abs(2.159-2.190), tick=.001,
                        order_type='LIMIT', v167_route='SMC_FVG',
                        v168_tp_band='BASE', target_kind='V1684_CONFIRMED_ZONE',
                        contract_spec=dict(contractSize=.1, volUnit=1, minVol=1,
                                           maxLeverage=5),
                        funding_rate=.000006,
                        spread_cost_rate=st.EXTRA_SPREAD+(.001)/(2*2.159),
                        entry_fee_rate=.0002, exit_fee_rate=.0002,
                        entry_slip_rate=0., exit_slip_rate=.0001))


class PerTradeAllocation(unittest.TestCase):
    # These fixtures open up to 7 same-side positions to test margin/notional allocation.
    # The v17.3 side-heat budget has its own tests (test_mexc_side_heat_v173); keep it out of here.
    def setUp(self):
        patcher=patch.dict(os.environ,{'BZU_SIDE_HEAT':'false'});patcher.start();self.addCleanup(patcher.stop)
    def test_saved_apt_lock_releases_risk_not_margin(self):
        b, a = apt_snapshot(); before = copy.deepcopy(b)
        self.assertAlmostEqual(p.locked_profit(a,SNAPSHOT_TS),2.54691362164724)
        used, nom, margin = p.reservations(b,SNAPSHOT_TS)
        self.assertEqual(used,0.); self.assertAlmostEqual(margin,99.99699102036735)
        self.assertAlmostEqual(p.budget(b)['deposit_usdt']-margin,834.9330089796327)
        self.assertEqual(p.risk_slots(b,SNAPSHOT_TS)['free_slots'],1)
        q = ordi_candidate(); z = p.size(q,b)
        self.assertIsNotNone(z,q.get('alpha_execution_reason'))
        self.assertAlmostEqual(z['position_usdt'],494.6269)
        self.assertAlmostEqual(z['portfolio_reserved_risk_usd'],8.165898186095452)
        self.assertAlmostEqual(z['v168_net_tp_usd'],13.163091362190753)
        self.assertEqual(z['deposit_usdt'],100.)
        self.assertEqual(b,before)
        self.assertEqual((q['entry'],q['stop'],q['tp']),(2.159,2.190,2.097))

    def test_reference_and_sizing_identical_with_sufficient_portfolio_room(self):
        b, _ = apt_snapshot()
        for side in (-1,1):
            for symbol in ('LINK_USDT','ORDI_USDT','NEAR_USDT'):
                q = candidate(side,dist=1.8,rr=3.,symbol=symbol)
                standalone = p.size(copy.deepcopy(q),{})
                self.assertIsNotNone(standalone)
                self.assertEqual(p.size(copy.deepcopy(q),b),standalone)
                self.assertEqual(p.reference_sizing(p.size(copy.deepcopy(q),b)),
                                 p.reference_sizing(standalone))

    def test_new_pending_or_open_blocks_another_unprotected_trade(self):
        for phase in ('PENDING_LIMIT','OPEN'):
            b, _ = apt_snapshot(); q = ordi_candidate(); z = p.size(q,b)
            self.assertIsNotNone(z)
            b[p.slot(q['symbol'])+'_active'] = dict(q, sizing=z, phase=phase,
                initial_stop=q['stop'], pnl_usd=0., be_armed=False)
            self.assertEqual(p.risk_slots(b,SNAPSHOT_TS)['unprotected_count'],1)
            self.assertEqual(p.risk_slots(b,SNAPSHOT_TS)['free_slots'],0)
            other = candidate(symbol='LINK_USDT',dist=1.8,rr=3.)
            self.assertIsNone(p.size(other,b)); self.assertEqual(other['alpha_execution_reason'],'V168_ACTIVE_RISK_BUSY')
            self.assertLessEqual(p.reservations(b,SNAPSHOT_TS)[0],15.)

    def test_stale_or_unprofitable_lock_still_blocks(self):
        for change in ({'v168_checked_ts': SNAPSHOT_TS-1}, {'stop':.343}, {'data_gap':True}):
            b,a = apt_snapshot(); a.update(change)
            self.assertIsNone(p.locked_profit(a,SNAPSHOT_TS))
            self.assertEqual(p.risk_slots(b,SNAPSHOT_TS)['free_slots'],0)
            self.assertIsNone(p.size(ordi_candidate(),b))

    def test_collateral_cannot_be_reused_when_cash_is_exhausted(self):
        b,a = apt_snapshot(); b[p.CAPITAL_KEY]['starting_balance_usdt']=100.
        self.assertAlmostEqual(p.budget(b)['deposit_usdt'],100.)
        q=ordi_candidate(); self.assertIsNone(p.size(q,b))
        self.assertEqual(q['alpha_execution_reason'],'BELOW_MIN_NOTIONAL')
        # Positive marked PnL does not fund additional collateral.
        self.assertAlmostEqual(p.account_equity(b)[1],109.68)

    def test_small_remaining_portfolio_room_never_overallocates(self):
        b,a=apt_snapshot(); b[p.CAPITAL_KEY]['starting_balance_usdt']=160.
        q=candidate(symbol='LINK_USDT',dist=2.5,rr=3.); z=p.size(q,b)
        self.assertIsNotNone(z,q.get('alpha_execution_reason'))
        self.assertLessEqual(z['deposit_usdt'],60.01)
        extra=p.exposure(dict(q,sizing=z,phase='PENDING_LIMIT'),SNAPSHOT_TS)
        self.assertLessEqual(extra[2]+p.reservations(b,SNAPSHOT_TS)[2],160.+1e-8)
        self.assertLessEqual(extra[0],15.)

    def test_negative_equity_and_unrealised_gains(self):
        b,a=apt_snapshot(); a['pnl_usd']=-50.
        self.assertAlmostEqual(p.budget(b)['deposit_usdt'],884.93)
        a['pnl_usd']=100.; self.assertAlmostEqual(p.budget(b)['deposit_usdt'],934.93)
        a['pnl_usd']=-1000.; self.assertEqual(p.budget(b)['deposit_usdt'],0.)
        self.assertIsNone(p.size(ordi_candidate(),b))

    def test_all_symbols_protected_still_honor_position_limit(self):
        b=funded()
        for sym in p.universe.ACTIVE_SYMBOLS:
            q=candidate(symbol=sym,dist=2.5,rr=3.)
            z=p.size(q,b); self.assertIsNotNone(z,q.get('alpha_execution_reason'))
            a=protected(q,z); b[p.slot(sym)+'_active']=a
        self.assertEqual(len(p.positions(b)),p.MAX_POSITIONS)
        self.assertEqual(p.risk_slots(b,T)['free_slots'],0)
        self.assertLessEqual(p.reservations(b,T)[2],100.*p.MAX_POSITIONS+1e-8)
        self.assertEqual(p.reservations(b,T)[0],0.)

    def test_scanner_admits_one_candidate_after_confirmed_lock(self):
        b=funded(now=PREV); b['last_run_ts']=PREV
        a=active_open(); b[p.slot(a['symbol'])+'_active']=a
        base,m,m15,h=fixture(); base['funding_events']=[]
        raw=select(base,m,m15,h,'ST_M15_CONTROL'); e=raw['entry']
        raw.update(stop=e-1.5,tp=e+3.75,risk=1.5,rr=2.5,net_rr=2.3)
        k=p.slot(base['symbol']); b[k+'_history']=[hist(candidate(),i) for i in range(3)]
        with patch.dict(os.environ,{'BZU_V171_ASSET_DNA':'false','BZU_V170_CONFLUENCE':'false','BZU_V168_STRUCTURAL_PILOT':'false'}), patch.object(st,'select',side_effect=lambda *args,**kw:raw if args[1]['symbol']==base['symbol'] else {'status':'WATCH'}):
            r=p.update(sc,b,{'updated_ts':T,'instruments':[base,item('SOL_USDT',102.)]},{base['symbol']:base})
        self.assertEqual(r['admissions'],1); self.assertEqual(r['open_count'],2)
        self.assertEqual(r['protected_count'],1); self.assertEqual(r['unprotected_count'],1)
        self.assertEqual(r['free_slots'],0); self.assertFalse(r['over_cap'])
        self.assertLessEqual(r['reserved_usdt'],15.)
        self.assertGreater(r['margin_used_usdt'],100.)
        self.assertLessEqual(r['margin_used_usdt'],200.)


if __name__=='__main__': unittest.main()
