"""Replay the actual V167_PROFIT engine on an existing verified 120s detector cache.
No live API orders. Optional settled funding JSON: {symbol: [{settleTime, fundingRate}]}.
Without funding history, results exclude funding and the strict return learner
cannot use incomplete-funding labels. The LIMIT attempt estimator still operates.
"""
from __future__ import annotations
import argparse,gzip,json,os
from contextlib import ExitStack
from pathlib import Path
import mexc_multi_scanner as sc
import mexc_profit_v167 as p
from mexc_alpha_cache_v161 import closed,data_for,verify_manifest,DAY
from mexc_portfolio_intelligence import contract_spec
from mexc_replay_v154 import metrics,iso_ms

def pack(rows):return [{'t':b.ts//1000,'o':b.open,'h':b.high,'l':b.low,'c':b.close,'v':b.volume} for b in rows]

def replay(path,cache,cfg,split,funding=None):
    start,end,interval=cfg['start'],cfg['end'],cfg['interval'];specs={s['symbol']:s for s in sc.INSTRUMENTS};data={s:data_for(path,s,start,end) for s in specs};contracts=json.loads((path/'contract_specs.json').read_text())['specs'];book={};history=[];seen=set();max_r=max_n=0.
    with ExitStack() as stack:
        files={s:stack.enter_context(gzip.open(cache/(s+'.jsonl.gz'),'rt')) for s in specs}
        for t in range(start,end,interval*1000):
            items=[];inputs={}
            for sym in specs:
                base=json.loads(files[sym].readline());assert base['quote_ts']==t
                candidates=base.pop('_alpha_candidates',[])
                base.update(candles_1m=pack(closed(data[sym],60,t)),candles_5m=pack(closed(data[sym],300,t)),candles_15m=pack(closed(data[sym],900,t)),_trend_h1=pack(closed(data[sym],3600,t)),trend_tick_valid=True,contract_spec=contracts[sym],require_contract_spec=True)
                if funding is not None and sym in funding:
                    base['funding_events']=[f for f in funding[sym] if f['settleTime']<=t]
                items.append(base);inputs[sym]={**base,'_alpha_candidates':candidates}
            state={'updated_ts':t,'instruments':items};summary=p.update(sc,book,state,inputs)
            max_r=max(max_r,summary['reserved_usdt']);max_n=max(max_n,summary['reserved_notional_usdt'])
            if max_r>3.000001 or max_n>500.000001:raise AssertionError('Absolute portfolio risk or leverage exceeded')
            for h in p.rows(book,'_history'):
                key=(h['symbol'],h.get('trade_id'),h['closed_ts'])
                if key not in seen:seen.add(key);history.append(h)
        for f in files.values():
            if f.readline():raise ValueError('Excess cache rows')
    history.sort(key=lambda h:h['closed_ts']);return {'profile':p.PROFILE,'start':start,'end_exclusive':end,'split':split,'cycles':summary['cycles'],'interval_sec':interval,'extra_spread_bps':4,'funding':'SUPPLIED_SETTLED_RATES_WITH_MARK_PROXY' if funding is not None else 'UNAVAILABLE_EX_FUNDING_NO_RETURN_LEARNING','data_hashes':cfg['hashes'],'all':metrics(history),'development':metrics([h for h in history if h['closed_ts']<split]),'holdout':metrics([h for h in history if h['opened_ts']>=split]),'carry':metrics([h for h in history if h['opened_ts']<split<=h['closed_ts']]),'by_symbol':{s:metrics([h for h in history if h['symbol']==s]) for s in specs},'max_reserved_usdt':max_r,'max_notional_usdt':max_n,'scan_mdd_usdt':summary['scan_mdd_usdt'],'marked_equity_usdt':summary['equity_usdt'],'weekly_normalized_net_usdt':metrics(history)['net_usdt']*7*DAY/(end-start),'paper_trades':history,'open_positions':summary['open_positions'],'notes':'PAPER model, no actual fills/order book. No parameter optimization. The detector cache requires complete contiguous CSV history. Only settled funding at or before scan is visible. End exclusive.'}

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--data',type=Path,required=True);a.add_argument('--cache',type=Path,required=True);a.add_argument('--out',type=Path,required=True);a.add_argument('--split',required=True);a.add_argument('--funding',type=Path);a=a.parse_args();cfg=verify_manifest(a.data,a.cache);split=iso_ms(a.split)
    if not cfg['start']<split<cfg['end'] or cfg['interval']!=120 or cfg['spread_bps']!=0:raise ValueError('Require 120s cache, zero quote spread, and internal split')
    specs=json.loads((a.data/'contract_specs.json').read_text())['specs']
    if any(contract_spec(specs.get(s['symbol'])) is None for s in sc.INSTRUMENTS):raise ValueError('Missing contract specs')
    os.environ.update(MEXC_TAKER_FEE_RATE='.0002',MEXC_MAKER_FEE_RATE='.0002',MEXC_SLIPPAGE_RATE='.0001');funding=json.loads(a.funding.read_text()) if a.funding else None
    r=replay(a.data,a.cache,cfg,split,funding);a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False));print(r['all'],flush=True)
if __name__=='__main__':main()
