import copy,json,unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
from mexc_adaptive_alpha_v163 import choose,momentum_evidence,protect_m1,PROFILES
from mexc_alpha_selection_v161 import select
from mexc_lifecycle import advance
from mexc_ledger_compact_v163 import compact,DIAGNOSTIC_TTL_MS
from mexc_opportunity import research_summary
from test_mexc_direction_v153 import fixture
from test_mexc_opportunity_v154 import T,active,item,bar,candidate

class AdaptiveAlphaTests(unittest.TestCase):
    def selection_fixture(self):
        args=fixture(1,'LINK_USDT');base=sc.analyze_instrument(**args,research_candidates=True);cs=base.pop('_alpha_candidates');c=next(x for x in cs if x['status']=='READY')
        kw=dict(m1=args['bars_1m'],m5=args['bars_5m'],atr_fn=sc.atr,contract={'contractSize':.1,'volUnit':1,'minVol':1},available_risk=3.)
        return base,c,args['now_ms'],kw
    def test_control_is_exact(self):
        base,c,now,kw=self.selection_fixture()
        self.assertEqual(choose(base,[c],[],{},now,'CONTROL',**kw),select(base,[c],[],{},now,'EXECUTION',**kw))
    def test_retest_only_research_marker_removed(self):
        base,c,now,kw=self.selection_fixture();c={**c,'family':'BREAKOUT_RETEST','research_variant':'RETEST_12','rejection_codes':['RESEARCH_ONLY'],'status':'WATCH'}
        before=copy.deepcopy(c);a=choose(base,[c],[],{},now,'ADAPTIVE_RETEST',**kw)
        self.assertEqual(a['status'],'READY');self.assertEqual(a['experiment_variant'],'RETEST_12');self.assertEqual(c,before)
        b=choose(base,[{**c,'rejection_codes':['RESEARCH_ONLY','GEOMETRY_OR_EXECUTION']}],[],{},now,'ADAPTIVE_RETEST',**kw)
        self.assertEqual(b['status'],'WATCH');self.assertIn('GEOMETRY_OR_EXECUTION',b['rejection_codes'])
    def test_retest_respects_consumption_and_original_directions(self):
        base,c,now,kw=self.selection_fixture();c={**c,'family':'BREAKOUT_RETEST','research_variant':'MEMORY_RETEST','rejection_codes':['RESEARCH_ONLY']}
        r=choose(base,[c],[],{c['signal_event_key']:now},now,'ADAPTIVE_RETEST',**kw)
        self.assertEqual(r['status'],'WATCH');self.assertIn('SIGNAL_CONSUMED',r['rejection_codes'])
    def test_early_momentum_mirror_no_future(self):
        now=T+12*60000
        rows=[sc.Bar(T+i*60000,100+i*.03,100.1+i*.03,99.95+i*.03,100.06+i*.03,100) for i in range(12)]
        c={**candidate(),'trigger_tf':'M1','trigger_ts':rows[-1].ts,'signal_known_ts':now,'reference':100.39,'retest_level':100.30,'impulse_phase':'FRESH_EXPANSION'}
        for side in (1,-1):
            rr=rows if side==1 else [sc.Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close,b.volume) for b in rows]
            cc=c if side==1 else {**c,'side':-1,'reference':200-c['reference'],'retest_level':200-c['retest_level']};price=100+side*.39
            f=momentum_evidence(cc,rr,[],now,price,sc.atr)
            self.assertTrue(f['fresh']);self.assertEqual(f['post_bars'],0);self.assertFalse(f['lost']);self.assertFalse(f['late'])
            self.assertEqual(f,momentum_evidence(cc,rr+[sc.Bar(now,100,200,1,150,100)],[],now,price,sc.atr))
    def test_invalidated_level_both_sides(self):
        for side in (1,-1):
            rows=[sc.Bar(T+i*60000,100,100.2,99.8,100,100) for i in range(12)];known=T+11*60000;now=known+60000
            rows[-1]=sc.Bar(known,100,100.05 if side==1 else 100.65,99.35 if side==1 else 99.95,100-side*.6,100)
            c={**candidate(side),'trigger_tf':'M1','trigger_ts':known-60000,'signal_known_ts':known,'reference':100+side*.1,'retest_level':100.}
            self.assertTrue(momentum_evidence(c,rows,[],now,100-side*.6,sc.atr)['lost'])
    def test_m1_lock_after_bar_not_inside_bar(self):
        for side in (1,-1):
            a=active(side);a.update(family='MOMENTUM',alpha_exit_policy='V163_M1_LOCK',tp1_enabled=False,idea_review_enabled=False,fee_rate=.0002,slippage_rate=.0001)
            # The first bar crosses the future protective stop BEFORE close; old stop is untouched.
            o,h,l,c=100,101.15,99.8,100.8
            if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
            first=bar(T,o,h,l,c);end=T+60000
            self.assertIsNone(advance(a,item([first],c,end),end,round_price=sc.round_price));st=a['stop'];self.assertGreater(side*(st-100),0);self.assertEqual(a['stop_effective_ts'],end)
            self.assertIsNone(advance(a,item([first],c,end),end,round_price=sc.round_price));self.assertEqual(a['stop'],st)
            nxt=bar(end,st+side*.2,st+.4,st-.4,st-side*.1)
            res=advance(a,item([first,nxt],nxt['c'],end+60000),end+60000,round_price=sc.round_price);self.assertEqual(res['reason'],'BE_STOP');self.assertEqual(res['closed_ts'],end+60000)
    def test_m1_swing_confirmed_only_and_no_gap(self):
        a=active();a.update(family='MOMENTUM',alpha_exit_policy='V163_M1_SWING',tp1_enabled=False)
        b=[(101.1,101.6,100.9,101.4),(101.4,101.5,100.8,101.3),(101.3,102.0,101.0,101.8)]
        st=99.
        for i,x in enumerate(b):
            st=protect_m1(a,x,st,2.,T+(i+1)*60000,.01,60000)
            if i<2:self.assertEqual(st,99.)
        self.assertGreater(st,100.);self.assertEqual(a['stop_effective_ts'],T+180000)
        self.assertEqual(protect_m1(a,b[0],st,2.,T+300000,.01,60000),st);self.assertEqual(len(a['v163_m1_trail']),1)
    def test_no_new_trail_for_other_families_or_pending(self):
        a=active();a.update(family='BREAKOUT_RETEST',alpha_exit_policy='V163_M1_LOCK');before=copy.deepcopy(a)
        self.assertEqual(protect_m1(a,(100,102,99.8,101),99,2,T+60000,.01,60000),99);self.assertEqual(a,before)
        a.update(family='MOMENTUM',opened_ts=None);self.assertEqual(protect_m1(a,(100,102,99.8,101),99,2,T+60000,.01,60000),99)
    def test_storage_retains_all_financial_records_pending_and_candidate_keys(self):
        r={'model_schema':sc.MODEL_SCHEMA,'shadow_variant':'CONTROL_EXIT','research_variant':'RETEST_12','pair_id':'p','quality':'OBSERVED_M1','net_r':1.2,'trade_id':'id','trail_m5':[{'o':1}],'action_alert':{'x':1}}
        m={'opportunity_ledger':{'resolved':[r],'pending':{'p':{'trail_m5':[{'o':2}]}},'events':{'x:WINDOW':T-DIAGNOSTIC_TTL_MS,'y:ELAPSED':T,'signal:MARKET':T-2*DIAGNOSTIC_TTL_MS},'observations':[{'x':1}]},'oil_active':{'stop':9}}
        s=research_summary(m['opportunity_ledger']);before=copy.deepcopy(m);z=compact(m,T)
        self.assertEqual(z['resolved_retained'],1);self.assertEqual(z['pending_retained'],1);self.assertEqual(z['removed_diagnostic_keys'],1)
        self.assertEqual(research_summary(m['opportunity_ledger']),s);self.assertEqual(m['opportunity_ledger']['pending'],before['opportunity_ledger']['pending']);self.assertEqual(m['oil_active'],before['oil_active'])
        self.assertIn('signal:MARKET',m['opportunity_ledger']['events']);self.assertNotIn('trail_m5',r)
    def test_profile_and_workflow(self):
        self.assertEqual(len(PROFILES),9);self.assertTrue(Path('.github/workflows/research_adaptive_v163.yml').is_file())

if __name__=='__main__':unittest.main()
