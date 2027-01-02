"""Adversarial offline checks for PAPER evidence handling. No market IO."""
import copy
import hashlib
import json
from unittest import TestCase
from unittest.mock import patch

from research.core13.audit import (
    FLAGS, START, archive_window, cohort, encoded, metrics, model_exit,
    verify_prints, interval, strict, classify_regime)
from test_moon_late_funding import Feed, position, Q, FLAG
from zenalgo import advance
from zenalgo_core import sequence
from zenalgo_v3 import advance_setup


def seal(row):
    row.pop('sha256',None)
    row['sha256']=hashlib.sha256(encoded(row)).hexdigest()
    return row


def sample():
    history=[]
    minutes={}
    for t in range(60,900,60):
        end=(t+60)*1000
        bar=[2,3,1,2,10]
        history.append(dict(at=t+60,buy=8,sell=2,trades=10,ohlcv=bar,via='REST',
                            known_ms=end,flow_received_ms=end,valid=True,coverage=1.,delta=6))
        trades=[[str(t+i),t*1000+i,1 if i<8 else 2,1,2] for i in range(10)]
        minutes[str(t)]=seal(dict(minute=t,symbol='A',contract=1,ohlcv=bar,prints=trades,
                                  observed_ms=end,m1_received_ms=end,native_known_ms=end,
                                  deals_received_ms=end,native_strict=True))
    return history,minutes


class Evidence(TestCase):
    def test_id_time_and_amount(self):
        for variant in ('duplicate','future','quantity','digest','wrong_minute'):
            h,m=sample()
            obj=m['60']
            if variant=='duplicate':
                obj['prints'][0][0]=m['120']['prints'][0][0]
            elif variant=='future':
                obj['deals_received_ms']=900001
            elif variant=='quantity':
                obj['prints'][0][3]=10
            elif variant=='wrong_minute':
                obj['prints'][0][1]=120000
            seal(obj)
            if variant=='digest':
                obj['sha256']=''
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verify_prints('A',m,900000,{r['at']:r for r in h},1)

    def test_archive_can_retain_only_past_full_receipts(self):
        h,m=sample()
        d={'data_quality':{'decision_timestamp':900},'quote':{'contract':1}}
        cache={}
        def replay():
            return archive_window(cache,'A',{'oi':{'minutes':m}},h,d)
        self.assertEqual(replay(),'strict')
        m['60']={'status':'CAP'}
        self.assertEqual(replay(),'strict')
        self.assertEqual(archive_window({},'A',{'oi':{'minutes':m}},h,d),'incomplete')
        m['60']={'status':'CONFLICT'}
        self.assertEqual(replay(),'incomplete')
        m['60']={'status':'CAP'}
        self.assertEqual(replay(),'incomplete')

    def test_quotes_reject_ties(self):
        def q(ms):
            return seal(dict(exchange_ms=ms,received_ms=ms+10,symbol='A',oi=10,price=2))
        a,b=q(60000),q(60020)
        with self.assertRaisesRegex(ValueError,'boundary'):
            interval('A',[dict(proof=a),dict(proof=b),{}],{60:[['id',60000,1,2,2]]},
                     dict(start=a,end=b,source_known_ms=61000,known_ms=61000),62000)

    def test_strict_receipts(self):
        r=sample()[0][-1]
        self.assertTrue(strict(r,900000))
        for edits in [dict(via='PROXY'),dict(flow_received_ms=899999),
                      dict(known_ms=900001),dict(coverage=.8),dict(disputed=True),
                      dict(trades=9),dict(delta=5),dict(first_verified_ms=900001)]:
            with self.subTest(edits=edits):
                self.assertFalse(strict(dict(r,**edits),900000))

    def test_cohort_by_entry_not_close(self):
        p=dict(opened=START-1,closed=START+1,signal={'defensive_admission':dict(flags=FLAGS,reasons=[])})
        self.assertEqual(cohort(p),'prior')
        self.assertEqual(cohort(dict(p,opened=START)),'btc_only')
        self.assertEqual(cohort(dict(p,opened=START,signal={})),'unverified')
        self.assertIsNone(metrics([])['pf'])
        self.assertEqual(metrics([dict(net=n,closed=i) for i,n in enumerate([1,-3,5])])['without_best'],-2)

    def test_bbo_both_sides_and_no_lookahead(self):
        q=dict(bid=99,ask=101,asof=51,received=52,tick=.1,fee=.001)
        p=dict(side=1,entry=100,entry_fee=.2,qty=2,closed=70,
               funding_events=[dict(at=51,cost=.4),dict(at=53,cost=10)])
        for sign,fill in [(1,98.9),(-1,101.1)]:
            p['side']=sign
            self.assertAlmostEqual(model_exit(p,q,50),(fill-100)*2*sign-.2-.4-fill*.002)
        for changes in [dict(asof=50),dict(received=70),dict(ask=98),dict(received=49)]:
            self.assertIsNone(model_exit(p,dict(q,**changes),50))

    def test_regime_priority_and_boundary(self):
        d=dict(data_quality=dict(quality='OK'),trend=dict(regime='FLAT'),
               engine=dict(tilt=.055,flow=dict(vector='CLIMAX')),
               suite=dict(modules={'Waves':dict(metrics=dict(low=-53,high=0)),
                                   'Squeeze':dict(metrics=dict(research_v2=dict(expansion=1,width_atr=4.5)))}))
        x=d['suite']['modules']['Squeeze']['metrics']['research_v2']
        self.assertEqual(classify_regime(d),'EXPANSION')
        x['expansion']=0
        self.assertEqual(classify_regime(d),'SQUEEZE')
        x['width_atr']=4.51
        self.assertEqual(classify_regime(d),'EXHAUSTION')
        d['engine']['flow']['vector']='NONE'
        self.assertEqual(classify_regime(d),'RANGE')
        d['engine']['tilt']=.056
        self.assertEqual(classify_regime(d),'TRANSITION')
        for label,tilt,result in [('BULL',1,'TREND_UP'),('BEAR',-1,'TREND_DOWN')]:
            d['trend']['regime']=label
            d['engine']['tilt']=tilt
            self.assertEqual(classify_regime(d),result)


class Restart(TestCase):
    def test_pending_duplicate_after_two_restarts(self):
        with patch.dict('os.environ',{FLAG:'1'}):
            for side in (1,-1):
                p=position(side)
                advance(p,'X',Q,Feed(3662),None,False)
                advance(p,'X',Q,Feed(3721,[(3600,.001)]*2,missing=True),None,False)
                self.assertEqual(p['funding_recovery']['pending'][0]['reason'],'PRICE_UNKNOWN')
                self.assertFalse(p['funding_events'])
                for at in (3781,3841):
                    p=json.loads(json.dumps(p))
                    advance(p,'X',Q,Feed(at,[(3600,.001)]*2),None,False)
                    self.assertEqual(len(p['funding_events']),1)
                    self.assertAlmostEqual(p['funding'],side*101*.001*p['qty'])

    def test_memory_survives_restart_but_not_route_substitution_or_expiry(self):
        z=dict(name='W',lo=1,hi=2,tests=0)
        a=dict(strategy_id='Starter',signal_family='PBV',direction=1,zone=z,buffer=.1,
               current_state='ZONE_IDENTIFIED',created_at=100,expires_at=1000,
               invalidation_level=.8,confirmation_timestamps={},state_history=[])
        advance_setup(a,180,120,1.5,True,True,None,None,['OI'],False,False)
        a=json.loads(json.dumps(a))
        advance_setup(a,300,240,1.5,True,False,True,True,[],True,False)
        self.assertEqual(a['current_state'],'READY')
        self.assertEqual(a['zone']['tests'],1)
        a['watch_ready']=True
        p=dict(system='Starter',family='PBV',side=1,zone=z)
        d=dict(trigger_bar=240,data_quality=dict(decision_timestamp=300,quality='OK'),
               oi=dict(valid=True),suite=dict(tape=dict(at=300,delta=2,valid=True),
               modules={'Engine':dict(metrics=dict(research_v2={'1':dict(tape_oi_vote=True)}))}))
        self.assertTrue(sequence(a,p,d,300))
        for changes in (dict(side=-1),dict(system='Orderflow'),dict(family='CV'),dict(zone=dict(z,hi=2.2))):
            self.assertFalse(sequence(a,dict(p,**changes),d,300))
        self.assertFalse(sequence(a,p,d,481))
        self.assertFalse(sequence(a,p,d,1000))
        self.assertFalse(sequence(dict(a,review_blocks=['PLAN']),p,d,300))
        before=copy.deepcopy(a)
        advance_setup(a,301,240,1.5,True,False,None,None,[],False,False)
        self.assertEqual(a,before)


class PassiveIsolation(TestCase):
    def test_same_cached_requests_and_projection(self):
        from zenalgo_fixture import Fixture
        from zenalgo import cycle, fresh
        from zenalgo_adapter import export
        from zenalgo_passive_data import KEY, FLAG as passive_flag

        def capture(value):
            feed=Fixture()
            env={k:str(int(v)) for k,v in FLAGS.items()}
            env[passive_flag]=value
            with patch.dict('os.environ',env), patch.object(feed,'request',wraps=feed.request) as send:
                s=cycle(fresh(),feed)
            s['mode']='FIXTURE'
            return s,send.call_args_list,export(s)

        off,a,old=capture('0')
        on,b,new=capture('1')
        self.assertTrue(a)
        self.assertEqual(a,b)
        self.assertNotIn(KEY,off)
        self.assertEqual(len(on[KEY]),7)
        self.assertNotIn(KEY,json.dumps(new))
        self.assertEqual(old[0]['zen']['stats'],new[0]['zen']['stats'])
        for field in ('closed','positions','used'):
            self.assertEqual(off[field],on[field])


class Reprice(TestCase):
    def test_ordi_two_routes_one_quote(self):
        from research.core13.audit import net_rr
        plan=dict(side=1,sl=2.246,tp=2.299)
        initial=dict(bid=2.266,ask=2.267,tick=.001,fee=0)
        self.assertAlmostEqual(net_rr(plan,initial),30/23)
        self.assertAlmostEqual(net_rr(plan,dict(initial,bid=2.268,ask=2.269)),28/25)
