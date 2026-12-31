import json
import unittest
from copy import deepcopy
from unittest.mock import Mock
from zenalgo_core import flow_review,refresh,final_plan,sequence
from zenalgo_data import observed_flow,reconcile
from zenalgo_delta import Bar
from zenalgo_engine import size
from zenalgo_fast import inspect_plan
from research.refusals import exposure
from research.core import Audit
from test_zenalgo import Q
import zenalgo_config as C

def scenario(s=1):
    z=dict(lo=99.9,hi=100.1,name='VWAP')
    d=dict(status='READY',side=s,system='Five Elements',family='TV',trigger_bar=300,setup_bar=300,
        data_quality=dict(quality='OK',decision_timestamp=363),sl=100-2*s,tp=100+7*s,
        risk_target=2.5,zone=z,oi=dict(valid=True),engine=dict(sides={str(i):dict(score=55 if i==s else 40) for i in (1,-1)}),
        suite=dict(tape=dict(at=360,valid=True,delta=s),modules=dict(Engine=dict(metrics=dict(
            research_v2={str(i):dict(tape_score=60 if i==s else 38,tape_oi_vote=i==s,tape_delta_vote=i==s) for i in (1,-1)})))))
    d['core']=flow_review(d)
    a=dict(watch_ready=True,setup_id='id',created_at=130,updated_at=363,expires_at=730,current_state='READY',
        direction=s,strategy_id=d['system'],signal_family=d['family'],zone=dict(z,center=100),
        review_price=dict(setup_bar=300,close=100,atr=1,zone=z,native_ready=True),
        buffer=.2,invalidation_level=100-.6*s,last_bar=300,sequence_confirmed=True,
        confirmation_timestamps=dict(touch=180,reaction=240,flow=363,oi=363),verified_flow_at=363,flow_close=360)
    state=dict(used={},positions={},scenarios={'X':{f'Five Elements/TV/{s}':a}})
    return state,d,a,dict(Q,received=363.9,asof=363.8)

class Core(unittest.TestCase):
    def test_replacement_never_skips_unknown(self):
        for s in (1,-1):
            _,d,_,_=scenario(s)
            self.assertEqual(d['core']['basis'],'DEALS_14_OI')
            self.assertTrue(d['core']['passed'][str(s)])
            for field in ('oi','data_quality','suite'):
                x=deepcopy(d)
                if field=='oi':x[field]['valid']=False
                elif field=='suite':x[field]['tape']['at']+=60
                else:x[field]['quality']='UNKNOWN'
                self.assertEqual(flow_review(x)['basis'],'OHLCV_PROXY')
            d['suite']['modules']['Engine']['metrics']['research_v2'][str(s)]['tape_score']=44
            self.assertFalse(flow_review(d)['passed'][str(s)])
    def test_real_reprice_both_sides(self):
        for s in (1,-1):
            st,d,a,q=scenario(s)
            p,why=final_plan(st,'X',d,q,100,364,100,1)
            self.assertIsNone(why)
            self.assertEqual(p,size(dict(d),q,100))
            self.assertEqual(d['execution_review']['sequence'],'id')
            self.assertEqual((p['sl'],p['tp']),(d['sl'],d['tp']))
            self.assertFalse(st['positions'])
            self.assertLessEqual(p['risk'],3)
            self.assertGreaterEqual(p['risk'],2)
            self.assertLessEqual(p['cost_r'],.2)
            self.assertGreaterEqual(p['net_rr'],1.2)
    def test_no_lookahead_no_rollback(self):
        for s in (1,-1):
            st,d,a,q=scenario(s)
            for k,v in [('reaction',170),('flow',180),('oi',370),('touch',60)]:
                b=deepcopy(a);b['confirmation_timestamps'][k]=v
                self.assertFalse(sequence(b,d,d,364))
            for field,val in [('last_bar',240),('expires_at',364),('current_state','CLOSED'),
                              ('verified_flow_at',180),('signal_family','CV'),('direction',-s)]:
                self.assertFalse(sequence(dict(a,**{field:val}),d,d,364))
            a['expires_at']=364
            self.assertEqual(final_plan(st,'X',d,q,100,364,100,1)[1],'SEQUENCE_EXPIRED')
    def test_freshness_margin_zone_used_and_rr(self):
        st,d,a,q=scenario()
        def check(why,q=q,d=d,free=100):
            p,r=final_plan(st,'X',deepcopy(d),q,free,364,100,1)
            self.assertEqual((p,r),(None,why))
        check('BBO_UNAVAILABLE',None)
        check('BBO_UNAVAILABLE',dict(q,asof=360))
        check('BBO_UNAVAILABLE',dict(q,received=365))
        check('DRIFT',dict(q,price=104))
        check('ZONE_SIDE',dict(q,price=99.7))
        check('MARGIN',free=0)
        check('NET_RR',d=dict(d,tp=101))
        check('FLOW_READINESS',d=dict(d,core=dict(passed={'1':False})))
        st['used']['X']=300
        check('USED')
    def test_ticker_fallback(self):
        st,d,a,q=scenario()
        feed=Mock(cache={})
        row=dict(symbol='X',timestamp=363900,bid1=99,ask1=101)
        feed.get.return_value=[row]
        self.assertEqual(refresh(feed,'X',q,lambda:364,lambda _:row)['price'],100)
        feed.get.assert_not_called()
        self.assertEqual(refresh(feed,'X',q,lambda:364,lambda _:None)['via'],'REST')
        for k,v in [('symbol','Y'),('timestamp',364001),('ask1',98),('timestamp',361900),('ask1','nan')]:
            feed.get.return_value=[dict(row,**{k:v})]
            self.assertIsNone(refresh(feed,'X',q,lambda:364,lambda _:None))
    def test_conflict_and_ambiguous_sign(self):
        b=Bar(0,9,11,8,10,100)
        deals=[dict(t=100,T=1 if i<5 else 2,i=str(i),v=9.6,p=10) for i in range(10)]
        deals[-1]['v']=9
        r=observed_flow(deals,b,1)
        self.assertEqual(reconcile(r,None,b,1)['reason'],'AMBIGUOUS')
        self.assertEqual(reconcile(r,dict(conflict=True),b,1)['reason'],'CONFLICT_ID')
        self.assertIsNone(observed_flow(deals+[dict(deals[0],p=11)],b,1))
        self.assertIsNone(observed_flow(deals+[dict(deals[0],t=102)],b,1))
    def test_isolated_exposure_matches_native(self):
        for s in (1,-1):
            st,d,a,q=scenario(s)
            x=exposure(d,q);p=size(d,q,100)
            for key in x:self.assertEqual(p[key],x[key])
            self.assertIsNone(exposure(d,dict(q,enabled=False)))
    def test_thesis_ignores_later_observations(self):
        a=Audit()
        a.final=[dict(symbol='X',opened=10,closed=80,net=1)]
        a.health['X',10]=[(50,'UNKNOWN',0),(80,'INVALIDATED',-2)]
        self.assertEqual(a.exits()['INVALIDATED'][3],1)

    def test_fast_retired_after_invalidation(self):
        from zenalgo_fast import observe
        for s in (1,-1):
            st,d,a,q=scenario(s)
            st.update(ledger=C.LEDGER,mode='PAPER',updated=360,rows={'X':d},stats=dict(free=100))
            d.update(quote=q,confirmation_source='DEALS')
            d['engine']['sides'][str(s)]['regime']=dict(risk=2.5)
            a['entry_plan']=dict(sl=d['sl'],tp=d['tp'])
            def msg(t,x):return json.dumps(['X',[t,t,x-.01,x+.01]])
            lines=[msg(364000,100),msg(365000,100-s),msg(366000,100)]
            times=iter((364100,365100,366100))
            checks=list(observe(st,lines,lambda:next(times)))
            self.assertEqual([x['check'] for x in checks],['PRICE_OK','INVALIDATED'])
            self.assertEqual(st['positions'],{})

    def test_fresh_alt_does_not_inherit_proof(self):
        st,d,a,q=scenario()
        alt=dict(d,system='Starter',family='PBV',setup_bar=240)
        d.update(tp=100.8,alternatives=[alt])
        p,why=final_plan(st,'X',d,q,100,364,100,1)
        self.assertIsNone(why)
        self.assertEqual((d['system'],p['tp']),('Starter',107))
        self.assertIsNone(d['execution_review']['sequence'])

    def test_actual_market_path_without_network_or_persistence(self):
        from unittest.mock import patch
        from zenalgo_fixture import Fixture
        from zenalgo import cycle,fresh
        from zenalgo_market import Market
        from zenalgo_engine import analyze
        # Enter the same owner branch as a real cycle, with only in-memory public fixtures.
        now=1798462805
        feed=Market(now)
        fixture=Fixture(now)
        feed.request=fixture.request
        def inject(*args):
            row=analyze(*args)
            if args[-1]['symbol']!=C.SYMBOLS[0]:
                row.update(status='WAIT_AREA');return row
            px=args[-1]['m1'][-1].c
            quote.update(price=px,bid=px-.01,ask=px+.01)
            row.update(system='Starter',family='PBV',side=1,zone=dict(name='TEST',lo=px-1,hi=px+1),
                status='READY',setup_bar=now-65,risk_target=2.5,sl=px-2,tp=px+7,alternatives=[],reason=None)
            row['engine']['sides']['1']['score']=70
            row['engine']['sides']['-1']['score']=40
            return row
        quote=dict(Q,asof=now+.1,received=now+.2,via='push.depth.full')
        with patch('time.time',return_value=now) as clock,patch('zenalgo.analyze',side_effect=inject):
            def refreshed(*args,after):
                self.assertEqual(after,now)
                clock.return_value=quote['received']
                return quote
            with patch('zenalgo.refresh',side_effect=refreshed):
                result=cycle(fresh(),feed)
        self.assertEqual(len(result['positions']),1,result['rows'][C.SYMBOLS[0]].get('reason'))
        pos=result['positions'][C.SYMBOLS[0]]
        self.assertEqual(pos['signal']['execution_review']['age_ms'],100)
        self.assertEqual(result['used'][C.SYMBOLS[0]],now-65)

    def test_measured_cvd_requires_bar_matching(self):
        from zenalgo_math import verified_chain
        bars=[Bar(t,10,11,9,10,100) for t in range(0,900,60)]
        h=[dict(at=b.t+60,valid=True,delta=20,buy=60,sell=40,trades=10) for b in bars]
        self.assertEqual(len(verified_chain(h,bars,840)),14)
        self.assertEqual(len(verified_chain(h+[h[12]],bars,840)),1)
        self.assertEqual(len(verified_chain(h[:12]+h[13:],bars,840)),1)
        h[13].update(buy=49,sell=47,delta=2)
        self.assertFalse(verified_chain(h,bars,840))

class PriceReview(unittest.TestCase):
    def check(self,s,used=None,bid=99.99,ask=100.01,**updates):
        st,d,a,q=scenario(s)
        st.update(updated=360,rows={'X':d},stats=dict(free=100),used={'X':used})
        d.update(quote=q,confirmation_source='DEALS')
        d['engine']['sides'][str(s)]['regime']=dict(risk=2.5)
        a['entry_plan']=dict(sl=d['sl'],tp=d['tp'])
        a['review_price'].update(updates)
        before=deepcopy(st)
        result=inspect_plan(st,'X',a,[364000,364100,bid,ask],364110)
        self.assertEqual(before,st)
        return result

    def test_route_specific_reuse(self):
        from zenalgo_systems import setup_time
        frame=dict(m1=[Mock(t=300)],m5=[Mock(t=0)])
        self.assertEqual(setup_time(frame,dict(name='VWAP')),300)
        self.assertEqual(setup_time(frame,dict(name='M5')),0)
        for s in (1,-1):
            self.assertEqual(self.check(s,used=0),'PRICE_OK')
            self.assertEqual(self.check(s,used=300),'USED')
            self.assertEqual(self.check(s,used=300,setup_bar=0),'PRICE_OK')
            self.assertEqual(self.check(s,used=0,setup_bar=0),'USED')
    def test_mid_and_executable(self):
        for s in (1,-1):
            self.assertEqual(self.check(s,native_ready=False),'NATIVE')
            self.assertEqual(self.check(s,atr=.005),'DRIFT')
            self.assertEqual(self.check(s,close=104),'DRIFT')
            self.assertEqual(self.check(s,bid=99.7 if s>0 else 100,ask=100 if s>0 else 100.3),'ZONE_SIDE')
            self.assertEqual(self.check(s,zone=dict(name='VWAP',lo=99.9+.12*s,hi=100.1+.12*s)),'ZONE_SIDE')
