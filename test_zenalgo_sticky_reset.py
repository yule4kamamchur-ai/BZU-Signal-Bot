"""Evidence-only sticky conflict regression; no native trading changes."""
import json
import os
import unittest
from unittest.mock import patch
from test_zenalgo_passive_oi import inputs, BASE, DURL, SYMBOL
import zenalgo_passive_oi as oi


class StickyReset(unittest.TestCase):
    def exercise(self, enabled, packed):
        def inspect(state):
            data=state[oi.KEY][SYMBOL]['minutes']
            codec=getattr(oi,'codec',None)
            return codec.decode(data,oi.MAX_SYMBOL_BYTES,oi.MAX_MINUTES) if codec else data

        def run(state,i,clash=False):
            bars,h,q,feed,cut=inputs(i,count=10)
            if clash:
                print_row=next(x for x in feed.cache[DURL] if x['i']==wanted)
                print_row['T']=2 if print_row['T']==1 else 1
            output={}
            oi.attach(state,SYMBOL,output,bars,h,q,feed,cut)
            return output[oi.OUTPUT]

        env={oi.FLAG:'1',oi.CONFLICT_RETENTION_FLAG:enabled,'MOON_PASSIVE_COMPRESSION_ENABLED':packed}
        with patch.dict(os.environ,env,clear=True):
            state={}
            minute=str(BASE-60)
            run(state,0)
            wanted=inspect(state)[minute]['prints'][0][0]
            run(state,1,True)
            self.assertEqual(inspect(state)[minute],{'status':'CONFLICT'})
            state=json.loads(json.dumps(state))
            state[oi.KEY][SYMBOL]['quotes']='damaged'
            out=run(state,2)
            self.assertEqual(out['reason'],'CORRUPT_HISTORY_RESET')
            if enabled=='1':
                self.assertEqual(inspect(state),{minute:{'status':'CONFLICT'}})
            else:
                self.assertEqual(inspect(state),{})
            state=json.loads(json.dumps(state))
            out=run(state,3)
            if enabled=='1':
                self.assertEqual(out['observed_delta14']['reason'],'CONFLICT_ID')
                self.assertEqual(inspect(state)[minute],{'status':'CONFLICT'})
                for i in range(4,9):
                    run(state,i)
                self.assertNotIn(minute,inspect(state))
            else:
                self.assertEqual(out['observed_delta14']['status'],'EXACT_OBSERVED_DELTA14')

    def test_restart_after_bad_quote_metadata(self):
        for active in ('0','1'):
            for packed in ('0','1'):
                with self.subTest(active=active,packed=packed):
                    self.exercise(active,packed)

    def test_reset_only_canonical_in_horizon_tombstones(self):
        bars,_,_,_,_=inputs(0,count=10)
        valid=str(BASE-60)
        with patch.dict(os.environ,{oi.CONFLICT_RETENTION_FLAG:'1'},clear=True):
            old={valid:{'status':'CONFLICT'},'00'+valid:{'status':'CONFLICT'},
                 str(BASE-1):{'status':'CONFLICT'},str(BASE-86400):{'status':'CONFLICT'},
                 str(BASE-120):{'status':'CONFLICT','extra':True},str(BASE):{'status':'CONFLICT'}}
            self.assertEqual(oi._reset_minutes(old,bars),{valid:{'status':'CONFLICT'}})


if __name__=='__main__':unittest.main()
