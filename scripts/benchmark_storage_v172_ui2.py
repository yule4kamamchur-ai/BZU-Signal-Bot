"""Offline storage stress test. Copies real records into temporary storage only.
Run from repo root: PYTHONPATH=. python scripts/benchmark_storage_v172_ui2.py
Simulates 60 observations, 1 microstructure sample, 2 resolved rows, and 3/2
filled/unfilled probes per 120s cycle. Not a market replay or P&L forecast.
"""
import copy,json,shutil,statistics,tempfile,time
from pathlib import Path
from mexc_storage_v1716 import ARCHIVE,KEY,archive_diagnostics,archival_cycle,dumps,flush_staged,stage
from mexc_storage_v17181 import archive_health,load_memory,pack_memory,unpack_memory
from mexc_ledger_compact_v163 import compact

PROFILE='V168_PROFIT_5_7'

def measure(m,d):
    costs=[]
    for _ in range(3):
        t=time.perf_counter();raw=dumps(pack_memory(m)).encode();(d/'scratch.json').write_bytes(raw);a=time.perf_counter()-t
        t=time.perf_counter();decoded=load_memory(d/'scratch.json');b=time.perf_counter()-t;assert decoded==m
        costs.append((a,b))
    l=m['opportunity_ledger'];r=m['parallel_v164'];b=r['books'][PROFILE]
    return dict(hot_bytes=len(raw),cold_bytes=sum(p.stat().st_size for p in (d/ARCHIVE).glob('*.json.gz')),chunks=sum(len(v['chunks']) for v in m[KEY]['streams'].values()),observations=len(l['observations']),samples=len(r['samples']),resolved=len(l['resolved']),probes=len(b['v168_probe_history']),unfilled=len(b['v168_probe_unfilled']),events=len(l['events']),encode_write_ms=round(statistics.median(c[0] for c in costs)*1000,2),read_decode_ms=round(statistics.median(c[1] for c in costs)*1000,2))

def cloned(rows,count,seq,now):
    out=[]
    for i in range(count):
        row=copy.deepcopy(rows[(seq*count+i)%len(rows)])
        if isinstance(row,dict):
            for k in ('ts','observed_at','closed_ts','created_ts','placed_ts','opened_ts','signal_known_ts'):
                if row.get(k) is not None:row[k]=now
            for k in ('trade_id','signal_id','signal_event_key'):
                if k in row:row[k]=f'stress:{seq}:{i}:{k}'
        out.append(row)
    return out

@archival_cycle
def exercise(m,d):
    l=m['opportunity_ledger'];r=m['parallel_v164'];b=r['books'][PROFILE]
    obs,micro=copy.deepcopy(l['observations']),copy.deepcopy(r['samples'])
    streams=[(l,'resolved',2,4000),(b,'v168_probe_history',3,1800),(b,'v168_probe_unfilled',2,1200)]
    streams=[(owner,key,n,cap,copy.deepcopy(owner[key])) for owner,key,n,cap in streams]
    def financial():return {k:v for k,v in b.items() if (k.endswith('_history') and k!='v168_probe_history') or k.endswith('_active') or k=='archived'}
    fin=copy.deepcopy(financial());now=json.loads(Path('multi_scanner_state.json').read_text())['updated_ts']
    checkpoints=[dict(scans=0,**measure(m,d))];cost=[]
    for seq in range(1,5041):
        t=time.perf_counter();clock=now+seq*120000
        l['observations'].extend(cloned(obs,60,seq,clock));r['samples'].extend(cloned(micro,1,seq,clock))
        for owner,key,n,cap,rows in streams:
            owner[key].extend(cloned(rows,n,seq,clock));stage(owner,key,owner[key][:-cap]);del owner[key][:-cap]
        l['events'].update({f'stress:{seq}:{i}'+(':WINDOW' if i>=5 else ''):clock for i in range(60)})
        l['events']={k:v for k,v in l['events'].items() if clock-v<48*3600000}
        compact(m,clock);archive_diagnostics(m,d/ARCHIVE);flush_staged(m,d/ARCHIVE)
        cost.append((time.perf_counter()-t)*1000)
        if seq in (720,5040):checkpoints.append(dict(scans=seq,**measure(m,d)))
    assert fin==financial()
    health=archive_health(m,d/ARCHIVE,verify=True)
    return dict(checkpoints=checkpoints,median_archive_cycle_ms=round(statistics.median(cost),2),p95_archive_cycle_ms=round(sorted(cost)[int(.95*len(cost))-1],2),archive_integrity=health,financial_history_unchanged=True)

if __name__=='__main__':
    m=load_memory('multi_scanner_memory.json');assert unpack_memory(pack_memory(m))==m
    with tempfile.TemporaryDirectory(prefix='atlas_storage_test_') as tmp:
        d=Path(tmp);shutil.copytree(ARCHIVE,d/ARCHIVE);print(json.dumps(exercise(m,d),indent=2,ensure_ascii=False))
