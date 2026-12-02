"""Portfolio ablation: baseline v16.1 execution and paired route choice only.
Each profile keeps its own positions, meta history, consumed signals and risk.
No H1 modifications. Labels are retrospective, but the policy sees only pairs
resolved strictly before the current simulated decision.
"""
import argparse,gzip,hashlib,json,math,os
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from collections import defaultdict,Counter
import mexc_multi_scanner as sc
import mexc_alpha_selection_v161 as sel
from mexc_alpha_cache_v161 import closed,data_for,DAY,verify_manifest
from mexc_replay_v154 import metrics,iso_ms
from mexc_execution_shadow_v162 import PooledEvidence,route_pairs,ready,observe

PROFILES=('EXECUTION_CONTROL','PAIRED_POOLED','PREFER_LIMIT','PREFER_MARKET')
SLOTS=('oil_active','cm_active','metal_active')
HIST=('oil_history','cm_history','metal_history')

def decision(base,cs,hist,memory,t,profile,m1,m5,spec,evidence,budget):
    kw=dict(m1=m1,m5=m5,atr_fn=sc.atr,contract=spec,available_risk=max(0.,3-sc._reserved(memory)[0]))
    chosen=sel.select(base,cs,hist,memory.get('consumed_signals',{}),t,'EXECUTION',**kw)
    if profile=='EXECUTION_CONTROL' or chosen.get('status')!='READY':return chosen,None
    pref={'PREFER_LIMIT':'LIMIT','PREFER_MARKET':'MARKET'}.get(profile)
    if profile=='PAIRED_POOLED':pref=evidence.estimate()['preferred']
    if not pref or pref==chosen.get('order_type'):return chosen,None
    for g in route_pairs(cs):
        if g['MARKET']['signal_id']!=chosen.get('signal_id'):continue
        # The original and proposed alternatives must both pass original readiness,
        # consumed-signal and last-exit checks. Do not re-rank other theses/assets.
        alt=sel.select(base,[g[pref]],hist,memory.get('consumed_signals',{}),t,'EXECUTION',**kw)
        if alt.get('status')!='READY':return chosen,None
        # Do not change an otherwise feasible signal to an unexecutable contract.
        if sel.execution_size(dict(alt),memory,budget,sc._reserved) is None:return chosen,None
        old=chosen['order_type'];alt['rank_score']=chosen['rank_score'];alt['alpha_profile']='EXECUTION'
        return alt,{'symbol':base['symbol'],'signal_id':alt['signal_id'],'from':old,'to':pref,'decision_ts':t,'evidence':evidence.estimate() if profile=='PAIRED_POOLED' else None}
    return chosen,None

def eligible_for_log(cs,hist,memory,sym,t):
    used=memory.get('consumed_signals',{});last=max((h.get('closed_ts',0) for h in hist if h.get('symbol')==sym),default=0)
    return [c for c in cs if ready(c) and c.get('signal_id') not in used and c.get('signal_event_key') not in used and c.get('signal_known_ts',t)>last]

def run(args):
    os.environ['BZU_PORTFOLIO_RISK_PCT']='3'
    path,cache,labels_path,out,profile,split=args;path,cache,labels_path,out=map(Path,(path,cache,labels_path,out));cfg=json.loads((cache/'manifest.json').read_text());start,end=cfg['start'],cfg['end'];interval=cfg['interval'];symbols=[s['symbol'] for s in sc.INSTRUMENTS]
    data={s:data_for(path,s,start,end) for s in symbols};specs=json.loads((path/'contract_specs.json').read_text())['specs'];files=[gzip.open(cache/(s+'.jsonl.gz'),'rt') for s in symbols]
    evidence=PooledEvidence(json.loads(labels_path.read_text()));memory={};peak=100.;mdd=0.;cycles=0;max_r=max_n=0.;traces=[];switches=[];placed_switches=[];placements=Counter();book={}
    defaults={'deposit_usdt':100,'risk_pct':3,'max_leverage':5};budget=sc._portfolio_limits({'defaults':defaults})
    for t in range(start,end,interval*1000):
        evidence.advance(t);hist=sum((memory.get(k,[]) for k in HIST),[]);items=[];pre=[];changes=[]
        for s,f in zip(symbols,files):
            a=json.loads(f.readline());assert a['quote_ts']==t
            cs=a.pop('_alpha_candidates',[]);m1=closed(data[s],60,t);m5=closed(data[s],300,t)
            a['candles_1m']=[{'t':b.ts//1000,'o':b.open,'h':b.high,'l':b.low,'c':b.close,'v':b.volume} for b in m1[-max(10,interval//60+2):]]
            if profile=='EXECUTION_CONTROL':pre.append({'symbol':s,'cluster':a['cluster'],'candidates':eligible_for_log(cs,hist,memory,s,t)})
            item,change=decision(a,cs,hist,memory,t,profile,m1,m5,specs.get(s),evidence,budget);items.append(item)
            if change:changes.append(change)
        state={'instruments':items,'defaults':defaults};sc.update_dual_paper_slots(state,memory,now_ms=t);cycles+=1
        r,n=sc._reserved(memory);max_r=max(max_r,r);max_n=max(max_n,n)
        if r>3+1e-6 or n>500+1e-6:raise AssertionError((profile,t,r,n))
        positions=[memory[k] for k in SLOTS if memory.get(k)];new=[p for p in positions if p.get('placed_ts')==t]
        for p in new:placements[p['order_type']]+=1
        switches.extend(changes)
        for ch in changes:
            if any(p['symbol']==ch['symbol'] and p['signal_id']==ch['signal_id'] and p['order_type']==ch['to'] for p in new):placed_switches.append(ch)
        if profile=='EXECUTION_CONTROL':observe(book,pre,state['instruments'],new,t)
        realised=sum(h['net_usd'] for k in HIST for h in memory.get(k,[]));equity=100+realised+sum(p.get('pnl_usd',0.) for p in positions);peak=max(peak,equity);mdd=max(mdd,peak-equity)
        if cycles%480==0:traces.append({'asof':t,'equity':equity,'realised':realised,'risk':r,'notional':n})
    for f in files:
        if f.readline():raise ValueError('Excess cache rows')
        f.close()
    hist=sorted(sum((memory.get(k,[]) for k in HIST),[]),key=lambda h:h['closed_ts']);train=[h for h in hist if h['closed_ts']<split];test=[h for h in hist if h['opened_ts']>=split and h['closed_ts']<end];carry=[h for h in hist if h['opened_ts']<split<=h['closed_ts']]
    groups=defaultdict(list)
    for h in hist:
        for k in ('family','symbol','trigger_tf','side','route','quality'):groups[k+':'+str(h.get(k))].append(h)
    report={'schema':'EXECUTION_PORTFOLIO_162','profile':profile,'start':start,'end':end,'split':split,'cycles':cycles,'data_hashes':cfg['hashes'],'spread_bps':cfg['spread_bps'],'funding':'UNAVAILABLE','development_reused_history':start<iso_ms('2026-11-28'),'all':metrics(hist),'train':metrics(train),'holdout':metrics(test),'carry':metrics(carry),'scan_mdd_usdt':mdd,'equity_usdt':equity,'max_reserved_usdt':max_r,'max_notional_usdt':max_n,'open_positions':positions,'paper_trades':hist,'by_group':{k:metrics(v) for k,v in groups.items()},'unfilled':sum(len(memory.get(k,[])) for k in ('oil_unfilled','cm_unfilled','metal_unfilled')),'placements':dict(placements),'switch_requests':len(switches),'switch_placements':len(placed_switches),'switches':placed_switches,'daily_scan':traces,'source_pair_sha256':hashlib.sha256(labels_path.read_bytes()).hexdigest(),'notes':'Fixed $100, 3% initial estimated stop risk, 5x gross cap. Same detectors and v16.1 lifecycle and sizing. No forced close. Pooled model uses paired static opportunity labels, not real trades. Always-prefer profiles are diagnostic bounds, not suggested rules.'}
    if profile=='EXECUTION_CONTROL':
        (out/'OPPORTUNITY_SHADOW.json').write_text(json.dumps(book,ensure_ascii=False,indent=2));report['shadow_counts']=book.get('counts',{})
    (out/(profile+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2));print(profile,report['all'],report['holdout'], 'switch placements',len(placed_switches),flush=True);return profile

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--research',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--split',required=True);p.add_argument('--profiles',nargs='+',choices=PROFILES,default=list(PROFILES));p.add_argument('--workers',type=int,default=3);p.add_argument('--forward',action='store_true');a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    cfg=verify_manifest(a.data,a.cache);split=iso_ms(a.split);report=json.loads((a.research/'EXECUTION_WAVE_REPORT.json').read_text());labels=a.research/'paired_routes.json'
    if not cfg['start']<split<cfg['end']:p.error('Split must be inside test window')
    if not 1<=a.workers<=4:p.error('Workers must be 1..4')
    if report['cache_manifest_sha256']!=hashlib.sha256((a.cache/'manifest.json').read_bytes()).hexdigest() or report['pairs_sha256']!=hashlib.sha256(labels.read_bytes()).hexdigest() or report['split']!=split:p.error('Research cache/labels/split mismatch')
    if a.forward and (cfg['start']<iso_ms('2026-11-28') or cfg['end']-cfg['start']<7*DAY):p.error('Forward needs at least seven new days')
    from mexc_portfolio_intelligence import contract_spec
    specs=json.loads((a.data/'contract_specs.json').read_text())['specs'];missing=[s['symbol'] for s in sc.INSTRUMENTS if contract_spec(specs.get(s['symbol'])) is None]
    if missing:p.error('Missing contract specs: '+', '.join(missing))
    with ProcessPoolExecutor(max_workers=a.workers) as pool:list(pool.map(run,[(a.data,a.cache,labels,a.out,pr,split) for pr in a.profiles]))
if __name__=='__main__':main()
