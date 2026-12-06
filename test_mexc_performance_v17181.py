"""Lossless storage, independent archive coverage, scoped caching, adaptive geometry."""
import copy,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import mexc_storage_v17181 as store
import mexc_storage_v1716 as cold
import mexc_universe_v1718 as u
import mexc_asset_dna_v171 as dna
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
from export_research_v1716 import export
from test_mexc_asset_dna_v171 import NOW,series,displaced_candidate
from test_mexc_profit_v168 import candidate,hist
from test_mexc_supertrend_v166 import T


class Performance17181(unittest.TestCase):
    def fixture(self):
        rows=[{'trade_id':f'trade{i}','extra_long_field_name':i,'optional':None,'nested':{'x':[i,None]}} if i%2 else {'trade_id':f'trade{i}','extra_long_field_name':i,'nested':{'x':[i,None]}} for i in range(128)]
        return {'opportunity_ledger':{'resolved':rows,'pending':{'x':{'stop':3}}},'parallel_v164':{'books':{p.PROFILE:{'v168_probe_history':copy.deepcopy(rows),'v168_probe_unfilled':copy.deepcopy(rows),'v168_ukoil_usdt_active':{'stop':2},'v168_ukoil_usdt_history':[{'net_usd':12.0}]}}}}

    def test_exact_lossless_roundtrip_and_size(self):
        m=self.fixture();before=copy.deepcopy(m);packed=store.pack_memory(m)
        self.assertEqual(packed['opportunity_ledger']['resolved']['format'],store.FORMAT)
        self.assertLess(cold.size(packed),cold.size(m));self.assertEqual(m,before)
        self.assertEqual(store.unpack_memory(json.loads(cold.dumps(packed))),before)
        self.assertEqual(list(store.unpack_memory(packed)['opportunity_ledger']['resolved'][0]),list(before['opportunity_ledger']['resolved'][0]))
        self.assertEqual(store.pack_memory(packed),packed)

    def test_legacy_and_packed_reader_and_rollback(self):
        m=self.fixture()
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'memory.json';a.write_text(cold.dumps(m));self.assertEqual(store.load_memory(a),m)
            a.write_text(cold.dumps(store.pack_memory(m)));self.assertEqual(store.load_memory(a),m)
            malformed=json.loads(a.read_text());malformed['opportunity_ledger']['resolved']['rows'][0][0]=1000;a.write_text(cold.dumps(malformed))
            with self.assertRaises(ValueError):store.load_memory(a)

    def test_notification_write_preserves_packed_rows(self):
        m=self.fixture()
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'TELEGRAM_TOKEN':'test','TELEGRAM_CHAT_ID':'test'}):
            f=Path(d)/'memory.json';f.write_text(cold.dumps(store.pack_memory(m)))
            self.assertEqual(sc.maybe_notify({'updated_ts':T,'main_profile':p.PROFILE,'main_status':'OK','instruments':[]},f),[])
            saved=store.load_memory(f)
            for k in m:self.assertEqual(saved[k],m[k])
            self.assertEqual(json.loads(f.read_text())['opportunity_ledger']['resolved']['format'],store.FORMAT)

    def test_archive_health_missing_corrupt_and_partial_export(self):
        m={'opportunity_ledger':{'observations':[{'ts':i} for i in range(1400)]}}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);arc=root/cold.ARCHIVE;cold.archive_diagnostics(m,arc)
            # Two batches written on separate cycles (the original batching rule).
            m['opportunity_ledger']['observations'] += [{'ts':i} for i in range(1400,2000)];cold.archive_diagnostics(m,arc)
            refs=m[cold.KEY]['streams']['opportunity_observations']['chunks'];self.assertGreaterEqual(len(refs),2)
            self.assertEqual(store.archive_health(m,arc,verify=True)['status'],'OK')
            (arc/refs[0]['file']).unlink();report=store.archive_health(m,arc,verify=True)
            self.assertEqual(report['missing'],[refs[0]['file']]);self.assertEqual(report['status'],'INCOMPLETE')
            f=root/'memory.json';f.write_text(cold.dumps(m));before=f.read_bytes()
            with self.assertRaises(ValueError):export(f,root/'strict')
            count=export(f,root/'partial',allow_incomplete=True)['opportunity_observations'];self.assertEqual(count,2000-refs[0]['count'])
            manifest=json.loads((root/'partial'/'manifest.json').read_text());self.assertFalse(manifest['complete']);self.assertEqual(manifest['archive_integrity']['missing'],report['missing'])
            self.assertEqual(before,f.read_bytes());(arc/refs[1]['file']).write_bytes(b'not gzip')
            self.assertIn(refs[1]['file'],store.archive_health(m,arc,verify=True)['invalid'])

    def test_cache_exact_and_isolated(self):
        c=dna.tag(p.tag_target(candidate(symbol='SUI_USDT')));rows=[hist(c,i) for i in range(8)]
        cache=dna.EvidenceCache(rows,T)
        for alt in (c,{**c,'tp':999.},{**c,'side':-1},{**c,'symbol':'NEAR_USDT'},{**c,'order_type':'LIMIT'}):
            self.assertEqual(cache.get(alt),dna.evidence(alt,rows,T))
        self.assertEqual((cache.hits,cache.misses),(1,4));x=cache.get(c);x['n']=99;self.assertEqual(cache.get(c)['n'],8)
        self.assertEqual(dna.EvidenceCache([],T).get(c)['n'],0)

    def test_geometry_wider_only_new_and_real_anchor(self):
        for side in (1,-1):
            for sym in u.NEW_SYMBOLS:
                s=series(1);hour=[sc.Bar(b.ts,100,101.6+.01*i,95.8 if i==23 else 97.8+.015*i,100.05,100) for i,b in enumerate(s[3])]
                if side==-1:
                    s=series(-1);hour=[sc.Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close,b.volume) for b in hour]
                s=(s[0],s[1],s[2],hour,s[4]);c={**displaced_candidate(side),'symbol':sym}
                out,reason=dna.displaced(c,s,[],NOW);self.assertTrue(out,reason)
                for a in out:
                    self.assertGreater(a['risk']/a['entry'],.03);self.assertLessEqual(a['risk']/a['entry'],.05)
                    self.assertGreater(side*(a['v171_entry']['h1_anchor']-a['stop']),0)
                    a.update(tp=a['entry']+side*2.5*a['risk'],target_kind='V1684_CONFIRMED_ZONE',rr=2.5)
                    a=dna.tag(p.tag_target(a));z=p.size(a,{});self.assertIsNotNone(z);self.assertLessEqual(z['portfolio_reserved_risk_usd'],15.);self.assertLessEqual(z['effective_leverage'],5)
                self.assertEqual(dna.displaced({**c,'symbol':'ORDI_USDT'},s,[],NOW)[0],[])
                self.assertTrue(all(a['v171_entry']['adaptive_profile']['policy']=='V17181_ADAPTIVE_ATR_SPREAD' for a in out))

    def test_policy_evidence_not_mixed(self):
        c=dna.tag(p.tag_target(candidate(symbol='ATOM_USDT')));c['v171_entry']={'adaptive_profile':{'policy':'V17181_ADAPTIVE_ATR_SPREAD'}}
        h=hist(c,1,alpha_exit_policy=dna.POLICY,v171_entry={'adaptive_profile':{'policy':'V1718_ADAPTIVE_ATR_SPREAD'}})
        self.assertEqual(dna.evidence(c,[h],T)['exact_n'],0)
        h['v171_entry']=c['v171_entry'];self.assertEqual(dna.evidence(c,[h],T)['exact_n'],1)

    def test_guard_workflow(self):
        y=Path('.github/workflows/compact_git_history.yml').read_text();self.assertLess(y.index('python3 mexc_storage_v17181.py --verify'),y.index('git checkout --orphan'))

if __name__=='__main__':unittest.main()
