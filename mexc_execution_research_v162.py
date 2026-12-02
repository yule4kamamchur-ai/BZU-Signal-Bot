"""Matched execution labels + small pooled wave pilot on cached causal detectors.
Research only; no synthetic candidate, no market orders. Separate static labels.
"""
import argparse,bisect,gzip,hashlib,json
from pathlib import Path
from collections import defaultdict,Counter
from mexc_alpha_cache_v161 import data_for,closed,verify_manifest,M,DAY
from mexc_alpha_selection_v161 import entry_context
from mexc_execution_shadow_v162 import ready,rank,route_pairs,make_pair,advance_arm,finish,pair_result,PooledEvidence,HORIZON
from mexc_replay_v154 import iso_ms
import mexc_multi_scanner as sc

STAGES=('FRESH','EXTENDED','EXHAUSTED'); TARGETS=(.5,1.,2.,3.)

def wave_stage(c,m1,m5,t,price):
    """Three coarse pre-specified proxies, not a trained or true wave classification."""
    f=entry_context(c,m1,m5,t,price,sc.atr)
    if f['exhaustion']>=.8 and (f['reaction_atr']<0 or f['wick']>=.45): return 'EXHAUSTED'
    if f['leg_atr']>=2.2 or f['extension_atr']>=.6: return 'EXTENDED'
    return 'FRESH'

def potential(c,bars,t,end):
    """Market entry, original SL, no original TP cap; 18h before stop/3R.
    A same-bar stop/new target is censored. End-of-history is not a failed trade.
    """
    e,s,r,side=c['entry'],c['stop'],c['risk'],c['side'];hit=[False]*len(TARGETS);cursor=t
    for ts,o,h,l,cl in bars:
        close=ts+M
        if close>end:break
        if ts!=cursor:return {'quality':'DATA_GAP','resolved_ts':None,'hits':None}
        cursor=close; stop=l<=s if side==1 else h>=s
        reached=[side*((h if side==1 else l)-e)/r>=x-1e-10 for x in TARGETS]
        if stop and any(n and not old for n,old in zip(reached,hit)):
            return {'quality':'AMBIGUOUS_OHLC','resolved_ts':close,'hits':None}
        if stop:return {'quality':'OBSERVED_M1','resolved_ts':close,'hits':hit}
        hit=[a or b for a,b in zip(hit,reached)]
        if hit[-1] or close>=t+HORIZON:return {'quality':'OBSERVED_M1','resolved_ts':close,'hits':hit}
    return {'quality':'CENSORED_END','resolved_ts':None,'hits':None}

def build(data,cache):
    cfg=verify_manifest(data,cache);start,end=cfg['start'],cfg['end'];pairs=[];waves=[]
    for f in sorted(cache.glob('*USDT.jsonl.gz')):
        sym=f.name.split('.')[0];d=data_for(data,sym,start,end);raw,idx=d[0][60],d[1][60];bars=[(b.ts,b.open,b.high,b.low,b.close) for b in raw];seen=set();wave_seen=set();count=0
        with gzip.open(f,'rt') as src:
            for line in src:
                base=json.loads(line);t=base['quote_ts'];cs=[c for c in base.get('_alpha_candidates',[]) if ready(c)];ix=bisect.bisect_left(idx,t);future=bars[ix:ix+1202]
                for g in sorted(route_pairs(cs),key=lambda g:rank(g['MARKET']),reverse=True):
                    a,b=g['MARKET'],g['LIMIT'];key=a['signal_event_key']
                    if key in seen:continue
                    seen.add(key);p=make_pair('ROUTE','ROUTE:'+key,a,b,sym,sym,t)
                    for x in p['arms'].values():
                        advance_arm(x,future,end)
                        if x['result'] is None:finish(x,end,'CENSORED_END',quality='CENSORED_END')
                    pairs.append(pair_result(p))
                for c in sorted((x for x in cs if x['order_type']=='MARKET'),key=rank,reverse=True):
                    key=c['signal_event_key']
                    if key in wave_seen:continue
                    wave_seen.add(key);stage=wave_stage(c,closed(d,60,t),closed(d,300,t),t,base['price']);waves.append({'symbol':sym,'event':key,'decision_ts':t,'stage':stage,**potential(c,future,t,end)});count+=1
        print(sym,'matched route events',len(seen),'wave events',count,flush=True)
    return sorted(pairs,key=lambda p:(p['resolved_ts'],p['key'])), sorted(waves,key=lambda p:(p['decision_ts'],p['event']))

def pair_summary(rows):
    usable=[p for p in rows if p['usable']];n=len(usable);out={'attempts':len(rows),'usable':n,'excluded':len(rows)-n,'quality':dict(Counter(a['result']['quality'] for p in rows for a in p['arms'].values()))}
    for route in ('MARKET','LIMIT'):
        rr=[p['arms'][route]['result'] for p in usable];filled=[r for r in rr if r['filled']];z=len(filled)
        out[route]={'attempts':n,'filled':z,'fill_rate':z/n if n else None,'net_r_per_attempt':sum(r['net_r'] for r in rr)/n if n else None,'net_r_per_fill':sum(r['net_r'] for r in filled)/z if z else None,'cost_r_per_attempt':sum(r['cost_r'] for r in rr)/n if n else None,'cost_r_per_fill':sum(r['cost_r'] for r in filled)/z if z else None,'sum_net_r':sum(r['net_r'] for r in rr)}
    ds=[p['delta_r'] for p in usable];out['paired_delta_r_mean']=sum(ds)/n if n else None;out['limit_better']=sum(x>0 for x in ds);out['market_better']=sum(x<0 for x in ds);out['equal']=sum(x==0 for x in ds)
    return out

def wave_summary(rows,split):
    valid=[r for r in rows if r['quality']=='OBSERVED_M1'];by=defaultdict(list)
    for r in valid:by[r['stage']].append(r)
    resolved=sorted(valid,key=lambda r:r['resolved_ts']);j=0;global_n=0;global_y=[0]*4;stats={s:[0,[0]*4] for s in STAGES};scores=[]
    for r in rows:
        t=r['decision_ts']
        while j<len(resolved) and resolved[j]['resolved_ts']<t:
            z=resolved[j];j+=1;global_n+=1;global_y=[a+int(b) for a,b in zip(global_y,z['hits'])];st=stats[z['stage']];st[0]+=1;st[1]=[a+int(b) for a,b in zip(st[1],z['hits'])]
        if r['quality']!='OBSERVED_M1' or t<split:continue
        gp=[(x+2)/(global_n+4) for x in global_y];n,y=stats[r['stage']];p=[(x+12*q)/(n+12) for x,q in zip(y,gp)]
        scores.append({'event':r['event'],'decision_ts':t,'stage':r['stage'],'n_global':global_n,'n_stage':n,'pooled':gp,'stage_probs':p,'hits':r['hits']})
    def desc(rr):
        n=len(rr);return {'n':n,'hit_rates':[sum(r['hits'][i] for r in rr)/n if n else None for i in range(4)]}
    def brier(k):return [sum((x[k][i]-int(x['hits'][i]))**2 for x in scores)/len(scores) if scores else None for i in range(4)]
    return {'scope':'MARKET_ONLY_STATIC_18H_COARSE_POOLED_PILOT_NOT_ACTIVE','thresholds_R':TARGETS,'attempts':len(rows),'usable':len(valid),'quality':dict(Counter(r['quality'] for r in rows)),'stages':{s:desc(by[s]) for s in STAGES},'holdout':{'n':len(scores),'pooled_brier':brier('pooled'),'stage_brier':brier('stage_probs'),'prediction_rows':scores},'warning':'No original TP cap; does not represent realised exits. Fixed initial SL and 18h horizon. Same historical development sample; no independent evidence.'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--split',required=True);p.add_argument('--forward',action='store_true');a=p.parse_args();cfg=verify_manifest(a.data,a.cache);split=iso_ms(a.split)
    if not cfg['start']<split<cfg['end']:p.error('Split must be inside period')
    if a.forward and (cfg['start']<iso_ms('2026-11-28') or cfg['end']-cfg['start']<7*DAY):p.error('Forward needs at least seven new days')
    a.out.mkdir(parents=True,exist_ok=True);pairs,waves=build(a.data,a.cache)
    f=a.out/'paired_routes.json';f.write_text(json.dumps(pairs,separators=(',',':')));(a.out/'wave_labels.json').write_text(json.dumps(waves,separators=(',',':')))
    evidence=PooledEvidence(pairs);evidence.advance(cfg['end'])
    report={'schema':'EXECUTION_WAVE_RESEARCH_162','start':cfg['start'],'end':cfg['end'],'split':split,'data_hashes':cfg['hashes'],'cache_manifest_sha256':hashlib.sha256((a.cache/'manifest.json').read_bytes()).hexdigest(),'pairs_sha256':hashlib.sha256(f.read_bytes()).hexdigest(),'development_reused_history':cfg['start']<iso_ms('2026-11-28'),'all_pairs':pair_summary(pairs),'first_period':pair_summary([p for p in pairs if p['decision_ts']<split and p['resolved_ts']<split]),'last_period':pair_summary([p for p in pairs if p['decision_ts']>=split]),'by_family':{f:pair_summary([p for p in pairs if p['arms']['MARKET']['family']==f]) for f in sorted({p['arms']['MARKET']['family'] for p in pairs})},'end_evidence':evidence.estimate(),'wave':wave_summary(waves,split),'notes':'Identical signal and decision, possibly different original brackets and entry prices; equal price-risk unit, no funding, no order book, no capital. Both arms must resolve with usable M1 before training. Unfilled LIMIT is zero opportunity return, not an executed trade. Wave thresholds are coarse pre-specified proxies, not calibrated live probabilities.'}
    (a.out/'EXECUTION_WAVE_REPORT.json').write_text(json.dumps(report,indent=2));print(json.dumps({k:report[k] for k in ('all_pairs','end_evidence')},indent=2),flush=True)
if __name__=='__main__':main()
