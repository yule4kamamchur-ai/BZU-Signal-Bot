"""Cache only public historical settlement rates, newest page first."""
import sys,json,hashlib
from pathlib import Path
from research.download import fetch,SYMBOLS,BASE
def download(root,start):
    manifest={}
    for k in SYMBOLS:
        rates={};files={}
        for p in range(1,45):
            path=f'funding_rate/history?symbol={k}&page_num={p}&page_size=100'
            f=root/f'{k}-funding-{p}.gz'
            try:data=fetch(path,f)['resultList']
            except Exception as e:print(e,flush=True);break
            files[f.name]=hashlib.sha256(f.read_bytes()).hexdigest()
            old=len(rates)
            rates.update({int(x['settleTime'])//1000:float(x['fundingRate']) for x in data})
            if len(rates)==old or min(rates)<=start:break
        manifest[k]=dict(records=len(rates),first=min(rates,default=None),last=max(rates,default=None),sha256=files)
        print(k,len(rates),min(rates,default=None),flush=True)
        (root/f'{k}-funding.json').write_text(json.dumps(rates))
        (root/'funding.json').write_text(json.dumps(manifest,indent=2))
if __name__=='__main__':download(Path(sys.argv[1]),int(sys.argv[2]))
