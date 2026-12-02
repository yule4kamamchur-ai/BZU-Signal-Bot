"""Independent portfolio ablations of retest, momentum, M1 exits and cost-sensitive selection.
No H1 changes or future labels in decisions.
"""
import argparse,gzip,hashlib,json,os
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from collections import defaultdict,Counter
import mexc_multi_scanner as sc
from mexc_alpha_cache_v161 import closed,data_for,DAY,verify_manifest
from mexc_replay_v154 import metrics,iso_ms
from mexc_adaptive_alpha_v163 import PROFILES,choose
from mexc_tail_research_v1622 import slot_order

SLOTS=('oil_active','cm_active','metal_active')
HIST=('oil_history','cm_history','metal_history')

def run(args, chooser=choose, schema="ADAPTIVE_ALPHA_163"):
    os.environ['BZU_PORTFOLIO_RISK_PCT']='3'
    path,cache,out,profile,split=args;path,cache,out=map(Path,(path,cache,out));cfg=json.loads((cache/'manifest.json').read_text());start,end=cfg['start'],cfg['end'];interval=cfg['interval'];symbols=[s['symbol'] for s in sc.INSTRUMENTS]
    data={s:data_for(path,s,start,end) for s in symbols};specs=json.loads((path/'contract_specs.json').read_text())['specs'];files=[gzip.open(cache/(s+'.jsonl.gz'),'rt') for s in symbols]
    memory={};peak=100.;mdd=0.;cycles=0;max_r=max_n=0.;traces=[];placements=Counter();policy_placements=[];cross_conflicts=0;changed_candidates=0;book={};observer_errors=[]
    defaults={'deposit_usdt':100,'risk_pct':3,'max_leverage':5};budget=sc._portfolio_limits({'defaults':defaults})
    for t in range(start,end,interval*1000):
        hist=sum((memory.get(k,[]) for k in HIST),[]);items=[];modified=set()
        for s,f in zip(symbols,files):
            a=json.loads(f.readline());assert a['quote_ts']==t
            cs=a.pop('_alpha_candidates',[]);m1=closed(data[s],60,t);m5=closed(data[s],300,t)
            a['candles_1m']=[{'t':b.ts//1000,'o':b.open,'h':b.high,'l':b.low,'c':b.close,'v':b.volume} for b in m1[-max(10,interval//60+2):]]
            item=chooser(a,cs,hist,memory.get('consumed_signals',{}),t,profile,m1=m1,m5=m5,atr_fn=sc.atr,contract=specs.get(s),available_risk=max(0.,3-sc._reserved(memory)[0]))
            if item.get('status')=='READY' and (item.get('experiment_variant') or item.get('alpha_exit_policy') or item.get('v163_momentum')):
                modified.add((s,item['signal_id'],item['order_type']));changed_candidates+=1
            items.append(item)
        order=None
        if profile=='ALPHA_CROSS_PRIOR':
            def order(candidates,group):
                nonlocal cross_conflicts
                if group=='CRYPTO' and len({x['symbol'] for x in candidates})>=2:cross_conflicts+=1
                return slot_order(candidates,group,'CROSS_PRIOR_RANK')
        state={'instruments':items,'defaults':defaults};sc.update_dual_paper_slots(state,memory,now_ms=t,candidate_order=order);cycles+=1
        r,n=sc._reserved(memory);max_r=max(max_r,r);max_n=max(max_n,n)
        if r>3+1e-6 or n>500+1e-6:raise AssertionError((profile,t,r,n))
        positions=[memory[k] for k in SLOTS if memory.get(k)];new=[p for p in positions if p.get('placed_ts')==t]
        for p in new:
            placements[p['order_type']]+=1
            if (p['symbol'],p['signal_id'],p['order_type']) in modified:policy_placements.append({'symbol':p['symbol'],'signal_id':p['signal_id'],'placed_ts':t,'tp':p['tp'],'entry':p['entry'],'stop':p['stop'],'trail_start_r':p['trail_start_r']})
        realised=sum(h['net_usd'] for k in HIST for h in memory.get(k,[]));equity=100+realised+sum(p.get('pnl_usd',0.) for p in positions);peak=max(peak,equity);mdd=max(mdd,peak-equity)
        if cycles%480==0:traces.append({'asof':t,'equity':equity,'realised':realised,'risk':r,'notional':n})
    for f in files:
        if f.readline():raise ValueError('Excess cache rows')
        f.close()
    hist=sorted(sum((memory.get(k,[]) for k in HIST),[]),key=lambda h:h['closed_ts']);train=[h for h in hist if h['closed_ts']<split];test=[h for h in hist if h['opened_ts']>=split and h['closed_ts']<end];carry=[h for h in hist if h['opened_ts']<split<=h['closed_ts']]
    groups=defaultdict(list)
    for h in hist:
        for k in ('family','symbol','trigger_tf','side','route','quality'):groups[k+':'+str(h.get(k))].append(h)
    report={'schema':'TAIL_PORTFOLIO_1622','profile':profile,'start':start,'end':end,'split':split,'cycles':cycles,'data_hashes':cfg['hashes'],'spread_bps':cfg['spread_bps'],'funding':'UNAVAILABLE','development_reused_history':start<iso_ms('2026-11-28'),'all':metrics(hist),'train':metrics(train),'holdout':metrics(test),'carry':metrics(carry),'scan_mdd_usdt':mdd,'equity_usdt':equity,'max_reserved_usdt':max_r,'max_notional_usdt':max_n,'open_positions':positions,'paper_trades':hist,'by_group':{k:metrics(v) for k,v in groups.items()},'unfilled':sum(len(memory.get(k,[])) for k in ('oil_unfilled','cm_unfilled','metal_unfilled')),'placements':dict(placements), 'policy_placements':policy_placements,'policy_candidate_changes':changed_candidates,'cross_conflict_scans':cross_conflicts,'daily_scan':traces,'notes':'Same v16.1 sizing, learner and lifecycle. EXTENDED MARKET only, existing 18h lifecycle, no new gate. Fixed target may bypass original liquidity target. Cross-asset rank only on per-symbol winners inside free crypto slot. Scan MDD, no funding.'}
    report['schema']=schema
    report['development_reused_history']=start<iso_ms('2026-11-30')
    report['notes']='Research-only. Dates before 2026-11-30 are development-reused; date eligibility alone does not guarantee independent validation. Fixed $100, same execution and sizing, M1/M5 unchanged for control. Only resolved prior PAPER observations in meta. No historical funding. Scan MDD, no forced close at end.'
    report['risk_turnover_usdt']=sum(float(h['risk_usd']) for h in hist)
    report['risk_weighted_net_r']=report['all']['net_usdt']/report['risk_turnover_usdt'] if report['risk_turnover_usdt'] else None
    report['net_per_week']=report['all']['net_usdt']*7*DAY/(end-start)
    report['cost_usdt_estimate']=sum(float(h['risk_usd'])*float(h.get('cost_r_estimate',0)) for h in hist)
    (out/(profile+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2));print(profile,report['all'],report['holdout'],'modified placements',len(policy_placements),'cross conflicts',cross_conflicts,flush=True);return profile

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--split',required=True);p.add_argument('--profiles',nargs='+',choices=PROFILES,default=list(PROFILES));p.add_argument('--workers',type=int,default=3);p.add_argument('--forward',action='store_true');a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    cfg=verify_manifest(a.data,a.cache);split=iso_ms(a.split)
    if not cfg['start']<split<cfg['end']:p.error('Split must be inside test window')
    if not 1<=a.workers<=4:p.error('Workers must be 1..4')
    if a.forward and (cfg['start']<iso_ms('2026-11-30') or cfg['end']-cfg['start']<7*DAY):p.error('v16.3 forward needs >=7 days starting on/after 2026-11-30')
    from mexc_portfolio_intelligence import contract_spec
    specs=json.loads((a.data/'contract_specs.json').read_text())['specs'];missing=[s['symbol'] for s in sc.INSTRUMENTS if contract_spec(specs.get(s['symbol'])) is None]
    if missing:p.error('Missing contract specs: '+', '.join(missing))
    with ProcessPoolExecutor(max_workers=a.workers) as pool:list(pool.map(run,[(a.data,a.cache,a.out,pr,split) for pr in a.profiles]))
if __name__=='__main__':main()
