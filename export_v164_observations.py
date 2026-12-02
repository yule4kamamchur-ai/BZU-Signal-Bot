"""Read-only export of retained v16.4 live PAPER and REST snapshot evidence."""
import argparse,csv,json
from pathlib import Path

def export(memory,out):
    out.mkdir(parents=True,exist_ok=True)
    root=memory.get('parallel_v164',{});fields=root.get('sample_fields',[]);count=0
    with (out/'microstructure_samples.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.writer(f);writer.writerow(['decision_ts','symbol',*fields])
        for line in root.get('samples',[]):
            t,rows=json.loads(line)
            if not isinstance(rows,list):raise ValueError('Unexpected snapshot schema')
            for row in rows:
                if len(row)!=1+len(fields):raise ValueError('Snapshot schema mismatch')
                writer.writerow([t,*row]);count+=1
    # Detailed trade retention is rolling; archived aggregates remain separate.
    (out/'parallel_paper_books.json').write_text(json.dumps(root.get('books',{}),ensure_ascii=False,indent=2,allow_nan=False))
    (out/'manifest.json').write_text(json.dumps({'snapshot_rows':count,'retained_cycles':len(root.get('samples',[])),'discarded_cycles':root.get('discarded_samples',0),'latest_ts':root.get('last_sample_ts'),'schema_fields':fields,'latency':root.get('latency',{}),'scope':'RETAINED_REST_SNAPSHOTS_NOT_CONTINUOUS_FLOW'},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--memory',type=Path,default=Path('multi_scanner_memory.json'));p.add_argument('--out',type=Path,default=Path('v164_live_evidence'));a=p.parse_args();export(json.loads(a.memory.read_text()),a.out)
