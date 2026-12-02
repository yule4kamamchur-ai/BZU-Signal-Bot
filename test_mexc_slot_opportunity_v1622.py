import unittest,copy
from unittest.mock import patch
import mexc_multi_scanner as sc
from mexc_slot_opportunity_v1622 import snapshot,record_admission,advance_book,summary,raw_rank
from mexc_tail_research_v1622 import exit_challenger,slot_order
from test_mexc_execution_v162 import cand,T,M
from test_mexc_opportunity_v154 import bar

BUDGET={'risk_usd':3.,'notional_usd':500.,'deposit_usdt':100.}
def route(symbol,event,tf='M1',rank=.1,**extra):
    return {**cand(event=event,signal=event),'symbol':symbol,'cluster':'CRYPTO','trigger_tf':tf,'rank_score':rank,'raw_rank_score':rank+.01,'score':90,'net_rr':1.9,'rr':2.,'rvol':2.,'price':100.,'sizing':{'position_usdt':100.},'alpha_execution':True,'alpha_limit_strict':True,'alpha_profile':'EXECUTION','contract_spec':{'contractSize':.1,'volUnit':1,'minVol':1},'quote_ts':T,**extra}
def row(c,others=()):
    return {**c,'analysis_fresh':True,'quote_valid':True,'candidate_diagnostics':[c,*others],'candles_1m':[]}
def log(book,pre,pick,memory=None):
    record_admission(book,pre,pick,memory if memory is not None else {},BUDGET,'CRYPTO',T,cap_size=sc._cap_sizing,reserved=sc._reserved,slot_group=sc._slot_group)
class SlotTests(unittest.TestCase):
    def test_capture_all_feasible_routes_no_mutation(self):
        a=route('SOL_USDT','A');b=route('LINK_USDT','B','M5',.09);c=route('LINK_USDT','C',rank=.05);d=route('LTC_USDT','D',sizing={'position_usdt':.1});e=route('APT_USDT','E',signal_known_ts=T-9999999)
        items=[row(a),row(b,[c]),row(d),row(e)];orig=copy.deepcopy(items);pre=snapshot(items,T)
        pick=copy.deepcopy(a);pick['sizing']=sc._cap_sizing(pick,{},BUDGET);mem={};book={};log(book,pre,pick,mem)
        self.assertEqual(items,orig);self.assertEqual(mem,{});self.assertEqual(len(book['pending']),2);self.assertEqual(book['decisions'][0]['excluded_budget'],1);self.assertEqual(book['decisions'][0]['free_risk_usdt'],3.)
        pairs=list(book['pending'].values());self.assertTrue(all(p['is_cross_asset'] for p in pairs));self.assertEqual(sum(p['alt_offered_to_slot'] for p in pairs),1);self.assertEqual(pairs[0]['chosen_tf'],'M1');self.assertEqual(pairs[0]['alt_tf'],'M5');self.assertEqual(pairs[0]['arms']['ALTERNATIVE']['post_meta_rank_score'],.09);self.assertAlmostEqual(pairs[0]['arms']['ALTERNATIVE']['raw_rank_score'],.10)
        log(book,pre,pick,mem);self.assertEqual(len(book['pending']),2)
        for it in items:it['candles_1m']=[bar(T,100,102.1,99.8,102.)]
        advance_book(book,items,T+M);s=summary(book);self.assertEqual(s['retained_usable'],2);self.assertEqual(s['retained_usable_decisions'],1);self.assertEqual(s['retained_cross_asset_decisions'],1)
        self.assertIn('delta_usdt_at_own_size',book['resolved'][0])
    def test_consumed_or_stale_and_missing_metadata(self):
        a=route('SOL_USDT','A');b=route('LINK_USDT','B');c=route('LTC_USDT','C',contract_spec=None);d=route('ORDI_USDT','D',quote_ts=T-M-1)
        pre=snapshot([row(a),row(b),row(c),row(d)],T);pick=copy.deepcopy(a);pick['sizing']=sc._cap_sizing(pick,{},BUDGET);book={};log(book,pre,pick,{'consumed_signals':{'B':T-1}});self.assertEqual(len(book['pending']),0);self.assertEqual(book['decisions'][0]['excluded_budget'],1)
    def test_prior_rank_and_cross_bonus_no_mutation(self):
        a=route('SOL_USDT','A','M1',.10);b=route('LINK_USDT','B','M5',.08,raw_rank_score=.2);before=copy.deepcopy([a,b]);self.assertEqual(slot_order([a,b],'CRYPTO','CROSS_M5_BONUS')[0]['symbol'],'LINK_USDT');self.assertEqual(slot_order([a,b],'CRYPTO','CROSS_PRIOR_RANK')[0]['symbol'],'LINK_USDT');self.assertEqual(slot_order([a,b],'METAL','CROSS_M5_BONUS')[0]['symbol'],'SOL_USDT');self.assertEqual([a,b],before)
        b['symbol']=a['symbol'];self.assertEqual(slot_order([a,b],'CRYPTO','CROSS_M5_BONUS')[0]['signal_id'],'A')
    def test_tp_side_stop_unchanged_and_no_limit_change(self):
        with patch('mexc_tail_research_v1622.wave_stage',return_value='EXTENDED'):
            for side in (1,-1):
                a={**route('SOL_USDT','A'), 'side':side,'stop':100-side,'tp':100+2*side};b=copy.deepcopy(a);self.assertTrue(exit_challenger(a,'EXTENDED_TP3_LATE_TRAIL',[],[],T));self.assertAlmostEqual(a['tp'],100+3*side);self.assertEqual(a['stop'],b['stop']);self.assertEqual(a['rank_score'],b['rank_score']);self.assertEqual(a['trail_start_r'],2.)
                b['order_type']='LIMIT';orig=copy.deepcopy(b);self.assertFalse(exit_challenger(b,'EXTENDED_TP3',[],[],T));self.assertEqual(b,orig)
        with patch('mexc_tail_research_v1622.wave_stage',return_value='FRESH'):
            a=route('SOL_USDT','A');self.assertFalse(exit_challenger(a,'EXTENDED_TP3',[],[],T))
    def test_callback_isolated_actual_slot(self):
        from test_mexc_direction_v153 import fixture
        with patch.dict('os.environ',{'BZU_ALLOW_M1_ENTRY':'false'}):
            a=sc.analyze_instrument(**fixture(1,'LINK_USDT'))
        x={'instruments':[a],'defaults':{'deposit_usdt':100,'risk_pct':3,'max_leverage':5}};y=copy.deepcopy(x);m1={};m2={};seen=[]
        sc.update_dual_paper_slots(x,m1,now_ms=a['quote_ts']);sc.update_dual_paper_slots(y,m2,now_ms=a['quote_ts'],admission_observer=lambda pick,mem,budget,group,now,split:seen.append((sc._reserved(mem),group)))
        self.assertEqual(m1,m2);self.assertEqual(x,y);self.assertEqual(seen,[((0.,0.),'CRYPTO')])
    def test_raw_rank_exact_prior_from_live(self):
        from test_mexc_direction_v153 import fixture
        with patch.dict('os.environ',{'BZU_ALLOW_M1_ENTRY':'false'}):
            a=sc.analyze_instrument(**fixture(1,'LINK_USDT'));b=sc.analyze_instrument(**fixture(1,'LINK_USDT'),research_candidates=True)
        for c in a['candidate_diagnostics']:
            if c['status']=='READY':
                d=next(x for x in b['_alpha_candidates'] if x['signal_id']==c['signal_id'] and x['order_type']==c['order_type'] and x['entry']==c['entry']);self.assertAlmostEqual(raw_rank(c,a),d['rank_score'])
if __name__=='__main__':unittest.main()
