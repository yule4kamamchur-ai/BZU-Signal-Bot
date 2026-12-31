"""Actual fast owner + advisory and snapshot guard flags together."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
import os
from test_core102_owner_risk_runtime import managed_fixture,lease,raw_pair,exact_source,HELD,REV,FLAGS
from zenalgo_fast_owner import manage_account

class TestOwnerPositionBridge(TestCase):
    def test_fast_price_receipt_does_not_forge_structural_update(self):
        for side in (-1,1):
            st=managed_fixture(side)
            p=st['positions'][HELD]
            p.update(health='VALID',reviewed_at=360,health_history=[[360,'VALID',[]]])
            original=deepcopy(st);l=lease(st,363500);raw=raw_pair(side,364100);ev=exact_source(st,raw,364100)
            with patch.dict(os.environ,{**FLAGS,'MOON_POSITION_REVIEW_V2':'0'}):
                off,_,_=manage_account(st,l,raw,ev,364100,{},parent=l.parent,revision=REV)
            with patch.dict(os.environ,{**FLAGS,'MOON_POSITION_REVIEW_V2':'1','MOON_SNAPSHOT_BBO_PROTECTION':'1'}),patch('zenalgo_position_review.snapshot_protection',side_effect=AssertionError('second owner point')):
                on,_,info=manage_account(st,l,raw,ev,364100,{},parent=l.parent,revision=REV)
            self.assertEqual(info['status'],'MANAGED_OWNER_CANDIDATE')
            current=on['positions'][HELD];r=current.pop('position_review')
            self.assertEqual(r['basis'],'PRICE_ONLY_FAST_BBO')
            self.assertFalse(r['automatic_exit'])
            self.assertEqual(r['price']['quote_basis'],'BBO_2S')
            self.assertEqual(r['price']['exchange_at'],364)
            self.assertEqual(r['structure_reviewed_at'],360)
            self.assertIn('FAST_INDICATORS_NOT_REFRESHED',r['missing'])
            self.assertEqual(on,off)
            self.assertEqual(st,original)

    def test_direct_stop_never_goes_through_snapshot_guard(self):
        for side in (-1,1):
            st=managed_fixture(side);l=lease(st,363500);raw=raw_pair(side,364100,stop=True)
            with patch.dict(os.environ,{**FLAGS,'MOON_POSITION_REVIEW_V2':'1','MOON_SNAPSHOT_BBO_PROTECTION':'1'}),patch('zenalgo_position_review.snapshot_protection',side_effect=AssertionError('second owner point')):
                result,_,_=manage_account(st,l,raw,exact_source(st,raw,364100),364100,{},parent=l.parent,revision=REV)
            self.assertNotIn(HELD,result['positions'])
            close=result['closed'][-1]
            self.assertEqual(close['close_chronology']['basis'],'VERIFIED_BBO')
            self.assertNotIn('snapshot_exit_receipt',close)

    def test_rollback_and_diagnostic_failure_do_not_abort_native_mark(self):
        st=managed_fixture(1);st['positions'][HELD]['position_review']={'old':True}
        l=lease(st,363500);raw=raw_pair(1,364100);ev=exact_source(st,raw,364100)
        with patch.dict(os.environ,{**FLAGS,'MOON_POSITION_REVIEW_V2':'0'}):
            off,_,_=manage_account(st,l,raw,ev,364100,{},parent=l.parent,revision=REV)
        with patch.dict(os.environ,{**FLAGS,'MOON_POSITION_REVIEW_V2':'1'}),patch(
                'zenalgo_position_review.refresh_fast_price',side_effect=ValueError('advisory failure')):
            on,_,_=manage_account(st,l,raw,ev,364100,{},parent=l.parent,revision=REV)
        self.assertEqual(on,off)
        self.assertNotIn('position_review',on['positions'][HELD])
        self.assertEqual(on['positions'][HELD]['checked'],364)
