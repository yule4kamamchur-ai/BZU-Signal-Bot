"""Read-only cold/hot journal export for independent research; never runs in live."""
import argparse,json,gzip,hashlib
from pathlib import Path
from mexc_storage_v1716 import KEY,STAGE,ARCHIVE,dumps,read_stream


def export(memory_path,out,*,allow_incomplete=False):
    from mexc_storage_v17181 import load_memory,archive_health
    memory=load_memory(memory_path);out.mkdir(parents=True,exist_ok=True)
    root=memory.get('parallel_v164',{});ledger=memory.get('opportunity_ledger',{})
    hot={'opportunity_observations':ledger.get('observations',[]),'microstructure_samples':root.get('samples',[]),'opportunity_resolved':ledger.get('resolved',[])}
    groups=[('legacy',memory),('opportunity',ledger)]+[('paper_'+name,b) for name,b in root.get('books',{}).items()]
    staging={}
    for prefix,book in groups:
        for k,v in book.items():
            if isinstance(v,list) and (k.endswith('_history') or k.endswith('_unfilled') or k=='v168_probe_history'):
                hot[prefix+'_'+k]=v
        for k,v in book.get(STAGE,{}).items():staging[prefix+'_'+k]=v
        if 'v1715_exit_comparison' in book:hot[prefix+'_v1715_exit_comparison']=book['v1715_exit_comparison'].get('history',[])
    streams=memory.get(KEY,{}).get('streams',{});counts={}
    integrity=archive_health(memory,memory_path.parent/ARCHIVE,verify=True)
    if integrity['status']!='OK' and not allow_incomplete:raise ValueError('Incomplete archive; use --allow-incomplete only for explicitly partial research')
    def chunks(stream):
        if not allow_incomplete:
            yield from read_stream(memory,memory_path.parent/ARCHIVE,stream);return
        # Recheck each retained chunk; the manifest reports all known gaps.
        excluded=set(integrity['missing']+integrity['invalid'])
        for ref in streams.get(stream,{}).get('chunks',[]):
            filename=ref['file']
            if filename in excluded or Path(filename).name!=filename:continue
            raw=gzip.decompress((memory_path.parent/ARCHIVE/filename).read_bytes());obj=json.loads(raw)
            if hashlib.sha256(raw).hexdigest()!=ref['sha256'] or obj['stream']!=stream or obj['start']!=ref['start'] or len(obj['rows'])!=ref['count']:raise ValueError('Archive changed during export')
            yield obj
    for stream in sorted(set(hot)|set(streams)|set(staging)):
        if not all(c.isalnum() or c=='_' or c=='-' for c in stream):raise ValueError('Invalid stream name')
        count=0
        with (out/(stream+'.jsonl')).open('w',encoding='utf-8') as f:
            for chunk in chunks(stream):
                for row in chunk['rows']:f.write(dumps(row)+'\n');count+=1
            for row in staging.get(stream,[])+hot.get(stream,[]):f.write(dumps(row)+'\n');count+=1
        counts[stream]=count
    (out/'manifest.json').write_text(json.dumps({'streams':counts,'archive_integrity':integrity,'complete':integrity['status']=='OK','microstructure_fields':root.get('sample_fields',[]),'previously_discarded_samples':root.get('discarded_samples',0),'scope':'RETAINED_AND_ARCHIVED_PAPER_AND_DIAGNOSTICS_NOT_RAW_EXCHANGE_HISTORY'},ensure_ascii=False,indent=2))
    # Include the precise current state of each research book (no exchange secrets).
    (out/'retained_memory.json').write_text(dumps(memory),encoding='utf-8')
    return counts

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--memory',type=Path,default=Path('multi_scanner_memory.json'));p.add_argument('--out',type=Path,default=Path('research-export'));p.add_argument('--allow-incomplete',action='store_true');a=p.parse_args();print(export(a.memory,a.out,allow_incomplete=a.allow_incomplete))
