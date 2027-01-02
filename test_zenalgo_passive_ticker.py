import copy
import os
import unittest
from unittest.mock import patch
from test_zenalgo_passive_data import dense_inputs, row_for, SYMBOL, FLAG, KEY
from zenalgo_passive_clocks import TICKER_URL
from zenalgo_passive_ticker import capture, view, FLAG as PIN
from zenalgo_core import refresh
import zenalgo_passive_oi as oi
import zenalgo_passive_data as pd


class PassiveTicker(unittest.TestCase):
    def run_steps(self, enabled):
        state = {'measurements': {SYMBOL: [row_for(i) for i in range(-30, 0)]}, 'closed': [{'native': 1}]}
        results = []
        with patch.dict(os.environ,{FLAG:'1', PIN: str(int(enabled))},clear=True):
            for i in range(4):
                d,f,feed,cut=dense_inputs(i,SYMBOL,state['measurements'][SYMBOL])
                orig=copy.deepcopy(feed.cache[TICKER_URL])
                orig_ms=feed.receipts_ms[TICKER_URL]
                pin=capture(feed)
                calls=[]
                if i==1:
                    def get(path):
                        calls.append(path)
                        new=copy.deepcopy(orig)
                        new[0].update(timestamp=int((cut+.1)*1000),bid1=d['quote']['bid']+.01,
                                      ask1=d['quote']['ask']+.01,holdVol=d['quote']['oi']+5,lastPrice=d['quote']['price']+.01)
                        feed.cache[TICKER_URL]=new
                        feed.receipts_ms[TICKER_URL]=int((cut+.15)*1000)
                        return new
                    feed.get=get
                    recovered=refresh(feed,SYMBOL,d['quote'],clock=lambda:cut+.2,reader=lambda k:None,after=cut)
                    self.assertEqual(recovered['via'],'REST')
                native=copy.deepcopy((state['measurements'],state['closed'],d,feed.cache,feed.receipts_ms))
                passive=view(feed,pin)
                if i==1 and enabled:
                    self.assertEqual(passive.cache[TICKER_URL],orig)
                    self.assertEqual(passive.receipts_ms[TICKER_URL],orig_ms)
                    self.assertNotEqual(feed.cache[TICKER_URL],orig)
                if not enabled:self.assertIs(passive,feed)
                pd.attach(state,SYMBOL,d,f,passive,cut)
                self.assertEqual(native,(state['measurements'],state['closed'],d,feed.cache,feed.receipts_ms))
                self.assertEqual(calls,['ticker'] if i==1 else [])
                x=state[KEY][SYMBOL]
                results.append((bool(x['oi']['quotes'][-1]['proof']),x['latest']['five']['bound_current_count']))
        return results

    def test_refresh_no_longer_erases_original_quote_or_next_oi_pair(self):
        self.assertEqual(self.run_steps(False),[(True,4),(False,4),(True,4),(True,5)])
        self.assertEqual(self.run_steps(True),[(True,4),(True,5),(True,5),(True,5)])

    def test_original_missing_or_duplicate_stays_unknown(self):
        d,f,feed,cut=dense_inputs(0,SYMBOL,[row_for(i) for i in range(-30,0)])
        with patch.dict(os.environ,{FLAG:'1',PIN:'1'},clear=True):
            raw=copy.deepcopy(feed.cache.pop(TICKER_URL))
            pin=capture(feed)
            feed.cache[TICKER_URL]=raw
            self.assertIsNone(oi.quote_proof(view(feed,pin),SYMBOL,d['quote'],int(cut*1000)))
            feed.cache[TICKER_URL]=raw+raw+raw
            pin=capture(feed)
            feed.cache[TICKER_URL]=raw
            self.assertIsNone(oi.quote_proof(view(feed,pin),SYMBOL,d['quote'],int(cut*1000)))
            self.assertEqual(len(pin[0]),2)

    def test_full_cycle_native_public_and_request_parity(self):
        from zenalgo_fixture import Fixture
        from zenalgo_adapter import export
        import zenalgo
        import json
        control=None
        off_control=None
        for parent in ('0','1'):
            for pin in ('0','1'):
                with patch.dict(os.environ,{FLAG:parent,PIN:pin},clear=True):
                    f=Fixture()
                    with patch.object(f,'request',wraps=f.request) as requests:
                        s=zenalgo.cycle(zenalgo.fresh(),f)
                    s['mode']='FIXTURE'
                    public=export(s)
                    self.assertNotIn(KEY,json.dumps(public))
                    if parent=='0':
                        self.assertNotIn(KEY,s)
                        pair=(requests.call_args_list,s,public)
                        if off_control is None:off_control=pair
                        self.assertEqual(pair,off_control)
                    else:
                        s.pop(KEY)
                        pair=(requests.call_args_list,s,public)
                        if control is None:control=pair
                        self.assertEqual(pair,control)
        self.assertEqual(control,off_control)

    def test_parent_off_and_pin_off_do_not_read_cache(self):
        class Bomb:
            @property
            def cache(self): raise AssertionError('read while off')
        for env in ({},{FLAG:'1'},{PIN:'1'}):
            with patch.dict(os.environ,env,clear=True):self.assertIsNone(capture(Bomb()))


if __name__=='__main__':unittest.main()
