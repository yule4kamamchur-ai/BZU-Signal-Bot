"""Frozen LAB score and PAPER admission regressions; not a financial replay."""
import copy
import math
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import mexc_geometry_trend_v174 as g
import mexc_profit_v168 as p
import mexc_decision_v1688 as decision
from test_mexc_portfolio_v172 import book, pool, diagnostics, sc, T


def bars(step, end, sign=1, n=40):
    end=end-end%step
    out=[]
    for i in range(n):
        a=100+sign*i*.4;b=a+sign*.4
        out.append(SimpleNamespace(ts=end-(n-i)*step,open=a,close=b,high=max(a,b)+.15,low=min(a,b)-.15))
    return out


def candidate(side=1, barriers=9):
    return dict(side=side,entry=100.,tp=100.+side*4.,risk=2.,rr=2.,v171_runner=True,
                v168_barrier_count=barriers,v1685_features={'target_atr':8.},v167_expected={'v171_rank':1.})


class GeometryTrend(unittest.TestCase):
    def test_archived_score_parity(self):
        c=dict(entry=.5528,tp=.4969,risk=.01990000000000003,side=-1,v168_barrier_count=9,
               v1685_features={'target_atr':8.65707964601771})
        ctx=[dict(side=0,move_atr=.753,efficiency=1.),dict(side=1,move_atr=1.445,efficiency=.608),dict(side=1,move_atr=1.197,efficiency=1.)]
        q=g.score(c,ctx)
        self.assertAlmostEqual(q['geometry'],-.03608098138211349,places=13)
        self.assertAlmostEqual(q['penalty'],.1166543,places=13)
        self.assertAlmostEqual(q['score'],-.15273528138211348,places=13)
    def test_opposing_impulse_is_soft_and_bounded(self):
        ctx=g.context(bars(300000,T),bars(900000,T),T)
        a=g.score(candidate(1),ctx);b=g.score(candidate(-1),ctx)
        self.assertEqual(a['penalty'],0.);self.assertGreater(b['penalty'],0.);self.assertLessEqual(b['penalty'],.35)
        self.assertGreater(a['score'],b['score']);self.assertTrue(math.isfinite(b['score']))
    def test_mirror(self):
        a=g.context(bars(300000,T,1),bars(900000,T,1),T)
        b=g.context(bars(300000,T,-1),bars(900000,T,-1),T)
        for side in (1,-1):self.assertEqual(g.score(candidate(side),a),g.score(candidate(-side),b))
    def test_closed_fresh_and_contiguous(self):
        a=bars(300000,T);b=bars(900000,T);x=g.context(a,b,T)
        self.assertIsNotNone(x)
        future=SimpleNamespace(ts=a[-1].ts+300000,open=100,high=999,low=1,close=900)
        self.assertEqual(x,g.context(a+[future],b,T))
        self.assertIsNone(g.context(a[:-1],b,T))
        self.assertIsNone(g.context(a[:-10]+a[-9:],b,T))
        self.assertIsNone(g.context(a[-15:],b,T))
    def test_no_mutation_or_imputation(self):
        c=candidate();before=copy.deepcopy(c);ctx=g.context(bars(300000,T),bars(900000,T),T)
        self.assertIsNotNone(g.score(c,ctx));self.assertEqual(c,before)
        self.assertIsNone(g.score(c,None));self.assertIsNone(g.score({**c,'v1685_features':None},ctx))
        self.assertIsNone(g.score({**c,'risk':float('nan')},ctx));self.assertIsNone(g.score({**c,'tp':99.},ctx))
    def test_pool_uses_one_scale_only(self):
        a,b=candidate(1,3),candidate(-1,20);ctx=g.context(bars(300000,T),bars(900000,T),T)
        a['v167_expected']['v174_geometry_trend']=g.score(a,ctx);b['v167_expected']['v174_geometry_trend']=g.score(b,ctx)
        self.assertTrue(g.apply_pool([a,b]));self.assertGreater(decision.rank(a),decision.rank(b))
        self.assertEqual(p.admission_quality(a),(2,1.))
        self.assertFalse(g.apply_pool([a,b,candidate()]));self.assertEqual(decision.rank(a),(2,1.,-2.));self.assertEqual(decision.rank(b),(2,1.,-2.))
    def test_legacy_floor_unchanged_and_no_negative_score_veto(self):
        pp=pool(3);ctx=g.context(bars(300000,T),bars(900000,T),T)
        for c,old,new in zip(pp,[2.,3.,1.],[-.1,-.3,.4]):
            c.update(v171_runner=True,v167_expected={'v171_rank':old,'v174_geometry_trend':dict(version=g.VERSION,score=new,applied=False)})
        def admit(k,group,state,b,**kw):b[k+'_active']={**state['instruments'][0],'phase':'OPEN','sizing':{}}
        b=book()
        with patch.object(sc,'_advance_single_slot',side_effect=admit),patch.object(p.position,'register'),patch.object(p,'capacity_reason',return_value=None):
            self.assertTrue(g.apply_pool(pp[:2]));self.assertEqual(p.admit_ranked(sc,b,pp[:2],diagnostics(),T),{id(pp[0])})
            self.assertTrue(g.apply_pool(pp[1:]));self.assertEqual(p.admit_ranked(sc,b,pp[1:],diagnostics(),T+120000),{id(pp[1])})
        self.assertEqual(len(p.positions(b)),2)
    def test_update_path_selection_and_fallback(self):
        # Deterministic detector/structural geometry fixture; use actual sizing,
        # admission, ranking, reservations and saved metadata in update().
        import os
        from contextlib import ExitStack
        from test_mexc_supertrend_v166 import fixture
        b,*_=fixture();sym=b['symbol']
        for field,step in [('candles_5m',300000),('candles_15m',900000)]:
            b[field]=[dict(t=x.ts//1000,o=x.open,h=x.high,l=x.low,c=x.close,v=100.) for x in bars(step,T)]
        raw=next(c for c in pool() if c['symbol']==sym)
        raw.update(side=1,side_ua='LONG',entry=100.,stop=98.,tp=106.,risk=2.,rr=3.,order_type='LIMIT',
                   v167_route='ST_M15_CONTROL',setup='SUPERTREND_M15_M1_PULLBACK',signal_id='rank-a',
                   signal_event_key='rank-a',price=b['price'],bid=b['bid'],ask=b['ask'],limit_ttl_min=45)
        x=p.tag_target(raw,12);y=p.tag_target({**raw,'tp':105.,'rr':2.5,'signal_id':'rank-b','signal_event_key':'rank-b'},2)
        for mode,missing,winner in [('false',False,'rank-a'),('true',False,'rank-b'),('true',True,'rank-a')]:
            with self.subTest(mode=mode,missing=missing),ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ,{'BZU_V171_ASSET_DNA':'true','BZU_V174_GEOMETRY_TREND':mode,
                    'BZU_V175_BTC_IMPULSE':'false','BZU_V173_QUALITY':'false','BZU_V1713_RETENTION':'false','BZU_V1715_POSITION_INTELLIGENCE':'false'}))
                fixture_row=copy.deepcopy(b)
                if missing:fixture_row['candles_15m']=fixture_row['candles_15m'][-15:]
                for obj,attr,val in [(p.st,'select',raw),(p.entries,'select',([],{})),
                    (p.early,'select',([],{},{'side':1,'er':.8,'move_atr':2.})),(p.smc,'structure_map',[]),
                    (p.smc,'select',([],{})),(p.setups,'select',([],{})),(p,'prepare',raw),
                    (p.dna,'displaced',([raw],None)),(p.prev,'recover_ok',True),
                    (p,'potential_targets',[copy.deepcopy(x),copy.deepcopy(y)]),(p.st,'context',{'state':'TREND'})]:
                    stack.enter_context(patch.object(obj,attr,return_value=val))
                old=p.dna.admission
                def rank(c,*args,**kw):
                    meta=old(c,*args,**kw);meta['v171_rank']=2. if c['signal_id']=='rank-a' else 1.;return meta
                stack.enter_context(patch.object(p.dna,'admission',side_effect=rank))
                mem={};summary=p.update(sc,mem,{'instruments':[fixture_row],'updated_ts':T},{sym:fixture_row})
                self.assertEqual(len(p.positions(mem)),1);a=p.positions(mem)[0]
                self.assertEqual(a['signal_id'],winner);self.assertEqual(a['entry'],100.);self.assertEqual(a['stop'],98.)
                self.assertEqual(a['tp'],105. if winner=='rank-b' else 106.)
                self.assertEqual(a['expires_ts']-a['placed_ts'],45*60000)
                self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],15.)
                self.assertLessEqual(a['sizing']['v168_margin_usd'],100.)
                self.assertEqual(summary.get('geometry_trend_ranking',{}).get('applied',False),winner=='rank-b')
                self.assertEqual(bool(a['v167_expected'].get('v174_geometry_trend',{}).get('applied')),winner=='rank-b')

    def test_default_enabled_and_rollback(self):
        with patch.dict('os.environ',{},clear=True):self.assertTrue(g.enabled())
        with patch.dict('os.environ',{'BZU_V174_GEOMETRY_TREND':'false'}):self.assertFalse(g.enabled())
    def test_non_dna_not_affected(self):
        c=candidate();c['v171_runner']=False;c['v167_expected']['expected_usd']=4.
        self.assertFalse(g.apply_pool([c]));self.assertEqual(decision.rank(c),(2,4.,-2.))

if __name__=='__main__':unittest.main()
