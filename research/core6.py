"""Frozen MOON PAPER audit. Research only, no runtime writes."""
from collections import Counter,defaultdict
from pathlib import Path
import math,json,sys
from research.core54 import Study,metrics,MODES
from research.core import Audit
from research.flow_audit import frames,load,download,Bar,replay,SYSTEMS
from research.portfolio_core import portfolio
import zenalgo_config as C

# First minute after the last core54 snapshot, no positions carried across cuts.
CUT=1798659120
EXTRA=('not_against','btc','long','short','defensive','spot_agree')


class Evidence(Study):
    def __init__(self):
        super().__init__()
        self.audit=Audit()
        self.fills={};self.latency=[];self.cover=defaultdict(Counter)
        self.post=Counter()
    def snapshot(self,st):
        self.audit.snapshot(st)
        now=st['updated']
        w=(st.get('watch') or {}).get('stats',{})
        if now>=CUT:
            self.latency.append([now]+[w.get(i) for i in ('unbufferedGapMs','fullGapMs','planGapMs','pendingHour','http429')])
            for x in w.get('priceChecks',{}).values():self.post.update(x.get('reasons',{}))
        for k,p in st['positions'].items():
            key=k+'/'+str(p['opened'])
            if key in self.fills or p.get('entry_cycle',p['opened'])!=now:continue
            d=st['rows'][k];suite=d.get('suite') or {};t=suite.get('tape') or {}
            self.fills[key]=dict(cycle=now,mtf={tf:q.get('ohlc') for tf,q in suite.get('mtf',{}).items()
                if q.get('valid') and q.get('asof',now)<=now},delta=t.get('delta') if t.get('valid') and not t.get('disputed') else None,
                proxy=t.get('proxy'),spot=t.get('spot_delta'),count=t.get('trades'),coverage=t.get('coverage'))
    def inspect(self,st,k,d,at):
        super().inspect(st,k,d,at)
        if st['updated']<CUT:return
        c=self.cover[k];t=d['suite']['tape'];core=d.get('core',{})
        c['rows']+=1;c['valid']+=int(bool(t.get('valid') and not t.get('disputed')))
        c[core.get('fallback_reason') or core.get('basis','unknown')]+=1
        if t.get('valid') and t.get('proxy') and t.get('delta'):
            c['paired']+=1;c['opposed']+=int(t['proxy']*t['delta']<0)
    def classify(self,st,k,d,p,flags):
        super().classify(st,k,d,p,flags)
        if 'common' not in flags:return
        s=p['side'];t=d['suite']['tape']
        flags.add('long' if s>0 else 'short')
        if 'aligned' not in flags:flags.add('defensive')
        if s*(d['macro'].get('btc') or 0)>0:flags.add('btc')
        if s*(t.get('spot_delta') or 0)>0:flags.add('spot_agree')
        if not t.get('valid') or t.get('disputed') or s*(t.get('delta') or 0)>=0:flags.add('not_against')


def run(tip,count):
    root=Path('sample');root.mkdir(exist_ok=True)
    obs=Evidence()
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
            obs.c[p['system']].update(f)
    print('COVER6',json.dumps(obs.cover))
    print('FILL6',json.dumps(obs.fills))
    print('HEALTH6',json.dumps(obs.audit.exits()))
    print('EVENT6',json.dumps([dict(excluded),{k:len(v) for k,v in obs.events.items()},obs.post]))
    print('GAP6',json.dumps([[r[0],*[(x or {}).get('max') for x in r[1:4]],bool(r[4]),r[5]] for r in obs.latency]))
    base=min(r['t']//60*60 for r in rows if r['plans'])
    cuts=[base]+[base+int((end-base)*f/60)*60 for f in C.TEST_WINDOWS]+[end]
    books={};results={}
    for label,a,b in [('all',base,end),('new',CUT,end),*[(str(i),x,y) for i,(x,y) in enumerate(zip(cuts,cuts[1:]))]]:
        res=replay(rows,bars,rates,a,b,MODES+EXTRA)
        results[label]=res
        for name in SYSTEMS:
            v=res[name]
            print('SYS6',json.dumps([label,name,metrics(v['common']),metrics(v['independent']),v['common']['mae'],v['common']['mfe'],v['common']['daily'],
                [v[m]['trades'] for m in ('long','short','aligned','defensive')]]))
        if label not in ('all','new'):continue
        for n,mode in [('all','common'),('all','independent'),('Avenger Flow','independent'),('Orderflow','tape'),
               ('Orderflow','no_spot_conflict'),('all','not_against'),('all','btc'),('all','sequence'),('all','strict'),('all','aligned')]:
            trial=[dict(r,plans=[(p,{'common'}) for p,f in r['plans'] if (mode if n=='all' or p['system']==n else 'common') in f]) for r in rows]
            m=portfolio(trial,bars,rates,a,b)['native']
            books[label+'/'+n+'/'+mode]=m
            print('PORT6',json.dumps([label,n,mode,metrics(m)]))
    (root/'core6.json').write_text(json.dumps(dict(tip=tip,codes=codes,sources=sources,counts=obs.c,systems=results,books=books,
         cuts=cuts,latency=obs.latency,fills=obs.fills,cover=obs.cover,exits=obs.audit.exits()),allow_nan=False))

if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]))
