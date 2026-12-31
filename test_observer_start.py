import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from zenalgo_data import load_watch


class Startup(unittest.TestCase):
    def test_only_same_position_timestamps_survive(self):
        last={k:dict(opened=n,at=t) for k,n,t in [('A',1,8000),('B',3,7000),('C',2,12000),('D',4,8000)]}
        state=dict(updated=10,positions={k:dict(opened=n) for k,n in [('A',1),('B',2),('C',2)]},
                   watch=dict(parent=9,stats=dict(lastVerified=last),events=[1],fast=[2]))
        with tempfile.TemporaryDirectory() as tmp:
            load_watch(Path(tmp),state)
            self.assertNotIn('watch',state)
            self.assertEqual(state['observer_resume'],{'A':last['A']})
            state['positions']['A']['opened']=9
            load_watch(Path(tmp),state)
            self.assertEqual(state['observer_resume'],{})

    def test_start_before_sleep_and_after_commit(self):
        repo=Path(__file__).resolve().parent
        workflow=(repo/'.github/workflows/paper.yml').read_text().split('  continue-paper:')[1]
        self.assertLess(workflow.index('bash zenalgo_observe.sh'),workflow.index('for cycle'))
        writer=(repo/'persist.sh').read_text()
        self.assertLess(writer.index('git commit-tree'),writer.index('bash zenalgo_observe.sh'))
        self.assertLess(writer.index('bash zenalgo_observe.sh'),writer.index('git push origin'))
        self.assertLess(writer.index('mv runtime/parent.tmp'),writer.rindex('wait "$observer"'))
        with tempfile.TemporaryDirectory() as td:
            tmp=Path(td)
            (tmp/'runtime').mkdir()
            ledger=tmp/'runtime/zenalgo_state.json'
            ledger.write_text('{"mode":"PAPER","positions":{}}')
            stub=tmp/'timeout'
            stub.write_text('#!/bin/sh\necho "$@" >> log\n')
            stub.chmod(0o755)
            for job in ('scan','tests','continue-paper'):
                subprocess.run(['bash',repo/'zenalgo_observe.sh'],cwd=tmp,check=True,
                    env=dict(os.environ,PATH=td+':'+os.environ['PATH'],GITHUB_JOB=job))
            self.assertEqual((tmp/'log').read_text().splitlines(),
                ['120s node zenalgo_watch.cjs runtime/zenalgo_state.json runtime/.watch'])
            self.assertEqual(ledger.read_text(),'{"mode":"PAPER","positions":{}}')
