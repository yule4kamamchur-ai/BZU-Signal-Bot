"""Offline matched slot comparison, no PAPER writes."""
from research.core7 import Direction,frames,Bar,metrics,portfolio,load,download,C
from pathlib import Path
from unittest.mock import patch
from collections import Counter
import math,json,sys


def run(tip,count):
    root=Path('sample');root.mkdir(exist_ok=True)
    obs=Direction()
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
        elif (r['k'],r['cycle']) not in obs.atr:reason='missing_m5'
        elif abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*obs.atr[r['k'],r['cycle']]:reason='drift'
        elif r['t']>=end:reason='end'
        else:reason=None
        if reason:
            excluded[reason]+=1;r['plans']=[];continue
        for p,f in r['plans']:
            obs.c['LONG' if p['side']>0 else 'SHORT'].update(f)
    base=min(r['t']//60*60 for r in rows if r['plans'])
    cuts=[base]+[base+int((end-base)*f/60)*60 for f in C.TEST_WINDOWS]+[end]
    print('EXCLUDED',excluded)
    print('CANDIDATES',obs.c['LONG']['common'],obs.c['SHORT']['common'])
    def accept(flags,mode):
        if 'common' not in flags:return False
        if 'long' in flags or mode=='native':return True
        if mode=='no_close':return 'closing' not in flags
        if mode=='new_flow':return 'opening' in flags and 'tape' in flags
        raise ValueError(mode)
    results={}
    for label,a,b in [('all',base,end),('next',1798696500,end),*[(str(i),x,y) for i,(x,y) in enumerate(zip(cuts,cuts[1:]))]]:
        for mode in ('native','no_close','new_flow'):
            trial=[dict(r,plans=[(p,{'common'}) for p,f in r['plans'] if accept(f,mode)]) for r in rows]
            for slots in (1,2):
                with patch.object(C,'SLOTS',slots):
                    m=portfolio(trial,bars,rates,a,b)['native']
                assert C.SLOTS==2
                shorts=[p for p in m['closed'] if p['side']<0]
                results[f'{label}/{mode}/{slots}']=m
                print('SLOT8',json.dumps([label,mode,slots,metrics(m),len(shorts),round(sum(p['net'] for p in shorts),4)]))
    (root/'slots.json').write_text(json.dumps(dict(tip=tip,base=base,end=end,cuts=cuts,
        sources=sources,codes=codes,excluded=excluded,results=results),allow_nan=False))


if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]))
