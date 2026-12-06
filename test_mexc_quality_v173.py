import copy
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import mexc_quality_v173 as q
import mexc_profit_v168 as p
import mexc_decision_v1688 as decision
from test_mexc_portfolio_v172 import book, pool, diagnostics, sc, T


def bars(step, end, changes):
    price=100.;out=[]
    for i,x in enumerate(changes):
        new=price+x;out.append(SimpleNamespace(ts=end-(len(changes)-i)*step,open=price,close=new,high=max(price,new)+.3,low=min(price,new)-.3));price=new
    return out


def candidate(side=1):
    return dict(symbol='SOL_USDT',side=side,v167_route='SMC_FVG',regime='TRANSITION',order_type='LIMIT',entry=100.,risk=2.,tp=100+side*4.,v1685_features={'er':.5,'stop_atr':5.,'target_atr':10.},v168_barrier_count=3,v1713_policy='V1713_ADAPTIVE_RETENTION',v1715_policy='V1715_POSITION_INTELLIGENCE',v171_entry={'kind':'OB_DISTAL','known':T-600000,'h1_known':T-7200000})


def history(i,y=2.,quality='PARTIAL_ENTRY_BAR',source='SHADOW',**kw):
    return {**candidate(), 'source':source,'model_schema':'MEXC_V1711_ALT_SMC_FVG_BASE','alpha_exit_policy':'V171_PROFIT_LOCK_RUNNER','route':'LIMIT','initial_stop':98.,'signal_event_key':str(i),'placed_ts':T-3600000-i*60000,'opened_ts':T-3000000-i*60000,'closed_ts':T-600000-i*60000,'cost_status':'FUNDING_SETTLED_RATE_MARK_PROXY','net_r':y,'quality':quality,**kw}


class DirectionalRating(unittest.TestCase):
    def test_direction_reverses_by_side(self):
        ctx=q.market_context(bars(60000,T,[1]*18),bars(300000,T,[1]*18),T)
        m=q.QualityModel([],T);z={'portfolio_reserved_risk_usd':5.,'v168_net_tp_usd':10.}
        a=m.score(candidate(1),z,ctx);b=m.score(candidate(-1),z,ctx)
        self.assertGreater(a['features']['d5'],0);self.assertLess(b['features']['d5'],0)
        self.assertGreater(a['score'],b['score']);self.assertAlmostEqual(a['expected_net_r'],0.)
        self.assertAlmostEqual(b['expected_net_r'],0.);self.assertFalse(a['validated'])
    def test_transition_and_no_future(self):
        r=bars(300000,T,[-1]*14+[1]*4);future=bars(300000,T+300000,[1000]);a=q.market_context([],r,T)
        self.assertGreater(a['transition'],0);self.assertEqual(a,q.market_context([],r+future,T));self.assertIsNone(a['m1'])
        self.assertIsNone(q.market_context([],r[:-1],T)['m5'])
    def test_evidence_causality_and_dedup(self):
        h=[history(1),history(1,y=-3.,placed_ts=T-1000000),history(2,closed_ts=T),history(3,quality='DATA_GAP'),history(4,closed_ts=T-2999999,opened_ts=T-3000000),history(5,close_origin='MANUAL'),history(6,source='PAPER'),history(6,source='SHADOW',y=-3.)]
        a=q.QualityModel(h,T);self.assertEqual(len(a.rows),2);self.assertTrue(all(row[1]==2. for row in a.rows));self.assertTrue(all('d5' not in row[0] for row in a.rows))
        z={'portfolio_reserved_risk_usd':5.,'v168_net_tp_usd':10.};s=a.score(candidate(),z,{})
        self.assertGreater(s['positive_weight'],0);self.assertEqual(s['negative_weight'],0);self.assertGreater(s['expected_net_r'],0);self.assertLess(s['confidence'],.3)
    def test_negative_profile_and_recency(self):
        z={'portfolio_reserved_risk_usd':5.,'v168_net_tp_usd':10.}
        recent=[history(i,y=-1.,quality='OBSERVED_M1') for i in range(20)]
        old=[history(100+i,y=3.,quality='OBSERVED_M1',placed_ts=T-10*q.DAY-3600000-i*60000,opened_ts=T-10*q.DAY-3000000-i*60000,closed_ts=T-10*q.DAY-600000-i*60000) for i in range(20)]
        result=q.QualityModel(recent+old,T).score(candidate(),z,{})
        self.assertLess(result['expected_net_r'],0);self.assertGreater(result['negative_weight'],result['positive_weight'])
        self.assertAlmostEqual(result['expected_net_r'],result['p_win_estimate']*result['mean_win_r']-(1-result['p_win_estimate'])*result['mean_loss_r'],places=4)
    def test_partial_discount_and_bound(self):
        h=[history(i,quality='OBSERVED_M1') for i in range(600)]
        self.assertEqual(len(q.QualityModel(h,T).rows),q.MAX_EPISODES)
        z={'portfolio_reserved_risk_usd':5.,'v168_net_tp_usd':10.}
        self.assertLess(q.QualityModel([history(1)],T).score(candidate(),z,{})['evidence_mass'],q.QualityModel([history(1,quality='OBSERVED_M1')],T).score(candidate(),z,{})['evidence_mass'])
    def test_independent_selection_no_floor_and_only_one(self):
        b=book();pp=pool(3)
        def setq(c,score,old):
            c.update(v171_runner=True,v167_expected={'v171_rank':old,'v172_quality':{'version':q.VERSION,'score':score}})
        for c,s,o in zip(pp,[.9,.2,.4],[10.,9.,-5.]):setq(c,s,o)
        def admit(k,group,state,book,**kw):book[k+'_active']={**state['instruments'][0],'phase':'OPEN','sizing':{}}
        with patch.object(sc,'_advance_single_slot',side_effect=admit),patch.object(p.position,'register'),patch.object(p,'capacity_reason',return_value=None):
            self.assertEqual(p.admit_ranked(sc,b,pp,diagnostics(),T,independent_quality=True),{id(pp[0])})
            self.assertEqual(p.admit_ranked(sc,b,pp[1:],diagnostics(),T+120000,independent_quality=True),{id(pp[2])})
        self.assertEqual(len(p.positions(b)),2);self.assertGreater(decision.rank(pp[2]),decision.rank(pp[1]))
    def test_legacy_floor_ignores_new_score_after_disable(self):
        c=pool(1)[0];c.update(v171_runner=True,v167_expected={'v171_rank':-2.,'v172_quality':{'version':q.VERSION,'score':.8}})
        self.assertEqual(p.admission_quality(c),(2,-2.))
        with patch.object(q,'DEFAULT_ENABLED',False),patch.dict('os.environ',{},clear=True):self.assertFalse(q.enabled())
    def test_frozen_features_preserved(self):
        z={'portfolio_reserved_risk_usd':5.,'v168_net_tp_usd':10.};c=candidate();a=q.QualityModel([],T).score(c,z,{'m5':.7,'m1':-.2,'transition':.3})
        h=history(1,v172_quality={'version':q.VERSION,'features':a['features'],'score':a['score']});m=q.QualityModel([h],T)
        self.assertEqual(m.rows[0][0]['d5'],.7);self.assertEqual(m.rows[0][0]['d1'],-.2)
    def test_missing_context_is_not_zero(self):
        result=q.QualityModel([],T).score(candidate(),{'portfolio_reserved_risk_usd':5.,'v168_net_tp_usd':10.},{})
        self.assertNotIn('d5',result['features']);self.assertEqual(result['market_adjustment'],0);self.assertEqual(result['confidence'],0)

if __name__=='__main__':unittest.main()
