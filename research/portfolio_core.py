"""Shared capital, alternative regime routing, fixed chronological decisions."""
from collections import defaultdict
import zenalgo_config as C
from research.replay import Book,BarInputs


def portfolio(rows,bars,rates,start,end):
    names=('native','filter','selector','verified','no_regime','no_trigger','neutral')
    books={x:Book() for x in names}
    groups=defaultdict(list)
    for r in rows:
        if start<=r['t']<end:groups[r['cycle']].append(r)
    cursor=start;prev=BarInputs();used={};pending=[]
    def step(limit):
        nonlocal cursor
        while cursor+60<=limit:
            for b in books.values():
                for k,p in list(b.open.items()):
                    if cursor<p['opened']:continue
                    last=prev.at(k,cursor)
                    trail=last['anchor']-p['side']*last['atr']*C.ATR_BUFFER
                    b.advance(k,bars[k][cursor],last['q'],rates[k].get(cursor,0),trail,60)
                b.mark()
            cursor+=60
    for cycle,group in sorted(groups.items(),key=lambda item:max(r['t'] for r in item[1])):
        t=max(x['t'] for x in group)
        step(t)
        plans=[]
        for r in group:
            prev.add(t,r['k'],r)
            for p,flags in r['plans']:
                if 'common' in flags:plans.append((r,p,flags))
            for why,p in r.get('refused',[]):
                if why=='REGIME':plans.append((r,p,{'blocked'}))
        for mode,b in books.items():
            def priority(item):
                r,p,f=item
                return (mode=='selector' and 'aligned' in f,r['score'],p['support'],p['grid_match'],
                        -abs(r['q']['price']-p['abc'][2]))
            for r,p,f in sorted(plans,key=priority,reverse=True):
                k=r['k']
                if 'blocked' in f and mode not in ('no_regime','neutral'):continue
                if mode in ('selector','filter','neutral','no_trigger') and p['system']=='Market Regime':continue
                if mode=='filter' and 'aligned' not in f:continue
                if mode=='verified' and 'score_replace' not in f:continue
                if t-r['q']['asof']>C.MAX_QUOTE_AGE:continue
                trigger=r['bar'] if p['zone']['name']!='M5' else (r['bar']+60)//300*300-300
                if used.get((mode,k))==trigger:continue
                if mode=='neutral':p=dict(p,risk_target=C.RISK_TARGET)
                if b.enter(k,t,p,r['q']):used[mode,k]=trigger
    step(end)
    return {k:dict(b.stats(),closed=b.closed) for k,b in books.items()}
