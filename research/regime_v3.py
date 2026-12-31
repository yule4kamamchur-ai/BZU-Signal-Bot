"""Frozen data only. Portfolio counterfactuals, no signal or financial overrides in PAPER."""
import json, gzip, sys, math
from pathlib import Path
from collections import Counter, defaultdict
from research.paired import eligible, permits
from research.replay import Book,BarInputs
from research.causal_time import timing,finite
from research.download import load
from zenalgo_frames import roll
from zenalgo_delta import Bar
from zenalgo_engine import atr
from zenalgo_channel import channel
from zenalgo_math import oscillators
from zenalgo_events import money_flow, momentum
from zenalgo_suite import rsi,ema,sign
import zenalgo_config as C


def compare(root):
    data=json.loads(gzip.decompress((root/'sync.gz').read_bytes()))
    rows=sorted(data['rows'],key=lambda r:r['t']);start=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    rates={};bars={};books={name:Book() for name in ('A','B','C')}
    for k in C.SYMBOLS:
        raw,info=load(root,k,start-86400,end,60)
        if info['duplicates'] or info['missing']:raise ValueError(k)
        bars[k]={r[0]:Bar(*r) for r in raw}
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>start:raise ValueError(k+' funding')
    bytime=defaultdict(list)
    for r in rows:bytime[r['t']].append(r)
    prev=BarInputs();seen=set();entry_seen=set();cursor=start;counts=Counter()
    cache={};seq=defaultdict(dict);events=set();used=set();timeline=[]
    for t,group in sorted(bytime.items()):
        while cursor+60<=min(t,end):
            for book in books.values():
                for k,p in list(book.open.items()):
                    if cursor<p['opened']:continue
                    old=prev.at(k,cursor)
                    trail=old['anchor']-p['side']*old['atr']*C.ATR_BUFFER
                    book.advance(k,bars[k][cursor],old['q'],rates[k].get(cursor,0),trail,60)
                book.mark()
            cursor+=60
        plans=[]
        for r in group:
            k=r['k']
            at,basis=timing(r)
            if at!=t:
                counts['excluded_'+basis.lower()]+=1;continue
            if not finite(r.get('bar')) or r['bar']+60>r['decision'] or r['bar'] not in bars[k]:
                counts['excluded_future_bar']+=1;continue
            b=bars[k][r['bar']]
            prev.add(at,k,r)
            already=(k,b.t) in seen
            seen.add((k,b.t))
            stamp=(b.t+60)//300*300
            if not already and (k,stamp) not in cache:
                m=[bars[k][i] for i in range(b.t+60-86400,b.t+60,60)]
                five=roll(m,300);local=channel(roll(m,900))
                radius=max(atr(five),r['q']['tick'])
                tilt=local['slope']/radius if local else None
                w,mars=oscillators(five);mf=money_flow(five)
                rs=rsi([x.c for x in five],C.SUITE_RSI_LENGTH)
                bias=sign(rs[-1]-ema(rs,C.SUITE_RSI_SMOOTH)[-1])
                cache[k,stamp]=radius
                counts['m5']+=1
                for s in (-1,1):
                    if w['wave']*s<=-C.SUITE_WAVE_EXTREME:
                        counts['extreme']+=1
                        if tilt is not None and abs(tilt)<=C.CHANNEL_TILT:counts['flat_extreme']+=1
                    for window in (1,2,3,5):
                        a=seq[k,s,window]
                        momentum(a,stamp,s,tilt,w['wave'],w['cross'],mars['cross'],bias,mf[-1][1],mf[-2][1],window)
                        for stage in ('extreme','cross','money','mars','timing'):
                            if stage in a and a[stage]==stamp:counts[str(window)+'_'+stage]+=1
            error=eligible(r,b)
            if not already:
                for side in (1,-1):
                    event=seq[k,side,5]
                    if 'timing' in event:
                        missing=r['sides'][str(side)]['trace']['Momentum Scalp'][0]['missing']
                        timeline.append(dict(symbol=k,side=side,observed=t,sequence=dict(event),missing=missing,excluded=error))
            if error:
                counts['excluded_'+error]+=1;continue
            if (k,b.t) in entry_seen:continue
            entry_seen.add((k,b.t))
            counts['availability_'+timing(r,tape=r['tape'])[1].lower()]+=1
            counts['quality']+=1
            if abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*cache[k,stamp]:continue
            for s in (-1,1):
                x=r['sides'][str(s)]
                missing=x['trace']['Momentum Scalp'][0]['missing']
                counts['current']+=int(not missing)
                for window in (1,2,3,5):
                    a=seq[k,s,window]
                    key=k,s,window,a.get('extreme')
                    if 'timing' in a and key not in events and not set(missing)-{'cross','extreme'}:
                        events.add(key);counts[str(window)+'_full']+=1
                for p in r['candidates']:
                    if p['side']!=s or not permits(r,s,'common'):continue
                    plans.append((x['score'],p['support'],x['regime'],r,p))
        if t>=end:continue
        for label,book in books.items():
            def rank(q):
                score,support,reg,_,_=q
                return (reg['mode']=='ALIGNED' if label=='C' else False,score,support)
            for _,_,reg,r,p in sorted(plans,key=rank,reverse=True):
                if label!='A' and p['system']=='Market Regime':continue
                if label=='B' and reg['mode']!='ALIGNED':continue
                k=r['k'];stamp=r['bar'] if p['zone']['name']!='M5' else (r['bar']+60)//300*300-300
                if (label,k,stamp) in used:continue
                if book.enter(k,t,dict(p,risk_target=reg['risk']),r['q']):
                    used.add((label,k,stamp))
    return dict(timing=timeline,source=data['ref'],start=start,end=end,observations=len(seen),events=counts,
                models={label:book.stats() for label,book in books.items()})

if __name__=='__main__':print(json.dumps(compare(Path(sys.argv[1])),allow_nan=False,indent=2))
