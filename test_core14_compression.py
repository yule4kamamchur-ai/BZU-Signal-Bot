"""Opt-in retention of whole passive minutes, tested through the real collector."""
import base64
import json
import os
import unittest
from unittest.mock import patch
import zlib

import zenalgo_passive_oi as oi
from test_zenalgo_passive_oi import BASE, DURL, SYMBOL, inputs

FLAG = 'MOON_PASSIVE_COMPRESSION_ENABLED'


def collect(state, i, value='1', trade_count=25, edit=None):
    bars,h,q,feed,cut=inputs(i,count=trade_count)
    if edit:
        edit(feed)
    suite={}
    env={oi.FLAG:'1'}
    if value is not None:
        env[FLAG]=value
    with patch.dict(os.environ,env,clear=True):
        oi.attach(state,SYMBOL,suite,bars,h,q,feed,cut)
    return suite[oi.OUTPUT],state[oi.KEY][SYMBOL]['minutes']


class Packing(unittest.TestCase):
    def test_dense_whole_receipts_survive_two_restarts(self):
        state={}
        for i in range(3):
            def new_only(feed):
                if i:
                    feed.cache[DURL]=[r for r in feed.cache[DURL] if r['t']>=(BASE+120*(i-1))*1000]
            proof,stored=collect(state,i,edit=new_only)
            d=proof['observed_delta14']
            self.assertEqual(d['status'],'EXACT_OBSERVED_DELTA14')
            self.assertEqual((d['native_strict_minutes'],d['trades'],d['delta']),(14,350,322))
            self.assertLessEqual(len(json.dumps(stored,separators=(',',':')).encode()),15000)
            state=json.loads(json.dumps(state))
        self.assertEqual(proof['status'],'EXACT_OBSERVED_INTERVAL')
        self.assertEqual(proof['trades'],50)
        self.assertEqual(proof['authority'],'RESEARCH_ONLY_NO_TRADING_VOTE')

    def test_default_off_matches_disabled(self):
        reference=collect({},0,'0')
        self.assertEqual(reference[0]['observed_delta14']['status'],'UNKNOWN')
        for value in (None,'true','yes',''):
            self.assertEqual(collect({},0,value),reference)
        self.assertEqual(collect({},0,'1',2),collect({},0,'0',2))

    def test_passive_switch_is_required(self):
        state={}
        with patch.dict(os.environ,{FLAG:'1'},clear=True):
            self.assertFalse(oi.attach(state,SYMBOL,{},*inputs(0)))
        self.assertEqual(state,{})


class Storage(unittest.TestCase):
    def decode(self, stored):
        return oi.codec.decode(stored, 15000, 14)

    def test_full_precision_and_exact_reencoding(self):
        state={}
        proof,encoded=collect(state,0)
        self.assertIn(oi.codec.KEY,encoded)
        minutes=self.decode(encoded)
        self.assertEqual(len(minutes),14)
        self.assertEqual(oi.codec.encode(minutes,15000),encoded)
        bars,h,q,feed,cut=inputs(0,count=25)
        for b in bars[-14:]:
            row=minutes[str(b.t)]
            self.assertEqual(row['native_known_ms'],cut)
            self.assertEqual(row['deals_received_ms'],cut-100)
            self.assertEqual(row['m1_received_ms'],cut-50)
            self.assertTrue(all(isinstance(t[0],str) and int(t[0])>2**53 for t in row['prints']))
        self.assertEqual(proof['observed_delta14'],oi.observed_delta14(
            SYMBOL,minutes,bars,h,q['contract'],cut))
        self.assertEqual(oi.observed_delta14(SYMBOL,minutes,bars,h,1,cut-1)['status'],'UNKNOWN')
        h[-1]['buy']+=1
        self.assertEqual(oi.observed_delta14(SYMBOL,minutes,bars,h,1,cut)['status'],'UNKNOWN')

    def test_rollback_rewrites_plain_only(self):
        state={}
        _,before=collect(state,0)
        self.assertIn(oi.codec.KEY,before)
        proof,after=collect(state,1,'0')
        self.assertNotIn(oi.codec.KEY,after)
        self.assertLessEqual(len(oi.codec.wire(after)),15000)
        self.assertEqual(proof['observed_delta14']['status'],'UNKNOWN')
        proof,_=collect(state,2)
        self.assertEqual(proof['observed_delta14']['status'],'EXACT_OBSERVED_DELTA14')

    def test_conflict_persists_when_toggling(self):
        state={}
        _,saved=collect(state,0)
        minute=str(BASE-60)
        original=self.decode(saved)[minute]['prints'][0][0]

        def clash(feed):
            tick=next(r for r in feed.cache[DURL] if r['i']==original)
            tick['T']=2
        for i,flag in [(1,'1'),(2,'0'),(3,'1')]:
            proof,persisted=collect(state,i,flag,edit=clash if i==1 else None)
            self.assertEqual(persisted[minute],{'status':'CONFLICT'})
            self.assertEqual(proof['observed_delta14']['status'],'UNKNOWN')

    def test_bad_stream_cannot_grant_a_new_proof(self):
        def b64(b):
            return base64.b64encode(b).decode()
        bomb=zlib.compress(b' '*(oi.codec.MAX_EXPANDED+1))
        good=zlib.compress(b'{}')
        for payload in ('!', 'a'*15001, b64(bomb), b64(good[:-1]), b64(good+good),
                        b64(zlib.compress(b'{"x":1,"x":1}')),b64(zlib.compress(b'['*1100))):
            state={}
            _,stored=collect(state,0)
            stored[oi.codec.KEY]=payload
            proof,reset=collect(state,1)
            self.assertEqual(proof['status'],'UNKNOWN')
            self.assertEqual(proof['reason'],'CORRUPT_PACKED_MINUTES')
            self.assertEqual(reset,{})

    def test_overflow_keeps_whole_minutes_only(self):
        import random
        rng=random.Random(1)
        def noisy(feed):
            for row in feed.cache[DURL]:
                row['i']=rng.randbytes(48).hex()
        proof,stored=collect({},0,edit=noisy)
        self.assertLessEqual(len(oi.codec.wire(stored)),15000)
        self.assertEqual(proof['observed_delta14']['status'],'UNKNOWN')
        minutes=self.decode(stored)
        self.assertTrue(any(v.get('status')=='CAP' for v in minutes.values()))
        self.assertTrue(any('prints' in v for v in minutes.values()))
        for m in minutes.values():
            if 'prints' in m:
                self.assertEqual(len(m['prints']),25)

    def test_on_off_full_cycle_and_no_extra_calls(self):
        import zenalgo
        from zenalgo_fixture import Fixture
        from zenalgo_adapter import export
        def sample(value):
            feed=Fixture()
            with patch.dict(os.environ,{oi.FLAG:'1',FLAG:value},clear=True), \
                    patch.object(feed,'request',wraps=feed.request) as calls:
                s=zenalgo.cycle(zenalgo.fresh(),feed)
                s['mode']='FIXTURE'
                projection=export(s)
                s.pop('moon_passive_data_proof_v1')
            return calls.call_args_list,s,projection
        self.assertEqual(sample('0'),sample('1'))
