"""Both passive data diagnostics in the same ordinary existing scan."""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch
from urllib.parse import urlencode
from zenalgo import fresh,cycle
from zenalgo_fixture import Fixture
from zenalgo_five_market_proof import FLAG as MARKET_FLAG
from zenalgo_five_sequence import FLAG as FIVE_FLAG,METRIC,RECEIPT
from zenalgo_oi_receipt_history import FLAG as OI_FLAG,KEY,OUTPUT


class ReceiptFixture(Fixture):
    def get(self,path,**params):
        data=super().get(path,**params)
        url='https://api.mexc.com/api/'+('v3/' if path=='klines' else 'v1/contract/')+path
        if params:url+='?'+urlencode(params)
        self.receipts_ms[url]=self.now*1000
        return data


def strip(state):
    x=deepcopy(state);x.pop(KEY,None)
    for symbol,row in x['rows'].items():
        suite=row.get('suite',{});suite.pop(OUTPUT,None)
        m=suite.get('modules',{}).get('Five Elements',{}).get('metrics',{})
        m.pop(METRIC,None);m.pop('research_v6_market_sources',None)
    for h in x['measurements'].values():
        for r in h:r.pop(RECEIPT,None);r.pop('five_market_receipt',None)
    return x


class CombinedPassive(unittest.TestCase):
    def test_existing_cycle_joint_flags_no_extra_requests_or_financial_changes(self):
        a,b=fresh(),fresh()
        for i in range(2):
            fa,fb=ReceiptFixture(1798462805+i*120),ReceiptFixture(1798462805+i*120)
            with patch.dict(os.environ,{},clear=True):cycle(a,fa)
            with patch.dict(os.environ,{MARKET_FLAG:'1',FIVE_FLAG:'1',OI_FLAG:'1'},clear=True):cycle(b,fb)
            self.assertEqual(fa.calls,fb.calls)
            self.assertEqual(a['stats'],b['stats']);self.assertEqual(a['closed'],b['closed']);self.assertEqual(a['positions'],b['positions']);self.assertEqual(a['used'],b['used'])
            self.assertEqual(a['rows'],strip(b)['rows']);self.assertEqual(a['measurements'],strip(b)['measurements'])
            self.assertTrue(b[KEY]);self.assertTrue(all(OUTPUT in r['suite'] and METRIC in r['suite']['modules']['Five Elements']['metrics'] for r in b['rows'].values()))

if __name__=='__main__':unittest.main()
