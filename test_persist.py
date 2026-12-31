"""Exercise the real writer in a temporary, network-free repository."""
from pathlib import Path
import os,subprocess,tempfile,unittest


class Persistence(unittest.TestCase):
    def test_reject_retry_ack_and_race(self):
        path=Path(__file__).resolve().with_name('persist.sh')
        for mode in ('reject','ack','race','permanent'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);runtime=root/'runtime';runtime.mkdir()
                for name in ('zenalgo_state','multi_scanner_state','multi_scanner_events'):
                    (runtime/(name+'.json')).write_text('{}')
                (runtime/'parent').write_text('old')
                (root/'remote').write_text('old')
                (root/'git').write_text("""#!/bin/bash
case "$1" in
 config) ;;
 hash-object) echo blob ;;
 mktree) cat >/dev/null; echo tree ;;
 commit-tree) echo new ;;
 ls-remote) printf '%s\\trefs/heads/zenalgo-state\\n' "$(cat remote)" ;;
 push)
   for i in {1..100}; do [[ -e observing ]] && break; /bin/sleep .02; done
   [[ -e observing ]] || exit 3
   echo "$3" >> pushes
   if [[ $MODE == permanent ]]; then exit 1; fi
   if [[ $MODE == race ]]; then echo other >remote; exit 1; fi
   if [[ $MODE == ack ]]; then echo new >remote; exit 1; fi
   if [[ $(wc -l <pushes) -eq 1 ]]; then exit 1; fi
   echo new >remote ;;
 *) exit 2 ;;
esac
""")
                (root/'sleep').write_text('#!/bin/sh\nexit 0\n')
                for tool in ('git','sleep'):(root/tool).chmod(0o755)
                (root/'zenalgo_observe.sh').write_text("""
set -eu
[[ $(cat runtime/parent) == old ]]
echo started >> observing
for i in {1..100}; do [[ -f pushes ]] && break; /bin/sleep .02; done
[[ -e pushes ]]
echo done >> observing
""")
                env=dict(os.environ,MODE=mode,GITHUB_JOB='continue-paper',PATH=folder+':'+os.environ['PATH'])
                run=subprocess.run(['bash',str(path)],cwd=folder,env=env,capture_output=True)
                ok=mode in ('ack','reject')
                self.assertEqual(run.returncode==0,ok,run.stderr)
                self.assertEqual((runtime/'parent').read_text().strip(),'new' if ok else 'old')
                self.assertEqual((root/'observing').read_text().splitlines(),['started','done'])
                calls=(root/'pushes').read_text().splitlines()
                self.assertEqual(calls,['new:refs/heads/zenalgo-state']*dict(reject=2,ack=1,race=1,permanent=4)[mode])
