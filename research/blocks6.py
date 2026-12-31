"""Recheck rejected observations and compare regime roles on closed evidence only."""
from collections import Counter
from pathlib import Path
import json,math,sys
import zenalgo_config as C
from research.core6 import Evidence,CUT,load,frames,download,Bar,metrics,portfolio
from research.refusals import outcomes


class Check(Evidence):
    def inspect(self,st,k,d,at):
        super().inspect(st,k,d,at)
        if (k,st['updated']) in self.atr:
            self.audit.inspect(st,k,d,at)
    def classify(self,st,k,d,p,flags):
        super().classify(st,k,d,p,flags)
        if 'common' not in flags:return
        scale=self.atr.get((k,st['updated']))
        if not scale:return
        at=math.ceil(d['data_quality']['decision_timestamp'])
        for reason in ('NO_STRUCTURE','ZONE_SIDE'):
            z=p['zone']
            key=k,p['system'],p['family'],p['side'],z['name'],reason
            old=self.audit.wait.get(key)
            if not old:continue
            t,prev,_=old
            if 0<at-t<=300 and max(abs(z[f]-prev[f]) for f in ('lo','hi'))<=.25*scale:
                self.audit.refused[k,at].append((reason+'_RETEST',p))
                del self.audit.wait[key]


def run(tip,count):
    root=Path('sample');root.mkdir(exist_ok=True)
    obs=Check()
    rows,_,_,_=frames(tip,count,obs)
    a=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    download(root,a)
    bars={};rates={}
    for k in C.SYMBOLS:
        raw,info=load(root,k,a-120,end,60)
        if info['missing'] or info['duplicates']:raise ValueError(k)
        bars[k]={b[0]:Bar(*b) for b in raw}
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>a:raise ValueError(k)
    kept=Counter()
    for r in rows:
        k,t=r['k'],r['t'];b=bars[k][r['bar']]
        scale=obs.atr.get((k,r['cycle']))
        if (not scale or not r['volume'] or not math.isclose(r['volume'],b.v*r['q']['contract'],rel_tol=1e-7)
                or r['close']!=b.c or abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*scale or t>=end):
            r['plans']=[];continue
        r['refused']=obs.audit.refused[k,t]
        kept.update(f for p,flags in r['plans'] for f in flags)
    print('STAGES6',json.dumps([obs.audit.blocks,kept]))
    report={}
    for label,start in [('all',min(r['t']//60*60 for r in rows if r['plans'])),('new',CUT)]:
        eligible=[r for r in rows if r['t']>=start]
        results=outcomes(eligible,bars,rates,end,include_open=True)
        pools=portfolio(eligible,bars,rates,start,end)
        for key,item in results.items():
            m=item['summary']
            print('BLOCK6',json.dumps([label,key,item['counts'],[m[x] for x in ('trades','wr','pf','expectancy','realized_mdd','net')],item['floating']]))
        for mode in ('native','filter','selector','no_trigger','no_regime'):
            print('REGIME6',json.dumps([label,mode,metrics(pools[mode])]))
        report[label]=dict(start=start,rejected=results,portfolios=pools)
    (root/'blocks6.json').write_text(json.dumps(dict(tip=tip,end=end,report=report),allow_nan=False))

if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]))
