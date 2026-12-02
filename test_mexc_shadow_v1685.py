import copy, unittest
from collections import Counter
from unittest.mock import patch
import mexc_shadow_quota_v1685 as q
import mexc_opportunity as o
import mexc_profit_v168 as p
import mexc_potential_v1684 as pp
import mexc_multi_scanner as sc
from test_mexc_opportunity_v154 import candidate as old_candidate
from test_mexc_profit_v168 import candidate,hist,T
from test_mexc_potential_v1684 import pivots

class ShadowQuotaTests(unittest.TestCase):
    def test_register_caps_episode_and_preserves_pair(self):
        c=old_candidate(); ep=o.policy('MOMENTUM','IMPULSE',2.,'NEUTRAL')
        c.update(shadow_exit_policy=ep)
        m={};x={'symbol':c['symbol'],'analysis_fresh':True,'candidate_diagnostics':[{**c,'signal_id':str(i)} for i in range(10)]}
        o.shadow_step(m,[x],T);o.register(m,[x],T)
        l=m['opportunity_ledger'];self.assertEqual(len(l['pending']),2)
        self.assertEqual({a['shadow_variant'] for a in l['pending'].values()},{'CONTROL_EXIT','V154_EXIT'})
        o.register(m,[x],T+1);self.assertEqual(len(l['pending']),2)
    def test_quota_symbol_not_global_starvation(self):
        c=old_candidate();m={};x={'symbol':c['symbol'],'analysis_fresh':True,'candidate_diagnostics':[{**c,'signal_id':str(i),'signal_event_key':str(i)} for i in range(50)]}
        y={**x,'symbol':'APT_USDT'}
        o.shadow_step(m,[x,y],T);o.register(m,[x,y],T)
        self.assertEqual(Counter(a['symbol'] for a in m['opportunity_ledger']['pending'].values()),{'LINK_USDT':24,'APT_USDT':24})
    def test_migrate_no_fake_outcomes_and_idempotent(self):
        pending={str(i):{'symbol':'SOL_USDT','signal_event_key':'event','pair_id':str(i//2),'placed_ts':i} for i in range(10)}
        resolved=[{'pair_id':'4','net_r':2,'trade_id':'closed'}];before=copy.deepcopy(resolved)
        book={'paper_active':{'sentinel':True}};self.assertEqual(q.retire(book,pending,resolved,T,paired=True),8)
        self.assertEqual(set(pending),{'8','9'});self.assertEqual(resolved,before);self.assertEqual(book['paper_active'],{'sentinel':True})
        self.assertEqual(q.retire(book,pending,resolved,T+1,paired=True),0);self.assertEqual(book['quota_cancelled_total'],8)
        self.assertTrue(all(x['reason']=='ADMIN_SHADOW_QUOTA' and 'net_r' not in x for x in book['quota_cancelled']))
    def test_probe_caps_across_policy_and_after_completion(self):
        c=candidate();book={}
        for rr in (2,3,3.5,4):
            a=p.tag_target({**c,'tp':100+rr*c['risk'],'signal_id':str(rr)},0);p.probe_start(book,a,T)
        self.assertEqual(len(book['v168_probes']),3)
        book['v168_probes'].clear();a=p.tag_target({**c,'tp':100+4*c['risk'],'signal_id':'new'},0);p.probe_start(book,a,T+1)
        self.assertFalse(book['v168_probes'])
    def test_fair_interleave(self):
        a=[{'symbol':'SOL','signal_id':str(i)} for i in range(20)]+[{'symbol':'LINK','signal_id':'x'}]
        self.assertEqual({x['symbol'] for x in list(q.fair_candidates(a))[:2]},{'SOL','LINK'})
    def test_features_and_calibration_separate(self):
        c=candidate();rows=[sc.Bar(T-(40-i)*300000,100+i*.1,100+i*.1+.5,99.8+i*.1,100+i*.1+.1,10) for i in range(40)]
        series=([],rows,[],[],[]);f=pp.features(c,series,T);self.assertEqual(f['er'],1.)
        self.assertEqual(f,pp.features(c,([],rows+[sc.Bar(T,100,300,1,100,10)],[],[],[]),T))
        c['v1685_features']=f
        compatible=[hist(c,i,v1684_raw_tp=.5,v1684_predicted_tp=.5,v1685_features=f) for i in range(12)]
        incompatible=[hist(c,i+30,v1684_raw_tp=.5,v1684_predicted_tp=.5,v1685_features={**f,'barriers':2}) for i in range(12)]
        legacy=[hist(c,i+60,v1684_raw_tp=.5,v1684_predicted_tp=.5) for i in range(12)]
        pred,n=pp.calibrate(c,.5,compatible+incompatible+legacy,T);self.assertEqual(n,12);self.assertAlmostEqual(pred,.75)
        self.assertEqual(pp.calibrate(c,.5,incompatible+legacy,T),(.5,0))
    def test_reconstructed_review_is_cost_complete_and_never_automatic(self):
        c=p.tag_target({**candidate(),'v167_route':p.RESEARCH_ROUTES[0]});hs=[hist(c,i,net=2 if i%2==0 else -1,source='SHADOW',spread_cost_rate=.0004) for i in range(30)]
        r=p.research_review(hs+hs,T);self.assertEqual(r['review_ready_routes'],1);self.assertFalse(r['automatic_paper']);self.assertEqual(r['routes'][c['v167_route']][0]['n'],30)
        self.assertEqual(p.research_review(hs[:10]*4,T)['review_ready_routes'],0)
        self.assertEqual(p.research_review([{**h,'spread_cost_rate':0} for h in hs],T)['review_ready_routes'],0)
        self.assertIsNone(p.size(c,{}))
    def test_first_passage_stop_wins_and_features_causal(self):
        c=candidate(dist=1,rr=2);c['v1684_barrier_levels']=[101,101.5]
        rows=[sc.Bar(T-(100-i)*60000,100+i*.03,100+i*.03+.6,100+i*.03-.3,100+i*.03+.1,10.) for i in range(100)]
        out=pp.analogues(c,(rows,[],[],[],[]),T)['15'];self.assertEqual(out['model'],'ATR_ER_FIRST_PASSAGE');self.assertEqual(out['n'],out['tp']+out['sl']+out['timeout']);self.assertGreaterEqual(out['p_barriers'][0],out['p_barriers'][1]);self.assertIn('mfe_median_pct',out);self.assertIn('mae_median_pct',out)

if __name__=='__main__':unittest.main()
