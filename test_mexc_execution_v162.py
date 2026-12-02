import copy,unittest
from mexc_execution_shadow_v162 import (M,ready,route_pairs,arm,advance_arm,finish,make_pair,pair_result,PooledEvidence,snapshot,observe)
from mexc_execution_research_v162 import potential,wave_summary,wave_stage
import mexc_multi_scanner as sc

T=1794096000000

def cand(route='MARKET',side=1,event='E',signal='S',entry=100):
    return {'status':'READY','valid':True,'family':'MOMENTUM','side':side,'signal_id':signal,'signal_event_key':event,'signal_known_ts':T,'trigger_tf':'M1','trigger_ts':T-M,'regime':'TRANSITION_UP','order_type':route,'entry':entry,'stop':entry-side,'tp':entry+2*side,'risk':1.,'tick':.1,'rank_score':.2,'limit_ttl_min':2,'entry_fee_rate':.0002,'exit_fee_rate':.0002,'entry_slip_rate':0 if route=='LIMIT' else .0001,'exit_slip_rate':.0001,'spread_cost_rate':0.}

def bar(t,o,h,l,c):return(t,o,h,l,c)

def complete_pair(t=T):
    p=make_pair('ROUTE','R',cand(),cand('LIMIT',entry=99.5),'SOL_USDT','SOL_USDT',t)
    for a in p['arms'].values():advance_arm(a,[bar(t,100,102.1,99.9,102)],t+M)
    return pair_result(p)

class Execution162(unittest.TestCase):
    def test_only_same_valid_thesis(self):
        a=cand();b=cand('LIMIT',entry=99.5)
        self.assertEqual(len(route_pairs([a,b])),1)
        for bad in ({**b,'signal_id':'X'},{**b,'signal_event_key':'X'},{**b,'status':'WATCH'},{**b,'rejection_codes':['CHASE_DISTANCE']},{**b,'research_variant':'TEST'},{**b,'family':'COUNTERTREND_WAVE'},{**b,'stop':101}):
            self.assertFalse(route_pairs([a,bad]))
    def test_tick_touch_is_not_fill_both_sides(self):
        for side in (1,-1):
            a=arm(cand('LIMIT',side),'SOL_USDT',T)
            b=bar(T,100.2 if side==1 else 99.8,100.3 if side==1 else 100.,100. if side==1 else 99.7,100.1 if side==1 else 99.9)
            self.assertIsNone(advance_arm(a,[b],T+M));self.assertFalse(a['filled'])
            b=bar(T+M,100.,100.2 if side==1 else 100.1,99.9 if side==1 else 99.8,100.)
            self.assertIsNone(advance_arm(a,[b],T+2*M));self.assertTrue(a['filled'])
    def test_unfilled_zero_cost_not_win(self):
        p=complete_pair();x=p['arms']['MARKET']['result'];y=p['arms']['LIMIT']['result']
        self.assertTrue(p['usable']);self.assertEqual(y['reason'],'UNFILLED_TARGET');self.assertFalse(y['filled']);self.assertEqual(y['net_r'],0);self.assertEqual(y['cost_r'],0);self.assertGreater(x['net_r'],0)
    def test_intrabar_ambiguity_and_gap(self):
        a=arm(cand(),'X',T);r=advance_arm(a,[bar(T,100,103,98,100)],T+M);self.assertIsNone(r['net_r']);self.assertEqual(r['quality'],'AMBIGUOUS_OHLC')
        a=arm(cand(),'X',T);r=advance_arm(a,[bar(T+M,100,101,99.5,100)],T+2*M);self.assertEqual(r['quality'],'DATA_GAP')
        a=arm(cand(),'X',T+500);r=advance_arm(a,[bar(T,100,103,99.5,102)],T+M);self.assertEqual(r['quality'],'AMBIGUOUS_PARTIAL')
    def test_no_future_or_same_time_label(self):
        p=complete_pair();e=PooledEvidence([p]);e.advance(p['resolved_ts']);self.assertEqual(e.estimate()['pairs'],0);self.assertIsNone(e.estimate()['preferred']);e.advance(p['resolved_ts']+1);self.assertEqual(e.estimate()['effective_n'],.5);self.assertIsNone(e.estimate()['preferred']);self.assertLess(e.estimate()['paired_delta_r_shrunk'],0)
        with self.assertRaises(ValueError):e.advance(T)
    def test_live_logger_immutable_and_slot_alternative(self):
        m=cand();l=cand('LIMIT',entry=99.5);alt=cand(event='E2',signal='S2')
        items=[{'symbol':'SOL_USDT','cluster':'CRYPTO','analysis_fresh':True,'quote_valid':True,'candidate_diagnostics':[m,l],'candles_1m':[]},{'symbol':'LTC_USDT','cluster':'CRYPTO','analysis_fresh':True,'quote_valid':True,'candidate_diagnostics':[alt],'candles_1m':[]}]
        original=copy.deepcopy(items);book={};new=[{**m,'symbol':'SOL_USDT','placed_ts':T,'sizing':{'portfolio_reserved_risk_usd':1}}]
        r=observe(book,snapshot(items),items,new,T);self.assertEqual(items,original);self.assertEqual(r['pending'],2);self.assertEqual(book['pending']['ROUTE:E']['selected_route'],'MARKET');self.assertEqual(book['pending']['SLOT:E']['arms']['ALTERNATIVE']['symbol'],'LTC_USDT')
        observe(book,snapshot(items),items,[],T);self.assertEqual(len(book['pending']),2)
        for it in items:it['candles_1m']=[{'t':T//1000,'o':100,'h':103,'l':99.9,'c':102}]
        r=observe(book,[],items,[],T+M);self.assertEqual(r['resolved_total'],2);self.assertEqual(r['usable_pairs'],2)
    def test_stale_live_quotes_not_logged(self):
        r={'symbol':'SOL_USDT','cluster':'CRYPTO','analysis_fresh':True,'quote_valid':True,'quote_ts':T,'candidate_diagnostics':[cand()]}
        self.assertEqual(len(snapshot([r],T+M)),1);self.assertEqual(snapshot([r],T+M+1),[])
        self.assertEqual(snapshot([{**r,'quote_ts':T+1}],T),[])
    def test_potential_monotonic_and_stop_first(self):
        c=cand();r=potential(c,[bar(T,100,102.2,99.5,101),bar(T+M,101,101.5,98,99)],T,T+2*M);self.assertEqual(r['hits'],[True,True,True,False]);self.assertEqual(potential(c,[bar(T,100,102,98,100)],T,T+M)['quality'],'AMBIGUOUS_OHLC');self.assertEqual(potential(c,[bar(T,100,100.1,99.9,100)],T,T+M)['quality'],'CENSORED_END')
    def test_pilot_pooling_no_future_and_nesting(self):
        rows=[{'stage':'FRESH','decision_ts':T,'resolved_ts':T+M,'quality':'OBSERVED_M1','hits':[True,True,False,False],'event':'1'}, {'stage':'FRESH','decision_ts':T+M,'resolved_ts':T+2*M,'quality':'OBSERVED_M1','hits':[False]*4,'event':'2'},{'stage':'FRESH','decision_ts':T+2*M,'resolved_ts':T+3*M,'quality':'OBSERVED_M1','hits':[True]*4,'event':'3'}]
        r=wave_summary(rows,T+M)['holdout']['prediction_rows'];self.assertEqual(r[0]['n_global'],0);self.assertEqual(r[1]['n_global'],1);self.assertEqual(r[1]['stage_probs'],sorted(r[1]['stage_probs'],reverse=True))
    def test_wave_stage_no_future_bar(self):
        bars=[sc.Bar(T+i*M,100+i*.1,100.2+i*.1,99.9+i*.1,100.1+i*.1,1) for i in range(24)];now=T+24*M;c={**cand(),'trigger_ts':bars[-1].ts,'signal_known_ts':now,'reference':102.3}
        self.assertEqual(wave_stage(c,bars,[],now,102.4),wave_stage(c,bars+[sc.Bar(now,100,1000,1,200,10)],[],now,102.4))

if __name__=='__main__':unittest.main()
