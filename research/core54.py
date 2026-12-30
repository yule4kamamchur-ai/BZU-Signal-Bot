"""Causal PAPER route experiments. No changes to live thresholds or orders."""
from collections import Counter,defaultdict
from pathlib import Path
import json,sys,math
import zenalgo_config as C
from research.flow_audit import frames,load,download,Bar,replay,SYSTEMS
from research.portfolio_core import portfolio
from zenalgo_events import after_timing
from zenalgo_core import sequence

MODES=('common','independent','aligned','tape','strict','no_spot_conflict','sequence','five')


def entry_atr(bars,close,tick):
    from zenalgo_engine import atr
    n=C.ATR_LENGTH+1
    if len(bars)<n:return
    end=close//300*300
    if any(x[0]!=end-300*(n-i) for i,x in enumerate(bars[-n:])):return
    return max(tick,atr([Bar(*x[:5],0) for x in bars[-n:]]))


def delayed(seq,window,close,missing):
    # Confirmed M5 events are consumed once. Preserve all current M1 conditions,
    # QQE and signed volume, even when MFI has already turned.
    if close%60 or window not in (1,2,3,5):return []
    results=[]
    for r in after_timing(seq,window,close,missing):
        if close-r['timing']>300:continue
        pending=[m for m in r['pending'] if m not in ('mars','rsi')]
        results.append(dict(timing=r['timing'],pending=pending,ready=not pending))
    return results


def flow(d,s):
    t=d['suite']['tape']
    if (t.get('at')!=d['trigger_bar']+60 or t.get('disputed') or
            d['data_quality']['quality']!='OK'):return set()
    f=set()
    if t.get('valid') and (t.get('delta') or 0)*s>0:f.add('tape')
    spot=t.get('spot_delta')
    if spot is None or spot*s>=0:f.add('no_spot_conflict')
    votes=d['suite']['modules']['Engine']['metrics'].get('research_v2',{}).get(str(s),{})
    if ('tape' in f and d.get('core',{}).get('basis')=='DEALS_14_OI'
            and d['oi']['valid'] and votes.get('tape_oi_vote') is True
            and votes.get('tape_delta_vote') is True):f.add('strict')
    return f


def five(a,p,d,at):
    if not sequence(a,p,d,at):return False
    s=p['side'];x=d['engine']['sides'][str(s)]
    return ('strict' in flow(d,s) and x['regime']['allowed'] and not x['veto']
        and d['core']['passed'][str(s)] and d['engine']['flow']['basis'] is not None
        and d['engine']['stable'] is not None
        and all(x['votes'][k] for k in ('volume','basis','stable')))


class Study:
    def __init__(self):
        self.times=set();self.atr={};self.c=defaultdict(Counter);self.events=defaultdict(set)
    def snapshot(self,st):pass
    def inspect(self,st,k,d,at):
        t=d.get('data_quality',{}).get('decision_timestamp')
        if not t or not d['quote']['asof']<=t or d['trigger_bar']+60>t:return
        self.times.add((k,st['updated']))
        bars=d['suite'].get('visual',{}).get('tail',{}).get('M5',[])
        scale=entry_atr(bars,d['trigger_bar']+60,d['quote']['tick'])
        if scale:self.atr[k,st['updated']]=scale
        for side,x in d['engine']['sides'].items():
            s=int(side);ev=x.get('evidence',{})
            if ev.get('break'):
                c=self.c['Breakout'];c['break']+=1
                c['release']+=int(bool(ev.get('release')))
                p=d['engine']['flow']
                c['low_volume']+=int(p['volume']<C.EXPANSION_VOLUME)
                c['basis_against']+=int(p['z'] is not None and s*p['z']<C.BASIS_Z)
                if scale and len(bars)>C.COMPRESSION:
                    prior=bars[-C.COMPRESSION-1:-1]
                    c['known']+=1
                    c['wide']+=int(max(b[2] for b in prior)-min(b[3] for b in prior)>C.COMPRESSION_WIDTH*scale)
                    c['slow']+=int(s*(bars[-1][4]-bars[-2][4])<C.RELEASE_ROC*scale)
            checks=x.get('checks',{}).get('Momentum Scalp')
            if not checks:continue
            for w in (1,2,3,5):
                seq=st.get('momentum_events',{}).get(k,{}).get(f'{s}/{w}',{})
                for r in delayed(seq,w,d['trigger_bar']+60,checks[0]['missing']):
                    key=(k,s,r['timing'])
                    self.events[f'{w}/timed'].add(key)
                    if 'reverse' not in r['pending']:
                        self.events[f'{w}/reacted'].add(key)
                        self.c[f'Momentum{w}'].update(r['pending'])
                    if set(r['pending'])<=set(('money','qqe')):
                        self.events[f'{w}/mfi_only'].add(key)
                    if r['ready']:self.events[f'{w}/ready'].add(key)
    def classify(self,st,k,d,p,flags):
        common='common' in flags
        flags.clear();flags.add('independent')
        if not common:return
        flags.add('common')
        if (k,st['updated']) not in self.times:return
        s=p['side'];x=d['engine']['sides'][str(s)]
        if x['regime']['mode']=='ALIGNED':flags.add('aligned')
        flags.update(flow(d,s))
        key=f"{p['system']}/{p['family']}/{s}"
        a=st.get('scenarios',{}).get(k,{}).get(key)
        pos=st['positions'].get(k,{})
        if pos.get('entry_cycle')==st['updated'] and pos.get('scenario',{} ) and pos['scenario'].get('setup_id','').startswith(k+'/'+key+'/'):
            a=pos['scenario']
        at=d['data_quality']['decision_timestamp']
        if a and sequence(a,p,d,at):
            flags.add('sequence')
            if p['system']=='Five Elements' and five(a,p,d,at):flags.add('five')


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
        elif (r['k'],r['cycle']) not in obs.atr:reason='missing_m5'
        elif abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*obs.atr[r['k'],r['cycle']]:reason='drift'
        elif r['t']>=end:reason='end'
        else:reason=None
        if reason:
            excluded[reason]+=1;r['plans']=[];continue
        for p,f in r['plans']:
            obs.c[p['system']].update(f)
    print('DETAIL',dict(excluded),json.dumps(obs.c),{k:len(v) for k,v in obs.events.items()},flush=True)
    full=replay(rows,bars,rates,start,end,MODES)
    for n in ('Orderflow','Five Elements','Avenger Flow','Trend Rider','Breakout Expansion','Momentum Scalp'):
        print('ROUTE',n,json.dumps({m:metrics(b) for m,b in full[n].items()}))
    books={}
    for n,mode in [('base','common'),('Avenger Flow','independent'),('Five Elements','sequence'),('Five Elements','five'),('Orderflow','no_spot_conflict'),('Orderflow','tape'),('Orderflow','strict'),('Trend Rider','aligned')]:
        trial=[dict(r,plans=[(p,{'common'}) for p,f in r['plans'] if (mode if p['system']==n else 'common') in f]) for r in rows]
        b=portfolio(trial,bars,rates,start,end)['native']
        books[n+'/'+mode]=b
        print('BOOK',n,mode,metrics(b))
    (root/'study.json').write_text(json.dumps(dict(tip=tip,codes=codes,sources=sources,counts=obs.c,systems=full,books=books),allow_nan=False))


if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]))
