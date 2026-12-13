import copy,json,tempfile,unittest
from pathlib import Path
from mexc_storage_v1716 import *
from export_research_v1716 import export

class Storage1716(unittest.TestCase):
    def fixture(self):
        return {'opportunity_ledger':{'observations':[{'ts':i} for i in range(3005)],'resolved':[{'trade_id':'keep','net_r':2}], 'pending':{'p':{'cursor':123}}},'parallel_v164':{'samples':[json.dumps([i,[]]) for i in range(1246)],'sample_fields':['side'],'discarded_samples':12,'books':{'V168_PROFIT_5_7':{'v168_probe_history':[{'trade_id':'a'}],'v168_probes':{'z':{'stop':1}},'oil_active':{'entry':123},'oil_history':[{'net_usd':3}]}}}}
    def test_lossless_diagnostics_roundtrip(self):
        m=self.fixture();before=copy.deepcopy(m)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/ARCHIVE;archive_diagnostics(m,path);archive_diagnostics(m,path)
            for name,b,k in [('opportunity_observations','opportunity_ledger','observations'),('microstructure_samples','parallel_v164','samples')]:
                cold=[r for c in read_stream(m,path,name) for r in c['rows']]
                self.assertEqual(cold+m[b][k],before[b][k]);self.assertEqual(len(list(read_stream(m,path,name))),1)
            self.assertEqual(m['opportunity_ledger']['resolved'],before['opportunity_ledger']['resolved']);self.assertEqual(m['opportunity_ledger']['pending'],before['opportunity_ledger']['pending']);self.assertEqual(m['parallel_v164']['books'],before['parallel_v164']['books']);self.assertEqual(m['parallel_v164']['discarded_samples'],12)
            self.assertLess(len(m['opportunity_ledger']['observations']),768);self.assertLess(len(m['parallel_v164']['samples']),256)
    def test_export_cold_and_hot_in_order(self):
        m=self.fixture()
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);before=copy.deepcopy(m);archive_diagnostics(m,path/ARCHIVE);p=path/'memory.json';p.write_text(dumps(m));out=path/'export';counts=export(p,out)
            self.assertEqual(counts['opportunity_observations'],3005);self.assertEqual(counts['microstructure_samples'],1246)
            for name,b,k in [('opportunity_observations','opportunity_ledger','observations'),('microstructure_samples','parallel_v164','samples')]:
                self.assertEqual([json.loads(x) for x in (out/(name+'.jsonl')).read_text().splitlines()],before[b][k])
    def test_archive_before_trim_and_transactional_stage(self):
        m=self.fixture();book=m['parallel_v164']['books']['V168_PROFIT_5_7'];rows=[{'id':i} for i in range(140)]
        stage(book,'v168_probe_history',rows);self.assertNotIn(STAGE,book) # standalone replay unchanged
        @archival_cycle
        def trim():stage(book,'v168_probe_history',rows)
        trim()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);flush_staged(m,p/ARCHIVE);self.assertEqual(len(book[STAGE]['v168_probe_history']),12)
            chunks=list(read_stream(m,p/ARCHIVE,'paper_V168_PROFIT_5_7_v168_probe_history'));self.assertEqual(chunks[0]['rows']+book[STAGE]['v168_probe_history'],rows)
            mp=p/'memory.json';mp.write_text(dumps(m));export(mp,p/'out');self.assertEqual([json.loads(x) for x in (p/'out/paper_V168_PROFIT_5_7_v168_probe_history.jsonl').read_text().splitlines()],rows+book['v168_probe_history'])
    def test_corruption_detected(self):
        m=self.fixture()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);archive_diagnostics(m,p);ref=m[KEY]['streams']['opportunity_observations']['chunks'][0];(p/ref['file']).write_bytes(b'broken')
            with self.assertRaises(Exception):list(read_stream(m,p,'opportunity_observations'))
    def test_compact_public_does_not_change_trades_or_decision(self):
        opts=[{'rr':1.8,'eligible':False,'money_ok':True},{'rr':2.1,'eligible':True,'money_ok':True},{'rr':3,'eligible':True,'money_ok':True,'research_only':True}];diag={'target_options':opts,'rejections':['x'],'smc_zones':[{}]*9};summary={'v168':{'X':diag},'equity_usdt':103,'potential_calibration':{'n':8},'open_positions':[{'symbol':'X'}]};trade={'symbol':'X','side':1,'stop':2,'v1715_decision':{'state':'HOLD'},'chart_candles_1m':[1],'candidate_diagnostics':[1,2],'v168_diagnostics':diag};state={'main_profile':'P','parallel_v164':{'accounts':{'P':summary}},'main_summary':summary,'instruments':[trade],'top_pick':trade,'closed_history':[{'net_usd':3}]};compact_public(state);self.assertEqual(diag['target_option_count'],2);self.assertEqual(diag['best_target_option']['rr'],2.1);self.assertNotIn('v168_diagnostics',trade);self.assertEqual(trade['stop'],2);self.assertEqual(trade['chart_candles_1m'],[1]);self.assertEqual(trade['v1715_decision'],{'state':'HOLD'});self.assertEqual(state['closed_history'],[{'net_usd':3}]);self.assertEqual(state['main_summary']['equity_usdt'],103);self.assertEqual(summary['potential_calibration'],{'n':8});self.assertEqual(state['top_pick'],{'symbol':'X'})
    def test_repeated_archive_append_and_idempotence(self):
        m=self.fixture()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);archive_diagnostics(m,p);first=copy.deepcopy(m[KEY]);archive_diagnostics(m,p);self.assertEqual(first,m[KEY]);m['parallel_v164']['samples'] += [str(i) for i in range(256)];archive_diagnostics(m,p);chunks=list(read_stream(m,p,'microstructure_samples'));self.assertEqual(len(chunks),2);self.assertEqual(chunks[1]['start'],len(chunks[0]['rows']))

    def test_legacy_csv_export_includes_cold_samples(self):
        from export_v164_observations import export as export_csv
        m=self.fixture();m['parallel_v164']['samples']=[json.dumps([i,[['X',1]]]) for i in range(400)]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);archive_diagnostics(m,p/ARCHIVE);export_csv(m,p/'csv',p/ARCHIVE)
            import csv
            with (p/'csv/microstructure_samples.csv').open() as f:rows=list(csv.DictReader(f))
            self.assertEqual(len(rows),400);self.assertEqual(rows[0]['decision_ts'],'0');self.assertEqual(rows[-1]['decision_ts'],'399')
