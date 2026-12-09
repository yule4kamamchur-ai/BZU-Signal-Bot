"""Deterministic regressions, not trading profitability backtests."""
import copy, json, os, unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_pending_priority as pp
import mexc_asset_dna_v171 as dna
from test_mexc_profit_lock_release import pending, item, active_open, PREV
from test_mexc_profit_v168 import candidate, hist, fixture, select, T
from test_mexc_asset_dna_v171 import series, displaced_candidate, NOW
import mexc_supertrend_v166 as st


def dep(side=1):
    t=T-T%pp.M5; placed=t-3*pp.M5+pp.M1
    a=dict(symbol='APT_USDT',alpha_profile=p.PROFILE,phase='PENDING_LIMIT',opened_ts=None,placed_ts=placed,processed_until_ts=t,expires_ts=t+pp.M5,quality='PARTIAL_ENTRY_BAR',side=side,entry=100.,risk=2.,tick=.01)
    pre=[dict(t=(t-i*pp.M5)//1000,o=100.9,h=101.1,l=100.7,c=100.9) for i in range(17,2,-1)]
    post=[dict(t=(t-i*pp.M5)//1000,o=101.8,h=102.0,l=101.7,c=101.9) for i in (2,1)]
    bars=pre+post
    if side==-1:bars=[{**b,'o':200-b['o'],'h':200-b['l'],'l':200-b['h'],'c':200-b['c']} for b in bars]
    q=100+side*1.9
    return a,dict(analysis_fresh=True,quote_valid=True,quote_ts=t,bid=q-.01,ask=q+.01,candles_5m=bars),t


def real_pending(symbol='SOL_USDT',book=None):
    a=pending(book or {});a.update(symbol=symbol,alpha_profile=p.PROFILE,signal_id='old-limit',signal_event_key='old-event',trade_id='old-limit')
    spec=next(x for x in sc.INSTRUMENTS if x['symbol']==symbol);a.update(cluster=spec['cluster'],label=spec['label'],cluster_ua=spec['cluster_ua'])
    return a


def market_fixture():
    base,m,m15,h=fixture();base['funding_events']=[]
    raw=select(base,m,m15,h,'ST_M15_CONTROL');e=raw['entry'];raw.update(stop=e-1.5,tp=e+3.75,risk=1.5,rr=2.5,net_rr=2.3)
    return base,raw


class PendingPriority(unittest.TestCase):
    def test_departure_both_sides_and_normal_pullback(self):
        for side in (1,-1):
            a,r,t=dep(side);self.assertEqual(pp.departure(a,r,t)['reason'],pp.STALE)
            near=100+side*.15;self.assertIsNone(pp.departure(a,{**r,'bid':near-.01,'ask':near+.01},t))
            self.assertIsNone(pp.departure(a,{**r,'candles_5m':r['candles_5m'][:-1]},t))
            wick=copy.deepcopy(r);wick['candles_5m'][-1]['l' if side==1 else 'h']=100.0
            self.assertIsNone(pp.departure(a,wick,t))
            self.assertIsNone(pp.departure(a,{**r,'candles_5m':r['candles_5m'][:10]+r['candles_5m'][11:-1]},t))

    def test_unknown_data_and_fill_own_the_reservation(self):
        a,r,t=dep()
        for change in ({'phase':'OPEN','opened_ts':t-60000},{'data_gap':True},{'quality':'DATA_GAP'},{'processed_until_ts':t-60000},{'expires_ts':t},{'opened_ts':t-60000}):
            self.assertFalse(pp.safe_pending({**a,**change},r,t),change)
        for change in ({'quote_valid':False},{'analysis_fresh':False},{'quote_ts':t-61000},{'quote_ts':t+1},{'ask':100.,'bid':99.99}):
            self.assertFalse(pp.safe_pending(a,{**r,**change},t),change)
        # A quote immediately before a minute boundary is still valid at the next scan.
        self.assertTrue(pp.safe_pending(a,{**r,'quote_ts':t+59999},t+60001))

    def test_uploaded_apt_snapshot(self):
        s=Path('multi_scanner_state.json');m=Path('multi_scanner_memory.json')
        if not s.exists() or not m.exists():self.skipTest('No recorded snapshot')
        stt=json.loads(s.read_text());book=json.loads(m.read_text())['parallel_v164']['books'][p.PROFILE]
        if stt['updated_ts']!=1796845262395:self.skipTest('Snapshot is not the original APT case')
        a=next(a for a in p.positions(book) if a['symbol']=='APT_USDT');r=next(x for x in stt['instruments'] if x['symbol']=='APT_USDT')
        x=pp.departure(a,r,stt['updated_ts']);self.assertEqual(x['reason'],pp.STALE);self.assertAlmostEqual(x['distance_r'],.7143,places=4)

    def test_market_variant_has_h1_and_real_price_no_limit_conversion(self):
        for side in (1,-1):
            c=displaced_candidate(side);c['entry']=c['ask' if side==1 else 'bid']
            x=dna.market_variant(c,series(side),NOW);self.assertIsNotNone(x)
            self.assertEqual(x['order_type'],'MARKET');self.assertEqual(x['entry'],c['entry']);self.assertEqual(x['v171_entry']['kind'],'MARKET_H1_CONFIRMED')
            self.assertTrue(dna.H1_STOP_MIN<=x['risk']/x['entry']<=dna.H1_STOP_MAX)
            self.assertIsNone(dna.market_variant({**c,'order_type':'LIMIT'},series(side),NOW))
            self.assertIsNone(dna.market_variant({**c,'entry':c['entry']+side*.5},series(side),NOW))
            self.assertIsNone(dna.market_variant(c,([],series(side)[1],[],[],[]),NOW))
            self.assertIsNone(dna.market_variant({**c,'status':'WATCH'},series(side),NOW))
            self.assertIsNone(dna.market_variant({**c,'rejection_codes':['CHASE_DISTANCE']},series(side),NOW))

    def run_cycle(self,*,price=101.,low=None,fresh=True,eligible=True,same=False,locked=False):
        b,raw=market_fixture();sym=b['symbol'] if same else 'SOL_USDT';book={'_v168_asof':PREV,'last_run_ts':PREV}
        if locked:
            a0=active_open();a0['symbol']='NEAR_USDT';book[p.slot(a0['symbol'])+'_active']=a0
        a=real_pending(sym,book);k=p.slot(sym);book[k+'_active']=a
        book['consumed_signals']={'old-limit':PREV,'old-event':PREV};book[p.slot(b['symbol'])+'_history']=[hist(candidate(),i) for i in range(3)] if eligible else []
        if same:
            b.update(candles_1m=item(sym,price,low=low)['candles_1m']);b.update(bid=price-.01,ask=price+.01,price=price)
            # Keep a true prepared MARKET with an independent fresh event at the executable quote.
            raw.update(entry=price+.01,stop=price+.01-1.5,tp=price+.01+3.75,risk=1.5)
        else:
            r=item(sym,price,low=low,fresh=fresh);r['analysis_fresh']=fresh
        instruments=[b] if same else [b,r]
        if locked:instruments.append(item('NEAR_USDT',102.))
        with patch.dict(os.environ,{'BZU_V171_ASSET_DNA':'false','BZU_V170_CONFLUENCE':'false','BZU_V168_STRUCTURAL_PILOT':'false'}),patch.object(st,'select',side_effect=lambda *args,**kwargs:raw if args[1]['symbol']==b['symbol'] else {'status':'WATCH'}):
            result=p.update(sc,book,{'updated_ts':T,'instruments':instruments},{b['symbol']:b})
        return book,k,result

    def test_real_scanner_replaces_other_asset_with_market(self):
        book,k,r=self.run_cycle();self.assertIsNone(book[k+'_active']);self.assertEqual(r['admissions'],1,r['v168'])
        a=p.positions(book)[0];self.assertEqual((a['symbol'],a['phase'],a['order_type']),('LINK_USDT','OPEN','MARKET'))
        self.assertEqual(book[k+'_unfilled'][-1]['reason'],pp.MARKET);self.assertEqual(book[k+'_unfilled'][-1]['quality'],'ADMIN_CANCEL');self.assertEqual(r['trades'],3) # seeded old history only
        self.assertEqual(book['consumed_signals']['old-event'],PREV);self.assertLessEqual(r['reserved_usdt'],5.);self.assertFalse(r['over_cap'])

    def test_same_asset_new_market_does_not_duplicate_order(self):
        book,k,r=self.run_cycle(same=True)
        self.assertEqual(r['admissions'],1);self.assertEqual(len(p.positions(book)),1)
        self.assertEqual(book[k+'_active']['phase'],'OPEN');self.assertEqual(book[k+'_unfilled'][-1]['reason'],pp.MARKET)
        self.assertNotEqual(book[k+'_active']['signal_event_key'],'old-event');self.assertLessEqual(r['reserved_usdt'],5.)

    def test_enabled_asset_dna_preserves_real_market_in_global_selection(self):
        from test_mexc_profit_v168 import pack
        base,raw=market_fixture();sym='SOL_USDT';book={'_v168_asof':PREV,'last_run_ts':PREV}
        a=real_pending(sym,book);a.update(v171_runner=True,alpha_exit_policy=dna.POLICY);k=p.slot(sym);book[k+'_active']=a
        book['consumed_signals']={'old-limit':PREV,'old-event':PREV}
        row=item(sym,101.);row['analysis_fresh']=True
        ss=series();base['candles_5m']=pack(ss[1]);base['_trend_h1']=pack(ss[3]);e=raw['entry']
        raw.update(tp=e+6.,rr=4.,net_rr=3.8)
        with patch.dict(os.environ,{'BZU_V171_ASSET_DNA':'true','BZU_V170_CONFLUENCE':'false','BZU_V168_STRUCTURAL_PILOT':'false'}),patch.object(st,'select',side_effect=lambda *args,**kwargs:raw if args[1]['symbol']==base['symbol'] else {'status':'WATCH'}):
            r=p.update(sc,book,{'updated_ts':T,'instruments':[base,row]},{base['symbol']:base})
        self.assertEqual(r['admissions'],1,r['v168']);self.assertIsNone(book[k+'_active'])
        x=p.positions(book)[0];self.assertEqual(x['v171_entry']['kind'],'MARKET_H1_CONFIRMED')
        self.assertEqual(x['order_type'],'MARKET');self.assertGreaterEqual(x['sizing']['v168_net_tp_usd'],8.)
        self.assertLessEqual(r['reserved_usdt'],5.);self.assertEqual(r['unprotected_count'],1)
        self.assertEqual(book[k+'_unfilled'][-1]['reason'],pp.MARKET)

    def test_rejected_market_keeps_pending(self):
        book,k,r=self.run_cycle(eligible=False);self.assertEqual(book[k+'_active']['phase'],'PENDING_LIMIT');self.assertFalse(book.get(k+'_unfilled'));self.assertEqual(r['admissions'],0)

    def test_chronological_fill_not_erased_for_market(self):
        book,k,r=self.run_cycle(low=99.9);self.assertEqual(book[k+'_active']['phase'],'OPEN');self.assertEqual(r['admissions'],0);self.assertFalse(book.get(k+'_unfilled'))

    def test_stale_pending_blocks_safe_switch(self):
        book,k,r=self.run_cycle(fresh=False);self.assertEqual(book[k+'_active']['phase'],'PENDING_LIMIT');self.assertEqual(r['admissions'],0)

    def test_transaction_rolls_back_if_market_consumed(self):
        b,raw=market_fixture();book={'_v168_asof':T,'_v167_slots':[p.slot('SOL_USDT'),p.slot(b['symbol'])]};a=real_pending('SOL_USDT');book[p.slot(a['symbol'])+'_active']=a
        c={**b,**raw,'v168':True,'v167_route':p.ROUTES[0]};book['consumed_signals']={c['signal_id']:T-60000};before=copy.deepcopy(book)
        self.assertIsNone(p.admit_market_replacement(sc,book,a,c,T,p.budget(book)));self.assertEqual(book,before)

    def test_protected_open_stays_and_margin_remains_reserved(self):
        book,k,r=self.run_cycle(locked=True);self.assertEqual(r['protected_count'],1);self.assertEqual(r['unprotected_count'],1);self.assertEqual(r['open_count'],2);self.assertEqual(r['admissions'],1);self.assertLessEqual(r['reserved_usdt'],5.);self.assertLessEqual(r['margin_used_usdt'],100.);self.assertFalse(r['over_cap'])

if __name__=='__main__':unittest.main()
