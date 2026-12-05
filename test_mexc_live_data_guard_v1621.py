"""Pre-forward maintenance: malformed quotes cannot stop the basket or poison JSON."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import mexc_multi_scanner as sc
from test_mexc_api_v1511 import mock_good


def malformed(sym, field, value):
    def fetch(url):
        result = mock_good(url)
        if url.endswith('/ticker'):
            for row in result['data']:
                if row['symbol'] == sym:
                    row[field] = value
        return result
    return fetch


class LiveDataGuardTests(unittest.TestCase):
    def test_bad_btc_does_not_crash_basket(self):
        result = sc.run_scan(fetcher=malformed('BTC_USDT','lastPrice','N/A'))
        self.assertEqual(len(result['instruments']), 9)
        self.assertEqual(result['health']['status'], 'DEGRADED')
        self.assertEqual(result['btc_macro']['state'], 'UNKNOWN')
        self.assertEqual(result['btc_macro']['side'], 0)
        self.assertTrue(all(r['quote_valid'] for r in result['instruments']))
        json.dumps(result, allow_nan=False)

    def test_nonfinite_and_bad_quotes_keep_closed_candles(self):
        for field, value in [('fundingRate','NaN'),('bid1','NaN'),('lastPrice','N/A'),('timestamp',float('inf')),('ask1',0),('holdVol','inf'),('bid1',101)]:
            with self.subTest(field=field, value=value):
                result = sc.run_scan(fetcher=malformed('SOL_USDT',field,value))
                self.assertEqual(len(result['instruments']),9)
                self.assertEqual(result['health']['status'],'DEGRADED')
                row = next(r for r in result['instruments'] if r['symbol']=='SOL_USDT')
                self.assertFalse(row['quote_valid'])
                self.assertFalse(row.get('analysis_fresh'))
                self.assertTrue(row['candles_1m'])
                self.assertNotEqual(row['status'],'READY')
                self.assertTrue(all(r['quote_valid'] for r in result['instruments'] if r['symbol']!='SOL_USDT'))
                json.dumps(result, allow_nan=False)

    def test_strict_json_preserves_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'state.json';p.write_text('{"good":true}')
            with self.assertRaises(ValueError): sc._atomic_write(p,{'invalid':float('nan')})
            self.assertEqual(p.read_text(),'{"good":true}')

    def test_cycle_publishes_partial_failure_and_recovers(self):
        with tempfile.TemporaryDirectory() as d, patch.dict('os.environ', {'TELEGRAM_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            state,mem=Path(d)/'state.json',Path(d)/'memory.json'
            result=sc.run_cycle(state,mem,fetcher=malformed('SOL_USDT','fundingRate','NaN'))
            self.assertEqual(result['health']['status'],'DEGRADED')
            self.assertEqual(result['health']['fresh_quotes'],8)
            self.assertEqual(result['health']['fresh_analysis_count'],8)
            self.assertEqual(json.loads(state.read_text()),result)
            recovered=sc.run_cycle(state,mem,fetcher=mock_good)
            self.assertEqual(recovered['health']['status'],'OK')
            self.assertEqual(recovered['health']['fresh_quotes'],9)

    def test_bad_ticker_list_member_does_not_discard_valid_rows(self):
        def fetch(url):
            result=mock_good(url)
            if url.endswith('/ticker'): result['data'].insert(0,None)
            return result
        result=sc.run_scan(fetcher=fetch)
        self.assertEqual(len(result['instruments']),9)
        self.assertTrue(all(r['quote_valid'] for r in result['instruments']))

if __name__=='__main__': unittest.main()
