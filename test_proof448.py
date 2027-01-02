import unittest
from zenalgo_passive_data import KEY,MAX_SYMBOL_BYTES,MAX_TOTAL_BYTES,size


class ProofBudget(unittest.TestCase):
    def test_twelve_full_buckets_with_envelope(self):
        self.assertEqual(MAX_SYMBOL_BYTES,36*1024)
        self.assertEqual(MAX_TOTAL_BYTES,448*1024)
        bucket={'data':''}
        bucket['data']='x'*(MAX_SYMBOL_BYTES-size(bucket))
        self.assertEqual(size(bucket),MAX_SYMBOL_BYTES)
        envelope={KEY:{f'TEST{i}_USDT':bucket for i in range(12)}}
        self.assertLess(size(envelope),MAX_TOTAL_BYTES)
