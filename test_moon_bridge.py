import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from test_evidence import Fast as _Existing
from zenalgo_bridge import capture, accepted, read_window
from zenalgo_fast import continuous, verified
import zenalgo_config as C

make=_Existing.make
del _Existing


class Bridge(unittest.TestCase):
    def states(self,side=1):
        old=make(self,side=side,parent=610)
        state=deepcopy(old)
        state['updated']=730
        state['positions']['K']['checked']=730
        state['rows']['K']['quote']=dict(state['rows']['K']['quote'],asof=730.25)
        state['watch']=dict(parent=610)
        return old,state

    def batch(self,old,points):
        lines=[json.dumps(['K',[t,t+20,x-.01,x+.01]]) for t,x in points]
        times=iter(t+50 for t,x in points)
        return dict(parent=610,items=list(capture(old,lines,lambda:next(times))))

    def test_take_profit_and_stop_rechecked(self):
        for side in (-1,1):
            for move,reason in ((9,'TAKE_PROFIT'),(-3,'STOP')):
                old,state=self.states(side)
                before=deepcopy(old)
                rows=self.batch(old,[(730010,100),(731000,100),(733000,100+move*side)])
                self.assertEqual(before,old)
                self.assertEqual(rows['items'][-1]['event']['action'],reason)
                with TemporaryDirectory() as directory:
                    path=Path(directory)/'handoff'
                    Path(str(path)+'.610').write_text(json.dumps(rows))
                    out=list(continuous(state,[],lambda:743000,path))
                self.assertEqual([x['at'] for x in out],[731050,733050])
                self.assertTrue(all(x.pop('replayed_at')==743000 for x in out))
                state['watch']=dict(parent=730,fast=[x for x in out if x['event']])
                self.assertEqual(verified(state,'K',850)[0]['action'],reason)
                self.assertNotIn('closed',state['positions']['K'])
                state['watch']['fast'][0]['at']+=2100
                self.assertFalse(verified(state,'K',850))

    def test_exact_identity_and_clock(self):
        old,state=self.states()
        data=self.batch(old,[(728000,100),(730100,100),(731000,100),(731000,101),(735000,101)])
        self.assertEqual(len(accepted(state,data,732000)),1)
        self.assertFalse(accepted(state,dict(data,parent=609),740000))
        self.assertFalse(accepted(state,dict(data,items=data['items']*C.WATCH_MAX_QUOTES),740000))
        self.assertFalse(accepted(dict(state,mode='LIVE'),data,740000))
        self.assertFalse(accepted(dict(state,positions={}),data,740000))
        for field in ('side','opened','checked'):
            copy=deepcopy(state)
            copy['positions']['K'][field]+=1
            self.assertFalse(accepted(copy,data,740000))
        row=data['items'][1]
        self.assertFalse(accepted(state,dict(data,items=[dict(row,at=row['at']+2100)]),740000))

    def test_historical_then_current_no_double(self):
        old,state=self.states()
        data=self.batch(old,[(731000,103)])
        with TemporaryDirectory() as directory:
            path=Path(directory)/'bridge'
            path.with_suffix('.610').write_text(json.dumps(data))
            lines=[json.dumps(['K',[t,t+10,99.99,100.01]]) for t in (731000,744000)]
            out=list(continuous(state,lines,lambda:744100,path))
        self.assertEqual([a['event']['action'] for a in out],['BE_STOP','BE_STOP'])
        self.assertFalse(out[0]['event']['terminal'])
        self.assertTrue(out[1]['event']['terminal'])
        self.assertNotIn('replayed_at',out[1])
        out[0].pop('replayed_at')
        state['watch']=dict(parent=730,fast=out)
        self.assertEqual(len(verified(state,'K',850)),2)

    def test_missing_malformed_nonpaper(self):
        old,state=self.states()
        self.assertFalse(self.batch(dict(old,mode='LIVE'),[(731000,103)])['items'])
        with TemporaryDirectory() as directory:
            path=Path(directory)/'bridge'
            self.assertFalse(read_window(state,path,740000))
            for data in ('{','null','{"parent":610,"items":[{}]}'):
                path.with_suffix('.610').write_text(data)
                self.assertFalse(read_window(state,path,740000))
