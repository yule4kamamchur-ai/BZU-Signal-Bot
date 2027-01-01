"""Export actual current/partial owner quote receipts without mutating route rows."""
from copy import deepcopy
from unittest import TestCase
from zenalgo import cycle,fresh
from zenalgo_fixture import Fixture
from zenalgo_adapter import export
from test_zenalgo import trade


class TestCombinedOwnerProjection(TestCase):
    def first(self):
        s=cycle(fresh(),Fixture());s['mode']='FIXTURE'
        n=s['updated']
        k='SOL_USDT'
        p=dict(trade(),symbol=k,opened=n-300,checked=n+3,
               signal=dict(system='Starter',family='TV'),owner_last_bbo_ms=n*1000+3000,
               owner_last_received_ms=n*1000+3100)
        p['unrealized']=-.6
        s['positions'][k]=p
        return s,k,p

    def test_real_fast_mark_and_missing_not_misrepresented(self):
        s,k,p=self.first()
        n=s['updated']
        t=[n*1000+3000,n*1000+3100,99.6,99.8]
        s['fast_owner_management']=dict(scan_parent=n,revision=s['revision_sha'],at_ms=n*1000+3200,
                positions={k:dict(opened=p['opened'],tick=t,outcome='HELD',checked=p['checked'])},missing={})
        pre=deepcopy(s)
        data,index=export(s)
        self.assertEqual(index['revision'],n*1000+3200)
        self.assertEqual(index['updated_ts'],n*1000)
        self.assertEqual(index['last_attempt_ts'],index['revision'])
        self.assertEqual(s,pre)
        i=next(i for i in data['instruments'] if i['symbol']==k)
        self.assertTrue(i['quote_valid'])
        self.assertAlmostEqual(i['current_price'],99.7)
        self.assertEqual(i['owner_quote_exchange_ms'],t[0])
        self.assertEqual(i['pnl_usd'],-.6)
        self.assertEqual(data['zen']['rows'][k],pre['rows'][k])
        s['fast_owner_management']['positions']={}
        s['fast_owner_management']['missing']={k:'OWNER_BOOK'}
        s['stats'].update(equity=None,pnl=None,free=None)
        data,_=export(s)
        i=next(i for i in data['instruments'] if i['symbol']==k)
        self.assertFalse(i['quote_valid'])
        self.assertEqual(i['owner_mark_quality'],'UNKNOWN')
        self.assertIsNone(data['zen']['stats']['equity'])
        self.assertEqual(data['zen']['fast_owner_management']['missing'][k],'OWNER_BOOK')
        del s['fast_owner_management']
        data,_=export(s)
        i=next(i for i in data['instruments'] if i['symbol']==k)
        self.assertTrue(i['quote_valid'])
        self.assertNotIn('owner_mark_quality',i)

    def test_first_fast_admission_revision_and_real_book(self):
        s,k,p=self.first();n=s['updated']
        received=n*1000+3900;exchange=n*1000+3800;at=n+4
        p['opened']=n+4
        p['signal']['execution_review']=dict(exchange=exchange/1000,received=received/1000,bid=99.6,ask=99.8,at=at)
        s['fast_owner']=dict(scan_parent=n,revision=s['revision_sha'],fills=[dict(symbol=k,opened=p['opened'],exchange=exchange,received=received)])
        data,index=export(s)
        self.assertEqual(index['revision'],at*1000)
        self.assertEqual(index['updated_ts'],n*1000)
        i=next(i for i in data['instruments'] if i['symbol']==k)
        self.assertEqual(i['owner_mark_quality'],'ENTRY_BBO')
        self.assertAlmostEqual(i['current_price'],99.7)
        proof=p['signal']['execution_review'];proof['received']=(received+1000)/1000
        corrupted,_=export(s)
        i=next(i for i in corrupted['instruments'] if i['symbol']==k)
        self.assertFalse(i['quote_valid'])
        self.assertEqual(i['owner_mark_quality'],'UNKNOWN')
        s['fast_owner']['scan_parent']=n-120
        data,index=export(s)
        self.assertEqual(index['revision'],n*1000)
