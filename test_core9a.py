import unittest
from unittest.mock import Mock
from zenalgo_delta import Bar,split
from zenalgo_data import update_history
from zenalgo_market import Market
from zenalgo_core import refresh
from zenalgo_v3 import setup,advance_setup,intermediate
from zenalgo_timeline import account
from test_trading_core import scenario


def zone():
    return setup('X','A','PBV',1,dict(name='VWAP',lo=99,hi=101),60,
                 dict(market_state='RANGE',data_quality={'quality':'OK'}),2)


class Regression(unittest.TestCase):
    def test_retest_after_stale_touch(self):
        a=zone()
        advance_setup(a,120,60,100,True,True,True,True,[],True,False)
        advance_setup(a,485,420,100,True,False,None,None,[],False,False,touch_at=410)
        self.assertEqual(a['confirmation_timestamps'],{'touch':410})
        self.assertEqual(a['zone']['tests'],2)

    def test_no_backdated_flow(self):
        a=zone()
        intermediate(a,Bar(120,100,102,99,102,12),180,245,
                     dict(at=180,valid=True,delta=12,flow_received_ms=243000))
        self.assertNotIn('flow',a['confirmation_timestamps'])
        self.assertIn('reaction',a['confirmation_timestamps'])

    def test_rest_after_bad_socket(self):
        _,_,_,q=scenario()
        feed=Mock(cache={},book_path=None)
        feed.get.return_value=[dict(symbol='X',bid1=99,ask1=100,timestamp=364000)]
        b=refresh(feed,'X',q,lambda:364.1,lambda k:dict(symbol=k,bid1='broken'),after=363)
        self.assertEqual(b['via'],'REST')

    def test_h1_repeat(self):
        feed=Market(3601)
        x=dict(t=100,i=1,T=1,v=2,p=1)
        feed.get=lambda *args,**kw:[x]*10
        bar=Bar(0,1,1,1,1,10)
        _,t=feed.optional('X',bar,.5)
        self.assertEqual(split(bar,t)[2],'CANDLE')
        self.assertLessEqual(len(t),1)

    def test_threshold_counts_only_valid_sides(self):
        self.assertEqual(split(Bar(0,1,1,1,1,9),[(1,1)]*9+[(0,1)])[2],'CANDLE')

    def test_partial_conflict_between_scans(self):
        bar=Bar(0,1,1,1,1,100)
        h={}
        for buy in (70,71):
            update_history(h,[bar],[],[dict(src='perp',at=0,k='X',buy=buy,sell=100-buy,n=5)],'X',1,120)
        self.assertTrue(h[60]['disputed'])
        self.assertEqual(h[60]['reason'],'SOURCE_DISAGREEMENT')

    def test_same_bar_execution_after_refusal(self):
        st,d,a,q=scenario()
        z=d['zone']
        d.update(bar=0,reason='SIZE')
        d['suite']['candidates']=[dict(system=d['system'],family='TV',side=1,zone=z)]
        for key,x in d['engine']['sides'].items():
            x['choices']=[(d['system'],'TV',z)] if key=='1' else []
        account(st,{'X':d},364)
        st['positions']['X']=dict(side=1,opened=365,entry_cycle=365,signal=d)
        account(st,{'X':d},365)
        account(st,{'X':d},365)
        self.assertEqual([r['stage'] for r in st['execution_audit']['recent']],['ECONOMICS','EXECUTED'])

class LateVolume(unittest.TestCase):
    def test_one_cycle_recheck_without_a_second_get(self):
        bad=Bar(0,1,1,1,1,8)
        good=Bar(0,1,1,1,1,10)
        h={}
        raw=[dict(t=1,T=1,i=i+1,v=1) for i in range(10)]
        update_history(h,[bad],raw,[],'X',1,62,rest_ms=63100)
        self.assertFalse(h[60]['valid'])
        update_history(h,[good,Bar(120,1,1,1,1,1)],[],[],'X',1,182)
        self.assertEqual(h[60]['delta'],10)
        self.assertEqual(h[60]['flow_received_ms'],63100)
        self.assertEqual(h[60]['recovered_at'],182)

    def test_no_repair_of_conflicting_or_changed_bars(self):
        for diff,at,conflict in [(True,182,False),(False,400,False),(False,182,True)]:
            h={}
            raw=[dict(t=1,T=1,i=i+1,v=1) for i in range(10)]
            update_history(h,[Bar(0,1,1,1,1,8)],raw,[],'X',1,62,rest_ms=63000)
            update_history(h,[Bar(0,1,2 if diff else 1,1,1,10)],[],
                           [dict(src='perp',k='X',at=0,conflict=True)] if conflict else [],'X',1,at)
            self.assertFalse(h[60]['valid'])

class Timing(unittest.TestCase):
    def test_socket_receipt_is_not_subprocess_return_time(self):
        _,_,_,q=scenario()
        book=dict(symbol='X',bid1=99,ask1=100,timestamp=364000,received=364010)
        b=refresh(Mock(cache={},book_path=None),'X',q,lambda:364.4,lambda k:book)
        self.assertEqual(b['received'],364.01)

    def test_stale_receipt_cannot_pass_as_a_new_quote(self):
        _,_,_,q=scenario()
        feed=Mock(cache={},book_path=None)
        feed.get.return_value=[]
        book=dict(symbol='X',bid1=99,ask1=100,timestamp=364000,received=363990)
        self.assertIsNone(refresh(feed,'X',q,lambda:364.4,lambda k:book))

    def test_exact_low_count_and_partial(self):
        from zenalgo_receipts import flow_quality
        t=dict(at=60,valid=False,reason='LOW_COUNT',buy=7,sell=3,via='WS',
               ohlcv=[1,1,1,1,10],coverage=1,trades=7,proxy=5)
        q=flow_quality(t,60)
        self.assertEqual((q['level'],q['count'],q['strict'],q['input']),('EXACT','LOW_COUNT',False,'PROXY'))
        self.assertEqual(flow_quality(dict(t,coverage=.7,buy=4),60)['level'],'PARTIAL')
        self.assertEqual(flow_quality(dict(t,disputed=True),60)['level'],'CONFLICT')
        self.assertEqual(flow_quality(t,120)['level'],'MISSING')
        self.assertEqual(flow_quality(dict(t,valid=True,trades=10,reason=None,delta=3,buy=6.5),60)['level'],'STRICT')

    def test_no_legacy_proof_without_arrival_time(self):
        a=zone()
        intermediate(a,Bar(120,100,102,99,102,12),180,245,dict(at=180,valid=True,delta=12))
        self.assertNotIn('flow',a['confirmation_timestamps'])

    def test_current_book_after_failed_socket_no_rest(self):
        import json,tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            feed=Mock(cache={},book_path=Path(root)/'.book')
            _,_,_,q=scenario()
            def socket(k):
                book=dict(symbol=k,bid1=99,ask1=100,timestamp=364000,received=364010,via='push.ticker')
                feed.book_path.write_text(json.dumps({k:book}))
                return None
            self.assertEqual(refresh(feed,'X',q,lambda:364.1,socket)['via'],'continuous/push.ticker')
            feed.get.assert_not_called()

    def test_strict_chains_across_gap(self):
        from zenalgo_evidence import window
        from zenalgo_math import verified_chain
        bars=[Bar(i*60,1,1,1,1,10) for i in range(14)]
        rows=[dict(k='X',at=b.t,n=10,src='perp',buy=8,sell=2,lastReceived=(b.t+59)*1000) for b in bars]
        h={}
        update_history(h,bars,[],rows,'X',1,842)
        self.assertEqual(window(h.values(),840,14)['delta'],84)
        self.assertEqual(window(h.values(),840,5)['delta'],30)
        self.assertEqual(len(verified_chain(h.values(),bars,840)),14)
        rows[-3]['conflict']=True
        update_history(h,bars,[],rows,'X',1,843)
        self.assertIsNone(window(h.values(),840,14)['delta'])
        self.assertIsNone(window(h.values(),840,5)['delta'])
        self.assertEqual(len(verified_chain(h.values(),bars,840)),2)
