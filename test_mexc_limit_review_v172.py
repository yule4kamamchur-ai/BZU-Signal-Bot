"""Regression tests for restored pre-review LIMIT lifecycle (no network)."""
import json
import unittest
import mexc_multi_scanner as sc
import mexc_profit_v168 as profit
import mexc_profit_v167 as prev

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


class RollbackTests(unittest.TestCase):
    def step(self,a,i,now,book=None):
        k=profit.slot(a['symbol'])
        if book is None:book={'_v167_slots':[k],k+'_active':a}
        sc._advance_single_slot(k,'CRYPTO',{'instruments':[i]},book,now_ms=now,advance_only=True)
        return book,k

    def test_opposing_structure_does_not_cancel_long_or_short(self):
        for side in (1,-1):
            with self.subTest(side=side):
                a,i,now=fixture(side)
                b,k=self.step(a,i,now)
                self.assertEqual(b[k+'_active']['phase'],'PENDING_LIMIT')
                self.assertFalse(b.get(k+'_unfilled'))
                self.assertNotIn('limit_review',b[k+'_active'])
                self.assertEqual(b[k+'_active']['expires_ts'],T+45*M1)
                self.assertAlmostEqual(profit.reservations(b,now)[0],5.)
                self.assertEqual(b[k+'_daily']['trades'],0)
                self.step(a,i,now+2*M1,b)
                self.assertEqual(b[k+'_active']['phase'],'PENDING_LIMIT')
                self.assertFalse(b.get(k+'_unfilled'))

    def test_fill_on_original_entry(self):
        for side in (1,-1):
            with self.subTest(side=side):
                a,i,now=fixture(side)
                if side==1:i['candles_1m'][0].update(l=99.5)
                else:i['candles_1m'][0].update(h=120.5)
                b,k=self.step(a,i,now)
                self.assertEqual(b[k+'_active']['phase'],'OPEN')
                self.assertFalse(b.get(k+'_unfilled'))
                self.assertEqual(b[k+'_active']['entry'],100. if side==1 else 120.)

    def test_expiry_still_releases_risk(self):
        a,i,now=fixture();a['expires_ts']=T+M1
        b,k=self.step(a,i,now)
        self.assertIsNone(b[k+'_active'])
        self.assertEqual(b[k+'_unfilled'][0]['reason'],'LIMIT_EXPIRED')
        self.assertEqual(profit.reservations(b,now),(0,0,0))
        self.assertEqual(b[k+'_daily']['trades'],0)
        self.assertFalse(b.get(k+'_history'))
        json.dumps(b,allow_nan=False)

    def test_target_reached_without_fill_still_cancels(self):
        for side in (1,-1):
            with self.subTest(side=side):
                a,i,now=fixture(side)
                if side==1:i['candles_1m'][0].update(h=a['tp']+.1)
                else:i['candles_1m'][0].update(l=a['tp']-.1)
                b,k=self.step(a,i,now)
                self.assertIsNone(b[k+'_active'])
                self.assertEqual(b[k+'_unfilled'][0]['reason'],'LIMIT_MISSED_TARGET')
                self.assertEqual(b[k+'_daily']['trades'],0)

    def test_old_recovery_logic_preserved(self):
        a,i,now=fixture();c={**a,'signal_known_ts':now+M1,'signal_event_key':'new-event'}
        h={**a,'ts':now,'reason':'LIMIT_EXPIRED','quality':'OBSERVED_M1'}
        self.assertFalse(prev.recover_ok(c,[h],now+M1,[],sc.atr,110.))
        self.assertTrue(prev.recover_ok(c,[h],now+16*M1,[],sc.atr,110.))

    def test_no_review_module_calls(self):
        import ast
        from pathlib import Path
        for file in ('mexc_multi_scanner.py','mexc_profit_v168.py','mexc_profit_v167.py','mexc_profit_main_v1682.py'):
            src=Path(__file__).with_name(file).read_text()
            ast.parse(src)
            for text in ('pending_limit_review','mexc_limit_review_v172','LIMIT_THESIS_INVALIDATED','limit_review'):
                self.assertNotIn(text,src,file)


if __name__=='__main__':unittest.main()
