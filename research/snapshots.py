"""Extract compact public decision snapshots once, pinned by state revision."""
import gzip,json,subprocess,sys,collections
from pathlib import Path
from zenalgo_config import LEDGER
from research.causal_time import timing
def git(*args):return subprocess.check_output(['git',*args])
def collect(ref,path):
    rows=[];counts=collections.Counter()
    for rev in git('rev-list','--reverse','--max-count=194',ref).decode().split():
        s=json.loads(git('show',rev+':zenalgo_state.json'))
        if s.get('ledger')!=LEDGER or s.get('mode')!='PAPER':continue
        out={}
        for k,r in s['rows'].items():
            counts[r.get('reason') or r['status']]+=1
            e=r.get('engine',{})
            out[k]=dict(cycle=s['updated'],decision=r.get('data_quality',{}).get('decision_timestamp'),
                quality=r.get('data_quality',{}).get('quality'),
                tape_timing={n:r.get('suite',{}).get('tape',{}).get(n) for n in ('at','known_ms','first_verified_ms','flow_received_ms')},
                q=r['quote'],vwap=r['vwap']['anchors']['D'],atr=r['atr'],cand=r.get('suite',{}).get('candidates',[]),
                long=e.get('long'),short=e.get('short'),sides={side:dict(regime=x['regime'],veto=x['veto'],
                choices=[i[:2] for i in x['choices']]) for side,x in e.get('sides',{}).items()},
                oi=r['oi']['tag'],regime=r['trend']['regime'],bar=r.get('trigger_bar'),
                reason=r.get('reason'),status=r['status'],system=r.get('system'),family=r.get('family'))
            out[k]['available_at'],out[k]['time_basis']=timing(out[k])
            out[k]['candidate_at'],out[k]['candidate_time_basis']=timing(out[k],tape=out[k]['tape_timing'])
        rows.append(dict(ts=s['updated'],rev=rev,rows=out,health=s['health']))
    print(len(rows),rows[0]['ts'],rows[-1]['ts'],counts,collections.Counter(x['system'] for s in rows for d in s['rows'].values() for x in d['cand']),flush=True)
    path.write_bytes(gzip.compress(json.dumps(rows).encode(),mtime=0))
if __name__=='__main__':collect(sys.argv[1],Path(sys.argv[2]))
