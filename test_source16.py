import os
from unittest import TestCase
from unittest.mock import patch
from test_core9b_funding_chronology import position,Q,FundingFeed
from zenalgo import advance


class Source(TestCase):
    def test_current_vs_minute(self):
        for side in (-1,1):
            for now in (3605,3721):
                outputs=[]
                for flag in ('1','0'):
                    p=position(side,3599)
                    f=FundingFeed()
                    f.now=now
                    with patch.dict(os.environ,MOON_FUNDING_SOURCE_ENABLED=flag):
                        advance(p,'X',Q,f,None,False)
                    e=p['funding_events'][0]
                    if flag=='1':
                        self.assertEqual(e['settlement_price_status'],'UNKNOWN' if now==3605 else 'MODELLED')
                        self.assertEqual(e['price_minute'],3600)
                    outputs.append((p['funding'],p['unrealized'],p['checked']))
                self.assertEqual(*outputs)

    @patch.dict(os.environ,MOON_FUNDING_SOURCE_ENABLED='1')
    def test_late(self):
        p=position(1,3599)
        p['checked']=3660
        advance(p,'X',Q,FundingFeed(),None,False)
        self.assertEqual(p['funding_events'][0]['price_source'],'M1_OPEN')
