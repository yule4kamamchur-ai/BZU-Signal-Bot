import unittest
from test_core3 import scan
from research.core54 import delayed,flow,five


class Corrections(unittest.TestCase):
    def test_ordered_momentum_needs_subsequent_reaction(self):
        seq=dict(last=900,paths=[dict(extreme=600,cross=900,money=900,mars=900,timing=900)])
        self.assertFalse(delayed(seq,1,900,[]))
        self.assertFalse(delayed(seq,1,961,[]))
        self.assertFalse(delayed(seq,1,1200,[]))
        for reason in ('money','reverse','pressure','slope','qqe'):
            self.assertFalse(delayed(seq,1,960,['cross',reason])[0]['ready'])
        self.assertTrue(delayed(seq,1,960,['extreme','cross'])[0]['ready'])
        seq['paths'][0]['money']=300
        self.assertFalse(delayed(seq,1,960,[]))

    def test_spot_is_separate_and_conflict_blocks(self):
        for s in (1,-1):
            d,_=scan({},s,'CV',420,True)
            d['core']=dict(basis='DEALS_14_OI')
            tape=d['suite']['tape']
            tape.update(spot_delta=-s)
            self.assertEqual(flow(d,s),{'strict','tape'})
            self.assertNotIn('strict',flow(d,-s))
            tape.update(disputed=True)
            self.assertFalse(flow(d,s))
            tape.update(disputed=False,at=420)
            self.assertFalse(flow(d,s))

    def test_five_keeps_identity_and_all_factors(self):
        for s in (-1,1):
            for family in ('TV','CV'):
                st={}
                scan(st,s,family,300,False)
                d,a=scan(st,s,family,420,True)
                d['core']=dict(basis='DEALS_14_OI',passed={str(s):True})
                self.assertTrue(five(a,d,d,484))
                self.assertFalse(five(dict(a,provisional=True),d,d,484))
                self.assertFalse(five(a,dict(d,side=-s),d,484))
                for key in ('volume','basis','stable'):
                    votes=d['engine']['sides'][str(s)]['votes']
                    votes[key]=False
                    self.assertFalse(five(a,d,d,484))
                    votes[key]=True
                d['oi']['valid']=False
                self.assertFalse(five(a,d,d,484))

    def test_entry_scale_only_closed_contiguous_m5(self):
        from research.core54 import entry_atr
        rows=[[i*300,10,12,9,11] for i in range(15)]
        self.assertEqual(entry_atr(rows,4560,.1),3)
        self.assertEqual(entry_atr(rows,4560,4),4)
        self.assertIsNone(entry_atr(rows,4440,.1))
        rows[4][0]+=60
        self.assertIsNone(entry_atr(rows,4560,.1))

    def test_executable_exit_side_invalidates_before_opening(self):
        from test_trading_core import scenario
        from zenalgo_core import final_plan
        for s in (-1,1):
            st,d,a,q=scenario(s)
            a['invalidation_level']=q['bid' if s==1 else 'ask']
            self.assertEqual(final_plan(st,'X',d,q,100,364,100,1),(None,'INVALIDATED'))
            a['invalidation_level']-=s*q['tick']
            self.assertIsNotNone(final_plan(st,'X',d,q,100,364,100,1)[0])
