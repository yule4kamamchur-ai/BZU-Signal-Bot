import json
import unittest
from copy import deepcopy
from pathlib import Path

import zenalgo_config as C
from zenalgo_engine import size
from research.core12.execution_evidence import account, entry_witness, fee_stress, funds_asof, bar_touch, audit
from research.core12.recorded_path import RecordedBook

D='a'*64; REV='b'*40; START=1_000_000; END=2_000_000


def coverage(due=None):
    return {k:dict(digest=D,start=START-10000,end=END-1,verified_ms=END,due=list((due or {}).get(k,[]))) for k in C.SYMBOLS}


def spec(**values):
    return dict(dict(digest=D,tick=.01,contract=1.,step=.01,min_qty=.01,max_qty=100.,max_lev=5,fee=.0006,enabled=True,
                     effective_from=START-1000,effective_to=END,known_ms=START-1000),**values)


def signal(k,side=1,ex=START,cid='a',**values):
    return dict(dict(symbol=k,candidate_id=cid,decision_known_ms=ex-1,decision_digest=D,revision=REV,
                     side=side,sl=(98. if side==1 else 102.),tp=(104. if side==1 else 96.),risk_target=2.5),**values)


def event(k='SOL_USDT',ex=START,bid=100.,ask=100.01,seq=0,candidates=None,**values):
    return dict(dict(id=k+str(seq),kind='QUOTE',checked_ms=ex+30,source='MEXC_WS_BBO_RECORDED',digest=D,
                     symbol=k,tick=[ex,ex+20,bid,ask],seq=seq,epoch='session',spec=spec(),
                     trail=100.5,trail_known_ms=ex-60,candidates=candidates or []),**values)


class RecordedPath(unittest.TestCase):
    def book(self,due=None):return RecordedBook(coverage(due),cutoff_ms=END)

    def open(self,b,k='SOL_USDT',side=1):
        self.assertEqual('QUOTE_MODELED',b.event(event(k,candidates=[signal(k,side)])))
        self.assertIn(k,b.positions)

    def test_stop_gap_and_same_symbol_non_reopen(self):
        b=self.book();self.open(b)
        p=deepcopy(b.positions['SOL_USDT']);q=event(ex=START+1000,bid=97.5,ask=97.51,seq=1,candidates=[signal('SOL_USDT',ex=START+1000,cid='b')])
        self.assertEqual('QUOTE_MODELED',b.event(q));r=b.result()
        self.assertEqual(r['closed_prefix'][0]['reason'],'STOP')
        self.assertLess(r['closed_prefix'][0]['net'],-p['risk']) # observed adverse gap is not capped artificial loss
        self.assertEqual(r['rejected']['SAME_SYMBOL_OR_CLOSE'],1)
        self.assertIsNone(r['full_net']);self.assertIsNotNone(r['flat_processed_prefix_net'])

    def test_midpoint_target_not_executable(self):
        b=self.book();self.open(b)
        self.assertEqual('QUOTE_MODELED',b.event(event(ex=START+1000,bid=103.99,ask=104.03,seq=1)))
        self.assertIn('SOL_USDT',b.positions);self.assertFalse(b.closed)
        self.assertEqual('QUOTE_MODELED',b.event(event(ex=START+1500,bid=104.01,ask=104.02,seq=2)))
        self.assertEqual('TAKE_PROFIT',b.closed[0]['reason'])

    def test_shared_two_slots_and_funded_margin(self):
        b=self.book();self.open(b)
        self.assertEqual('QUOTE_MODELED',b.event(event('LTC_USDT',ex=START+200,candidates=[signal('LTC_USDT',ex=START+200,cid='c')])))
        self.assertEqual('QUOTE_MODELED',b.event(event('APT_USDT',ex=START+300,candidates=[signal('APT_USDT',ex=START+300,cid='d')])))
        self.assertEqual(len(b.positions),2);self.assertLessEqual(b.result()['max_observed_reserved_risk'],5)
        self.assertEqual(b.rejected['SLOTS'],1);self.assertIsNone(b.result()['full_net'])

    def test_funding_paid_once_both_sides(self):
        for side in (1,-1):
            with self.subTest(side=side):
                due=START+1000;b=self.book({'SOL_USDT':[due]});self.open(b,side=side)
                p=b.positions['SOL_USDT'];qty=p['qty'];f=dict(id='f',kind='FUNDING',symbol='SOL_USDT',settled_ms=due,
                    received_ms=due+10,checked_ms=due+15,source='MEXC_SETTLEMENT_RECORDED',digest=D,rate=.001,mark=100.)
                self.assertEqual('FUNDING_RECORDED',b.event(f));self.assertAlmostEqual(p['funding'],side*qty*.1)
                self.assertEqual('QUOTE_MODELED',b.event(event(ex=START+1500,seq=1,bid=100.,ask=100.01)))
                self.assertEqual(len(b.positions['SOL_USDT']['funding_events']),1)
                self.assertEqual(b.event(dict(f,id='f2',received_ms=START+1600,checked_ms=START+1610)),'SETTLEMENT_RECEIPT')
                self.assertAlmostEqual(b.positions['SOL_USDT']['funding'],side*qty*.1)

    def test_funding_missing_censors_no_artificial_zero(self):
        b=self.book({'SOL_USDT':[START+1000]});self.open(b)
        self.assertEqual('SETTLEMENT_NOT_AVAILABLE',b.event(event(ex=START+1500,seq=1,bid=105.,ask=105.01)))
        self.assertEqual(b.result()['status'],'CENSORED_HOLD');self.assertFalse(b.closed);self.assertIsNone(b.result()['full_net'])
        self.assertIn('SOL_USDT',b.positions)

    def test_gap_or_duplicate_censors_and_does_not_release(self):
        for item,reason in [(event(ex=START+2100,seq=1,bid=97.,ask=97.01),'BBO_PATH_GAP'),
                            (event(ex=START+1000,seq=2),'SEQUENCE_GAP_OR_DUPLICATE'),
                            (event(ex=START+1000,seq=1,id='SOL_USDT0'),'DUPLICATE_EVENT')]:
            with self.subTest(why=reason):
                b=self.book();self.open(b);self.assertEqual(b.event(item),reason)
                self.assertFalse(b.closed);self.assertIn('SOL_USDT',b.positions)
                self.assertIsNone(b.result()['full_net'])

    def test_future_decision_and_atomicity(self):
        b=self.book();valid=signal('SOL_USDT');late=signal('SOL_USDT',cid='future',decision_known_ms=START+1)
        self.assertEqual('CANDIDATE_CLOCK_OR_ID',b.event(event(candidates=[valid,late])))
        self.assertFalse(b.positions);self.assertFalse(b.candidates);self.assertFalse(b.closed)
        b=self.book();self.assertEqual('SPEC_INVALID',b.event(event(spec=spec(known_ms=START+1))))

    def test_future_trail_and_stale_cross_asset_mark(self):
        b=self.book();self.open(b)
        self.assertEqual('TRAIL_UNAVAILABLE_OR_FUTURE',b.event(event(ex=START+500,seq=1,trail_known_ms=START+501)))
        b=self.book();self.open(b)
        self.assertEqual('HELD_MARK_STALE',b.event(event('LTC_USDT',ex=START+2100,candidates=[signal('LTC_USDT',ex=START+2100,cid='b')])))

    def test_coverage_unknown_and_closed_prefix_is_not_full_result(self):
        with self.assertRaisesRegex(ValueError,'FUNDING_COVERAGE'):RecordedBook({},cutoff_ms=END)
        broken=coverage();broken['SOL_USDT']['due']=[START+1000]*2
        with self.assertRaisesRegex(ValueError,'FUNDING_COVERAGE'):RecordedBook(broken,cutoff_ms=END)
        b=self.book();self.assertIsNone(b.result()['full_net']);self.assertIsNone(b.result()['observed_prefix_mdd']);self.open(b);self.assertIsNone(b.result()['full_mdd']);self.assertEqual(b.result()['open_right_censored'],['SOL_USDT'])


class NativeWitness(unittest.TestCase):
    def test_native_entry_exact_and_future_or_stale_rejected(self):
        q=spec();q.update(bid=100.,ask=100.01,price=100.005,asof=999.7,received=999.8)
        d=dict(side=1,sl=98.,tp=104.,risk_target=2.5);p=size(d,q,100.)
        p.update(symbol='SOL_USDT',opened=1000,signal=dict(sl=98.,tp=104.,execution_review=dict(at=999.9,exchange=999.85,received=999.86,bid=q['bid'],ask=q['ask'],price=q['price'],via='push.depth.full'),
                 data_quality=dict(decision_timestamp=999.82,execution_timestamp=999.9,quality='OK'),engine={'sides':{'1':{'regime':{'risk':2.5}}}}))
        out=entry_witness(p,q,100.);self.assertEqual(out['state'],'NATIVE_PAPER_ENTRY_MODEL_RECONCILED');self.assertTrue(all(out['match'].values()))
        late=deepcopy(p);late['signal']['execution_review']['received']=1001
        self.assertEqual(entry_witness(late,q,100.)['state'],'UNKNOWN')
        fake=deepcopy(p);fake['risk']+=.01
        self.assertEqual(entry_witness(fake,q,100.)['state'],'MISMATCH')

    def test_funding_ledger_clock_and_fee_stress(self):
        p=dict(opened=100,entry=100.,exit=90.,qty=2.,net=-20.,funding=.2,funding_events=[dict(at=110,cost=.2,rate=.001)])
        self.assertTrue(funds_asof(p,120));self.assertFalse(funds_asof(p,109))
        p['funding_events']*=2;self.assertFalse(funds_asof(p,120));self.assertAlmostEqual(fee_stress(p,.0006),-20.228)

    def test_chart_stop_first_only_never_financial(self):
        p=dict(side=1,opened=180,entry=100,sl=98,tp=104)
        self.assertEqual(bar_touch(p,[240,100,105,97,101],300001,300002),'STOP_FIRST_CHART_PROXY')
        self.assertEqual(bar_touch(p,[120,100,105,97,101],180001,180002),'ENTRY_BAR_UNRESOLVED')
        self.assertEqual(bar_touch(p,[240,100,105,97,101],299999,300002),'UNRESOLVED_BAR')
        self.assertEqual(bar_touch(dict(p,side=0),[240,100,105,97,101],300001,300002),'UNRESOLVED_BAR')
        self.assertEqual(bar_touch(dict(p,sl=-1),[240,100,105,97,101],300001,300002),'UNRESOLVED_BAR')
        self.assertEqual(bar_touch(dict(p,sl=101),[240,100,105,97,101],300001,300002),'UNRESOLVED_BAR')
        self.assertEqual(bar_touch(dict(p,sl=101,initial_sl=98,stop_reason='PROFIT_LOCK_STOP'),[240,100,105,97,101],300001,300002),'STOP_FIRST_CHART_PROXY')
        self.assertEqual(bar_touch(dict(p,opened=240),[240,100,105,97,101],300001,300002),'ENTRY_BAR_UNRESOLVED')

    def test_frozen_native_results_and_gap_reject(self):
        data=json.loads((Path(__file__).parent/'research/core12/execution_results.json').read_text())
        self.assertEqual(data['counts']['new_recorded_admissions'],1);self.assertEqual(data['counts']['new_recorded_closures'],1)
        self.assertEqual(data['counts']['observations'],35);self.assertFalse(data['violations']);self.assertLessEqual(data['risk_peak'],C.RISK_CAP)
        self.assertTrue(all(data['actual_entries'][0]['match'].values()));self.assertTrue(all(data['actual_closures'][0]['match'].values()))
        self.assertEqual(data['full_independent_execution_replay']['status'],'UNKNOWN');self.assertIsNone(data['full_independent_execution_replay']['n'])
        with self.assertRaisesRegex(ValueError,'noncontiguous'):audit([('a','b',dict(updated=100)),('c','d',dict(updated=340))])


if __name__=='__main__':unittest.main()
