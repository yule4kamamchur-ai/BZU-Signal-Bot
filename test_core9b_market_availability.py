"""CORE9B: combined observation availability must not backdate setup flow."""
import unittest
import os
from unittest.mock import patch
from zenalgo_delta import Bar
from zenalgo_data import update_history
from zenalgo_evidence import window
from zenalgo_v3 import setup, intermediate, advance_setup


def scenario(side=1,at=60):
    return setup('X','A','PBV',side,dict(name='VWAP',lo=99,hi=101),at,
                 dict(market_state='RANGE',data_quality={'quality':'OK'}),2)


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.flag=patch.dict(os.environ,{'MOON_CAUSAL_INTERMEDIATE_FLOW':'1'})
        self.flag.start();self.addCleanup(self.flag.stop)

    def test_default_off_preserves_current_behavior(self):
        a=scenario(); b=Bar(120,100,102,99,102,10)
        r=dict(at=180,valid=True,delta=10,flow_received_ms=179000,known_ms=302000)
        with patch.dict(os.environ,{'MOON_CAUSAL_INTERMEDIATE_FLOW':'0'}):
            intermediate(a,b,180,302,r)
            self.assertEqual(a['confirmation_timestamps'],{'touch':180,'reaction':180})
            a=scenario();r.pop('known_ms')
            intermediate(a,b,180,302,r)
        self.assertEqual(a['confirmation_timestamps'],{'touch':180,'reaction':180,'flow':180})
    def test_corrected_repeated_ws_cannot_backdate(self):
        h={}
        ws=dict(src='perp',at=120,k='X',buy=10,sell=0,n=10,lastReceived=179000)
        bad=Bar(120,100,102,99,101,8)
        good=Bar(120,100,102,99,102,10)
        update_history(h,[bad],[],[ws],'X',1,182,observed_ms=182000)
        self.assertEqual(h[180]['reason'],'COVERAGE')
        update_history(h,[good,Bar(180,102,103,101,102,1),
                          Bar(240,102,104,101,103,1)],[],[ws],'X',1,302,observed_ms=302000)
        receipt=h[180]
        self.assertEqual((receipt['flow_received_ms'],receipt['known_ms']), (179000,302000))
        self.assertIsNone(receipt.get('recovered_at'))
        self.assertTrue(receipt['valid'])
        a=scenario()
        intermediate(a,good,180,302,receipt)
        self.assertEqual(a['confirmation_timestamps'],{'touch':180,'reaction':180})
        self.assertFalse(a['sequence_confirmed'])
        self.assertEqual(window(h.values(),180,1,cutoff_ms=182000)['reason'],'NOT_YET_KNOWN')
        self.assertEqual(window(h.values(),180,1,cutoff_ms=302000)['delta'],10)

    def test_unknown_and_later_revision_fail_closed(self):
        b=Bar(120,100,102,99,102,10)
        for known in (None,True,0,180001,float('nan'),float('inf')):
            with self.subTest(known=known):
                a=scenario()
                r=dict(at=180,valid=True,delta=10,flow_received_ms=179000,first_verified_ms=179000)
                if known is not None:r['known_ms']=known
                intermediate(a,b,180,302,r)
                self.assertEqual(a['confirmation_timestamps'],{'touch':180,'reaction':180})

    def test_genuine_boundary_remains_available_both_sides(self):
        for side in (1,-1):
            with self.subTest(side=side):
                a=scenario(side)
                b=Bar(120,100,102,98,100+side*2,10)
                r=dict(at=180,valid=True,delta=10*side,flow_received_ms=179000,known_ms=180000)
                intermediate(a,b,180,302,r)
                self.assertEqual(a['confirmation_timestamps'],{'touch':180,'reaction':180,'flow':180})
                self.assertEqual(a['flow_close'],180)
                advance_setup(a,303,180,100,False,True,True,True,[],True,True)
                self.assertTrue(a['sequence_confirmed'])

    def test_archive_apt_sui_revision_cutoffs(self):
        # Frozen native states c3f4707b -> 57d12423 (APT), 1a03677d -> ccfa6b5e (SUI).
        # Replay exact archived aggregate volumes and candle geometry, not raw IDs.
        # Snapshot publication times are conservative fixture availability witnesses.
        records=(
            ('APT_USDT',.1,1798724520,10,92.9,8758.800000000001,
             (.3364,.3369,.3364,.3369,7033.200000000001),
             (.3364,.3369,.3364,.3368,8851.7),-8665.9),
            ('SUI_USDT',1,1798725960,23,140062,135981,
             (.5706,.5714,.5702,.5712,177835),
             (.5706,.5714,.5702,.5714,276043),4081),
        )
        for k,contract,end,n,buy,sell,old,new,dx in records:
            with self.subTest(k=k):
                h={};t=end-60
                ws=dict(src='perp',at=t,k=k,buy=buy/contract,sell=sell/contract,n=n)
                update_history(h,[Bar(t,*old)],[],[ws],k,contract,end+2)
                first=h[end].copy()
                self.assertFalse(first['valid'])
                self.assertEqual(first['reason'],'COVERAGE')
                update_history(h,[Bar(t,*new)],[],[ws],k,contract,end+122)
                self.assertTrue(h[end]['valid'])
                self.assertEqual(h[end]['first_observed_ms'],(end+2)*1000)
                self.assertEqual(h[end]['first_verified_ms'],(end+122)*1000)
                self.assertEqual(h[end]['revised_ms'],(end+122)*1000)
                self.assertEqual(h[end]['known_ms'],(end+122)*1000)
                self.assertEqual(window(h.values(),end,1,cutoff_ms=(end+2)*1000)['reason'],'NOT_YET_KNOWN')
                self.assertAlmostEqual(window(h.values(),end,1,cutoff_ms=(end+122)*1000)['delta'],dx)

    def test_thin_exact_does_not_gain_strict_trade_vote(self):
        # Native APT minute at 1798724460: six prints, exact original and repeat aggregate.
        h={};end=1798724460;bar=Bar(end-60,.336,.3365,.336,.3364,12667.900000000001)
        ws=dict(src='perp',at=end-60,k='APT_USDT',buy=11578,sell=115101,n=6)
        for now in (end+2,end+122):
            update_history(h,[bar],[],[ws],'APT_USDT',.1,now)
            self.assertFalse(h[end]['valid'])
            self.assertIsNone(h[end]['delta'])
            self.assertEqual(h[end]['reason'],'LOW_COUNT')
            self.assertAlmostEqual(h[end]['coverage'],1)
            self.assertIsNone(h[end].get('first_verified_ms'))
        self.assertEqual(window(h.values(),end,1,cutoff_ms=(end+122)*1000)['reason'],'LOW_COUNT')

