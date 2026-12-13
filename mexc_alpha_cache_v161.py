"""Static detector cache for reproducible multi-profile PAPER replay.
History and consumption are applied after cache generation. No future labels in cache.
"""
import argparse,bisect,gzip,hashlib,json,os,math,inspect
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import mexc_multi_scanner as sc
from mexc_replay_v154 import read_bars,iso_ms
M=60000;DAY=1440*M
TFS=(60,300,900,3600,14400); WINDOWS={60:300,300:130,900:110,3600:145,14400:35}

def data_for(path,sym,start,end):
    raw=[b for b in read_bars(sc,path/(sym+'.csv')) if start-8*DAY<=b.ts<end]
    if not raw or raw[0].ts>start-5*DAY or raw[-1].ts+M<end or any(b.ts-a.ts!=M for a,b in zip(raw,raw[1:])):raise ValueError('Incomplete history: '+sym)
    rows={tf:raw if tf==60 else sc.aggregate_bars(raw,60,tf,end) for tf in TFS};return rows,{tf:[b.ts for b in r] for tf,r in rows.items()}

def closed(data,tf,t,n=None):
    rows,idx=data;j=bisect.bisect_right(idx[tf],t-tf*1000);return rows[tf][max(0,j-(n or WINDOWS[tf])):j]

def quote(data,t,spread):
    rows,idx=data;j=bisect.bisect_left(idx[60],t)
    if j==len(idx[60]) or idx[60][j]!=t:return {}
    mid=rows[60][j].open; half=mid*spread/20000
    return {'lastPrice':mid,'bid1':mid-half,'ask1':mid+half,'_observed_ts':t}

def generate(args):
    path,out,symbol,start,end,interval,spread=args;path=Path(path);out=Path(out);spec=next(s for s in sc.INSTRUMENTS if s['symbol']==symbol)
    os.environ.update(BZU_ALLOW_M1_ENTRY='true',MEXC_TAKER_FEE_RATE='.0002',MEXC_MAKER_FEE_RATE='.0002',MEXC_SLIPPAGE_RATE='.0001')
    tick=json.loads((path/'ticks.json').read_text())[symbol];d=data_for(path,symbol,start,end);btc=data_for(path,'BTC_USDT',start,end);prior=[]
    with gzip.open(out/(symbol+'.jsonl.gz'),'wt',compresslevel=3) as f:
        for i,t in enumerate(range(start,end,interval*1000)):
            b15=closed(btc,900,t);b1=closed(btc,3600,t);bq=quote(btc,t,spread)
            macro=sc.analyze_btc_macro(b15,b1,bq.get('lastPrice',b15[-1].close if b15 else 0.))
            bar={tf:closed(d,tf,t) for tf in TFS}
            a=sc.analyze_instrument(spec,ticker=quote(d,t,spread),bars_1m=bar[60],bars_5m=bar[300],bars_15m=bar[900],bars_1h=bar[3600],bars_4h=bar[14400],btc_bars_15m=b15,tick=tick,btc_macro=macro,now_ms=t,history=[],consumed_signals={},prior_breaks=prior,research_candidates=True)
            if a.get('analysis_fresh'):prior=a.get('opportunity_breaks',[])
            for k in ('candles_1m','candles_5m','candles_15m','elapsed_m1_windows','direction_diagnostics','opportunity_breaks'):a.pop(k,None)
            f.write(json.dumps(a,separators=(',',':'),ensure_ascii=False)+'\n')
            if (i+1)%2000==0: print(symbol,i+1,flush=True)
    print(symbol,'complete',flush=True)

def detector_signature():
    parts=[inspect.getsource(sc.analyze_instrument),inspect.getsource(sc.atr),inspect.getsource(sc.compute_sizing),inspect.getsource(sc.aggregate_bars)]
    here=Path(__file__).resolve().parent
    for f in ('mexc_geometry.py','mexc_hybrid.py','mexc_direction.py','mexc_opportunity.py','mexc_evidence.py'):
        parts.append((here/f).read_text())
    return hashlib.sha256('\n'.join(parts).encode()).hexdigest()

def write_manifest(path,out,start,end,interval,spread):
    files=sorted(path.glob('*.csv'))+[path/'ticks.json',path/'contract_specs.json']
    manifest={'start':start,'end':end,'interval':interval,'spread_bps':spread,'hashes':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in files},'cache_hashes':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(out.glob('*USDT.jsonl.gz'))},'detector_signature':detector_signature(),'schema':'ALPHA_STATIC_161'}
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))

def verify_manifest(path,out):
    cfg=json.loads((out/'manifest.json').read_text())
    if cfg.get('schema')!='ALPHA_STATIC_161' or cfg.get('detector_signature')!=detector_signature():raise ValueError('Stale detector cache; regenerate')
    expected={s['symbol']+'.jsonl.gz' for s in sc.INSTRUMENTS}
    if set(cfg.get('cache_hashes',{}))!=expected:raise ValueError('Missing symbol cache')
    for folder,key in ((path,'hashes'),(out,'cache_hashes')):
        for file,h in cfg[key].items():
            if hashlib.sha256((folder/file).read_bytes()).hexdigest()!=h:raise ValueError('Cache mismatch: '+file)
    return cfg

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--start',required=True);p.add_argument('--end',required=True);p.add_argument('--interval',type=int,default=180);p.add_argument('--spread-bps',type=float,default=0);p.add_argument('--workers',type=int,default=4);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    start,end=map(iso_ms,(a.start,a.end));assert start<end and a.interval>=60 and a.interval%60==0 and math.isfinite(a.spread_bps) and a.spread_bps>=0
    with ProcessPoolExecutor(max_workers=a.workers) as pool:list(pool.map(generate,[(a.data,a.out,s['symbol'],start,end,a.interval,a.spread_bps) for s in sc.INSTRUMENTS]))
    write_manifest(a.data,a.out,start,end,a.interval,a.spread_bps)
if __name__=='__main__':main()
