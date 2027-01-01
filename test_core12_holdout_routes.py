import hashlib,json
from pathlib import Path
import tempfile
import unittest
from research.core12.holdout_routes import (
  read_manifest, first_boundary, HORIZON, OBSERVATION_GRACE,
  fresh_point, metric, ledger_prefix, REV,
)
import zenalgo_config as C

class HoldoutGate(unittest.TestCase):
    def test_manifest_integrity_and_chronological(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);m=p/'manifest'
            start,end='a'*40,'b'*40
            for sha,t in ((start,120),(end,240)):
                raw=json.dumps(dict(mode='PAPER',ledger=C.LEDGER,rows={k:{} for k in C.SYMBOLS},updated=t)).encode()
                blob=hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()
                (p/(sha+'.json')).write_bytes(raw)
                with m.open('a') as out:out.write(f'{sha} {blob}\n')
            states,_=read_manifest(p,m,start,end)
            self.assertEqual(len(states),2)
            with (p/(end+'.json')).open('ab') as f:f.write(b' ')
            with self.assertRaisesRegex(ValueError,'blob mismatch'):read_manifest(p,m,start,end)
    def test_fresh_bbo_never_uses_future_receive(self):
        q=dict(asof=120.5,received=121,bid=100,ask=101)
        r=dict(data_quality=dict(quality='OK',is_closed=True,decision_timestamp=122),trigger_bar=60,quote=q)
        self.assertIsNotNone(fresh_point(r))
        q['received']=123;self.assertIsNone(fresh_point(r))
        q['received']=121;q['asof']=119;self.assertIsNone(fresh_point(r))
        q['asof']=120.5;r['trigger_bar']=120;self.assertIsNone(fresh_point(r))
    def screen(self,side=1,first=None,partial=None,omit=None):
        # At 65s decision minute is 60; full window starts 120, ends 1020.
        sym='X_USDT';g=(sym,side,65,100,95 if side==1 else 105,105 if side==1 else 95)
        obs={}
        for b in range(60,120+HORIZON,60):
            if b==omit:continue
            vals=(100,102,98,100)
            if b==60 and partial:vals=partial
            if b==120 and first:vals=first
            obs[(sym,b)]=[(b+70,vals)]
        return g,obs,120+HORIZON+OBSERVATION_GRACE
    def test_first_boundary_both_sides_and_unknown_same_bar(self):
        for side,high,low in [(1,106,99),(-1,101,94)]:
            g,obs,end=self.screen(side=side,first=(100,high,low,100))
            self.assertEqual(first_boundary(g,obs,end),'TP_BOUNDARY_FIRST')
        g,obs,end=self.screen(first=(100,106,94,100))
        self.assertEqual(first_boundary(g,obs,end),'BOTH_SAME_BAR_AMBIGUOUS')
        g,obs,end=self.screen(first=(100,101,94,100))
        self.assertEqual(first_boundary(g,obs,end),'SL_BOUNDARY_FIRST')
    def test_right_censor_missing_or_partial_minute(self):
        g,obs,end=self.screen()
        self.assertEqual(first_boundary(g,obs,end),'NEITHER_BOUNDARY')
        self.assertEqual(first_boundary(g,obs,end-1),'RIGHT_CENSORED')
        g,obs,end=self.screen(omit=240)
        self.assertEqual(first_boundary(g,obs,end),'MISSING_OR_CONFLICTING_OHLC')
        g,obs,end=self.screen(partial=(100,106,99,100))
        self.assertEqual(first_boundary(g,obs,end),'DECISION_MINUTE_AMBIGUOUS')
    def test_prefix_invariance_and_conflicts(self):
        g,obs,end=self.screen()
        obs[('X_USDT',120)].append((end+1,(100,106,99,100)))
        self.assertEqual(first_boundary(g,obs,end+100),'NEITHER_BOUNDARY')
        obs[('X_USDT',120)].append((end,(100,106,99,100)))
        self.assertEqual(first_boundary(g,obs,end+100),'MISSING_OR_CONFLICTING_OHLC')
        g,obs,end=self.screen()
        obs[('X_USDT',120)]=[(179,(100,106,99,100))] # before close
        self.assertEqual(first_boundary(g,obs,end),'MISSING_OR_CONFLICTING_OHLC')
    def test_metrics_empty_are_unknown_and_no_loss_pf_unknown(self):
        d=metric([])
        self.assertTrue(all(d[x] is None for x in ('net','wr','pf','ev','closed_only_mdd')))
        self.assertIsNone(metric([{'net':1.}])['pf'])
        self.assertEqual(metric([{'net':-1.}])['pf'],0)
    def test_every_ledger_transition_and_terminal_identity(self):
        p=dict(symbol='X',side=1,opened=1,net=-1)
        a=dict(closed=[p],positions={})
        b=dict(closed=[dict(p,net=99)],positions={})
        c=dict(closed=[p,p],positions={})
        for q in (b,c,dict(closed=[p],positions={'X':p})):
            with self.assertRaises(ValueError):
                ledger_prefix(a,[('q',q),('a',a)])
        ledger_prefix(a,[('a',a)])
    def test_published_frozen_result_invariants(self):
        x=json.loads((Path(__file__).parent/'research/core12/holdout_results.json').read_text())
        self.assertEqual(x['source_revision'],REV)
        self.assertEqual(x['eligible_cycles'],31)
        self.assertEqual(sum(v['counts'].get('detected_receipts',0) for v in x['routes'].values()),47)
        self.assertEqual(sum(v['counts'].get('unique_candidate_events',0) for v in x['routes'].values()),15)
        self.assertEqual(sum(v['actual_entries'] for v in x['routes'].values()),1)
        self.assertEqual(x['actual_post_revision_closed']['n'],0)
        self.assertIsNone(x['actual_post_revision_closed']['pf'])
        self.assertEqual(x['carryover_closed']['n'],1)
        self.assertEqual(sum(x['chart_only_boundary_screen'].values()),6)
        self.assertEqual(x['native_full_historical_backtest'],'INSUFFICIENT_DATA')

if __name__=='__main__':unittest.main()
