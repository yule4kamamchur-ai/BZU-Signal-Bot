"""Lossless JSON row encoding and archive integrity checks (Atlas 17.1.8.1).
Only large completed research lists are encoded on disk. All learners see the
original list/dict objects, in the original order, with no fields discarded.
"""
import argparse
import gzip
import hashlib
import json
import zlib
from pathlib import Path
from mexc_storage_v1716 import KEY, ARCHIVE, dumps

FORMAT = 'ATLAS_ROWS_V1'
PATHS = (('opportunity_ledger','resolved'),)
BOOK_FIELDS = ('v168_probe_history','v168_probe_unfilled')


def _encode(rows):
    if not isinstance(rows,list) or len(rows)<64 or not all(isinstance(r,dict) for r in rows):
        return rows
    schemas=[]; lookup={}; packed=[]
    for row in rows:
        keys=tuple(row)
        if keys not in lookup:
            lookup[keys]=len(schemas); schemas.append(list(keys))
        packed.append([lookup[keys],*row.values()])
    result={'format':FORMAT,'count':len(rows),'schemas':schemas,'rows':packed}
    return result if len(dumps(result))<len(dumps(rows)) else rows


def _decode(obj):
    if isinstance(obj,list):return obj
    if not isinstance(obj,dict) or obj.get('format')!=FORMAT:raise ValueError('Unsupported packed research history')
    schemas=obj['schemas'];rows=obj['rows']
    if not isinstance(schemas,list) or not isinstance(rows,list) or len(rows)!=obj['count']:raise ValueError('Invalid packed row count')
    if not all(isinstance(s,list) and all(isinstance(k,str) for k in s) and len(set(s))==len(s) for s in schemas):raise ValueError('Invalid packed schema')
    out=[]
    for r in rows:
        if not isinstance(r,list) or not r or type(r[0]) is not int or not 0<=r[0]<len(schemas) or len(r)!=1+len(schemas[r[0]]):raise ValueError('Invalid packed row')
        out.append(dict(zip(schemas[r[0]],r[1:])))
    return out


def transform(memory,fn):
    # Copy only the containers modified by the codec, never the trading book.
    result=dict(memory)
    for root,field in PATHS:
        if root in result and field in result[root]:
            result[root]=dict(result[root]);result[root][field]=fn(result[root][field])
    if 'parallel_v164' in result:
        root=dict(result['parallel_v164']);result['parallel_v164']=root
        if 'books' in root:
            root['books']=dict(root['books'])
            for name,book in root['books'].items():
                b=dict(book);root['books'][name]=b
                for field in BOOK_FIELDS:
                    if field in b:b[field]=fn(b[field])
    return result


def pack_memory(memory):return transform(memory,_encode)
def unpack_memory(memory):return transform(memory,_decode)
def load_memory(path):return unpack_memory(json.loads(Path(path).read_text(encoding='utf-8')))


def archive_health(memory,directory,*,verify=False):
    """Cheap existence/manifest check in LIVE. Full SHA256 on demand.
    Read-only; missing historical data never become invented training outcomes.
    """
    directory=Path(directory);missing=[];invalid=[];total=0;referenced=set();bytes_on_disk=0
    for name,meta in memory.get(KEY,{}).get('streams',{}).items():
        offset=int(meta.get('pruned_count',0) or 0)  # rows retired by mexc_archive_retention; 0 for every untouched stream
        for ref in meta.get('chunks',[]):
            total+=1;filename=ref.get('file','');count=ref.get('count',0)
            if not filename or Path(filename).name!=filename or filename in referenced or ref.get('start')!=offset or type(count) is not int or count<=0:
                invalid.append(str(filename));continue
            referenced.add(filename);offset+=count;path=directory/filename
            try:
                if not path.is_file():raise FileNotFoundError(filename)
                bytes_on_disk+=path.stat().st_size
            except OSError:missing.append(filename);continue
            if verify:
                try:
                    raw=gzip.decompress(path.read_bytes());obj=json.loads(raw)
                    if hashlib.sha256(raw).hexdigest()!=ref['sha256'] or obj['stream']!=name or obj['start']!=ref['start'] or len(obj['rows'])!=count:raise ValueError('Bad archive')
                except (OSError,ValueError,KeyError,EOFError,TypeError,zlib.error):invalid.append(filename)
        if offset!=meta.get('count',0):invalid.append('stream:'+name)
    return {'status':'INCOMPLETE' if missing or invalid else 'OK','checked':'SHA256' if verify else 'MANIFEST_AND_EXISTS','expected_chunks':total,'missing':missing,'invalid':invalid,'archive_bytes':bytes_on_disk}


def main():
    p=argparse.ArgumentParser();p.add_argument('--memory',type=Path,default=Path('multi_scanner_memory.json'));p.add_argument('--unpack-to',type=Path);p.add_argument('--verify',action='store_true');a=p.parse_args()
    m=load_memory(a.memory)
    if a.unpack_to:
        if a.unpack_to.resolve()==a.memory.resolve():raise SystemExit('Use a separate output path for rollback')
        a.unpack_to.write_text(dumps(m),encoding='utf-8')
    if a.verify:
        report=archive_health(m,a.memory.parent/ARCHIVE,verify=True);print(json.dumps(report,ensure_ascii=False,indent=2));return int(report['status']!='OK')
    return 0

if __name__=='__main__':raise SystemExit(main())
