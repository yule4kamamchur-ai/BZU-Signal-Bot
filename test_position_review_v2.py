"""Both sides; native review and protection, no exchange or live ledger."""
import os
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from zenalgo import cycle, fresh
from zenalgo_fixture import Fixture
from zenalgo_v3 import manage_thesis
from zenalgo_engine import manage, exit_value
from zenalgo_fast import apply
from zenalgo_delta import Bar
from test_zenalgo import trade, Q

NOW=1800000100

def fixture(side=1, price=100):
    p=dict(side=side,opened=NOW-300,entry=100,initial_sl=100-2*side,
           sl=100-2*side,tp=100+5*side,stop_reason='STOP',risk=2.5,qty=1,
           signal=dict(zone=dict(lo=99,hi=101),market_state='RANGE',engine=dict(long=70,short=70)))
    q=dict(asof=NOW-.5,received=NOW-.2,bid=price-.01,ask=price+.01,oi=1000,price=price)
    d=dict(quote=q,price=price,trigger_bar=NOW//60*60-60,data_quality=dict(quality='OK',decision_timestamp=NOW),
           market_state='RANGE',confirmation_source='DEALS',
           oi=dict(valid=True,oi=1000,previous_oi=990,price=price),engine=dict(sides={str(s):dict(score=70,votes=dict(structure=False),
                choices=[],regime=dict(allowed=True)) for s in (-1,1)}),
           suite=dict(tape=dict(valid=True,via='REST',at=NOW//60*60,delta=10*side,trades=20,buy=15+5*side,sell=15-5*side,coverage=1,
                     known_ms=(NOW-1)*1000,flow_received_ms=(NOW-2)*1000,oi=1000,exchange_time=q['asof'],received=q['received']),
                modules={'Waves':dict(metrics=dict(divergence={})),
                         'Heavy Delta':dict(metrics={}),
                         'Engine':dict(metrics=dict(research_v2={str(s):dict(tape_oi_vote=s==side) for s in (-1,1)})),
                         'Advanced Open Interest':dict(metrics={})}))
    return p,d

class PositionReview(TestCase):
    def run_review(self,p,d,now=NOW):
        with patch.dict(os.environ,{'MOON_POSITION_REVIEW_V2':'1'}):
            manage_thesis(p,d,now)
        return p['position_review']

    def test_live_price_even_with_missing_tape_and_oi(self):
        for s in (-1,1):
            p,d=fixture(s,100-1.8*s)
            d['suite']['tape'].update(valid=False,delta=None,reason='LOW_COUNT')
            d['oi']['valid']=False
            before=deepcopy(p)
            r=self.run_review(p,d)
            self.assertEqual(p['health'],'UNKNOWN')
            self.assertEqual(r['price']['status'],'CRITICAL_STOP')
            self.assertIn('TAPE_LOW_COUNT',r['missing'])
            self.assertIn('OI_MISSING',r['missing'])
            self.assertEqual({k:p[k] for k in before},before)

    def test_executable_boundary_independent_of_frames(self):
        for s in (-1,1):
            p,d=fixture(s,100-1.995*s)
            d['data_quality']['quality']='UNKNOWN'
            r=self.run_review(p,d)
            self.assertEqual(p['health'],'INVALIDATED')
            self.assertEqual(r['price']['status'],'STOP_TOUCHED')
            self.assertEqual(r['basis'],'EXECUTABLE_INITIAL_SL')
            self.assertFalse(r['automatic_exit'])

    def test_quote_stale_future_before_entry_invalid_spread(self):
        for qchange in (dict(asof=NOW-91),dict(received=NOW+1),dict(asof=NOW-301),
                        dict(bid=104,ask=103),dict(asof=float('nan')),dict(bid=10**1000)):
            p,d=fixture(1,97)
            d['quote'].update(qchange)
            r=self.run_review(p,d)
            self.assertEqual(p['health'],'UNKNOWN')
            self.assertEqual(r['price']['status'],'UNKNOWN')
            self.assertNotIn('INVALIDATION',p['health_reasons'])

    def test_opposite_structure_and_confirmed_flow(self):
        for s in (-1,1):
            p,d=fixture(s,100-1.3*s)
            d['suite']['tape'].update(delta=-10*s,buy=15-5*s,sell=15+5*s)
            d['engine']['sides'][str(-s)]['votes']['structure']=True
            d['suite']['modules']['Engine']['metrics']['research_v2'][str(s)]['tape_oi_vote']=False
            self.assertEqual(self.run_review(p,d)['basis'],'CONFIRMED_STRUCTURE_FLOW')
            self.assertEqual(p['health'],'INVALIDATED')
            for field,value in [('known_ms',(NOW+1)*1000),('at',NOW//60*60-60),('disputed',True),('valid',False),('reason','SOURCE_DISAGREEMENT'),('trades',7),('coverage',.8),('buy',0)]:
                p2=fixture(s)[0];d2=deepcopy(d);d2['suite']['tape'][field]=value
                self.run_review(p2,d2)
                self.assertEqual(p2['health'],'UNKNOWN')
                self.assertNotIn('DELTA',p2['health_reasons'])

    def test_stale_oi_snapshot_cannot_confirm_reversal(self):
        p,d=fixture(1,98.7)
        d['suite']['tape'].update(delta=-10,buy=10,sell=20)
        d['engine']['sides']['-1']['votes']['structure']=True
        d['suite']['tape']['exchange_time']-=1
        self.run_review(p,d)
        self.assertEqual(p['health'],'UNKNOWN')
        self.assertIn('OI_SNAPSHOT_MISMATCH',p['position_review']['missing'])

    def test_protected_stop_not_initial_loss(self):
        for s in (-1,1):
            p,d=fixture(s,100+1.01*s)
            p.update(sl=100+1*s,stop_reason='PROFIT_LOCK_STOP')
            r=self.run_review(p,d)
            self.assertEqual(r['price']['protection'],'PROFIT_LOCK_STOP')
            self.assertIn(r['price']['status'],('PROTECTED_STOP_NEAR','PROTECTED_STOP_TOUCHED'))
            self.assertNotEqual(p['health'],'INVALIDATED')

    def test_old_row_not_reversed_by_new_quote_only(self):
        p,d=fixture(1,98.5)
        d['trigger_bar']=NOW//60*60-120
        d['suite']['tape']['at']=d['trigger_bar']+60
        p['opened']=NOW-35
        self.run_review(p,d)
        self.assertEqual(p['health'],'UNKNOWN')
        self.assertIn('TAPE_TIME',p['position_review']['missing'])

    def test_rollback_removes_only_advisory_payload(self):
        p,d=fixture()
        before=deepcopy(p)
        self.run_review(p,d)
        with patch.dict(os.environ,{'MOON_POSITION_REVIEW_V2':'0'}):
            manage_thesis(p,d,NOW+1)
        self.assertNotIn('position_review',p)
        self.assertEqual({k:p[k] for k in before},before)

    def test_no_reversal_from_immutable_thesis_conflict(self):
        p,d=fixture()
        self.run_review(p,d)
        p['entry_thesis']['entry_invalidation']=101
        self.run_review(p,d,NOW+1)
        self.assertEqual(p['health'],'UNKNOWN')
        self.assertIn('THESIS_GEOMETRY_CONFLICT',p['position_review']['missing'])
        self.assertEqual(p['entry_thesis']['entry_invalidation'],101)

    def test_native_cycle_no_trading_delta(self):
        p0=cycle(fresh(),Fixture())
        for side in (-1,1):
            k='SOL_USDT'
            p=dict(trade(side),symbol=k,opened=p0['updated']-300,checked=p0['updated'],
                   signal=dict(zone=dict(lo=99,hi=101),engine=dict(long=70,short=70)))
            baseline=deepcopy(p0);baseline['positions'][k]=p
            with patch.dict(os.environ,{'MOON_POSITION_REVIEW_V2':'0'}):
                a=cycle(deepcopy(baseline),Fixture(p0['updated']+120))
            with patch.dict(os.environ,{'MOON_POSITION_REVIEW_V2':'1'}):
                b=cycle(deepcopy(baseline),Fixture(p0['updated']+120))
            for k in ('closed','stats','used'):
                self.assertEqual(a[k],b[k])
            for k in a['positions']:
                keys=set(a['positions'][k])|set(b['positions'][k])
                keys-=set(('health','health_group','health_reasons','reviewed_at','review','health_history','position_review'))
                self.assertEqual({i:a['positions'][k].get(i) for i in keys},{i:b['positions'][k].get(i) for i in keys})

class NativeProtection(TestCase):
    def test_both_sides_stop_tie_gap_be_lock_and_costs(self):
        for s in (-1,1):
            p=trade(s);p['funding']=.015
            manage(p,Q,Bar(120,100+3*s,100+3*s,100+3*s,100+3*s,0))
            self.assertEqual(p['stop_reason'],'BE_STOP')
            self.assertGreaterEqual(exit_value(p,p['sl'],Q)[2],0)
            manage(p,Q,Bar(180,100+4*s,100+4*s,100+4*s,100+4*s,0),100+2*s)
            self.assertEqual(p['stop_reason'],'PROFIT_LOCK_STOP')
            old=p['sl']
            manage(p,Q,Bar(240,100+3*s,100+3*s,100+3*s,100+3*s,0),100+s)
            self.assertEqual(p['sl'],old)
            point=p['sl']-.01*s
            reason=manage(p,Q,Bar(300,point,110,90,100,0))
            self.assertEqual(reason,'PROFIT_LOCK_STOP')
            self.assertAlmostEqual(p['net'],s*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee']-p['funding'])
            p=trade(s);mid=p['sl']+.005*s
            bid,ask=mid-.01,mid+.01
            event=apply(dict(p,opened=1),Q,[2000,2010,bid,ask],None)
            self.assertEqual(event['action'],'STOP')

class SnapshotPointProtection(TestCase):
    def point(self,side,bid,ask,last,enabled,*,asof=None,fast=None,manual=False,after=None):
        from zenalgo import advance
        feed=Fixture(NOW)
        feed.settlements=lambda *_:[]
        p=dict(trade(side),opened=NOW-15,checked=NOW-1)
        q=dict(Q,bid=bid,ask=ask,price=last,asof=NOW-.1 if asof is None else asof,received=NOW)
        if after is not None:p['fast_events']=[dict(tick=[int(after*1000),int(after*1000),bid,ask])]
        with patch.dict(os.environ,{'MOON_SNAPSHOT_BBO_PROTECTION':'1' if enabled else '0'}):
            result=advance(p,'SOL_USDT',q,feed,None,manual,fast or ())
        return result,p

    def test_executable_stop_even_when_last_price_inside(self):
        for s in (-1,1):
            sl=trade(s)['sl'];mid=sl+.005*s
            a,_=self.point(s,mid-.01,mid+.01,mid,False)
            b,p=self.point(s,mid-.01,mid+.01,mid,True)
            self.assertFalse(a)
            self.assertTrue(b)
            self.assertEqual(p['reason'],'STOP')
            self.assertEqual(p['snapshot_exit_receipt']['quote_side'],'BID' if s>0 else 'ASK')
            self.assertAlmostEqual(p['net'],s*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee']-p['funding'])

    def test_tp_requires_executable_side_even_when_last_price_crosses(self):
        for s in (-1,1):
            tp=trade(s)['tp'];mid=tp+.005*s
            a,_=self.point(s,mid-.01,mid+.01,mid,False)
            b,p=self.point(s,mid-.01,mid+.01,mid,True)
            self.assertTrue(a)
            self.assertFalse(b)
            self.assertNotIn('exit',p)
            beyond=tp+.02*s
            b,p=self.point(s,beyond-.01,beyond+.01,beyond,True)
            self.assertTrue(b)
            self.assertEqual(p['reason'],'TAKE_PROFIT')

    def test_old_quote_falls_back_exactly_to_legacy(self):
        for s in (-1,1):
            sl=trade(s)['sl'];mid=sl+.005*s
            for options in (dict(asof=NOW-100),dict(asof=NOW-16),dict(after=NOW-.05),dict(manual=True)):
                a,p=self.point(s,mid-.01,mid+.01,mid,False,**options)
                b,q=self.point(s,mid-.01,mid+.01,mid,True,**options)
                self.assertEqual((a,p),(b,q))
