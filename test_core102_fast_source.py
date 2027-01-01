"""Offline source adapter tests; no GET, no runtime, no ledger writer."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import zenalgo_config as C
from zenalgo_market import Market
from zenalgo_fast_owner import fresh_books
from zenalgo_fast_source import (book_witness,cached_ticker_clock,funding_witness,
    funding_url,TICKER_URL,wire_integer)

K=C.SYMBOLS[0]


def bbo(t=363800,r=363900,**extras):
    return {K:dict(symbol=K,via='push.depth.full',timestamp=t,received=r,
                   bid1=99.99,ask1=100.01,**extras)}


def spec(k):
    return dict(symbol=k,priceUnit=.001,contractSize=.1,volUnit=1,minVol=1,
                maxVol=1000,maxLeverage=10,takerFeeRate=.0004)


def ticker(k,t):
    return dict(symbol=k,bid1='99.99',ask1='100.01',timestamp=t,lastPrice='100',holdVol='1000')


def fixture_market(scan=18060):
    m=Market(scan)
    def no_network(*args,**kw):raise AssertionError('Network forbidden')
    m.request=no_network
    return m


def funding_fixture():
    scan=18060;check=18060500;m=fixture_market(scan)
    raw=dict(resultList=[dict(settleTime=7200000,fundingRate='.0001'),
                         dict(settleTime=14400000,fundingRate='.0002'),
                         dict(settleTime=18000000,fundingRate='-.0001')])
    url=funding_url(K);m.cache[url]=raw;m.receipts_ms[url]=18060200
    p=dict(symbol=K,opened=10000,checked=scan,entry_cycle=10000,
           funding=.1,funding_events=[dict(at=14400,rate=.0002,cost=.2),
                                      dict(at=18000,rate=-.0001,cost=-.1)])
    return m,p,scan,check


class Book(unittest.TestCase):
    def test_exact_book_source_and_age_boundaries(self):
        w=book_witness(bbo(),K,364100,after_ms=363000)
        self.assertIsNotNone(w)
        self.assertEqual(w.tick,[363800,363900,99.99,100.01])
        self.assertEqual(w.audit()['source'],'push.depth.full')
        self.assertEqual(book_witness(bbo(),K,364300,after_ms=363000).audit()['age_ms'],500)
        self.assertIsNone(book_witness(bbo(),K,364301,after_ms=363000))
        self.assertIsNotNone(book_witness(bbo(),K,365800,after_ms=363000,max_age_ms=2000))
        self.assertIsNone(book_witness(bbo(),K,365801,after_ms=363000,max_age_ms=2000))
        self.assertIsNone(book_witness(bbo(),K,364100,after_ms=363000,max_age_ms=2001))

    def test_native_latest_only_is_not_consumed_monotonic_receipt(self):
        old=bbo(363800,364000);new=bbo(363850,363950)
        self.assertIn(K,fresh_books({K:{}},old,364100,363000))
        self.assertIn(K,fresh_books({K:{}},new,364100,363000))
        previous=book_witness(old,K,364100,after_ms=363000)
        self.assertIsNone(book_witness(new,K,364100,after_ms=363000,previous=previous))
        self.assertIsNone(book_witness(old,K,364200,after_ms=363000,previous=previous))
        self.assertIsNone(book_witness(bbo(363900,364050),K,364090,after_ms=363000,previous=previous))
        successor=book_witness(bbo(363900,364050),K,364200,after_ms=363000,previous=previous)
        self.assertEqual(successor.received_ms,364050)
        self.assertEqual(successor.exchange_ms,363900)

    def test_reject_bad_symbol_source_clock_market(self):
        for changes in (dict(symbol='BAD'),dict(via='REST'),dict(timestamp=True),
                        dict(timestamp=-1),dict(received=363799),dict(received=364101),
                        dict(timestamp=363000),dict(bid1=True),dict(bid1=float('nan')),
                        dict(ask1=10**1000),dict(ask1=99.98),dict(bid1=0)):
            with self.subTest(case=str(changes)[:80]):
                raw=bbo();raw[K].update(changes)
                self.assertIsNone(book_witness(raw,K,364100,after_ms=363000))
        self.assertIsNone(wire_integer('1e1000000'))
        self.assertIsNone(wire_integer('1.5'))


class CachedTicker(unittest.TestCase):
    def test_native_cache_relabels_receipt_but_source_clock_unchanged(self):
        m=fixture_market(100)
        m.cache['https://api.mexc.com/api/v1/contract/detail/country']=[spec(k) for k in C.SYMBOLS]
        m.cache[TICKER_URL]=[ticker(k,99990) for k in C.SYMBOLS]
        m.receipts_ms[TICKER_URL]=100000
        with patch('zenalgo_market.time.time',return_value=100.1):
            first=m.quotes()[K]
        with patch('zenalgo_market.time.time',return_value=101.1):
            second=m.quotes()[K]
        self.assertEqual(first['asof'],second['asof'])
        self.assertGreater(second['received'],first['received']) # RED diagnostic
        a=cached_ticker_clock(m,K,100100);b=cached_ticker_clock(m,K,101100)
        self.assertEqual(a['received_ms'],b['received_ms'])
        self.assertEqual(b['received_ms'],100000)
        self.assertEqual(b['authority'],'DIAGNOSTIC_ONLY')
        self.assertEqual(m.calls,0)
        m.cache[TICKER_URL].append(ticker(K,99991))
        self.assertIsNone(cached_ticker_clock(m,K,101100))


class Funding(unittest.TestCase):
    def test_existing_provider_page_matches_ledger_no_extra_get(self):
        m,p,scan,check=funding_fixture()
        before=deepcopy(p);v=funding_witness(m,K,p,scan,check)
        self.assertEqual(v['status'],'MATCHED_SCAN_LEDGER')
        self.assertEqual(v['provider_received_ms'],18060200)
        self.assertEqual(v['history_from_ms'],7200000)
        self.assertEqual(v['provider_events'],[dict(at=14400,rate=.0002),dict(at=18000,rate=-.0001)])
        self.assertEqual(v['authority'],'PUBLISHED_SCAN_PLUS_NATIVE_SAME_HOUR_FENCE')
        self.assertEqual(p,before);self.assertEqual(m.calls,0)
        m.cache[funding_url(K)]['resultList'].append(dict(settleTime='14400000',fundingRate='.000200'))
        self.assertEqual(funding_witness(m,K,p,scan,check)['status'],'MATCHED_SCAN_LEDGER')

    def test_bad_page_clock_or_provider_events_holds(self):
        for case,reason in (
            ('old_receipt','PAGE_CLOCK'),('future_receipt','PAGE_CLOCK'),
            ('missing_page','PAGE_MISSING'),('uncovered','HISTORY_UNCOVERED'),
            ('conflicting','PROVIDER_CONFLICT'),('off_hour','NON_HOURLY_SETTLEMENT_HISTORY'),
            ('future_settlement','PROVIDER_CLOCK'),('fractional_seconds','PROVIDER_CLOCK'),
            ('entry_tie','ENTRY_SETTLEMENT_TIE'),('rate_missing','LEDGER_PROVIDER_MISMATCH'),
            ('bad_rate','LEDGER_PROVIDER_MISMATCH'),('duplicate_ledger','LEDGER_FUNDING_EVENT'),
            ('bad_sum','LEDGER_FUNDING_SUM'),('nan_rate','PROVIDER_INVALID')):
            with self.subTest(case=case):
                m,p,scan,check=funding_fixture()
                url=funding_url(K);rows=m.cache[url]['resultList']
                if case=='old_receipt':m.receipts_ms[url]=scan*1000-1
                if case=='future_receipt':m.receipts_ms[url]=check+1
                if case=='missing_page':m.cache.pop(url)
                if case=='uncovered':rows.pop(0)
                if case=='conflicting':rows.append(dict(settleTime=14400000,fundingRate='.0003'))
                if case=='off_hour':rows.append(dict(settleTime=14401000,fundingRate='.0003'))
                if case=='future_settlement':rows.append(dict(settleTime=21600000,fundingRate='.0003'))
                if case=='fractional_seconds':rows[1]['settleTime']=14400001
                if case=='entry_tie':p['opened']=14400
                if case=='rate_missing':p['funding_events'].pop()
                if case=='bad_rate':p['funding_events'][0]['rate']=.0009
                if case=='duplicate_ledger':p['funding_events'].insert(0,deepcopy(p['funding_events'][0]))
                if case=='bad_sum':p['funding']=.3
                if case=='nan_rate':rows[1]['fundingRate']='NaN'
                v=funding_witness(m,K,p,scan,check)
                self.assertEqual((v['status'],v['reason']),('HOLD',reason))
                self.assertEqual(m.calls,0)

    def test_only_new_fill_same_hour_native_guard_no_claim_future_funding(self):
        scan=3598;check=3599500;m=fixture_market(scan)
        p=dict(symbol=K,opened=3599,entry_cycle=scan,checked=scan,funding_events=[],funding=0)
        v=funding_witness(m,K,p,scan,check)
        self.assertEqual(v['status'],'NATIVE_SAME_HOUR_FENCE')
        self.assertEqual(v['authority'],'NO_CROSSED_UTC_HOUR_GUARD_ONLY')
        self.assertEqual(funding_witness(m,K,p,scan,3600000)['reason'],'FUNDING_BOUNDARY')
        self.assertEqual(funding_witness(m,K,dict(p,checked=3599),scan,check)['reason'],'POSITION_CURSOR')
        self.assertEqual(funding_witness(m,K,dict(p,entry_cycle=3597),scan,check)['reason'],'POSITION_CURSOR')
        url=funding_url(K);m.cache[url]=dict(resultList=[dict(settleTime=3598000,fundingRate='.1')])
        m.receipts_ms[url]=3599000
        self.assertEqual(funding_witness(m,K,p,scan,check)['reason'],'NEW_FILL_CONTRADICTORY_PAGE')
        self.assertEqual(m.calls,0)
        m=fixture_market(3600)
        tied=dict(p,opened=3600,entry_cycle=3600,checked=3600)
        self.assertEqual(funding_witness(m,K,tied,3600,3600500)['reason'],'ENTRY_SETTLEMENT_TIE')


if __name__=='__main__':unittest.main()
