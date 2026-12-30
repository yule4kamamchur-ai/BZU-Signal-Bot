"""Match the previously unresolved isolated simulations to their completed records."""
from collections import Counter
from pathlib import Path
import json


def follow(old,new):
    def identity(p):
        return tuple(p[field] for field in ('symbol','system','family','side','opened','entry','qty','tp'))
    results={}
    for p in new['closed']+new['open']:
        key=identity(p)
        if key in results:raise ValueError('duplicate outcome')
        results[key]=p
    return [results[identity(p)] for p in old['open']]


if __name__=='__main__':
    def read(folder):
        return json.loads(Path(folder,'recovered.json').read_text())['ZONE_SIDE']
    rows=follow(read('old'),read('new'))
    print('MATCHED',len(rows),Counter(p.get('reason','OPEN') for p in rows),sum(p.get('net',0) for p in rows))
    for p in rows:print('OLD',p['symbol'],p['system'],p['opened'],p.get('closed'),p.get('net'))
    data=json.loads(Path('new/sample/core.json').read_text())
    for n,variants in data['systems'].items():
        print('METRICS',n,{k:variants['common'][k] for k in ['mae','mfe','floating']})
