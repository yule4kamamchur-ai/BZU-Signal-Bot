"""Validate the unmodified persisted PAPER data against the new read-only analysis."""
import json,sys
from copy import deepcopy
from zenalgo_v3 import manage_thesis,context
from zenalgo_config import LEDGER
from zenalgo import stats

def verify(state):
    assert state['mode']=='PAPER' and state['ledger']==LEDGER
    saved=deepcopy(state)
    for k,p in state['positions'].items():
        d=deepcopy(state['rows'][k])
        if not d.get('suite'):continue
        # Old snapshots did not store a receipt timestamp. Never reconstruct it.
        d.setdefault('data_quality',dict(quality='UNKNOWN'))
        d.setdefault('market_state',context(d))
        d.setdefault('confirmation_source','UNKNOWN')
        manage_thesis(p,d,state['updated'])
        for key in ('side','entry','sl','tp','risk','qty','funding','opened','signal'):
            assert p[key]==saved['positions'][k][key]
        assert 'entry_thesis' in p and 'health' in p
    assert state['closed']==saved['closed']
    assert stats(state)['balance']==saved['stats']['balance']
    print('Verified ledger continuity',len(state['positions']),len(state['closed']))

if __name__=='__main__':verify(json.load(sys.stdin))
