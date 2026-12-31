"""Frozen input export. No backfill of OI or tape from a later observation."""
import json, gzip, sys
from pathlib import Path
from research.detectors import git
from zenalgo_config import LEDGER
from zenalgo_suite import extra_routes
from zenalgo_systems import routes
from research.causal_time import timing

def collect(ref,path,count=480):
    commits=git('rev-list','--reverse',f'--max-count={count}',ref).decode().split()
    rows=[]
    for rev in commits:
        s=json.loads(git('show',rev+':zenalgo_state.json'))
        if s.get('ledger')!=LEDGER or s.get('mode')!='PAPER':continue
        for k,d in s['rows'].items():
            e=d.get('engine',{}); suite=d.get('suite',{})
            sides=e.get('sides',{})
            if not suite.get('tape') or not all(i in sides for i in ('1','-1')):continue
            tests={}
            for sign,a in sides.items():
                trace={}; x=a['evidence']
                expected=routes(x,trace)+extra_routes(x,suite,int(sign),a['regime'],trace)
                if [list(item) for item in expected]!=a['choices']:
                    raise ValueError((rev,k,'changed detector'))
                tests[sign]=dict(score=a['score'],veto=a['veto'],regime=a['regime'],trace=trace,
                                 reversal=x['reversal'],value=x['value'])
            row=dict(k=k,cycle=s['updated'],decision=d.get('data_quality',{}).get('decision_timestamp'),
                     quality=d.get('data_quality',{}).get('quality'),bar=d['trigger_bar'],q=d['quote'],tape=suite['tape'],
                     oi=d['oi'],sides=tests,atr=d['atr'],anchor=d['vwap']['anchors']['D'],
                     candidates=suite.get('candidates',[]),commit=rev,code=s.get('revision_sha'))
            at,quote_basis=timing(row)
            _,tape_basis=timing(row,tape=row['tape'])
            row.update(t=at if at is not None else row['cycle'],quote_time_basis=quote_basis,tape_time_basis=tape_basis)
            rows.append(row)
    rows.sort(key=lambda r:(r['t'],r['cycle'],r['k']))
    out=dict(ref=commits[-1],commits=len(commits),rows=rows,clock='ACTUAL_DECISION_CEIL_V1')
    path.write_bytes(gzip.compress(json.dumps(out,separators=(',',':')).encode(),mtime=0))
    print(len(rows),rows[0]['t'],rows[-1]['t'])
if __name__=='__main__':collect(sys.argv[1],Path(sys.argv[2]))
