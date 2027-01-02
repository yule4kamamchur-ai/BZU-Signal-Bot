"""Frozen, out-of-window research only. No changes to PAPER."""
import json,sys,math
from collections import Counter
from pathlib import Path
from research.core7 import Direction,frames,Bar,portfolio,load,download,metrics,SYSTEMS
import zenalgo_config as C
from zenalgo_audit import summary

PREV='7f5a866a80a8f2a63b50396b8638f5daf07f0666'
START=1798696500  # 07:55 Kyiv. First full minute after the previous snapshot.
END=1798721400
MODES=('baseline','gateS_both','delta_oi','opening','closing')


def accept(flags,mode):
    if 'common' not in flags:return False
    if mode=='baseline':return True
    if mode=='gateS_both':return 'long' in flags or 'both' in flags
    return mode in flags


def trade(p):
    return [p['symbol'],p['opened'],p['side'],p['signal']['system'],p['signal']['family'],
            p['closed'],round(p['net'],5)]


def changes(baseline,trial):
    def index(result):
        return {tuple(p[:5]):p for p in map(trade,result['closed'])}
    before=index(baseline);after=index(trial)
    return dict(removed=[v for k,v in before.items() if k not in after],
                added=[v for k,v in after.items() if k not in before],
                resized=[[v,after[k]] for k,v in before.items() if k in after and v[-1]!=after[k][-1]])


def select(rows,mode,side=None,system=None):
    def keep(p,f):
        return (accept(f,mode) and (not side or p['side']==side) and
                (not system or p['system']==system))
    return [dict(r,plans=[(p,{'common'}) for p,f in r['plans'] if keep(p,f)]) for r in rows]


def run(tip,count):
    from research.detectors import git
    if git('rev-parse',tip+'~'+str(count)).decode().strip()!=PREV:raise ValueError('non-contiguous split')
    root=Path('sample');root.mkdir(exist_ok=True)
    obs=Direction();rows,_,_,codes=frames(tip,count,obs)
    if not rows or rows[0]['cycle']<START or rows[-1]['cycle']//60*60!=END:
        raise ValueError('window')
    bars={};rates={};sources={}
    download(root,START)
    for k in C.SYMBOLS:
        raw,info=load(root,k,START-120,END,60)
        if info['missing'] or info['duplicates']:raise ValueError(k)
        sources[k]=info
        bars[k]={b[0]:Bar(*b) for b in raw}
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>START:raise ValueError(k)
    excluded=Counter();counts=Counter()
    for r in rows:
        b=bars[r['k']][r['bar']]
        if (r['k'],r['cycle']) not in obs.times:reason='timestamp'
        elif not r['volume'] or not math.isclose(r['volume'],b.v*r['q']['contract'],rel_tol=1e-7):reason='volume'
        elif r['close']!=b.c:reason='close'
        elif (r['k'],r['cycle']) not in obs.atr:reason='missing_m5'
        elif abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*obs.atr[r['k'],r['cycle']]:reason='drift'
        elif r['t']>=END:reason='end'
        else:reason=None
        if reason:
            excluded[reason]+=1;r['plans']=[];continue
        for p,f in r['plans']:
            for m in MODES:
                if accept(f,m):counts[m+'/'+str(p['side'])]+=1
    print('WINDOW8',count,len(rows),codes,excluded,counts)
    print('COVER8',json.dumps(obs.cover))
    print('FILL8',json.dumps(list(obs.filled.values())))
    print('CHECK8',json.dumps(obs.post))
    cuts=[START]+[START+int((END-START)*f/60)*60 for f in C.TEST_WINDOWS]+[END]
    out={}
    for label,a,b in [('all',START,END),*[(str(i),u,v) for i,(u,v) in enumerate(zip(cuts,cuts[1:]))]]:
        for side in (None,1,-1):
            baseline=None
            for mode in MODES:
                m=portfolio(select(rows,mode,side),bars,rates,a,b)['native']
                if mode=='baseline':baseline=m
                diff=changes(baseline,m)
                k=f'{label}/{side}/{mode}'
                out[k]=dict(result=m,delta=diff)
                print('BOOK8',json.dumps([k,metrics(m)]))
                if label=='all' and not side:print('DIFF8',mode,json.dumps(diff))
    for system in SYSTEMS:
        m=portfolio(select(rows,'baseline',system=system),bars,rates,START,END)['native']
        out[system]=m
        print('SYS8',json.dumps([system,metrics(m)]))
    delay=[x for x in obs.latency if START<=x[0]<=END+59]
    for i in (1,2,3):
        values=sorted(x[i]['max'] for x in delay if x[i])
        if values:print('GAPS8',i,len(values),values[len(values)//2],values[math.ceil(len(values)*.95)-1],max(values))
    print('EVIDENCE8',len(delay),sum(1 for x in delay if x[3]))
    (root/'study8.json').write_text(json.dumps(dict(previous=PREV,tip=tip,range=[START,END],cuts=cuts,
        excluded=excluded,counts=counts,sources=sources,coverage=obs.cover,latency=delay,books=out,
        checks=obs.post,fills=list(obs.filled.values())),allow_nan=False))


if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]))
