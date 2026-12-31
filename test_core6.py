import json
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zenalgo_math import verified_chain
from zenalgo_delta import Bar
from zenalgo_core import refresh


class CoreSix(TestCase):
    def test_verified_chain_rejects_changed_bar(self):
        b=Bar(60,10,11,9,10,12)
        r=dict(at=120,valid=True,trades=12,buy=11,sell=1,delta=10,ohlcv=[10,11,9,10,12])
        self.assertEqual(verified_chain([r],[b],120),[r])
        r['ohlcv'][3]=10.5
        self.assertEqual(verified_chain([r],[b],120),[])

    def test_continuous_quote_preserves_receipt_and_rejects_bad_data(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'.book'
            feed=SimpleNamespace(book_path=path,cache={})
            k='SOL_USDT'
            row=dict(timestamp=99900,received=99920,symbol=k,bid1=9,ask1=10,via='push.depth.full')
            fallback=dict(row,timestamp=100000,received=100000,bid1=8,via='on demand')
            def read():
                return refresh(feed,k,dict(asof=99),clock=lambda:100,reader=lambda _:fallback,after=99.6)
            self.assertEqual(read()['bid'],8)
            path.write_text('{')
            self.assertEqual(read()['bid'],8)
            path.write_text(json.dumps({k:row}))
            result=read()
            self.assertEqual((result['received'],result['asof'],result['bid']),(99.92,99.9,9))
            for change in (dict(timestamp=99590),dict(timestamp=99000),dict(received=100001),
                           dict(received=99899),dict(bid1=11),dict(ask1=float('inf')),dict(bid1=True),
                           dict(symbol='BTC_USDT'),dict(via='rest'),dict(timestamp=99900.1)):
                path.write_text(json.dumps({k:dict(row,**change)}))
                self.assertEqual(read()['bid'],8,change)

    def test_provisional_stop_before_new_quote_does_not_hide_later_target(self):
        from test_moon_bridge import Bridge
        from zenalgo_bridge import accepted
        helper=Bridge()
        for side in (1,-1):
            old,state=helper.states(side)
            batch=helper.batch(old,[(730010,100-3*side),(731000,100+9*side)])
            self.assertEqual(batch['items'][0]['event']['action'],'STOP')
            rows=accepted(state,batch,732000)
            self.assertEqual(len(rows),1)
            self.assertEqual(json.loads(rows[0][0])[1][0],731000)

    def test_paired_squeeze_requires_consecutive_points(self):
        from zenalgo_events import squeeze_pair
        a=[[50,1],[170,3]]
        b=[[50,2],[170,2]]
        def pair():return squeeze_pair({'Basis Z':a,'Delta Z':b})
        self.assertEqual(pair(),dict(cross=1,spread=1))
        b[0][1]=None
        self.assertIsNone(pair()['cross'])
        b[0][1]=2
        b[1][0]=171
        self.assertIsNone(pair()['spread'])
        b[1][0]=a[1][0]=450
        self.assertIsNone(pair()['cross'])

    def test_m1_reuse_is_local_to_symbol_resolution_and_close(self):
        from zenalgo_fixture import Fixture
        f=Fixture()
        bars=f.bars('SOL_USDT',60,30)
        self.assertEqual(f.bars('SOL_USDT',60,2),bars[-2:])
        self.assertEqual(f.calls,1)
        f.bars('LINK_USDT',60,2)
        f.bars('SOL_USDT',300,2)
        f.now+=60
        self.assertGreater(f.bars('SOL_USDT',60,2)[-1].t,bars[-1].t)
        self.assertEqual(f.calls,4)

    def test_ambiguous_flow_never_authorizes_memory(self):
        from zenalgo_evidence import causes
        a=dict(watch_ready=True,confirmation_timestamps=dict(touch=1,reaction=2))
        self.assertIn('SOURCE_DISAGREEMENT',causes(a,1,dict(valid=True,disputed=True,delta=5),
            {'1':dict(tape_oi_vote=True)}))
