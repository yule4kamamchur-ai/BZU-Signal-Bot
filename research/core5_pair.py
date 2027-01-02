"""Offline A/B. Change only the delta vote on identical archived candidates."""
from collections import Counter
import json,math,sys
from pathlib import Path
from research.core5_coverage import classify
from research.flow_audit import frames,download,load,Bar
from research.portfolio_core import portfolio
import zenalgo_config as C


def thin_chain(history,end,decision):
    by={}
    for r in history:
        if not end-14*60<r['at']<=end:continue
        if r['at'] in by:return
        by[r['at']]=r
    if len(by)!=14 or decision<end:return
    changes=[];err=0;thin=False
    for i in range(14):
        r=by.get(end-i*60)
        if not r or r.get('recovered_at',0)>decision:return
        if len(r.get("ohlcv") or [])!=5:return
        kind=classify(r)
        if kind not in ('valid','thin_exact'):return
        thin|=kind=='thin_exact'
        v=r['ohlcv'][4];a=r['buy'];b=r['sell']
        if not all(math.isfinite(x) for x in (a,b,v)) or not .95*v<=a+b<=v/.95:return
        margin=abs(v-a-b)+v*1e-10
        if abs(a-b)<=margin:return
        changes.append(a-b);err+=margin
    if thin and abs(sum(changes))>err:return changes[0],sum(changes)


def scores(sides,signal):
    return {s:x['score']+C.WEIGHTS['delta']*((min(int(s)*v for v in signal)>0)-x['votes']['delta'])
            for s,x in sides.items()}


class Pair:
    def __init__(self):
        self.c=Counter();self.data={};self.gaps=[];self.fresh=set()
    def snapshot(self,st):
        w=st.get('watch',{}).get('stats',{})
        if w.get('unbufferedGapMs'):
            self.gaps.append([st['updated'],w['unbufferedGapMs']['max'],(w.get('fullGapMs') or {}).get('max'),w.get('planGapMs')])
    def inspect(self,st,k,d,at):
        decision=d.get('data_quality',{}).get('decision_timestamp')
        if not decision or d['quote']['asof']>decision:return
        q=d['quote']
        if q['asof']<=q.get('received',float('inf'))<=decision<=q['asof']+2:
            self.fresh.add((k,st['updated']))
        sig=thin_chain(st['measurements'][k],d['trigger_bar']+60,decision)
        if sig:
            self.data[k,st['updated']]=scores(d['engine']['sides'],sig)
            self.c[k]+=1
    def classify(self,st,k,d,p,flags):
        v=self.data.get((k,st['updated']))
        if not v:return
        s=str(p['side'])
        flags.add('matched')
        if v[s]>=C.READY_SCORE and v[s]-v[str(-int(s))]>=C.DIRECTION_GAP:flags.add('changed')


def run(tip,n,root):
    root.mkdir(exist_ok=True)
    obs=Pair()
    rows,_,_,_=frames(tip,n,obs)
    start=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    print('SAMPLE',len(rows),start,end,obs.c,flush=True)
    print('GAPS',obs.gaps[-12:],flush=True)
    download(root,start)
    bars={};rates={}
    for k in C.SYMBOLS:
        raw,info=load(root,k,start-120,end,60)
        if info['missing'] or info['duplicates']:raise ValueError(k)
        bars[k]={b[0]:Bar(*b) for b in raw}
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>start:raise ValueError(k)
    counts=Counter()
    for r in rows:
        b=bars[r['k']][r['bar']]
        if (not r['volume'] or not math.isclose(r['volume'],b.v*r['q']['contract'],rel_tol=1e-7)
                or r['close']!=b.c or abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*r['atr']):
            r['plans']=[];counts['excluded']+=1
        for p,f in r['plans']:
            if (r['k'],r['cycle']) in obs.fresh:
                counts['fresh_plans']+=1
                counts['fresh_common']+=int('common' in f)
                counts['fresh_changed']+=int('changed' in f)
            if 'matched' in f:counts['both' if 'common' in f and 'changed' in f else 'lost' if 'common' in f else 'new' if 'changed' in f else 'neither']+=1
    print('PLANS',counts,'fresh_rows',len(obs.fresh))
    from research.refusals import outcomes
    for r in rows:
        r['refused']=[('lost' if 'common' in f else 'new',p) for p,f in r['plans']
                      if 'matched' in f and (('common' in f)!=('changed' in f))]
    for key,item in outcomes(rows,bars,rates,end).items():
        print('ISOLATED',key,dict(item['counts']),item['summary']['net'])
    deadline={}
    for r in rows:deadline[r['cycle']]=max(deadline.get(r['cycle'],0),r['t'])
    results={}
    for mode in ('base','replace','paired_base','paired_replace','fresh_base','fresh_replace','veto'):
        trial=[]
        for r in rows:
            matched=obs.data.get((r['k'],r['cycle']))
            variant=bool(matched and mode.endswith('replace'))
            key='changed' if variant else 'common'
            plans=[(p,{'common'}) for p,f in r['plans'] if key in f and (matched or not mode.startswith('paired'))]
            if mode=='veto' and matched:
                plans=[(p,{'common'}) for p,f in r['plans'] if {'common','changed'}<=f]
            if mode.startswith('fresh'):
                q=r['q'];t=deadline[r['cycle']]
                if not (q['asof']<=q.get('received',float('inf'))<=t<=q['asof']+2):plans=[]
            trial.append(dict(r,plans=plans,score=max(matched.values()) if variant else r['score']))
        book=portfolio(trial,bars,rates,start,end)['native']
        results[mode]=book
        print('RESULT',mode,{k:book[k] for k in ('executed','trades','net','pf','wr','mdd','expectancy','floating')})
        print('CLOSED',mode,[(x['symbol'],x['opened'],round(x['net'],3)) for x in book['closed']])
    (root/'pair.json').write_text(json.dumps(dict(tip=tip,counts=dict(counts),books=results,gaps=obs.gaps)))


if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]),Path('sample'))
