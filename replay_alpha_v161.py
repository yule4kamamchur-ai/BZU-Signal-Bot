"""Comparative chronological portfolio replay with shared static detector cache.
Separate history/capital for each profile, no live state writes. Route profiles use resolved static opportunity proxies.
"""
import argparse,gzip,hashlib,json,math,os
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from collections import defaultdict
import mexc_multi_scanner as sc
import mexc_alpha_selection_v161 as sel
from mexc_alpha_cache_v161 import closed,data_for,M,DAY,verify_manifest
from mexc_replay_v154 import metrics,iso_ms

def run(args):
    os.environ['BZU_PORTFOLIO_RISK_PCT']='3'
    path,cache,out,profile,split=args;path,cache,out=map(Path,(path,cache,out));cfg=json.loads((cache/'manifest.json').read_text());start,end=cfg['start'],cfg['end'];interval=cfg['interval']; assert start<split<end
    symbols=[s['symbol'] for s in sc.INSTRUMENTS];series={s:data_for(path,s,start,end) for s in symbols};specs=json.loads((path/'contract_specs.json').read_text())['specs'];fs=[gzip.open(cache/(s+'.jsonl.gz'),'rt') for s in symbols]
    from mexc_alpha_route_evidence_v161 import RouteEvidence
    evidence=RouteEvidence(json.loads((cache/'route_labels.json').read_text())) if profile in sel.ROUTE_PROFILES else None
    memory={};peak=100.;mdd=0.;cycles=0;rejected=0;max_r=0.;max_n=0.;traces=[]
    for t in range(start,end,interval*1000):
        if evidence is not None:evidence.advance(t)
        hist=sum((memory.get(k,[]) for k in ('oil_history','cm_history','metal_history')),[])
        items=[];used_r,_=sc._reserved(memory)
        for s,f in zip(symbols,fs):
            a=json.loads(f.readline());assert a['quote_ts']==t
            c=a.pop('_alpha_candidates',[]);d=series[s];m1=closed(d,60,t);m5=closed(d,300,t)
            a['candles_1m']=[{'t':b.ts//1000,'o':b.open,'h':b.high,'l':b.low,'c':b.close,'v':b.volume} for b in m1[-max(10,interval//60+2):]]
            # Full quote/state for decision; lifecycle only reads unseen closed M1.
            item=sel.select(a,c,hist,memory.get('consumed_signals',{}),t,profile,m1=m1,m5=m5,atr_fn=sc.atr,contract=specs.get(s),available_risk=max(0.,3-used_r),route_evidence=evidence)
            items.append(item)
        state={'instruments':items,'defaults':{'deposit_usdt':100,'risk_pct':3,'max_leverage':5}}
        sc.update_dual_paper_slots(state,memory,now_ms=t);cycles+=1
        r,n=sc._reserved(memory);max_r=max(max_r,r);max_n=max(max_n,n)
        if r>3+1e-6 or n>500+1e-6:raise AssertionError((profile,t,r,n))
        positions=[memory.get(k) for k in ('oil_active','cm_active','metal_active') if memory.get(k)]
        realised=sum(h['net_usd'] for k in ('oil_history','cm_history','metal_history') for h in memory.get(k,[]));equity=100+realised+sum(p.get('pnl_usd',0.) for p in positions);peak=max(peak,equity);mdd=max(mdd,peak-equity)
        if cycles%480==0:traces.append({'asof':t,'equity':equity,'realised':realised,'risk':r,'notional':n})
    for f in fs:
        if f.readline():raise ValueError('Excess cache rows')
        f.close()
    hist=sorted(sum((memory.get(k,[]) for k in ('oil_history','cm_history','metal_history')),[]),key=lambda h:h['closed_ts']);train=[h for h in hist if h['closed_ts']<split];test=[h for h in hist if h['opened_ts']>=split and h['closed_ts']<end];carry=[h for h in hist if h['opened_ts']<split<=h['closed_ts']]
    groups=defaultdict(list)
    for h in hist:
        for k in ('family','symbol','trigger_tf','side','route','quality'):groups[k+':'+str(h.get(k))].append(h)
    report={'schema':'ALPHA_PORTFOLIO_V161','profile':profile,'start':start,'end':end,'split':split,'cycles':cycles,'data_hashes':cfg['hashes'],'spread_bps':cfg['spread_bps'],'funding':'UNAVAILABLE','development_reused_history':start<iso_ms('2026-11-28'),'all':metrics(hist),'train':metrics(train),'holdout':metrics(test),'carry':metrics(carry),'scan_mdd_usdt':mdd,'equity_usdt':equity,'max_reserved_usdt':max_r,'max_notional_usdt':max_n,'source_cache_manifest_sha256':hashlib.sha256((cache/'manifest.json').read_bytes()).hexdigest(),'open_positions':positions,'paper_trades':hist,'by_group':{k:metrics(v) for k,v in groups.items()},'unfilled':sum(len(memory.get(k,[])) for k in ('oil_unfilled','cm_unfilled','metal_unfilled')),'daily_scan':traces,'notes':'Fixed $100 account, 3% aggregate initial estimated stop risk, 5x gross cap, no funding. Closed and scan-mark drawdowns differ. Route profiles use resolved static opportunity proxies, not realised trades or live Shadow ledger. The prior development window is not independent validation; forward status is date-based only.'}
    (out/(profile+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2));print(profile,report['all'],report['holdout'],flush=True);return profile

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--split',required=True);p.add_argument('--profiles',nargs='+',choices=sel.PROFILES,default=list(sel.PROFILES));p.add_argument('--workers',type=int,default=3);p.add_argument('--forward',action='store_true');a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    cfg=verify_manifest(a.data,a.cache);split=iso_ms(a.split)
    if cfg['schema']!='ALPHA_STATIC_161':p.error('Unknown cache schema')
    if not cfg['start']<split<cfg['end']:p.error('Split must be inside test window')
    if set(a.profiles)&sel.EXEC:
        from mexc_portfolio_intelligence import contract_spec
        specs=json.loads((a.data/'contract_specs.json').read_text())['specs']
        missing=[s['symbol'] for s in sc.INSTRUMENTS if contract_spec(specs.get(s['symbol'])) is None]
        if missing:p.error('Missing or invalid contract specs: '+', '.join(missing))
    if a.forward and (cfg['start']<iso_ms('2026-11-28') or cfg['end']-cfg['start']<7*DAY):p.error('Forward needs at least seven new days')
    if set(a.profiles)&sel.ROUTE_PROFILES:
        route_manifest=json.loads((a.cache/'route_manifest.json').read_text())
        for file,key in (('manifest.json','cache_manifest_sha256'),('route_labels.json','labels_sha256')):
            if hashlib.sha256((a.cache/file).read_bytes()).hexdigest()!=route_manifest[key]:raise ValueError('Route cache mismatch: '+file)
    with ProcessPoolExecutor(max_workers=a.workers) as pool:list(pool.map(run,[(a.data,a.cache,a.out,p,split) for p in a.profiles]))
if __name__=='__main__':main()
