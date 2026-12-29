"""Run only with a frozen, read-only zenalgo-state history. No ledger writes."""
import gzip,json,sys
from pathlib import Path
from research.synchronized import collect
from research.funding import download
from research.paired import run

def main(ref,folder):
    root=Path(folder);root.mkdir(exist_ok=True)
    archive=root/'sync.gz'
    collect(ref,archive,240)
    data=json.loads(gzip.decompress(archive.read_bytes()))
    download(root,data['rows'][0]['t'])
    result=run(root)
    print('SAMPLE',result['ref'],result['total'],result['accepted'],result['excluded'])
    for n,items in result['systems'].items():
        print('MOON',n,result['detectors'][n]['passed'],[(v,items[v]['executed'],items[v]['trades'],
              round(items[v]['net'],4),items[v]['window_closes']) for v in ('common','independent','soft','conditional')])
    (root/'report.json').write_text(json.dumps(result,allow_nan=False,ensure_ascii=False,indent=2))

if __name__=='__main__':main(*sys.argv[1:])
