"""Pending thesis tests with synthetic candles (no exchange/network access)."""
import copy
import json
import unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as profit
import mexc_profit_v167 as prev
from mexc_limit_review_v172 import evaluate, review, REASON, QUALITY

T=1800000000000  # UTC-aligned M5 boundary
M5=300000
M1=60000


def pack(t,o,c,side=1):
    h=max(o,c)+.12;l=min(o,c)-.12
    if side==-1:o,h,l,c=220-o,220-l,220-h,220-c
    return dict(t=t//1000,o=o,h=h,l=l,c=c,v=100)


def fixture(side=1, moves=(109.2,108.4,107.2), *, minutes=None):
    before=[pack(T-i*M5,110.,110.,side) for i in range(16,0,-1)]
    last=110.;after=[];one=[]
    for n,c in enumerate(moves):
        after.append(pack(T+n*M5,last,c,side))
        for j in range(5):
            one.append(pack(T+n*M5+j*M1,last+(c-last)*j/5,last+(c-last)*(j+1)/5,side))
        last=c
    now=T+len(moves)*M5
    q=last if side==1 else 220-last
    a=dict(phase='PENDING_LIMIT',alpha_profile=profit.PROFILE,symbol='SOL_USDT',side=side,
        entry=100. if side==1 else 120.,stop=98. if side==1 else 122.,tp=125. if side==1 else 95.,risk=2.,tick=.01,
        placed_ts=T,opened_ts=None,opened_kyiv=None,processed_until_ts=T,expires_ts=T+45*60000,stop_effective_ts=T,
        quality='OBSERVED_M1',alpha_limit_strict=True,order_type='LIMIT',family='BREAKOUT_RETEST',signal_id='old',
        signal_event_key='old-event',model_schema=profit.SCHEMAS[0],v167_route=profit.ROUTES[0],
        alpha_exit_policy='V168_STRUCTURAL',sizing={'risk_usd':4.5,'position_usdt':220.,'v168_leverage':2.2,'portfolio_reserved_risk_usd':5.,'v168_funding_reserve_rate':.0006},
        peak_r=0.,side_ua='LONG' if side==1 else 'SHORT',label='Solana',cluster='CRYPTO',cluster_ua='Крипта',setup='SMC_FVG',setup_ua='FVG',rr=12.5,score=90,current_price=q)
    i=dict(symbol=a['symbol'],candles_5m=before+after,candles_1m=one,bid=q-.005,ask=q+.005,price=q,quote_ts=now,quote_valid=True,analysis_fresh=True,tick=.01)
    return a,i,now


class ReviewTests(unittest.TestCase):
    def test_mirrored_long_short_confirmed_break(self):
        for side in (1,-1):
            with self.subTest(side=side):
                a,i,now=fixture(side)
                r=evaluate(a,i,now)
                self.assertEqual(r['status'],'CANCEL');self.assertEqual(r['evidence'],'M5_PERSISTENT_BREAK')
                self.assertEqual(review(a,i,now),dict(reason=REASON,exit=a['entry'],closed_ts=now,quality=QUALITY))
    def test_fast_m5_break_with_m1_followthrough(self):
        for side in (1,-1):
            a,i,now=fixture(side,moves=(109.9,108.8))
            self.assertEqual(evaluate(a,i,now)['evidence'],'M5_BREAK_M1_FOLLOWTHROUGH')
            i['candles_1m']=[]
            self.assertEqual(evaluate(a,i,now)['status'],'WATCH_OPPOSING_MOVE')
    def test_normal_retest_and_single_spike_do_not_cancel(self):
        for moves in ((109.98,109.93,110.01),(109.3,110.,109.96)):
            a,i,now=fixture(moves=moves)
            self.assertNotEqual(evaluate(a,i,now)['status'],'CANCEL')
    def test_recovered_quote_prevents_cancel(self):
        a,i,now=fixture();i.update(bid=110.,ask=110.01)
        self.assertEqual(evaluate(a,i,now)['status'],'KEEP')
    def test_future_bars_and_stale_quote(self):
        a,i,now=fixture();i['quote_ts']=T+M5
        self.assertEqual(evaluate(a,i,now)['status'],'DATA_UNAVAILABLE')
        i['quote_ts']=T+M5;self.assertNotEqual(evaluate(a,i,T+M5)['status'],'CANCEL')
    def test_missing_bar_and_bad_input(self):
        a,i,now=fixture();i['candles_5m'].pop(-2)
        self.assertEqual(evaluate(a,i,now)['status'],'DATA_UNAVAILABLE')
        i['ask']=float('nan');self.assertEqual(evaluate(a,i,now)['status'],'DATA_UNAVAILABLE')
    def test_straddling_bar_not_new_evidence(self):
        a,i,now=fixture(moves=(109.6,));a['placed_ts']=T+1000
        self.assertEqual(evaluate(a,i,now)['status'],'WAIT_STRUCTURE')
    def test_not_relabel_possible_fill(self):
        a,i,now=fixture();i['candles_5m'][-2]['l']=99.8
        self.assertEqual(evaluate(a,i,now)['status'],'FILL_IN_RANGE')
    def test_open_and_research_positions_unchanged(self):
        a,i,now=fixture();a['phase']='OPEN';before=copy.deepcopy(a)
        self.assertIsNone(review(a,i,now));self.assertEqual(a,before)
        a['phase']='PENDING_LIMIT';a['alpha_profile']='OTHER';before=copy.deepcopy(a)
        self.assertIsNone(review(a,i,now));self.assertEqual(a,before)
    def test_expiry_unchanged_and_keep_replaces_diagnostic(self):
        a,i,now=fixture(moves=(110.01,109.97,110.02));before=(a['entry'],a['stop'],a['tp'],a['expires_ts'])
        for _ in range(100):self.assertIsNone(review(a,i,now))
        self.assertEqual((a['entry'],a['stop'],a['tp'],a['expires_ts']),before)
        self.assertEqual(set(a['limit_review']),{'status','asof_ts'})
    def test_real_slot_cancellation_releases_reservation_not_trade(self):
        a,i,now=fixture();k=profit.slot(a['symbol']);book={'_v167_slots':[k],k+'_active':a}
        sc._advance_single_slot(k,'CRYPTO',{'instruments':[i]},book,now_ms=now,advance_only=True,pending_limit_review=True)
        self.assertIsNone(book[k+'_active']);self.assertFalse(book.get(k+'_history'));self.assertEqual(book[k+'_daily']['trades'],0)
        self.assertEqual(book[k+'_unfilled'][0]['reason'],REASON);self.assertEqual(book[k+'_unfilled'][0]['quality'],QUALITY)
        self.assertEqual(profit.reservations(book,now),(0,0,0));json.dumps(book,allow_nan=False)
        sc._advance_single_slot(k,'CRYPTO',{'instruments':[i]},book,now_ms=now+M1,advance_only=True,pending_limit_review=True)
        self.assertEqual(len(book[k+'_unfilled']),1)
    def test_fill_before_review_keeps_open_trade(self):
        a,i,now=fixture();i['candles_1m'][0].update(l=99.5);k=profit.slot(a['symbol']);book={'_v167_slots':[k],k+'_active':a}
        sc._advance_single_slot(k,'CRYPTO',{'instruments':[i]},book,now_ms=now,advance_only=True,pending_limit_review=True)
        self.assertEqual(book[k+'_active']['phase'],'OPEN');self.assertFalse(book.get(k+'_unfilled'));self.assertNotIn('limit_review',book[k+'_active'])
    def test_expired_order_existing_reason_wins(self):
        a,i,now=fixture();a['expires_ts']=T+M1;k=profit.slot(a['symbol']);book={'_v167_slots':[k],k+'_active':a}
        sc._advance_single_slot(k,'CRYPTO',{'instruments':[i]},book,now_ms=now,advance_only=True,pending_limit_review=True)
        self.assertEqual(book[k+'_unfilled'][0]['reason'],'LIMIT_EXPIRED')
    def test_cancellation_not_fill_model_label_and_fresh_episode_allowed(self):
        a,i,now=fixture();c={**a,'signal_known_ts':now+M1,'signal_event_key':'new-event'}
        h={**a,'ts':now,'reason':REASON,'quality':QUALITY}
        self.assertTrue(prev.recover_ok(c,[h],now+M1,[],sc.atr,110.))
        self.assertFalse(prev.recover_ok({**c,'signal_known_ts':now},[h],now+M1,[],sc.atr,110.))
        self.assertFalse(prev.recover_ok({**c,'signal_event_key':'old-event'},[h],now+M1,[],sc.atr,110.))
        est=prev.estimate(c,[],[h],now+M1)
        self.assertEqual(est['miss_weight'],0.);self.assertEqual(est['p_fill'],.5)
    def test_quality_admission_cannot_recycle_cancelled_same_side(self):
        a,i,now=fixture();k=profit.slot(a['symbol']);h={**a,'ts':now,'reason':REASON,'quality':QUALITY};b={'_v167_slots':[k],k+'_unfilled':[h]}
        c={**a,'signal_known_ts':now-M1,'rr':2.,'v167_expected':{},'rank_score':1}
        d={a['symbol']:dict(rejections=[],target_options=[],entry_routes={a['v167_route']:'ELIGIBLE'})}
        with patch.object(profit.decision,'rank',return_value=(1,1)),patch.object(sc,'_advance_single_slot') as admit:
            self.assertEqual(profit.admit_ranked(sc,b,[c],d,now),set());admit.assert_not_called()
        self.assertIn(REASON,d[a['symbol']]['rejections'])


if __name__=='__main__':unittest.main()
