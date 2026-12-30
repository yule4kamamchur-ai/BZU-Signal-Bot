"""Independent isolated what-if outcomes only. Never send rejected plans to PAPER."""
from collections import Counter, defaultdict
from math import isclose
from zenalgo_engine import grid,manage
from zenalgo_audit import summary
import zenalgo_config as C


def exposure(plan,q):
    # Compute the exposure from published stop economics, without editing size()
    # or sending hypothetical orders to a portfolio. Disclose all other failures.
    s=plan['side'];tick=q['tick'];fee=q['fee'];lev=min(q['max_lev'],C.LEVERAGE)
    mid=(q['ask']+q['bid'])/2;spread=(q['ask']-q['bid'])/2
    entry=grid((mid+s*spread)*(1+s*C.SLIPPAGE),tick,s>0)
    sl=grid(plan['sl'],tick,s<0);tp=grid(plan['tp'],tick,s<0)
    stop=grid((sl-s*spread)*(1-s*C.SLIPPAGE),tick,s<0)
    loss=(entry-stop)*s+(entry+stop)*fee
    if not (q.get('enabled',True) and lev>0 and loss>0 and s*(mid-sl)>0 and
            (loss-s*(mid-sl))/loss<=C.MAX_COST_R and (tp-entry)*s>0):return
    units=min(min(plan['risk_target'],C.RISK_MAX)/loss,C.START/(entry/lev+entry*fee))
    n=grid(min(units/q['contract'],q['max_qty']),q['step'])
    qty=n*q['contract']
    if n<q['min_qty'] or not C.RISK_MIN<=qty*loss<=C.RISK_MAX:return
    return dict(side=s,entry=entry,sl=sl,tp=tp,qty=qty,risk=qty*loss,entry_fee=qty*entry*fee,
        funding=0.,stop_reason='STOP',spread_cost=qty*spread,slippage_cost=(s*(entry-mid)-spread)*qty)


def outcomes(rows,bars,rates,end,*,include_open=False):
    """One observation per symbol/system/family/side/bar, no compounding.
    Only prior known quotes and trails. Never use a full bar containing the fill.
    """
    counts=defaultdict(Counter);done=defaultdict(list);prices=defaultdict(list);seen=set()
    unresolved=defaultdict(list)
    for r in rows:prices[r['k']].append(r)
    for k,history in prices.items():
        for i,r in enumerate(history):
            for reason,idea in r.get('refused',[]):
                key=k,idea['system'],idea['family'],idea['side'],r['bar'],reason
                if key in seen or r['t']>=end:continue
                seen.add(key)
                counts[reason]['signals']+=1
                p=exposure(idea,r['q'])
                if not p:counts[reason]['other_limits']+=1;continue
                p.update(opened=r['t'],symbol=k,system=idea['system'],family=idea['family'])
                j=i
                for t in range((r['t']+59)//60*60,end,60):
                    while j+1<len(history) and history[j+1]['t']<=t:j+=1
                    last=history[j];bar=bars[k][t]
                    if t>r['t']:p['funding']+=p['side']*rates[k].get(t,0)*p['qty']*bar.o
                    trail=last['anchor']-p['side']*C.ATR_BUFFER*last['atr']
                    if manage(p,last['q'],bar,trail):
                        p.update(closed=t+60)
                        done[reason].append(p)
                        counts[reason]['positive' if p['net']>0 else 'negative' if p['net']<0 else 'flat']+=1
                        break
                else:
                    counts[reason]['unresolved']+=1
                    if include_open:unresolved[reason].append(p)
    results={k:dict(counts=v,summary=summary(done[k]),closed=done[k]) for k,v in counts.items()}
    if include_open:
        for k,result in results.items():
            marks=[p.get('unrealized') for p in unresolved[k]]
            result.update(open=unresolved[k],floating=sum(marks) if None not in marks else None)
    return results
