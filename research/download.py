"""python -m research.download CACHE --end YYYY-MM-DD --days 365 --minutes 60"""
import argparse, json, time, hashlib, math, gzip, subprocess
from datetime import datetime, timezone
from pathlib import Path
from zenalgo_config import SYMBOLS

BASE="https://api.mexc.com/api/v1/contract/"
def fetch(path,file):
    if file.exists():return json.loads(gzip.decompress(file.read_bytes()))
    for retry in range(3):
        time.sleep(.4+retry*2)
        p=subprocess.run(["curl","-sS","--max-time","35","-w","\n%{http_code}",BASE+path],capture_output=True)
        body,_,code=p.stdout.rpartition(b'\n')
        if code==b'429':raise SystemExit("HTTP 429, resume later")
        if code==b'200':
            r=json.loads(body)
            if str(r.get('code'))=='429':raise SystemExit('429')
            if not r.get("success"):raise ValueError(str(r)[:100])
            data=r['data']
            tmp=file.with_suffix('.tmp')
            tmp.write_bytes(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))
            tmp.replace(file)
            return data
    raise IOError((path,code,p.stderr[:120]))

def load(root,k,start,end,step):
    rows=[]; hashes={}
    for a in range(start,end,step*1999):
        b=min(a+step*1999,end)
        file=root/f'{k}-{step}-{a}-{b}.gz'
        raw=fetch(f'kline/{k}?interval=Min{step//60}&start={a}&end={b-1}',file)
        hashes[file.name]=hashlib.sha256(file.read_bytes()).hexdigest()
        keys=('time','open','high','low','close','vol')
        if len({len(raw[x]) for x in keys})!=1: raise ValueError("unequal columns")
        for t,o,h,l,c,v in zip(*(raw[x] for x in keys)):
            if not a<=t<b:continue
            if not (t%step==0 and 0<l<=min(o,c)<=max(o,c)<=h and v>=0 and math.isfinite(h+v)):
                raise ValueError((k,t,'invalid bar'))
            rows.append((t,o,h,l,c,v))
    rows.sort()
    ts=set(r[0] for r in rows)
    quality=dict(symbol=k,first=rows[0][0],last=rows[-1][0],count=len(rows),duplicates=len(rows)-len(ts),
                 missing=(end-start)//step-len(ts),sha256=hashes)
    return rows,quality

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('cache',type=Path);p.add_argument('--end',required=True);p.add_argument('--days',type=int,default=365)
    p.add_argument('--minutes',type=int,default=60)
    a=p.parse_args();root=a.cache;root.mkdir(exist_ok=True,parents=True)
    end=int(datetime.fromisoformat(a.end).replace(tzinfo=timezone.utc).timestamp())
    if end>time.time():raise ValueError('future end')
    report=dict(source=BASE,start=end-86400*a.days,end=end,step=a.minutes*60,assets=[])
    for k in SYMBOLS:
        try:
            rows,q=load(root,k,report['start'],end,report['step'])
            print(k,len(rows),q['missing'],q['duplicates'],flush=True)
        except Exception as ex:
            print(k,ex,flush=True);q=dict(symbol=k,error=str(ex))
        report['assets'].append(q)
        (root/f'manifest-{a.minutes}.json').write_text(json.dumps(report,indent=2))
