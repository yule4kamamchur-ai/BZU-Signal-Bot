"""Apply the existing data gate to one frozen history. Discard transient raw copies."""
from tempfile import TemporaryDirectory
from pathlib import Path
from research.core11.audit import git,END,REV
from research.mike_core10.backtest_gate import snapshot_gate
import json


def run():
    with TemporaryDirectory() as directory:
        root=Path(directory)
        manifest=root/'manifest'
        with manifest.open('w') as out:
            for sha in reversed(git('rev-list','-240',END).decode().split()):
                ref=sha+':zenalgo_state.json'
                blob=git('rev-parse',ref).decode().strip()
                (root/(sha+'.json')).write_bytes(git('show',ref))
                print(sha,blob,file=out)
        return snapshot_gate(root,manifest,REV)


if __name__=='__main__':
    print(json.dumps(run(),indent=1))
