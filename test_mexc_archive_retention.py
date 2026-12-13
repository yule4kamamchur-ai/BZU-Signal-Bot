import json, tempfile, unittest
from pathlib import Path
import mexc_archive_retention as ret
from mexc_storage_v1716 import KEY, ARCHIVE, _write_chunk, read_stream
from mexc_storage_v17181 import archive_health

NOW = 1_800_000_000_000
DAY = ret.DAY


def build(root, days_old=(40, 30, 20, 10, 5, 2, 1, 0)):
    """One chunk per entry: obs rows are dicts, samples are JSON strings, evidence rows have no ts."""
    memory = {'last_run_ts': 1, 'keep': {'x': [1, 2, 3]}}
    directory = Path(root) / ARCHIVE
    for age in days_old:
        ts = NOW - age * DAY
        _write_chunk(memory, directory, 'opportunity_observations', [{'ts': ts, 'symbol': 'A'}, {'ts': ts + 1, 'symbol': 'B'}])
        _write_chunk(memory, directory, 'microstructure_samples', [json.dumps([ts, [['A', 1]]]), json.dumps([ts + 1, [['A', 2]]])], fields=['f'])
        _write_chunk(memory, directory, 'opportunity_resolved', [{'closed': ts}, {'closed': ts + 1}])
    path = Path(root) / 'multi_scanner_memory.json'
    path.write_text(ret._dump(memory), encoding='utf-8')
    return path, directory


class RetentionTests(unittest.TestCase):
    def test_preview_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            path, directory = build(d)
            before = path.read_bytes(); files = sorted(p.name for p in directory.iterdir())
            rep = ret.run(path, 'preview', now_ms=NOW)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(sorted(p.name for p in directory.iterdir()), files)
            self.assertGreater(rep['streams']['opportunity_observations']['drop_chunks'], 0)

    def test_clean_prunes_only_old_prefix_and_stays_valid(self):
        with tempfile.TemporaryDirectory() as d:
            path, directory = build(d)
            rep = ret.run(path, 'clean', {'opportunity_observations': 14, 'microstructure_samples': 45}, now_ms=NOW)
            m = json.loads(path.read_text(encoding='utf-8'))
            s = m[KEY]['streams']
            # observations: ages 40,30,20 dropped (14d); samples: none older than 45d
            self.assertEqual(s['opportunity_observations']['pruned_chunks'], 3)
            self.assertEqual(s['opportunity_observations']['pruned_count'], 6)
            self.assertNotIn('pruned_count', s['microstructure_samples'])
            self.assertNotIn('pruned_count', s['opportunity_resolved'])
            self.assertEqual(len(s['opportunity_resolved']['chunks']), 8)
            self.assertEqual(archive_health(m, directory, verify=True)['status'], 'OK')
            rows = [r for c in read_stream(m, directory, 'opportunity_observations') for r in c['rows']]
            self.assertEqual(len(rows), 10)
            self.assertEqual(m['keep'], {'x': [1, 2, 3]})
            self.assertEqual(rep['archive_after']['status'], 'OK')

    def test_new_chunks_after_prune_keep_manifest_consistent(self):
        with tempfile.TemporaryDirectory() as d:
            path, directory = build(d)
            ret.run(path, 'clean', {'opportunity_observations': 14}, now_ms=NOW)
            m = json.loads(path.read_text(encoding='utf-8'))
            _write_chunk(m, directory, 'opportunity_observations', [{'ts': NOW, 'symbol': 'N'}])
            self.assertEqual(archive_health(m, directory, verify=True)['status'], 'OK')
            self.assertEqual(sum(len(c['rows']) for c in read_stream(m, directory, 'opportunity_observations')), 11)

    def test_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            path, _ = build(d)
            ret.run(path, 'clean', now_ms=NOW)
            once = path.read_bytes()
            rep = ret.run(path, 'clean', now_ms=NOW)
            self.assertEqual(path.read_bytes(), once)
            self.assertEqual(sum(v['drop_chunks'] for v in rep['streams'].values()), 0)

    def test_keep_min_chunks_protects_newest(self):
        with tempfile.TemporaryDirectory() as d:
            path, directory = build(d, days_old=(90, 80, 70, 60, 50))
            ret.run(path, 'clean', {'opportunity_observations': 3}, now_ms=NOW, keep_min=4)
            m = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(len(m[KEY]['streams']['opportunity_observations']['chunks']), 4)

    def test_missing_head_chunk_is_repaired(self):
        with tempfile.TemporaryDirectory() as d:
            path, directory = build(d)
            m = json.loads(path.read_text(encoding='utf-8'))
            head = m[KEY]['streams']['opportunity_observations']['chunks'][0]['file']
            (directory / head).unlink()
            rep = ret.run(path, 'clean', {'opportunity_observations': 14}, now_ms=NOW)
            self.assertEqual(rep['archive_after']['status'], 'OK')

    def test_missing_middle_chunk_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            path, directory = build(d)
            m = json.loads(path.read_text(encoding='utf-8'))
            mid = m[KEY]['streams']['opportunity_observations']['chunks'][5]['file']
            (directory / mid).unlink()
            before = path.read_bytes()
            with self.assertRaises(SystemExit):
                ret.run(path, 'clean', now_ms=NOW)
            self.assertEqual(path.read_bytes(), before)

    def test_corrupt_chunk_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            path, directory = build(d)
            m = json.loads(path.read_text(encoding='utf-8'))
            (directory / m[KEY]['streams']['microstructure_samples']['chunks'][-1]['file']).write_bytes(b'broken')
            with self.assertRaises(SystemExit):
                ret.run(path, 'clean', now_ms=NOW)

    def test_non_roundtrip_memory_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            path, _ = build(d)
            path.write_text(json.dumps(json.loads(path.read_text(encoding='utf-8')), indent=2), encoding='utf-8')
            with self.assertRaises(SystemExit):
                ret.run(path, 'clean', now_ms=NOW)

    def test_retention_floor(self):
        with self.assertRaises(SystemExit):
            ret.main(['--observations-days', '1'])


if __name__ == '__main__':
    unittest.main()
