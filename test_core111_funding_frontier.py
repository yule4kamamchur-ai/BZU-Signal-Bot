"""Receipt verification + actual native settlement/replay regressions, no network."""
from copy import deepcopy
from dataclasses import replace
import json
import os
import unittest
from unittest.mock import patch

from zenalgo import advance
from zenalgo_delta import Bar
from zenalgo_engine import size
from zenalgo_fast_source import funding_url
from zenalgo_market import Market
from zenalgo_owner_frontier import (
    FLAG, NATIVE_FLAG, ClosedM1, Schedule, FundingHistory, Frontier,
    evidence_fields, make_evidence,
)
from zenalgo_owner_management import OwnerReplayFeed, ReplayEvidence
from test_zenalgo import Q

K='SOL_USDT'
S='MEXC_CONTRACT_FUNDING_SCHEDULE'
H='MEXC_CONTRACT_FUNDING_HISTORY'
M='MEXC_CONTRACT_REST_KLINE_CLOSED'


def position(side=1,opened=3610,checked=3660):
    p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
    p.update(symbol=K,opened=opened,checked=checked,mae=0.,mfe=0.)
    return p


def same_hour():
    tick=[3723800,3723900,99.99,100.01]
    at=3724100
    before=Schedule(K,S,3605000,3605100,7200000,1)
    after=Schedule(K,S,3723900,3724000,7200000,1)
    page=FundingHistory(K,H,3660100,3660200,((3600000,'.001'),))
    bars=ClosedM1(K,M,3720100,3720200,(Bar(3660,100,100.02,99.98,100,1),))
    return tick,at,Frontier(bars,before,after,page)


def midnight(missed=False):
    tick=[86403800,86403900,99.99,100.01]
    at=86404100
    before=Schedule(K,S,86340000,86340100,86400000,1)
    after=Schedule(K,S,86403900,86404000,90000000,1)
    rows=((82800000,'.001'),) if missed else ((82800000,'.001'),(86400000,'.002'))
    page=FundingHistory(K,H,86400100,86400200,rows)
    return tick,at,Frontier(None,before,after,page)


def market(rows,now):
    f=Market(now)
    f.funding_ms={}
    url=funding_url(K)
    # Use actual Market.settlements, mock only transport and candle response.
    def get(path,**kwargs):
        if path!='funding_rate/history':raise AssertionError('unexpected request')
        f.calls+=1
        f.cache[url]=dict(resultList=[dict(settleTime=t,fundingRate=r) for t,r in rows])
        f.receipts_ms[url]=now*1000+100
        return f.cache[url]
    f.get=get
    f.bars=lambda k,seconds,count:[Bar(t,100,100,100,100,1) for t in range(now//60*60-count*60,now//60*60,60)]
    return f


class OwnerFrontier(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{'MOON_FAST_OWNER_ENABLED':'1',
            'MOON_FAST_OWNER_MANAGEMENT_ENABLED':'1',FLAG:'1'},clear=True)
        self.flags.start();self.addCleanup(self.flags.stop)

    def test_same_hour_actual_native_replay_both_sides_and_restart(self):
        for side in (1,-1):
            p=position(side);t,at,f=same_hour()
            e=make_evidence(K,p,t,at,f)
            self.assertEqual(e.settlements,())
            r=OwnerReplayFeed(K,p,t,at,e)
            self.assertFalse(advance(p,K,Q,r,None,False,owner_tick=t,owner_at_ms=at))
            self.assertEqual(p['checked'],3723)
            self.assertEqual(p['funding_events'],[])
            self.assertEqual(p['funding'],0)
            self.assertEqual(p['owner_last_bbo_ms'],t[0])
            # persisted position, next actual quote within same open minute
            p=json.loads(json.dumps(p));t=[3725800,3725900,99.99,100.01];at=3726100
            f=replace(f,bars=None,schedule_after=replace(f.schedule_after,
                exchange_ms=3725900,received_ms=3726000))
            e=make_evidence(K,p,t,at,f)
            r=OwnerReplayFeed(K,p,t,at,e)
            self.assertFalse(advance(p,K,Q,r,None,False,owner_tick=t,owner_at_ms=at))
            self.assertEqual(p['checked'],3725)
            self.assertEqual(p['funding_events'],[])

    def test_flag_requires_source_proof_and_matching_native_fields(self):
        p=position();t,at,f=same_hour()
        e=make_evidence(K,p,t,at,f)
        cases=(replace(e,frontier=None),replace(e,settlements=((3700,.001),)),
            replace(e,funding_known_ms=e.funding_known_ms-1),replace(e,bars_known_ms=e.bars_known_ms+1))
        for bad in cases:
            with self.assertRaisesRegex(ValueError,'OWNER_FRONTIER'):
                OwnerReplayFeed(K,p,t,at,bad)
        with patch.dict(os.environ,{FLAG:'0'}):
            r=OwnerReplayFeed(K,p,t,at,replace(e,frontier=None))
            self.assertEqual(r.now,3723)
            with self.assertRaisesRegex(ValueError,'OWNER_FRONTIER_OFF'):
                make_evidence(K,p,t,at,f)

    def test_missing_or_future_candle_wrong_identity_or_incomplete_prefix(self):
        p=position();t,at,f=same_hour()
        for bad in (replace(f,bars=None),
            replace(f,bars=replace(f.bars,symbol='BTC_USDT')),
            replace(f,bars=replace(f.bars,requested_ms=3719999)),
            replace(f,bars=replace(f.bars,received_ms=at+1)),
            replace(f,bars=replace(f.bars,bars=(Bar(3600,100,101,99,100,1),))),
            replace(f,bars=replace(f.bars,bars=(Bar(3660,100,101,99,100,1),)*2)),
            replace(f,bars=replace(f.bars,bars=(Bar(3660,100,99,98,100,1),))),
            replace(f,bars=replace(f.bars,source='MEXC_WS_UNCONFIRMED'))):
            with self.assertRaisesRegex(ValueError,'OWNER_FRONTIER_M1'):
                make_evidence(K,p,t,at,bad)

    def test_schedule_stale_change_wrong_symbol_missing_history_and_duplicate_conflict(self):
        p=position();t,at,f=same_hour()
        bad=(
            replace(f,schedule_after=replace(f.schedule_after,exchange_ms=t[0]-1)),
            replace(f,schedule_before=replace(f.schedule_before,received_ms=p['opened']*1000+1)),
            replace(f,schedule_after=replace(f.schedule_after,cycle_hours=2,next_ms=10800000)),
            replace(f,schedule_after=replace(f.schedule_after,next_ms=3600000)),
            replace(f,schedule_after=replace(f.schedule_after,symbol='BTC_USDT')),
            replace(f,history=replace(f.history,rows=())),
            replace(f,history=replace(f.history,rows=((3600000,'.001'),(3600000,'.002')))),
            replace(f,history=replace(f.history,rows=((3600000,'.001'),(3600001,'.001')))),
            replace(f,history=replace(f.history,rows=((3600000,'NaN'),))),
        )
        for b in bad:
            with self.assertRaisesRegex(ValueError,'OWNER_FRONTIER'):
                make_evidence(K,p,t,at,b)

    def test_midnight_actual_history_prefix_verified_but_owner_handoff_preserved(self):
        p=position(opened=86350,checked=86399);t,at,f=midnight()
        e=make_evidence(K,p,t,at,f)
        self.assertEqual(e.settlements,((86400,.002),))
        with self.assertRaisesRegex(ValueError,'OWNER_FUNDING_BOUNDARY'):
            OwnerReplayFeed(K,p,t,at,e)
        self.assertEqual(p['funding_events'],[])
        # Missing scheduled row cannot be interpreted as zero funding.
        t,at,f=midnight(True)
        with self.assertRaisesRegex(ValueError,'SCHEDULE_HISTORY_MISMATCH'):
            make_evidence(K,p,t,at,f)

    def test_verified_other_stop_survives_missing_funding_no_slot_reuse(self):
        from zenalgo_fast_owner import manage_account, Lease, state_digest, process_batch
        from test_core102_owner_management import sample_with_held, base
        from zenalgo_engine import exit_value
        st,p=sample_with_held()
        shift=3600
        st['updated']+=shift
        st['fast_owner_scan']['parent']=st['updated']
        p['opened']+=shift; p['checked']+=shift
        d=st['rows']['Y']
        p2=size(dict(d,risk_target=2.25),d['quote'],100.)
        p2.update(symbol='Z',opened=p['opened'],checked=p['checked'])
        p2['unrealized']=exit_value(p2,d['quote']['price'],d['quote'])[2]
        # Existing held fixture uses a risk target of 3; <=5 across both.
        st['positions']['Z']=p2;st['rows']['Z']=deepcopy(d)
        if sum(x['risk'] for x in st['positions'].values())>5:
            p=size(dict(d,risk_target=2.5),d['quote'],100.)
            p.update(symbol='Y',opened=p2['opened'],checked=p2['checked'])
            p['unrealized']=exit_value(p,d['quote']['price'],d['quote'])[2]
            st['positions']['Y']=p
        at=(st['updated']+4)*1000+100
        yy=base.row_book('Y',at-300,at-200,p['sl']-.02,p['sl']+.02)
        zz=base.row_book('Z',at-300,at-200,p2['sl']-.02,p2['sl']+.02)
        tick=[yy[x] for x in ('timestamp','received','bid1','ask1')]
        before=Schedule('Y',S,3605000,3605100,7200000,1)
        after=Schedule('Y',S,tick[0]+100,tick[0]+200,7200000,1)
        f=Frontier(None,before,after,FundingHistory('Y',H,3606000,3606100,((3600000,'.001'),)))
        e=make_evidence('Y',p,tick,at,f)
        # Z has a genuine fresh STOP quote but missing funding evidence.
        held=deepcopy(st['positions']['Z'])
        lease=base.lease(st,acquired=at-1100)
        state,account,info=manage_account(st,lease,{'Y':yy,'Z':zz},
            {'Y':e,'Z':replace(e,symbol='Z',frontier=None)},at,{},
            parent=lease.parent,revision=lease.revision)
        self.assertEqual(info['status'],'PROTECTIVE_ONLY_PARTIAL')
        self.assertIsNone(account)
        self.assertEqual(state['closed'][-1]['symbol'],'Y')
        self.assertEqual(state['closed'][-1]['reason'],'STOP')
        self.assertEqual(state['positions'],{'Z':held})
        self.assertEqual(state['stats']['equity'],None)
        self.assertEqual(state['stats']['free'],None)
        self.assertEqual(state['mdd'],st['mdd'])
        current=Lease(lease.parent,lease.revision,state_digest(state),lease.updated,lease.acquired_ms)
        cand,result=process_batch(state,base.feed(state),current,None,{},lambda:at,{},
                                  parent=lease.parent,revision=lease.revision)
        self.assertIsNone(cand)
        self.assertEqual(result['status'],'ACCOUNT_UNVERIFIED')

    def test_exact_duplicate_idempotent_not_offhour_or_future(self):
        p=position(opened=86350,checked=86399);t,at,f=midnight()
        f=replace(f,history=replace(f.history,rows=f.history.rows+((86400000,'.0020'),)))
        self.assertEqual(make_evidence(K,p,t,at,f).settlements,((86400,.002),))
        f=replace(f,history=replace(f.history,rows=f.history.rows+((86400000,'.003'),)))
        with self.assertRaisesRegex(ValueError,'SETTLEMENT_CONFLICT'):
            make_evidence(K,p,t,at,f)


class NativeContinuity(unittest.TestCase):
    def test_native_midnight_settlement_once_both_sides_and_json_restart(self):
        for side in (1,-1):
            p=position(side,86350,86399)
            rows=((82800000,'.001'),(86400000,'.002'))
            with patch.dict(os.environ,{NATIVE_FLAG:'1'},clear=True):
                f=market(rows,86401)
                self.assertFalse(advance(p,K,Q,f,None,False))
                self.assertEqual(f.calls,1)
                expected=side*p['qty']*Q['price']*.002
                self.assertAlmostEqual(p['funding'],expected)
                self.assertEqual(len(p['funding_events']),1)
                old=json.loads(json.dumps(p))
                f=market(rows,86403)
                self.assertFalse(advance(old,K,Q,f,None,False))
                self.assertEqual(old['funding_events'],p['funding_events'])
                self.assertEqual(old['funding'],p['funding'])

    def test_actual_native_stop_before_vs_after_midnight_settlement(self):
        rows=((82800000,'.001'),(86400000,'.002'))
        with patch.dict(os.environ,{NATIVE_FLAG:'1'},clear=True):
            for side in (1,-1):
                # The fully closed 23:59 bar touches SL before funding at 00:00.
                p=position(side,86280,86340)
                f=market(rows,86403)
                lo,hi=((p['sl']-.1,100.02) if side==1 else (99.98,p['sl']+.1))
                f.bars=lambda _k,_sec,_count:[Bar(86340,100,hi,lo,100,1)]
                self.assertTrue(advance(p,K,Q,f,None,False))
                self.assertEqual(p['reason'],'STOP')
                self.assertEqual(p['funding_events'],[])
                self.assertEqual(p['funding'],0)
                self.assertEqual(p['closed'],86340)
                before_net=p['net']
                self.assertAlmostEqual(before_net,side*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee'])
                # At the 00:00 bar, settlement is due before the protective hit.
                p=position(side,86350,86399)
                f=market(rows,86461)
                lo,hi=((p['sl']-.1,100.02) if side==1 else (99.98,p['sl']+.1))
                f.bars=lambda _k,_sec,_count:[Bar(86400,100,hi,lo,100,1)]
                self.assertTrue(advance(p,K,Q,f,None,False))
                self.assertEqual(p['reason'],'STOP')
                self.assertEqual(p['closed'],86400)
                self.assertEqual(len(p['funding_events']),1)
                self.assertAlmostEqual(p['funding'],side*p['qty']*100*.002)
                self.assertAlmostEqual(p['net'],side*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee']-p['funding'])
                self.assertAlmostEqual(p['net'],before_net-p['funding'])

    def test_late_provider_row_silently_omitted_on_base_now_detected_without_mutation(self):
        p=position(1,86350,86399)
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(advance(p,K,Q,market(((82800000,'.001'),),86401),None,False))
            self.assertEqual(p['checked'],86401)
            self.assertFalse(p['funding_events'])
            later=deepcopy(p)
            rows=((82800000,'.001'),(86400000,'.002'))
            self.assertFalse(advance(later,K,Q,market(rows,86403),None,False))
            self.assertFalse(later['funding_events']) # actual prior code loses settlement
        before=deepcopy(p)
        with patch.dict(os.environ,{NATIVE_FLAG:'1'},clear=True):
            f=market(rows,86403)
            with self.assertRaisesRegex(ValueError,'LEDGER_PROVIDER_MISMATCH'):
                advance(p,K,Q,f,None,False)
            self.assertEqual(p,before)
            self.assertEqual(f.calls,1)

    def test_settlement_open_second_ambiguous_guard_before_mutation(self):
        for side in (1,-1):
            p=position(side,86400,86399)
            rows=((82800000,'.001'),(86400000,'.002'))
            before=deepcopy(p)
            with patch.dict(os.environ,{NATIVE_FLAG:'1'},clear=True):
                f=market(rows,86401)
                with self.assertRaisesRegex(ValueError,'ENTRY_SETTLEMENT_TIE'):
                    advance(p,K,Q,f,None,False)
                self.assertEqual(p,before)
                self.assertEqual(f.calls,1)


if __name__=='__main__':unittest.main()
