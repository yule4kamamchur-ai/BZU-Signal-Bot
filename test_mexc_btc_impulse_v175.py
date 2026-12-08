"""V175 admission and frozen LAB parity regressions (no exchange requests)."""
import copy
import math
import os
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from types import SimpleNamespace
import mexc_btc_impulse_v175 as b
import mexc_geometry_trend_v174 as g
import mexc_profit_v168 as p
import mexc_decision_v1688 as decision
from test_mexc_geometry_trend_v174 import bars, candidate
from test_mexc_portfolio_v172 import book, pool, diagnostics, sc, T
from test_mexc_supertrend_v166 import fixture, pack


def strength(m15, ret=.5, rel=1.):
    return dict(available=True,method='SHRUNK_BETA_RESIDUAL',beta=.85,beta_n=38,
                btc_return_pct=ret,relative_atr=rel,
                asset_return_pct=round(100*(m15[-1].close/m15[-5].close-1),3))


class BTCImpulse175(unittest.TestCase):
    def test_formula_and_mirror(self):
        ctx=dict(btc_return_pct=.75,relative_atr=-1.2,bar_end=T)
        q=b.score(.06,1,ctx)
        self.assertAlmostEqual(q['score'],.06+.15*.75-.15*.6)
        self.assertEqual(q,b.score(.06,-1,dict(btc_return_pct=-.75,relative_atr=1.2,bar_end=T)))
        self.assertAlmostEqual(b.score(.1,1,dict(btc_return_pct=9.,relative_atr=20.))['score'],.4)
        self.assertAlmostEqual(b.score(.1,-1,dict(btc_return_pct=9.,relative_atr=20.))['score'],-.2)
    def test_zero_threshold_and_neutral(self):
        self.assertTrue(b.score(0.,1,None)['passed'])
        self.assertFalse(b.score(-1e-9,1,None)['passed'])
        self.assertTrue(b.score(-.01,1,dict(btc_return_pct=.2,relative_atr=.2))['passed'])
        self.assertFalse(b.score(.01,-1,dict(btc_return_pct=.2,relative_atr=.2))['passed'])
        self.assertEqual(b.score(.1,1,None)['score'],.1)
        self.assertEqual(b.score(.1,1,dict(btc_return_pct=float('nan'),relative_atr=2.))['score'],.1)
        self.assertIsNone(b.score(float('nan'),1,None));self.assertIsNone(b.score(0.,0,None))
    def test_context_fresh_and_causal(self):
        m15=bars(b.STEP,T);q=strength(m15)
        row=dict(relative_strength=q,quote_ts=T,analysis_fresh=True,quote_valid=True)
        macro=dict(state='NEUTRAL')
        before=copy.deepcopy(row);ctx=b.context(row,m15,T,macro)
        self.assertIsNotNone(ctx);self.assertEqual(ctx['btc_return_pct'],q['btc_return_pct'])
        self.assertEqual(row,before)
        future=SimpleNamespace(ts=m15[-1].ts+b.STEP,close=100000.)
        self.assertEqual(b.context(row,m15+[future],T,macro),ctx)
        for changed,rows,now,m in [
            ({**row,'quote_ts':T-60001},m15,T,macro),
            ({**row,'quote_ts':T+1},m15,T,macro),
            (row,m15[:-1],T,macro),
            (row,m15[:-3]+m15[-2:],T,macro),
            (row,m15,T,{'state':'UNKNOWN'}),
            ({**row,'relative_strength':{**q,'method':'UNIT_BETA_FALLBACK'}},m15,T,macro),
            ({**row,'relative_strength':{**q,'beta_n':19}},m15,T,macro),
            ({**row,'relative_strength':{**q,'asset_return_pct':999.}},m15,T,macro),
            ({**row,'relative_strength':{**q,'relative_atr':float('inf')}},m15,T,macro),
            ({**row,'quote_valid':False},m15,T,macro),
        ]:
            self.assertIsNone(b.context(changed,rows,now,m))
    def test_screen_only_new_candidates_and_routes(self):
        pp=pool(3);d=diagnostics();pairs=[]
        for c,val in zip(pp,[-.01,0.,None]):
            c.update(v171_runner=True,v167_expected={'v171_rank':2.})
            if val is not None:
                c['v167_expected'].update(v174_geometry_trend=dict(version=g.VERSION,score=val,applied=False),v175_btc_impulse=b.score(val,c['side'],None))
            o=d[c['symbol']]['target_options'][0];pairs.append((c,o))
        active=copy.deepcopy(pp[0]);original=copy.deepcopy(active)
        watch=list(pp)
        survivors,info=b.screen(pp,pairs,d)
        self.assertEqual(survivors,[pp[1]]);self.assertEqual(len(watch),3)
        self.assertEqual(active,original)
        self.assertEqual((info['negative'],info['positive'],info['missing']),(1,1,1))
        self.assertEqual(d[pp[0]['symbol']]['rejections'][0],b.NEGATIVE)
        self.assertEqual(d[pp[2]['symbol']]['rejections'][0],b.MISSING)
        self.assertEqual(p.admission_quality(pp[1]),(2,2.))
        self.assertEqual(decision.rank(pp[1])[1],0.)
    def test_same_route_positive_variant_preserved(self):
        a=pool(1)[0];a.update(v171_runner=True,v167_expected={'v171_rank':1.,b.KEY:b.score(-.1,1,None)})
        c=copy.deepcopy(a);c['v167_expected'][b.KEY]=b.score(.1,1,None)
        d=diagnostics();sym=a['symbol'];o={'eligible':True};z={'eligible':True};d[sym]['target_options']=[o,z]
        survivors,info=b.screen([a,c],[(a,o),(c,z)],d)
        self.assertEqual(survivors,[c]);self.assertFalse(o['eligible']);self.assertTrue(z['eligible'])
        self.assertEqual(d[sym]['entry_routes'][a['v167_route']],'ELIGIBLE');self.assertEqual(d[sym]['rejections'],[])
    def test_btc_ranking_legacy_floor_separate(self):
        a=pool(1)[0];a.update(v171_runner=True,v167_expected={'v171_rank':7.,b.KEY:{**b.score(.1,1,dict(btc_return_pct=.5,relative_atr=1.)), 'applied':True}})
        self.assertAlmostEqual(decision.rank(a)[1],.25);self.assertEqual(p.admission_quality(a),(2,7.))
    def test_switch(self):
        with patch.dict(os.environ,{},clear=True):self.assertTrue(b.enabled())
        with patch.dict(os.environ,{'BZU_V175_BTC_IMPULSE':'false'}):self.assertFalse(b.enabled())
    def test_actual_update_gate_fallback_and_rollback(self):
        # Use real update/admission/sizing; only detectors and historical
        # geometry are fixtures. Strong opposite BTC moves a valid score
        # below the threshold, while unavailable BTC is neutral.
        base,*_=fixture();sym=base['symbol'];m15=bars(900000,T)
        base['candles_5m']=pack([sc.Bar(x.ts,x.open,x.high,x.low,x.close,100.) for x in bars(300000,T)])
        base['candles_15m']=pack([sc.Bar(x.ts,x.open,x.high,x.low,x.close,100.) for x in m15])
        raw=next(c for c in pool() if c['symbol']==sym)
        raw.update(side=1,side_ua='LONG',entry=100.,stop=98.,tp=106.,risk=2.,rr=3.,order_type='LIMIT',
                   v167_route='ST_M15_CONTROL',setup='SUPERTREND_M15_M1_PULLBACK',signal_id='v175-a',signal_event_key='v175-a',
                   price=base['price'],bid=base['bid'],ask=base['ask'],limit_ttl_min=45)
        x=p.tag_target(raw,12)
        # Exercise actual score, but freeze base model output to isolate new
        # overlay and the legacy admission gates from unrelated target variants.
        for mode,ret,rel,missing,should_open,expected in [
            ('true',-1.,-2.,False,False,-.2),
            ('true',1.,2.,False,True,.4),
            ('true',None,None,False,True,.1),
            ('true',None,None,True,False,None),
            ('false',-1.,-2.,False,True,None),
        ]:
            with self.subTest(mode=mode,ret=ret,missing=missing),ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ,{'BZU_V171_ASSET_DNA':'true','BZU_V174_GEOMETRY_TREND':'true','BZU_V175_BTC_IMPULSE':mode,'BZU_V173_QUALITY':'false','BZU_V1713_RETENTION':'false','BZU_V1715_POSITION_INTELLIGENCE':'false'}))
                row=copy.deepcopy(base)
                if ret is not None:row['relative_strength']=strength(m15,ret,rel)
                else:row['relative_strength']={'available':False}
                if missing:row['candles_15m']=row['candles_15m'][-15:]
                for obj,attr,val in [(p.st,'select',raw),(p.entries,'select',([],{})),(p.early,'select',([],{}, {'side':1,'er':.8,'move_atr':2.})),(p.smc,'structure_map',[]),(p.smc,'select',([],{})),(p.setups,'select',([],{})),(p,'prepare',raw),(p.dna,'displaced',([raw],None)),(p.prev,'recover_ok',True),(p,'potential_targets',[copy.deepcopy(x)]),(p.st,'context',{'state':'TREND'})]:
                    stack.enter_context(patch.object(obj,attr,return_value=val))
                stack.enter_context(patch.object(g,'score',side_effect=lambda c,ctx:dict(version=g.VERSION,score=.1,geometry=.1,penalty=0.,applied=False) if ctx is not None else None))
                mem={};summary=p.update(sc,mem,{'instruments':[row],'updated_ts':T,'btc_macro':{'state':'NEUTRAL'}},{sym:row})
                self.assertEqual(len(p.positions(mem)),int(should_open))
                if mode=='true':
                    q=summary['btc_impulse_ranking'];self.assertEqual(q['positive'],int(should_open));self.assertEqual(q['missing'],int(missing))
                    if not should_open:
                        self.assertIn(b.MISSING if missing else b.NEGATIVE,summary['v168'][sym]['rejections'])
                        self.assertFalse(mem.get('consumed_signals'))
                        self.assertTrue(mem.get('v168_probes'))
                else:self.assertNotIn('btc_impulse_ranking',summary)
                if should_open:
                    a=p.positions(mem)[0];self.assertEqual(a['phase'],'PENDING_LIMIT');self.assertEqual(a['expires_ts']-a['placed_ts'],45*60000)
                    self.assertEqual((a['entry'],a['stop'],a['tp']),(100.,98.,106.))
                    self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],15.);self.assertLessEqual(a['sizing']['v168_margin_usd'],100.)
                    if expected is not None:self.assertAlmostEqual(a['v167_expected'][b.KEY]['score'],expected)

if __name__=='__main__':unittest.main()
