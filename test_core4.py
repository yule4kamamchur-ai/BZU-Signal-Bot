import json,os,subprocess,tempfile,unittest
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch

import zenalgo_config as C
from zenalgo_core import flow_review,final_plan,pressure_block
from zenalgo_data import observed_flow,read_tape,update_history,reconcile
from zenalgo_delta import Bar
from zenalgo_fast import preview,observe
from zenalgo_engine import analyze
from zenalgo_fixture import Fixture
from zenalgo import fresh,cycle
from test_trading_core import scenario
from research.follow4 import follow
from research.core4 import pivot_test


def verified_case(s=1):
    st,d,a,q=scenario(s)
    d['suite']['modules']['Delta']=dict(metrics=dict(research_v2=dict(
        actual14=s*20,volume14=100,unmatched14=0,contiguous=14)))
    d['engine']['flow']=dict(flow=-s*.2,spot=False,cumulative=-s*20)
    d['engine']['sides'][str(s)].update(regime=dict(risk=2.5))
    d.update(core=flow_review(d),quote=q,confirmation_source='DEALS')
    a['entry_plan']=dict(sl=d['sl'],tp=d['tp'])
    st.update(mode='PAPER',ledger=C.LEDGER,updated=360,rows={'X':d},stats=dict(free=100))
    return st,d,a,q


class Tape(unittest.TestCase):
    def test_disjoint_sources_never_add(self):
        b=Bar(0,1,1,1,1,100)
        rest=observed_flow([],b,2)
        part=dict(buy=25,sell=0,n=12)
        other=dict(buy=30,sell=20,n=15)
        self.assertFalse(reconcile(rest,part,b,2,part)['valid'])
        r=reconcile(rest,part,b,2,other)
        self.assertEqual((r['delta'],r['stream'],r['trades']),(20,'continuous',15))
        for bad in [dict(buy=35,sell=15,n=12),dict(buy=5,sell=45,n=12)]:
            self.assertEqual(reconcile(rest,bad,b,2,other)['reason'],'SOURCE_DISAGREEMENT')
        self.assertFalse(reconcile(rest,other,b,2,dict(other,conflict=True))['valid'])

    def test_receipts_stale_duplicate_or_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'.tape'
            r=dict(k=C.SYMBOLS[0],at=0,n=33,buy=12,sell=4)
            for at,rows,expected in [(60000,[r],1),(59999,[r],0),(60000,[r,r],0),(62000,[r],0)]:
                p.write_text(json.dumps(dict(now=at,rows=rows)))
                self.assertEqual(len(read_tape(root,61)),expected)
            self.assertFalse(read_tape(root,73))
            p.write_text('bad')
            self.assertFalse(read_tape(root,61))

    def test_older_m1_recovery_without_previous_oi_or_backdating(self):
        bars=[Bar(i*60,1,1,1,1,10) for i in range(16)]
        raw=[dict(i=i+1,p=1,v=2,T=1,t=120000+i) for i in range(10)]
        hist={}
        result=update_history(hist,bars,raw,[],'X',.5,900)
        self.assertEqual(result,[180])
        self.assertNotIn(960,hist)
        self.assertEqual(hist[180]['recovered_at'],900)
        self.assertNotIn('oi',hist[180])
        self.assertEqual(hist[180]['delta'],10)
        self.assertFalse(update_history(hist,bars,raw,[],'X',.5,960))
        update_history(hist,bars,raw+[dict(raw[0],t=180000)],[],'X',.5,960)
        self.assertEqual(hist[180]['reason'],'CONFLICT_ID')
        update_history(hist,bars,raw,[],'X',.5,960)
        self.assertFalse(hist[180]['valid'])

    def test_thin_is_not_promoted_by_volume(self):
        b=Bar(60,1,1,1,1,5)
        hist={}
        raw=[dict(i=i,p=1,v=1,T=1,t=60000+i) for i in range(5)]
        update_history(hist,[b],raw,[],'X',1,121)
        update_history(hist,[b],raw[:1],[],'X',1,181)
        self.assertEqual((hist[120]['reason'],hist[120]['trades']),('LOW_COUNT',5))
        self.assertFalse(hist[120]['valid'])


class Entry(unittest.TestCase):
    def test_pressure_replaces_perpetual_only(self):
        for s in (1,-1):
            st,d,a,q=verified_case(s)
            self.assertAlmostEqual(d['core']['measured']['blend'],.2*s)
            d['engine']['flow'].update(spot=True,flow=.1*s)
            self.assertAlmostEqual(flow_review(d)['measured']['blend'],.3*s)
            d['suite']['tape']['disputed']=True
            self.assertIsNone(flow_review(d)['measured'])
            self.assertEqual(flow_review(d)['fallback_reason'],'SOURCE_DISAGREEMENT')

    def test_actual_contradiction_and_only_existing_alternative(self):
        for s in (-1,1):
            st,d,a,q=verified_case(s)
            d['system']='Sniper Entry'
            d['core']['measured'].update(total=-s*20,blend=-.2*s)
            self.assertEqual(final_plan(st,'X',d,q,100,364,100,1)[1],'FLOW_DETECTOR')
            d['alternatives']=[dict(d,system='Starter',family='PBV')]
            p,why=final_plan(st,'X',d,q,100,364,100,1)
            self.assertIsNone(why)
            self.assertEqual(d['system'],'Starter')
            d['core']['measured']['last']=-s
            self.assertEqual(pressure_block(d['core'],'Starter',s),'FLOW_PRESSURE')
            self.assertEqual(final_plan(st,'X',d,q,100,364,100,1)[1],'FLOW_PRESSURE')
            self.assertFalse(st['positions'])

    def test_one_preview_per_identity_and_no_writes(self):
        for s in (-1,1):
            st,d,a,q=verified_case(s)
            before=deepcopy(st)
            lines=[json.dumps(['X',[t,t+20,99.99,100.01]]) for t in (364000,365000)]
            clock=iter((364100,365100))
            replies=list(observe(st,lines,lambda:next(clock)))
            self.assertEqual(len(replies),2)
            self.assertIn('preview',replies[0])
            self.assertEqual(replies[0]['preview']['setup'],'id')
            self.assertNotIn('preview',replies[1])
            self.assertEqual(st,before)

    def test_no_preview_on_expired_signal_reuse_or_block(self):
        st,d,a,q=verified_case()
        def run(at=364100):
            return preview(st,'X',a,[at-100,at-90,99.99,100.01],at)
        self.assertIsNotNone(run())
        self.assertIsNone(run(420000))
        st['used']['X']=300
        self.assertIsNone(run())
        st['used'].clear()
        st['positions']={'Y':dict(risk=3)}
        self.assertIsNone(run())
        st['positions'].clear()
        d.update(status='WAIT_CONFIRM',reason='SLOTS')
        self.assertIsNone(run())
        d['reason']='BBO_UNAVAILABLE'
        self.assertIsNotNone(run())
        st['handoff']=True
        self.assertIsNone(run())

    def test_handoff_forbids_all_new_entries(self):
        def forced(*args):
            row=analyze(*args)
            row.update(status='READY',side=1,system='Starter',family='PBV')
            return row
        with patch('zenalgo.analyze',side_effect=forced):
            st=cycle(fresh(),Fixture(),handoff=True)
        self.assertFalse(st['positions'] or st['closed'] or st['used'])
        self.assertTrue(all(r['reason']=='HANDOFF' for r in st['rows'].values()))

    def test_resume_only_explicit_scan(self):
        script=Path(__file__).resolve().with_name('zenalgo_observe.sh')
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder);(base/'runtime').mkdir()
            (base/'runtime/zenalgo_state.json').write_text('{"mode":"PAPER","positions":{}}')
            cmd=base/'timeout';cmd.write_text('#!/bin/sh\necho called >> seen\n');cmd.chmod(0o755)
            for job in ['tests','scan']:
                subprocess.run(['bash',script,'--resume'],cwd=folder,check=True,
                    env=dict(os.environ,GITHUB_JOB=job,PATH=folder+':'+os.environ['PATH']))
            self.assertEqual((base/'seen').read_text(),'called\n')

    def test_matching_old_simulations_requires_full_identity(self):
        row=dict(symbol='X',system='Starter',family='PBV',side=1,opened=10,entry=10,qty=10,tp=12)
        new=dict(closed=[dict(row,net=1)],open=[])
        self.assertEqual(follow(dict(open=[row]),new)[0]['net'],1)
        with self.assertRaises(KeyError):follow(dict(open=[dict(row,qty=11)]),new)
        with patch('research.core4.swings',return_value=[(0,1,'L'),(2,3,'L'),(4,4,'H')]):
            self.assertTrue(pivot_test([],dict(lo=2,hi=2),1))

    def test_rsi_extremes_and_warmup(self):
        from zenalgo_math import rsi_signals
        up=rsi_signals([23,28],[25,26])
        self.assertEqual((up['extreme_cross'],up['histogram'],up['ema100']),(1,2,None))
        self.assertEqual(rsi_signals([77,72],[75,74])['extreme_cross'],-1)
        self.assertEqual(rsi_signals([49,55],[50,51])['extreme_cross'],0)

    def test_five_history_only_at_observation(self):
        st=cycle(fresh(),Fixture())
        for d in st['rows'].values():
            curves=d['suite']['curves']
            self.assertTrue(curves['Q EMA100'])
            for key in ['Volume Z','Delta Z','Open interest Z','Basis Z','USDC Z']:
                self.assertEqual(len(curves[key]),1)
                self.assertGreaterEqual(curves[key][0][0],d['data_quality']['decision_timestamp'])
