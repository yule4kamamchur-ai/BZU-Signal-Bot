"""Isolate the two common readiness tests on frozen, native PAPER geometries."""
from collections import Counter,defaultdict
import json,math,sys
from pathlib import Path
import zenalgo_config as C
from research.flow_audit import frames,load,download,Bar,replay,SYSTEMS
from research.portfolio_core import portfolio

MODES=('common','score_only','gap_only','independent','dual','flow_only')


def gates(score,opposite):
    flags={'independent'}
    if score>=C.READY_SCORE:flags.add('score_only')
    if score-opposite>=C.DIRECTION_GAP:flags.add('gap_only')
    if len(flags)==3:flags.add('common')
    return flags


def select(rows,exception=None):
    """Keep ranking and all other systems fixed. Drop only the target's 50/8."""
    for r in rows:
        plans=[(p,{'common'}) for p,f in r['plans']
               if 'common' in f or p['system']==exception]
        yield dict(r,plans=plans)


class Study:
    def __init__(self):
        self.counts=defaultdict(Counter)
        self.near=defaultdict(Counter)
        self.times=set()
    def snapshot(self,st):pass
    def inspect(self,st,k,d,at):
        decision=d.get('data_quality',{}).get('decision_timestamp')
        if decision and d['quote']['asof']<=decision:self.times.add((k,st['updated']))
        for side,x in d['engine']['sides'].items():
            for name,branches in x.get('checks',{}).items():
                for b in branches:
                    m=b['missing']
                    self.counts[name]['checks']+=1
                    if len(m)==1:self.near[name][m[0]]+=1
            for name,family,z in x.get('choices',[]):self.counts[name]['native']+=1
        for p in d['suite'].get('candidates',[]):
            self.counts[p['system']]['geometry']+=1
    def classify(self,st,k,d,p,flags):
        s=p['side'];x=d['engine']['sides']
        test=gates(x[str(s)]['score'],x[str(-s)]['score'])
        assert ('common' in test)==('common' in flags)
        flags.clear();flags.update(test)
        # Separate the initial candle gate from the archived final flow vote.
        core=d.get('core') or {}
        if core.get('passed',{}).get(str(s)) is True:
            flags.add('flow_only')
            if 'common' in test:flags.add('dual')
        if core.get('passed',{}).get(str(s)) is not None:flags.add('known')


def metrics(b):
    return [round(b[k],4) if isinstance(b[k],float) else b[k]
            for k in ('executed','trades','wr','pf','expectancy','mdd','net','floating')]


def run(tip,count):
    root=Path('sample');root.mkdir(exist_ok=True)
    obs=Study()
    rows,_,_,codes=frames(tip,count,obs)
    start=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    print('WINDOW',len(rows),start,end,len(obs.times),flush=True)
    download(root,start)
    bars={};rates={};sources={}
    for k in C.SYMBOLS:
        raw,info=load(root,k,start-120,end,60)
        if info['missing'] or info['duplicates']:raise ValueError(k)
        sources[k]=info
        bars[k]={b[0]:Bar(*b) for b in raw}
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>start:raise ValueError(k)
    excluded=Counter()
    for r in rows:
        b=bars[r['k']][r['bar']]
        if (r['k'],r['cycle']) not in obs.times:reason='timestamp'
        elif not r['volume'] or not math.isclose(r['volume'],b.v*r['q']['contract'],rel_tol=1e-7):reason='volume'
        elif r['close']!=b.c:reason='close'
        elif abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*r['atr']:reason='drift'
        elif r['t']>=end:reason='end'
        else:reason=None
        if reason:
            excluded[reason]+=1;r['plans']=[];continue
        for p,f in r['plans']:
            c=obs.counts[p['system']]
            c['economic']+=1
            if 'known' in f:
                c['known']+=1
                if 'common' in f and 'flow_only' not in f:c['later_block']+=1
                if 'common' not in f and 'flow_only' in f:c['early_block']+=1
                if 'dual' in f:c['dual']+=1
            f.discard('known')
            c['pass' if 'common' in f else 'gap' if 'score_only' in f else 'score' if 'gap_only' in f else 'both']+=1
    print('SKIP',dict(excluded))
    full=replay(rows,bars,rates,start,end,MODES)
    cut=[start]+[start+int((end-start)*f/60)*60 for f in C.TEST_WINDOWS]+[end]
    parts=[replay(rows,bars,rates,a,b,MODES) for a,b in zip(cut,cut[1:])]
    books={}
    for name in [None,*SYSTEMS]:
        b=portfolio(list(select(rows,name)),bars,rates,start,end)['native']
        books[name or 'baseline']=b
        if not name:
            print('BASE53',json.dumps(metrics(b)));continue
        variants=full[name]
        for mode,v in variants.items():
            v['splits']=[metrics(x[name][mode]) for x in parts]
            v['enough']=all(s[1]>=n for s,n in zip(v['splits'],C.MIN_CALIBRATION_CLOSES))
        print('ROW53',json.dumps([name,obs.counts[name],obs.near[name].most_common(3),
              [metrics(variants[m]) for m in MODES],metrics(b),
              [[s[1] for s in variants[m]['splits']] for m in MODES]]))
    data=dict(tip=tip,count=count,codes=codes,sources=sources,excluded=excluded,cut=cut,
        counts=obs.counts,near=obs.near,systems=full,books=books)
    (root/'independence.json').write_text(json.dumps(data,allow_nan=False))


if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]))
