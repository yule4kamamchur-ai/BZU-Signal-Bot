"""CORE10.2 independent native moving-position risk acceptance (offline only)."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

import zenalgo as native
from zenalgo_delta import Bar
from zenalgo_engine import size
from zenalgo_owner_management import OwnerReplayFeed,ReplayEvidence
from test_zenalgo import Q
from research.mike_core101.owner_risk_contract import FixtureReplay,bbo


def position(side,*,opened=300,checked=360):
    p=size(dict(side=side,sl=100-2*side,tp=100+8*side),Q,100)
    p.update(symbol='SOL_USDT',opened=opened,checked=checked,mae=0.,mfe=0.)
    return p


def mark(side,seconds,favorable,*,spread=.02):
    px=100+side*favorable
    return [seconds*1000,seconds*1000+10,px-spread/2,px+spread/2]


def replay_evidence(p,tick,at,*,bars=(),settlements=(),**changes):
    data=dict(symbol=p['symbol'],opened=p['opened'],checked=p['checked'],bars=tuple(bars),bars_known_ms=at-1,
              settlements=tuple(settlements),funding_known_ms=at-1,funding_through=tick[0]//1000,funding_complete=True)
    return ReplayEvidence(**dict(data,**changes))


def fast_native(p,tick,trail,*,bars=(),settlements=()):
    """Call new authoritative owner-mode advance on complete fixture evidence.

    No synthetic observer event is supplied. The actual owner applies the
    executable side after native closed-bar/funding replay, retaining cursor.
    """
    q=bbo(Q,tick);at=tick[1]+90;old=len(p.get('fast_events',[]))
    evidence=replay_evidence(p,tick,at,bars=bars,settlements=settlements)
    feed=OwnerReplayFeed(p['symbol'],p,tick,at,evidence)
    result=native.advance(p,p['symbol'],q,feed,trail,False,owner_tick=tick,owner_at_ms=at)
    e=p['fast_events'][-1] if len(p.get('fast_events',[]))>old else None
    return result,e


class TestCore102NativeRisk(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict(os.environ,{'MOON_FAST_OWNER_ENABLED':'1','MOON_FAST_OWNER_MANAGEMENT_ENABLED':'1','MOON_CLOSE_CHRONOLOGY_TELEMETRY':'0','MOON_POSITION_REVIEW_V2':'0',
                                          'MOON_SNAPSHOT_BBO_PROTECTION':'0'})
        self.flags.start();self.addCleanup(self.flags.stop)

    def test_multiple_same_minute_protection_keeps_oldest_initial_stop(self):
        for side in(-1,1):
            with self.subTest(side=side):
                p=position(side);trail=100+3.2*side;initial=p['sl']
                result,e=fast_native(p,mark(side,364,3),trail)
                self.assertFalse(result);self.assertEqual(e['action'],'BE_STOP')
                self.assertEqual(p['fast_partial'],[360,initial,'STOP'])
                result,e=fast_native(p,mark(side,366,4),trail)
                self.assertFalse(result);self.assertEqual(e['action'],'PROFIT_LOCK_STOP')
                self.assertEqual(p['fast_partial'],[360,initial,'STOP'])
                self.assertEqual(p['checked'],366)
                # Ambiguous earlier adverse extremum never hit original SL;
                # later verified quotes and close stayed past protected level.
                # Applying BE backward to the full minute invents a closure.
                close=100+3.7*side
                b=Bar(360,100,104 if side>0 else 101,99 if side>0 else 96,close,1)
                result,_=fast_native(p,mark(side,421,3.7),trail,bars=[b])
                self.assertFalse(result);self.assertEqual(p['stop_reason'],'PROFIT_LOCK_STOP')
                self.assertNotIn('closed',p);self.assertEqual(p['checked'],421)

    def test_closed_bar_original_stop_wins_even_after_two_fast_upgrades(self):
        for side in(-1,1):
            with self.subTest(side=side):
                p=position(side);trail=100+3.2*side;initial=p['sl']
                self.assertFalse(fast_native(p,mark(side,364,3),trail)[0])
                self.assertFalse(fast_native(p,mark(side,366,4),trail)[0])
                # Conservative native ambiguity rule: original SL actually
                # touched at some point in completed bar. It must take priority
                # over the later protected stop, not relabel an original loss.
                close=100+3.7*side
                b=Bar(360,100,104 if side>0 else 103,97 if side>0 else 96,close,1)
                result,_=fast_native(p,mark(side,421,3.7),trail,bars=[b])
                self.assertTrue(result);self.assertEqual(p['reason'],'STOP')
                self.assertEqual(p['sl'],initial)
                self.assertAlmostEqual(p['net'],side*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee']-p['funding'])

    def test_authoritative_later_executable_bbo_crosses_profit_lock_exact_once(self):
        for side in(-1,1):
            with self.subTest(side=side):
                p=position(side);trail=100+3.2*side;qty=p['qty'];risk=p['risk'];margin=p['margin']
                self.assertFalse(fast_native(p,mark(side,364,3),trail)[0])
                be=p['sl'];self.assertEqual(p['stop_reason'],'BE_STOP')
                self.assertFalse(fast_native(p,mark(side,366,4),trail)[0])
                self.assertGreater(side*(p['sl']-be),0)
                # Fresh later bid (LONG)/ask (SHORT) crosses the actual PL;
                # midpoint remains slightly on protected side. Exact native
                # executable event is a valid terminal, unlike an old M1 low.
                level=p['sl'];mid=level+.005*side
                tick=[368000,368010,mid-.01,mid+.01]
                result,event=fast_native(p,tick,trail)
                self.assertTrue(result);self.assertEqual(event['action'],'PROFIT_LOCK_STOP')
                self.assertEqual(p['closed'],368.);self.assertEqual(p['reason'],'PROFIT_LOCK_STOP')
                self.assertEqual((p['qty'],p['risk'],p['margin']),(qty,risk,margin))
                self.assertEqual([v['action'] for v in p['fast_events']],['BE_STOP','PROFIT_LOCK_STOP','PROFIT_LOCK_STOP'])
                self.assertGreater(p['net'],0)
                self.assertAlmostEqual(p['net'],side*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee']-p['funding'])

    def test_actual_owner_tp_requires_executable_side_and_marks_current(self):
        for side in(-1,1):
            with self.subTest(side=side):
                p=position(side);risk=p['risk'];qty=p['qty'];target=p['tp']
                mid=target+.005*side
                t=[364000,364010,mid-.01,mid+.01]
                result,event=fast_native(p,t,None)
                self.assertFalse(result);self.assertNotIn('exit',p);self.assertIsNone(event)
                self.assertGreater(p['unrealized'],0)
                self.assertEqual(p['checked'],364);self.assertEqual(p['owner_last_bbo_ms'],364000)
                # True executable side now crosses the original target.
                beyond=target+.03*side;t=[366000,366010,beyond-.01,beyond+.01]
                result,event=fast_native(p,t,None)
                self.assertTrue(result);self.assertEqual(event['action'],'TAKE_PROFIT')
                self.assertEqual((p['risk'],p['qty']),(risk,qty))
                self.assertAlmostEqual(p['net'],side*(p['exit']-p['entry'])*qty-p['entry_fee']-p['exit_fee']-p['funding'])

    def test_actual_owner_stop_on_executable_side_when_midpoint_inside(self):
        for side in(-1,1):
            with self.subTest(side=side):
                p=position(side);mid=p['sl']+.005*side
                t=[364000,364010,mid-.01,mid+.01]
                result,event=fast_native(p,t,None)
                self.assertTrue(result);self.assertEqual(event['action'],'STOP')
                self.assertEqual(p['closed'],364.);self.assertEqual(p['checked'],364)
                self.assertAlmostEqual(p['net'],side*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee']-p['funding'])

    def test_actual_owner_refuses_reused_quote_and_missing_causal_prefix(self):
        for side in(-1,1):
            with self.subTest(side=side):
                p=position(side);t=mark(side,364,-.5)
                self.assertFalse(fast_native(p,t,None)[0]);before=deepcopy(p)
                for bad in (t,[t[0],t[1]+10,t[2],t[3]],[363900,364020,t[2],t[3]]):
                    with self.assertRaises(ValueError):fast_native(p,bad,None)
                    self.assertEqual(p,before)
                # Real minute rollover requires exact missing closed M1, no
                # synthetic forward fill and no cursor/risk change on hold.
                t=mark(side,421,-.5)
                with self.assertRaisesRegex(ValueError,'OWNER_BAR_FRONTIER'):fast_native(p,t,None)
                self.assertEqual(p,before)
                # Missing funding completeness cannot release an adverse slot.
                at=t[1]+90;bars=[Bar(360,100,100,100,100,1)]
                with self.assertRaisesRegex(ValueError,'OWNER_FUNDING_FRONTIER'):
                    OwnerReplayFeed(p['symbol'],p,t,at,replay_evidence(p,t,at,bars=bars,funding_complete=False))
                self.assertEqual(p,before)
                self.assertFalse(fast_native(p,t,None,bars=bars)[0]);self.assertEqual(p['checked'],421)

    def test_rollover_settlement_then_protection_native_net(self):
        # The old watch cannot certify a cross-hour fast event. Native owner
        # settles against known timestamp/open then makes its current decision.
        for side in(-1,1):
            with self.subTest(side=side):
                p=position(side,opened=3480,checked=3599);qty=p['qty'];before=deepcopy(p)
                t=mark(side,3601,-3)
                with self.assertRaisesRegex(ValueError,'OWNER_FUNDING_BOUNDARY'):
                    fast_native(p,t,None,bars=[Bar(3540,100,100,100,100,1)],settlements=[(3600,.001)])
                self.assertEqual(p,before)
                q=dict(Q,price=100-3*side,bid=100-3*side-.01,ask=100-3*side+.01)
                f=FixtureReplay(3601,{'SOL_USDT':[Bar(3540,100,100,100,100,1)]},{'SOL_USDT':[(3600,.001)]})
                self.assertTrue(native.advance(p,'SOL_USDT',q,f,None,False))
                self.assertEqual(p['reason'],'STOP');self.assertEqual(len(p['funding_events']),1)
                self.assertAlmostEqual(p['funding'],side*qty*q['price']*.001)
                self.assertAlmostEqual(p['net'],side*(p['exit']-p['entry'])*qty-p['entry_fee']-p['exit_fee']-p['funding'])


if __name__=='__main__':unittest.main()
