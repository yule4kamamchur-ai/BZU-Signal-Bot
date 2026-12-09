"""Profit-lock release: actual scanner reservation and chronological lifecycle tests."""
import copy
import unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_supertrend_v166 as st
from test_mexc_profit_v168 import candidate,protected,hist,T,fixture,select,state_fixture,pack


PREV=T-120000


def active_open(side=1,now=PREV):
    c=candidate(side,dist=2.5,rr=3.,symbol='SOL_USDT')
    z=p.size(c,{})
    a=protected(c,z,now)
    a.update(alpha_exit_policy='V166_STATIC',placed_ts=now-180000,quality='AMBIGUOUS_LIMIT_FILL',
             label='SOL',cluster_ua='КРИПТА',side_ua='LONG' if side==1 else 'SHORT',setup='TEST',setup_ua='TEST',rr=3.,score=90,
             trade_id='locked',signal_id='locked',signal_event_key='locked',current_price=100+side*2.)
    return a


def item(symbol,price,*,fresh=True,low=None):
    spec=next(x for x in sc.INSTRUMENTS if x['symbol']==symbol)
    bars=[sc.Bar(t,price,price+.04,price-.04 if low is None else low,price,100.) for t in (PREV,PREV+60000)]
    return {**spec,'price':price,'bid':price-.01,'ask':price+.01,'quote_ts':T,'quote_valid':fresh,
            'analysis_fresh':False,'trend_tick_valid':False,'tick':.01,'candles_1m':pack(bars),
            'funding_events':[]}


def pending(book):
    c=candidate(dist=2.5,rr=3.,symbol='LINK_USDT')
    z=p.size(c,book);assert z is not None
    a={**c,'sizing':z,'phase':'PENDING_LIMIT','order_type':'LIMIT','placed_ts':PREV,'opened_ts':None,
       'expires_ts':PREV+480000,'stop_effective_ts':PREV,'processed_until_ts':PREV,'initial_stop':c['stop'],
       'quality':'OBSERVED_M1','be_armed':False,'peak_r':0.,'pnl_usd':0.,'current_price':101.,
       'alpha_limit_strict':True,'alpha_exit_policy':'V166_STATIC','label':'LINK','cluster_ua':'КРИПТА',
       'side_ua':'LONG','setup':'TEST','setup_ua':'TEST','rr':3.,'score':90,'trade_id':'new-limit','signal_id':'new-limit','signal_event_key':'new-limit'}
    return a


class ProfitLockRelease(unittest.TestCase):
    def book(self):
        a=active_open();return {p.slot(a['symbol'])+'_active':a,'_v168_asof':PREV,'last_run_ts':PREV}

    def test_positive_not_just_break_even_long_short(self):
        for side in (1,-1):
            a=active_open(side,T)
            self.assertGreater(p.locked_profit(a,T),0)
            self.assertEqual(p.exposure(a,T)[0],0.)
            for changes in ({'stop':100.},{'stop':100+side*.01},{'funding_r':1.},
                {'v168_checked_quote_ts':T-61000},{'v168_checked_quote_ts':T+1},
                {'v168_checked_quote':a['stop']},{'v168_checked_quote':None},
                {'processed_until_ts':a['stop_effective_ts']-1},{'v168_checked_ts':T-1},
                {'stop_effective_ts':T+1},{'stop_effective_ts':a['opened_ts']},
                {'quality':'DATA_GAP'},{'data_gap':True},{'funding_status':'FUNDING_HISTORY_UNAVAILABLE'},
                {'phase':'PENDING_LIMIT'},{'be_armed':False},{'tp1_hit':True}):
                with self.subTest(side=side,changes=changes):
                    self.assertIsNone(p.locked_profit({**a,**changes},T))
                    self.assertGreater(p.exposure({**a,**changes},T)[0],0.)

    def test_margin_and_notional_not_released(self):
        b=self.book();a=p.positions(b)[0];q=copy.deepcopy(a)
        # An oversized grandfathered position consumes the full available allocation.
        q['sizing']={**q['sizing'],'position_usdt':500.}
        b[p.slot(a['symbol'])+'_active']=q
        self.assertEqual(p.exposure(q,PREV)[0],0.)
        self.assertEqual(p.risk_slots(b,PREV)['free_slots'],0)
        self.assertIsNone(p.size(candidate(symbol='LINK_USDT',dist=2.5,rr=3.),b))

    def test_limit_remains_after_next_real_lifecycle_scan(self):
        b=self.book();a=pending(b);k=p.slot(a['symbol']);b[k+'_active']=a
        r=p.update(sc,b,{'updated_ts':T,'instruments':[item('LINK_USDT',101.),item('SOL_USDT',102.)]}, {},allow_new=False)
        self.assertEqual(b[k+'_active']['phase'],'PENDING_LIMIT')
        self.assertEqual(r['protected_count'],1);self.assertEqual(r['unprotected_count'],1)
        self.assertEqual(r['open_count'],2);self.assertEqual(r['free_slots'],0)
        self.assertFalse(r['over_cap']);self.assertLessEqual(r['reserved_usdt'],5.)
        self.assertLessEqual(r['margin_used_usdt'],100.);self.assertLessEqual(r['reserved_notional_usdt'],500.)
        self.assertEqual(r['admissions'],0);self.assertEqual(r['trades'],0)
        self.assertFalse(b.get('v1712_restore_cancelled'))

    def test_stale_lock_cancels_only_still_pending_order(self):
        b=self.book();a=pending(b);k=p.slot(a['symbol']);b[k+'_active']=a
        r=p.update(sc,b,{'updated_ts':T,'instruments':[item('LINK_USDT',101.),item('SOL_USDT',102.,fresh=False)]},{},allow_new=False)
        self.assertIsNone(b[k+'_active']);self.assertEqual(r['open_count'],1);self.assertEqual(r['free_slots'],0)
        self.assertEqual(b['v1712_restore_cancelled'][-1]['reason'],'ADMIN_PROFIT_LOCK_UNVERIFIED')
        self.assertEqual(r['trades'],0);self.assertEqual(r['realised_usdt'],0.)

    def test_stale_lock_does_not_erase_fill_in_elapsed_interval(self):
        b=self.book();a=pending(b);k=p.slot(a['symbol']);b[k+'_active']=a
        r=p.update(sc,b,{'updated_ts':T,'instruments':[item('LINK_USDT',101.,low=99.9),item('SOL_USDT',102.,fresh=False)]},{},allow_new=False)
        self.assertEqual(b[k+'_active']['phase'],'OPEN');self.assertEqual(r['open_count'],2)
        self.assertEqual(r['free_slots'],0);self.assertTrue(r['over_cap']);self.assertEqual(r['trades'],0)
        self.assertFalse(b.get('v1712_restore_cancelled'))

    def test_global_ranking_admits_other_asset_after_confirmed_lock(self):
        b=self.book();base,m,m15,h=fixture();base['funding_events']=[]
        raw=select(base,m,m15,h,'ST_M15_CONTROL');e=raw['entry'];raw.update(stop=e-1.5,tp=e+3.75,risk=1.5,rr=2.5,net_rr=2.3)
        k=p.slot(base['symbol']);b[k+'_history']=[hist(candidate(),i) for i in range(3)]
        with patch.object(st,'select',return_value=raw):
            r=p.update(sc,b,{'updated_ts':T,'instruments':[base,item('SOL_USDT',102.)]},{base['symbol']:base})
        self.assertEqual(r['open_count'],2,(r['v168'],r['reserved_usdt']))
        self.assertEqual(r['admissions'],1);self.assertEqual(r['protected_count'],1);self.assertEqual(r['unprotected_count'],1)
        self.assertIsNotNone(b[k+'_active']);self.assertEqual(r['free_slots'],0);self.assertFalse(r['over_cap'])

if __name__=='__main__':unittest.main()
