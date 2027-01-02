"""Disposable CI only. Exercise combinations on deterministic local market inputs."""
import itertools
import json
import os
from unittest import TestCase
from unittest.mock import patch
import zenalgo
from zenalgo_fixture import Fixture
from zenalgo_adapter import export
from zenalgo_passive_data import KEY


class Integration(TestCase):
    def test_matrix(self):
        control=None
        for packed,ws,origin in itertools.product('01',repeat=3):
            env=dict(MOON_PASSIVE_DATA_PROOF_ENABLED='1',
                     MOON_M1_ORIGIN_ENABLED=origin,MOON_PASSIVE_WS_PRINTS_ENABLED=ws,
                     MOON_PASSIVE_COMPRESSION_ENABLED=packed)
            with self.subTest(**env),patch.dict(os.environ,env):
                f=Fixture()
                with patch.object(f,'request',wraps=f.request) as requests:
                    s=zenalgo.cycle(zenalgo.fresh(),f)
                s['mode']='FIXTURE'
                public=export(s)
                self.assertNotIn(KEY,json.dumps(public))
                evidence=s.pop(KEY)
                self.assertEqual(len(evidence),7)
                current=(requests.call_args_list,s,public)
                if control is None:
                    control=current
                self.assertEqual(current,control)
