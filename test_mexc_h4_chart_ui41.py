import copy
import json
import tempfile
import unittest
from pathlib import Path
from collections import Counter
from urllib.parse import urlsplit, parse_qs

import mexc_multi_scanner as ms
from test_mexc_api_v1511 import mock_good

STEP = 14400
NOW = 1796551200 // STEP * STEP

def bars(n, end=NOW, base=100.):
    return [dict(t=end-i*STEP,o=base,h=base+1,l=base-1,c=base+.5,v=50) for i in range(n,0,-1)]

class H4ChartTests(unittest.TestCase):
    def test_cap_closed_only_and_no_trade_mutation(self):
        source = bars(150)+[dict(t=NOW,o=100,h=101,l=99,c=100),dict(t=NOW-STEP,o=1,h=0,l=1,c=1)]
        state = {'updated_ts':NOW*1000,'instruments':[{'symbol':'APT_USDT','entry':99,'stop':98,'_potential_series':{'Hour4':source}}]}
        before=copy.deepcopy(state)
        with tempfile.TemporaryDirectory() as d:
            ms.publish_h4_chart(state,Path(d)/'no-state.json')
        result=state['instruments'][0].pop('chart_candles_4h')
        self.assertEqual(len(result),100)
        self.assertEqual(result[-1]['t'],NOW-STEP)
        self.assertEqual(result[-1]['c'],100.5)
        self.assertEqual(set(result[-1]),{'t','o','h','l','c'})
        self.assertEqual(state,before)

    def test_prior_snapshot_reused_during_missing_history(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'state.json'
            prior={'updated_ts':NOW*1000,'instruments':[{'symbol':'APT_USDT','chart_candles_4h':bars(100)}]}
            path.write_text(json.dumps(prior))
            current={'updated_ts':(NOW+STEP)*1000,'instruments':[{'symbol':'APT_USDT','_potential_series':{'Hour4':[]}}, {'symbol':'LINK_USDT','_potential_series':{'Hour4':[]}}]}
            ms.publish_h4_chart(current,path)
            self.assertEqual(len(current['instruments'][0]['chart_candles_4h']),100)
            self.assertEqual(current['instruments'][1]['chart_candles_4h'],[])
            current['instruments'][0]['_potential_series']['Hour4']=bars(1,NOW+STEP,101.)
            ms.publish_h4_chart(current,path)
            result=current['instruments'][0]['chart_candles_4h']
            self.assertEqual(len(result),100)
            self.assertEqual(result[-1]['t'],NOW)
            self.assertEqual(result[-1]['c'],101.5)
            self.assertEqual(json.loads(path.read_text()),prior)

    def test_full_cycle_reuses_existing_h4_requests(self):
        calls=Counter()
        def fetch(url):
            q=parse_qs(urlsplit(url).query)
            if q.get('interval')==['Hour4']:calls[urlsplit(url).path]+=1
            return mock_good(url)
        with tempfile.TemporaryDirectory() as d:
            out,mem=Path(d)/'state.json',Path(d)/'memory.json'
            result=ms.run_cycle(out,mem,fetcher=fetch)
            self.assertEqual(len(calls),9)
            self.assertTrue(all(n==1 for n in calls.values()),calls)
            self.assertEqual(len(result['instruments']),9)
            for r in result['instruments']:
                self.assertEqual(len(r['chart_candles_4h']),100)
                self.assertNotIn('_potential_series',r)
            self.assertNotIn('chart_candles_4h',mem.read_text())
            self.assertEqual(json.loads(out.read_text()),result)

if __name__=='__main__':unittest.main()
