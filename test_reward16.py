import os
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from zenalgo_adapter import entry_reward,export
from zenalgo import fresh,cycle
from zenalgo_fixture import Fixture
from test_core9b_funding_chronology import position


class Reward(TestCase):
    def test_missing(self):
        for x in (None,False,float('inf'),0):
            self.assertIsNone(entry_reward(dict(net_rr=x,risk=1)))

    @patch.dict(os.environ,MOON_ENTRY_REWARD_ENABLED='1')
    def test_historical(self):
        s=cycle(fresh(),Fixture())
        s['mode']='FIXTURE'
        k=next(iter(s['rows']))
        p=position(-1,3599)
        p.update(symbol=k,net=1.,signal={},exit=99.,closed=3700,reason='TAKE_PROFIT')
        s['closed']=[p]
        for spread in (1,10):
            s['rows'][k]['quote']['ask']+=spread
            item=export(s)[0]['closed_history'][0]
            self.assertEqual(item['sizing']['reward_usdt'],p['risk']*p['net_rr'])
            self.assertEqual(item['net_usd'],1.)
            self.assertEqual(item['sizing']['reward_basis'],'ENTRY_PLAN')

        p.pop('net_rr')
        original=deepcopy(s)
        item=export(s)[0]['closed_history'][0]
        self.assertIsNone(item['sizing']['reward_usdt'])
        self.assertEqual(item['sizing']['reward_basis'],'UNKNOWN_ENTRY_PLAN')
        self.assertEqual(item['net_usd'],1.)
        self.assertEqual(s,original)

    @patch.dict(os.environ,MOON_ENTRY_REWARD_ENABLED='0')
    def test_off_no_basis(self):
        s=cycle(fresh(),Fixture())
        s['mode']='FIXTURE'
        k=next(iter(s['rows']))
        p=position(-1,3599)
        p.update(symbol=k,net=1.,signal={},exit=99.,closed=3700,reason='TAKE_PROFIT')
        s['closed']=[p]
        original=deepcopy(s)
        item=export(s)[0]['closed_history'][0]
        self.assertNotIn('reward_basis',item['sizing'])
        self.assertEqual(item['net_usd'],1.)
        self.assertEqual(s,original)
