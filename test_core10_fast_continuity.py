"""CORE10 read-only observer continuity. No network or ledger writes."""
import json
import os
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zenalgo_data import load_watch

FLAG='MOON_FAST_CONTINUITY_ENABLED'


class FastContinuity(unittest.TestCase):
    def sample(self):
        return dict(updated=100,positions={'A':{'opened':1},'B':{'opened':2}},
                    watch=dict(parent=90,stats=dict(
                        lastVerified={'A':{'opened':1,'at':98000}},
                        lastDirect={'A':{'opened':1,'at':91000},
                                    'B':{'opened':3,'at':93000}},
                        lastObserved={'A':{'opened':1,'at':99000},
                                      'B':{'opened':2,'at':100001}}),
                        events=[{'setup_id':'untrusted'}],fast=[{'event':'untrusted'}]))

    def test_split_timestamps_survive_missing_watch_and_restart(self):
        st=self.sample()
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{FLAG:'1'}):
            load_watch(Path(tmp),st)
            self.assertEqual(st['observer_resume'],{'A':{'opened':1,'at':98000}})
            self.assertEqual(st['observer_resume_direct'],{'A':{'opened':1,'at':91000}})
            self.assertEqual(st['observer_resume_observed'],{'A':{'opened':1,'at':99000}})
            self.assertNotIn('watch',st)
            # No reconstructed direct receipt from a generic verified timestamp.
            load_watch(Path(tmp),st)
            self.assertEqual(st['observer_resume_direct']['A']['at'],91000)
            st['positions']['A']['opened']=4
            load_watch(Path(tmp),st)
            self.assertEqual(st['observer_resume_direct'],{})
            self.assertEqual(st['observer_resume_observed'],{})

    def test_never_accept_forged_or_older_resume_clock(self):
        st=self.sample()
        st['observer_resume_direct']={'A':{'opened':1,'at':97000,'quote':'ignore'}}
        st['observer_resume_observed']={'A':{'opened':1,'at':99500}}
        st['watch']['stats']['lastDirect']['A']['at']=100001
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{FLAG:'1'}):
            load_watch(Path(tmp),st)
            self.assertEqual(st['observer_resume_direct'],{'A':{'opened':1,'at':97000}})
            self.assertEqual(st['observer_resume_observed'],{'A':{'opened':1,'at':99500}})

    def test_preopen_and_exact_open_clock_rejected(self):
        for opened,at,valid in ((50,49999,False),(50,50000,False),(50,50001,True),
                                (0,50001,False),(True,50001,False)):
            st=self.sample()
            st['positions']['A']['opened']=opened
            for field in ('lastDirect','lastObserved'):
                st['watch']['stats'][field]={'A':{'opened':opened,'at':at}}
            with self.subTest(opened=opened,at=at),TemporaryDirectory() as tmp,patch.dict(os.environ,{FLAG:'1'}):
                load_watch(Path(tmp),st)
                expected={'A':{'opened':opened,'at':at}} if valid else {}
                self.assertEqual(st['observer_resume_direct'],expected)
                self.assertEqual(st['observer_resume_observed'],expected)

    def test_default_off_original_state_shape(self):
        st=self.sample()
        before=deepcopy(st)
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{FLAG:'0'}):
            load_watch(Path(tmp),st)
        self.assertEqual(st,{'updated':100,'positions':before['positions'],
                            'observer_resume':{'A':{'opened':1,'at':98000}}})


if __name__=='__main__': unittest.main()
