"""Prospective PAPER-only raw proof. Stream and REST never fill each other's gaps."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

from test_zenalgo_passive_oi import inputs, BASE, SYMBOL, DURL
import zenalgo_passive_oi as oi

FLAG='MOON_PASSIVE_WS_PRINTS_ENABLED'


def fixture(i=0,count=10):
    bars,h,q,feed,cut=inputs(i,count=count)
    group={}
    for x in feed.cache[DURL]:
        minute=x['t']//60000*60
        group.setdefault(minute,[]).append([x['i'],x['t'],x['T'],x['v'],x['p'],x['t']+3])
    rest=feed.cache[DURL]
    # Existing complete REST history, with only partial REST for the two newest minutes.
    feed.cache[DURL]=rest[:-2*count]+rest[-2*count:-2*count+3]
    recent={}
    for x in h[-2:]:
        x.update(via='WS',stream='continuous')
        t=x['at']-60
        recent[str(t)]=group[t]
        x['flow_received_ms']=group[t][-1][-1]
    feed.passive_ws=(cut-10,dict(started=(BASE-18*60)*1000,now=cut-200,rows={SYMBOL:recent}))
    return bars,h,q,feed,cut


def run(state,args,flag='1'):
    out={}
    with patch.dict(os.environ,{oi.FLAG:'1',FLAG:flag},clear=True):
        oi.attach(state,SYMBOL,out,*args)
    return out[oi.OUTPUT]


class WS(TestCase):
    def test_complete_separate_source(self):
        args=fixture()
        self.assertEqual(run({},args,'0')['observed_delta14']['status'],'UNKNOWN')
        state={}
        detail=run(state,args)['observed_delta14']
        self.assertEqual(detail['status'],'EXACT_OBSERVED_DELTA14')
        self.assertEqual(detail['trades'],140)
        self.assertEqual(detail['native_strict_minutes'],14)
        self.assertEqual(detail['ws_minutes'],2)
        self.assertEqual(detail['authority'],'RESEARCH_ONLY_NO_TRADING_VOTE')
        stored=state[oi.KEY][SYMBOL]['minutes'][str(BASE-60)]
        self.assertEqual(stored['source'],'WS_CONTINUOUS')
        self.assertEqual(stored['ws']['received'][-1],args[1][-1]['flow_received_ms'])
        self.assertIsInstance(stored['prints'][0][0],str)

    def test_clocks_sources_and_partial_pages(self):
        for case in ('future','stale','late','read','start','partial','replayed','id',
                     'cycle','price','side','qty','received','timestamp','opaque','no_bar'):
            with self.subTest(case=case):
                b,h,q,f,c=fixture()
                read,data=f.passive_ws
                a,z=data['rows'][SYMBOL].values()
                if case=='future': z[0][-1]=c+1
                if case=='stale': data['now']-=5001
                if case=='late': f.passive_ws=(c-21000,dict(data,now=c-22000))
                if case=='read': f.passive_ws=(c+1,data)
                if case=='start': data['started']=(BASE-60)*1000+1
                if case=='partial': a.pop(0)
                if case=='replayed': z[1][0]=z[0][0]
                if case=='id': z[1][0]=a[1][0]
                if case=='cycle': h[-1]['stream']='cycle'
                if case=='price': z[0][4]=2
                if case=='side': z[0][2]=2
                if case=='qty': z[0][3]=2
                if case=='received': h[-1]['flow_received_ms']+=1
                if case=='timestamp': z[0][1]=a[0][1]
                if case=='opaque': z[0][0]=123
                if case=='no_bar': f.cache={DURL:f.cache[DURL]}
                self.assertEqual(run({},(b,h,q,f,c))['observed_delta14']['status'],'UNKNOWN')

    def test_rest_conflict_sticky_and_no_stitching(self):
        for mode in ['disagreement','extra','marker','union']:
            with self.subTest(mode=mode):
                args=fixture()
                f=args[3]
                rows=f.passive_ws[1]['rows'][SYMBOL]
                key=str(BASE-120)
                if mode=='disagreement': f.cache[DURL][-1]['T']=2
                if mode=='extra': f.cache[DURL][-1]['i']='other'
                if mode=='marker': rows[key]='CONFLICT'
                if mode=='union': rows[key]=rows[key][3:]
                s={}
                self.assertEqual(run(s,args)['observed_delta14']['status'],'UNKNOWN')
                if mode!='union':
                    self.assertEqual(s[oi.KEY][SYMBOL]['minutes'][key],dict(status='CONFLICT'))
                    self.assertEqual(run(json.loads(json.dumps(s)),fixture(1))['observed_delta14']['status'],'UNKNOWN')

    def test_rest_exact_falsified_by_extra_ws_id(self):
        args=fixture()
        args[3].cache[DURL]=inputs(0,count=10)[3].cache[DURL]
        self.assertNotIn('ws_minutes',run({},args)['observed_delta14'])
        args[3].passive_ws[1]['rows'][SYMBOL][str(BASE-60)][2][0]='different'
        self.assertEqual(run({},args)['observed_delta14']['reason'],'CONFLICT_ID')

    def test_restart_provenance_and_rollback(self):
        state={}
        run(state,fixture())
        state=json.loads(json.dumps(state))
        args=inputs(1,count=10)
        d=run(state,args,'0')['observed_delta14']
        self.assertEqual(d['ws_minutes'],2)
        r=state[oi.KEY][SYMBOL]['minutes'][str(BASE-60)]
        r['ws']['received'][0]=r['prints'][0][1]-1
        r['sha256']=oi.digest({k:v for k,v in r.items() if k!='sha256'})
        args=fixture(2)
        args[3].cache[DURL]=[]
        self.assertEqual(run(state,args)['observed_delta14']['status'],'UNKNOWN')
        for i in range(3,10):
            run(state,fixture(i),'0')
        self.assertNotIn('WS_CONTINUOUS',json.dumps(state))

    def test_interval_and_delayed_quote_boundaries(self):
        state={}
        for i in range(3):
            args=fixture(i)
            args[3].cache[DURL]=[]
            r=run(state,args)
            state=json.loads(json.dumps(state))
        self.assertEqual((r['status'],r['ws_minutes'],r['trades']),('EXACT_OBSERVED_INTERVAL',3,20))
        self.assertEqual(r['oi_clock'],'TICKER_PAYLOAD_TIMESTAMP_ONLY')
        self.assertEqual(r['observed_delta14']['status'],'UNKNOWN')

    def test_node_aggregate_identity_and_source_roundtrip(self):
        import zenalgo_passive_ws as ws
        b,h,q,f,c=fixture()
        raw=f.passive_ws[1]
        script="""
const assert=require('node:assert/strict'), {collector}=require('./zenalgo_tape.cjs');
const {started,now,rows}=JSON.parse(require('fs').readFileSync(0,'utf8'));
const k=Object.keys(rows)[0], items=Object.values(rows[k]).flat();
const on=collector([k],started,true),off=collector([k],started);
for(const [i,t,T,v,p,received] of items){
  for(const x of [off,on]){
    x.ingest(k,{i,t,T,v,p},received);
    x.ingest(k,{i,t,T,v,p},received+1);
  }
}
assert.equal(off.proof(now),null);
assert.deepEqual(off.snapshot(now),on.snapshot(now));
const out=on.proof(now);
const [i,t,T,v,p,received]=items[0];
on.ingest(k,{i,t,T,v,p:2},received+1);
assert.equal(on.proof(now).rows[k][Math.floor(t/60000)*60],'CONFLICT');
process.stdout.write(JSON.stringify([out,off.snapshot(now)]));
"""
        data=subprocess.run(['node','-e',script],input=json.dumps(raw),text=True,
                            check=True,capture_output=True).stdout
        out,summary=json.loads(data)
        self.assertEqual(out,raw)
        data=json.dumps(out)
        from zenalgo_data import update_history
        hist={}
        rolling={(x['k'],x['at']):x for x in summary['rows']}
        update_history(hist,b,f.cache[DURL],[],SYMBOL,1,f.now,rolling,f.receipts_ms[DURL],c-1)
        h=[hist[k] for k in sorted(hist)]
        self.assertEqual([x.get('stream') for x in h[-2:]],['continuous']*2)
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{ws.FLAG:'1',oi.FLAG:'1'},clear=True), \
                patch.object(ws.time,'time_ns',return_value=(c-10)*1000000):
            f.tape_root=Path(root)
            path=f.tape_root/'.moon-ws-prints'
            for bad in (None,'{',data+' '*ws.MAX_BYTES,'[]','{}'):
                if bad is not None: path.write_text(bad)
                ws.capture(f)
                self.assertIsNone(f.passive_ws)
            path.write_text(data)
            with patch.dict(os.environ,{oi.FLAG:'0'}):
                ws.capture(f)
                self.assertIsNone(f.passive_ws)
            ws.capture(f)
            self.assertEqual(f.passive_ws,(c-10,raw))
            self.assertEqual(run({},(b,h,q,f,c))['observed_delta14']['delta'],112)

    def test_node_budget_opaque_ids_and_closed_minutes(self):
        script="""
const assert=require('node:assert/strict'), {collector}=require('./zenalgo_tape.cjs');
const symbols=Array.from({length:7},(_,i)=>'PAIR'+i);
const start=1798782000000,b=collector(symbols,start+1,true);
for(const k of symbols)for(let m=0;m<6;m++)for(let j=0;j<(m===3?5:600);j++){
  const t=start+m*60000+j+5;
  b.ingest(k,{i:'9'.repeat(50)+m+'_'+j,t,T:1,v:1,p:1},t+5);
}
const out=b.proof(start+5*60000+2000);
assert.ok(Buffer.byteLength(JSON.stringify(out))<=256*1024);
for(const k of symbols){
  assert.ok(Buffer.byteLength(JSON.stringify(out.rows[k]))<=36*1024);
  assert.deepEqual(Object.keys(out.rows[k]),[String(start/1000+180)]);
  assert.equal(Object.values(out.rows[k])[0].length,5);
}
"""
        subprocess.run(['node','-e',script],check=True)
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

    def test_dense_stream_after_seven_restarts(self):
        # This branch works independently. Also exercise the optional codec
        # when the two changes are checked out in a common worktree.
        for packed in ('0','1'):
            s={}
            for i in range(7):
                b,h,q,f,c=fixture(i,count=25)
                f.cache[DURL]=[]
                out={}
                flags={oi.FLAG:'1',FLAG:'1','MOON_PASSIVE_COMPRESSION_ENABLED':packed}
                with patch.dict(os.environ,flags,clear=True):
                    oi.attach(s,SYMBOL,out,b,h,q,f,c)
                s=json.loads(json.dumps(s))
                minutes=s[oi.KEY][SYMBOL]['minutes']
                self.assertLessEqual(len(json.dumps(minutes,separators=(',',':')).encode()),15000)
                d=out[oi.OUTPUT]['observed_delta14']
                if i<6 or packed=='0' or not hasattr(oi,'codec'):
                    self.assertEqual(d['status'],'UNKNOWN')
                else:
                    self.assertEqual((d['trades'],d['delta'],d['ws_minutes']),(350,322,14))
