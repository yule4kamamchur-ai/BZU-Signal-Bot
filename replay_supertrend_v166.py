"""Replay the live v16.6 route and hybrid against a verified v16.1 detector cache.
Requires real M1 candle CSVs, ticks, contract specs, and cache with zero quote spread.
Additional 4 bps is charged by the route, not by cache quote construction.
"""
from __future__ import annotations
import argparse,gzip,json,math,os
from collections import Counter,defaultdict
from contextlib import ExitStack
from pathlib import Path
import mexc_multi_scanner as sc
import mexc_supertrend_v166 as st
import mexc_cost_v165 as v165
from mexc_alpha_cache_v161 import closed,data_for,verify_manifest,DAY
from mexc_replay_v154 import metrics,iso_ms
from mexc_portfolio_intelligence import contract_spec
SLOTS=('oil','cm','metal')

def replay(path,cache,cfg,profile,split):
    start,end,interval=cfg['start'],cfg['end'],cfg['interval'];specs={x['symbol']:x for x in sc.INSTRUMENTS};data={s:data_for(path,s,start,end) for s in specs};contracts=json.loads((path/'contract_specs.json').read_text())['specs']
    book={};peak=100.;mdd=0.;max_r=max_n=0.;reasons=Counter();admissions=[];cycles=0;equity=100.
    defaults={'deposit_usdt':100.,'risk_pct':3.,'max_leverage':5.}
    def admit(pick,memory,cap,group,now,split_metal):
        size=pick['sizing'];r,n=sc._reserved(memory);admissions.append({'ts':now,'symbol':pick['symbol'],'profile':pick.get('alpha_profile'),'entry':pick['entry'],'stop':pick['stop'],'tp':pick['tp'],'reserve':size['portfolio_reserved_risk_usd'],'prior_reserved':r,'risk_cap':cap['risk_usd'],'notional':size['position_usdt'],'prior_notional':n,'notional_cap':cap['notional_usd']})
    with ExitStack() as stack:
        files={s:stack.enter_context(gzip.open(cache/(s+'.jsonl.gz'),'rt')) for s in specs}
        for t in range(start,end,interval*1000):
            history=sum((book.get(k+'_history',[]) for k in SLOTS),[]);items=[];cap=st.budget(book)
            for s,spec in specs.items():
                base=json.loads(files[s].readline());assert base['quote_ts']==t
                candidates=base.pop('_alpha_candidates',[]);m1=closed(data[s],60,t);m5=closed(data[s],300,t)
                base.update(candles_1m=[{'t':b.ts//1000,'o':b.open,'h':b.high,'l':b.low,'c':b.close,'v':b.volume} for b in m1],trend_tick_valid=True,contract_spec=contracts[s],require_contract_spec=True)
                item=st.select(sc,base,history,book.get('consumed_signals',{}),t,profile,m1=m1,m15=closed(data[s],900,t),h1=closed(data[s],3600,t),contract=contracts[s],spec=spec)
                if profile=='ST_M15_HYBRID' and base.get('analysis_fresh') and base.get('quote_valid') and candidates:
                    legacy=v165.choose(base,st.stress_legacy(candidates),history,book.get('consumed_signals',{}),t,'EQ3_COST',m1=m1,m5=m5,atr_fn=sc.atr,contract=contracts[s],available_risk=max(0.,cap['risk_usd']-sc._reserved(book)[0]),flow={})
                    item=st.hybrid(item,legacy)
                reasons[item.get('st166',{}).get('reason','UNKNOWN')]+=1
                items.append(item)
            state={'instruments':items,'defaults':defaults};sc.update_dual_paper_slots(state,book,now_ms=t,budget_policy=st.budget,admission_observer=admit);cycles+=1
            r,n=sc._reserved(book);max_r=max(max_r,r);max_n=max(max_n,n)
            if r>3.000001 or n>500.000001:raise AssertionError('Absolute portfolio cap exceeded')
            positions=[book[k+'_active'] for k in SLOTS if book.get(k+'_active')]
            history=sum((book.get(k+'_history',[]) for k in SLOTS),[]);equity=100.+sum(h['net_usd'] for h in history)+sum(float(p.get('pnl_usd',0.)) for p in positions);peak=max(peak,equity);mdd=max(mdd,peak-equity)
        for f in files.values():
            if f.readline():raise ValueError('Excess cache rows')
    bad=[a for a in admissions if a['reserve']+a['prior_reserved']>a['risk_cap']+1e-6 or a['notional']+a['prior_notional']>a['notional_cap']+1e-6]
    if bad:raise AssertionError(('Admission cap violations',bad[:3]))
    history=sorted(sum((book.get(k+'_history',[]) for k in SLOTS),[]),key=lambda h:h['closed_ts']);groups=defaultdict(list)
    for h in history:groups[h['symbol']].append(h)
    result={'schema':'SUPERTREND_166_RECONSTRUCTION','profile':profile,'start':start,'end_exclusive':end,'split':split,'cycles':cycles,'interval_sec':interval,'cache_spread_bps':cfg['spread_bps'],'extra_spread_bps':4,'funding':'UNAVAILABLE','data_hashes':cfg['hashes'],'all':metrics(history),'development':metrics([h for h in history if h['closed_ts']<split]),'holdout':metrics([h for h in history if h['opened_ts']>=split]),'carry':metrics([h for h in history if h['opened_ts']<split<=h['closed_ts']]),'by_symbol':{s:metrics(groups[s]) for s in specs},'scan_mdd_usdt':mdd,'marked_equity_usdt':equity,'max_reserved_usdt':max_r,'max_notional_usdt':max_n,'net_usdt_per_week':metrics(history)['net_usdt']*7*DAY/(end-start),'paper_trades':history,'open_positions':positions,'admission_count':len(admissions),'admissions':admissions,'reasons':dict(reasons),'notes':'No historical funding or real order book. Cached minute open is a quote proxy. End is exclusive. All reported profits are PAPER; development window is not independent. Fixed 18h maximum holding time; 4 bps charged once in addition to fees/slippage.'}
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--split',required=True);p.add_argument('--profiles',nargs='+',choices=st.PROFILES,default=list(st.PROFILES));a=p.parse_args()
    cfg=verify_manifest(a.data,a.cache);split=iso_ms(a.split)
    if not cfg['start']<split<cfg['end'] or cfg['interval']!=120 or cfg['spread_bps']!=0:p.error('Require 120s cache, zero quote spread, and split strictly inside window')
    specs=json.loads((a.data/'contract_specs.json').read_text())['specs'];missing=[x['symbol'] for x in sc.INSTRUMENTS if contract_spec(specs.get(x['symbol'])) is None]
    if missing:p.error('Missing contract specifications: '+', '.join(missing))
    os.environ.update(MEXC_TAKER_FEE_RATE='.0002',MEXC_MAKER_FEE_RATE='.0002',MEXC_SLIPPAGE_RATE='.0001');a.out.mkdir(parents=True,exist_ok=True)
    for profile in a.profiles:
        result=replay(a.data,a.cache,cfg,profile,split);(a.out/(profile+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));print(profile,result['all'],result['net_usdt_per_week'],flush=True)
if __name__=='__main__':main()
