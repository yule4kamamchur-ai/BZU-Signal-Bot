import json
import tempfile
import unittest
from pathlib import Path
from urllib.request import urlopen
from unittest.mock import patch

from mexc_dashboard_events_v1717 import event_index, write_index
from mexc_worker import serve


def snapshot(ts=1000):
    return {'main_profile':'V168_PROFIT_5_7', 'updated_ts':ts,'last_attempt_ts':ts,
            'instruments':[{'symbol':'ORDI_USDT','status':'IN_TRADE','phase':'OPEN','signal_id':'ID','opened_ts':1,'side':1,'stop':2.4,'stop_effective_ts':2,'chart_candles_1m':[{'t':1}]*1000},
                           {'symbol':'XPT_USDT','status':'IN_TRADE','phase':'PENDING_LIMIT'},{'symbol':'SOL_USDT','status':'WATCH'}],
            'closed_history':[{'symbol':'XPT_USDT','closed_ts':i,'net_usd':1,'reason':'STOP','private_extra':'not exported'} for i in range(30)],'private_extra':'not exported'}


class EventIndexTest(unittest.TestCase):
    def test_bounded_and_public_only(self):
        state=snapshot(); result=event_index(state)
        self.assertEqual(result['revision'],1000); self.assertEqual(len(result['active']),1)
        self.assertEqual(result['active'][0]['stop'],2.4);self.assertEqual(result['active'][0]['signal_id'],'ID')
        self.assertEqual(len(result['closed']),16);self.assertEqual(result['closed'][0]['closed_ts'],14)
        self.assertNotIn('private_extra',json.dumps(result));self.assertNotIn('chart_candles',json.dumps(result))
        self.assertEqual(len(state['closed_history']),30)

    def test_failure_heartbeat_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'state.json'; e=Path(d)/'events.json'; state=snapshot();state['last_attempt_ts']=2000
            p.write_text(json.dumps(state)); before=p.read_bytes();write_index(p,e)
            self.assertEqual(json.loads(e.read_text())['revision'],2000);self.assertEqual(p.read_bytes(),before)
            self.assertFalse(e.with_suffix('.json.tmp').exists())
            p.write_text('{bad'); old=e.read_bytes()
            with self.assertRaises(ValueError):write_index(p,e)
            self.assertEqual(e.read_bytes(),old)

    def test_worker_revision_cache(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'multi_scanner_state.json';p.write_text(json.dumps(snapshot()))
            server=serve(root,p,'127.0.0.1',0)
            url=f'http://127.0.0.1:{server.server_port}/multi_scanner_events.json'
            try:
                with patch('mexc_worker.event_index',wraps=event_index) as build:
                    for _ in range(2):
                        with urlopen(url,timeout=2) as r:
                            self.assertIn('no-store',r.headers['Cache-Control']);self.assertEqual(json.load(r)['revision'],1000)
                    self.assertEqual(build.call_count,1)
                    temp=root/'tmp.json';temp.write_text(json.dumps(snapshot(2000)));temp.replace(p)
                    with urlopen(url,timeout=2) as r:self.assertEqual(json.load(r)['revision'],2000)
                    self.assertEqual(build.call_count,2)
            finally:server.shutdown();server.server_close()

    def test_workflow_publishes_same_commit(self):
        y=Path('.github/workflows/main.yml').read_text()
        self.assertIn('python mexc_dashboard_events_v1717.py',y)
        self.assertIn('git add -f multi_scanner_state.json multi_scanner_memory.json multi_scanner_events.json',y)
        self.assertIn('multi_scanner_state.json multi_scanner_events.json pages-artifact/',y)
        self.assertIn('multi_scanner_memory.json multi_scanner_events.json research_archive',y)
        self.assertNotIn('issues:',y)

if __name__=='__main__': unittest.main()
