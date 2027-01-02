"""No network or state branch needed for the historical evidence reader."""
from pathlib import Path
import json
import unittest

from research.core14 import five as f
from test_zenalgo_passive_oi import inputs, SYMBOL
import zenalgo_passive_oi as oi


def stream(n=14):
    for i in range(n):
        bars,h,q,feed,cut=inputs(i,count=10+i%3)
        minutes=oi.retained_minutes({},SYMBOL,bars,h,feed,1,cut)
        for r in h[-2:]:
            yield r,minutes[str(r['at']-60)],cut


class FiveReference(unittest.TestCase):
    def test_population_deviation_finite_and_missing(self):
        self.assertIsNone(f.normalize([1]*23,2))
        self.assertIsNone(f.normalize([1]*30,2))
        self.assertIsNone(f.normalize([1]*29+[float('nan')],2))
        self.assertEqual(f.normalize([1,3]*12,4),2)
        self.assertIsNone(f.normalize([1,3]*16,4))
        self.assertIsNone(f.normalize([1,3]*13,None))

    def test_prior_30_excludes_current_and_missing(self):
        h=[dict(at=i*60,delta=i if i%2 else None) for i in range(1,66)]
        self.assertEqual([r['delta'] for r in f.baseline(h)],list(range(5,65,2)))
        with self.assertRaises(ValueError):f.baseline(h+[h[-1]])

    def test_replay_against_real_collector_synthetic_prints(self):
        data=list(stream(13))
        h=[r for r,_,_ in data]
        archive={r['at']:(p,c) for r,p,c in data}
        z=f.replay(SYMBOL,h,archive,1,data[-1][2])
        self.assertAlmostEqual(z,-24/(424**.5))
        self.assertIsNone(f.replay(SYMBOL,h,archive,1,data[-1][2]-1))
        archive.pop(h[1]['at'])
        self.assertIsNone(f.replay(SYMBOL,h,archive,1,data[-1][2]))

    def test_altered_source_or_future_is_not_a_repair(self):
        r,p,cut=next(stream())
        self.assertEqual(f.raw_delta(SYMBOL,r,p,1,cut)[0],8)
        self.assertIsNone(f.raw_delta(SYMBOL,r,p,.01,cut))
        self.assertIsNone(f.raw_delta(SYMBOL,dict(r,known_ms=cut+1),p,1,cut))
        self.assertIsNone(f.raw_delta(SYMBOL,r,dict(p,sha256='wrong'),1,cut))
        for key,val in [('symbol','UNKNOWN'),('observed_ms',cut+1),('deals_received_ms',cut+1),
                        ('native_strict',False),('minute',0),('source','WS_CONTINUOUS')]:
            bad=dict(p,**{key:val})
            bad['sha256']=oi.digest({k:v for k,v in bad.items() if k!='sha256'})
            self.assertIsNone(f.raw_delta(SYMBOL,r,bad,1,cut))

    def test_duplicate_id_across_otherwise_valid_minutes(self):
        data=list(stream(13))
        h=[r for r,_,_ in data]
        r,p,c=data[-1]
        p['prints'][1][0]=data[0][1]['prints'][0][0]
        p['sha256']=oi.digest({k:v for k,v in p.items() if k!='sha256'})
        self.assertIsNotNone(f.raw_delta(SYMBOL,r,p,1,c))
        self.assertIsNone(f.replay(SYMBOL,h,{r['at']:(p,c) for r,p,c in data},1,c))

    def test_partial_or_mixed_cohort_is_invalid(self):
        with self.assertRaises(ValueError):f.evaluate([(10,'other',{})])
        with self.assertRaises(ValueError):f.evaluate([(10,f.REV,{})])

    def test_pinned_result_partitions(self):
        saved=json.loads(Path('research/core14/five.json').read_text())
        self.assertEqual((saved['first'],saved['last'],saved['main']),(f.FIRST,f.LAST,f.REV))
        t=saved['totals']
        self.assertEqual(t['scans'],59*7)
        for key,value in t.items():
            self.assertEqual(value,sum(row.get(key,0) for row in saved['by_symbol'].values()))
        self.assertEqual(t['scans'],t['numeric_z']+t['z_missing'])
        self.assertEqual(t['numeric_z'],t['raw_z_matched']+t['raw_z_incomplete'])
        self.assertEqual(t['sample_positions'],sum(t[x] for x in
                         ['between_scans','bound_then_lost','pre_window','still_bound','unbound_at_scan']))


class CompressedEvidence(unittest.TestCase):
    def test_unavailable_decoder_stops_instead_of_counting_absent_receipts(self):
        from unittest.mock import patch
        import sys
        with patch.dict(sys.modules,{'zenalgo_passive_codec':None}):
            self.assertEqual(f.minute_receipts({}),{})
            with self.assertRaisesRegex(ValueError,'PR71 decoder'):
                f.minute_receipts({'_minutes_zlib_v1':'payload'})
        with self.assertRaises(ValueError):
            f.minute_receipts(None)

    def test_integrated_first_sight_and_conflict_marker(self):
        from unittest.mock import patch
        import os
        try:
            import zenalgo_passive_codec as codec
        except ModuleNotFoundError as exc:
            if exc.name!='zenalgo_passive_codec':
                raise
            self.skipTest('integration with PR71')
        b,h,q,feed,cut=inputs(0,count=22)
        state={}
        with patch.dict(os.environ,{oi.FLAG:'1','MOON_PASSIVE_COMPRESSION_ENABLED':'1'},clear=True):
            oi.attach(state,SYMBOL,{},b,h,q,feed,cut)
        minutes=state[oi.KEY][SYMBOL]['minutes']
        self.assertIn(codec.KEY,minutes)
        plain=codec.decode(minutes,oi.MAX_SYMBOL_BYTES,oi.MAX_MINUTES)

        def count(stored):
            bound=dict(native_n=len(h)-1,current_bound=False,matches_reported=False)
            five=dict(nominal_close=h[-1]['at'],decision_ms=cut,z_provenance=dict(delta=bound))
            proof=dict(oi=dict(minutes=stored),latest=dict(five=five))
            # Other symbols are deliberately not bound to this symbol's prints.
            pairs={k:(proof,h,1,cut,None) for k in oi.C.SYMBOLS}
            return f.evaluate([(feed.now,f.REV,pairs)])['totals']['first_raw_m1']

        self.assertEqual(count(plain),2)
        self.assertEqual(count(minutes),2)
        plain[str(h[-1]['at']-60)]={'status':'CONFLICT'}
        self.assertEqual(count(codec.encode(plain,oi.MAX_SYMBOL_BYTES)),1)
        with self.assertRaises(ValueError):
            count({codec.KEY:'!'})
