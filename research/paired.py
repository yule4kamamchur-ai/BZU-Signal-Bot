"""Per-system PAPER ablations. The discovery interval cannot authorize a live rule."""
import json,gzip,math,sys
from collections import Counter
from pathlib import Path
from research.replay import Book,BarInputs
from research.causal_time import timing,finite
from research.download import load
from zenalgo_suite import SYSTEMS
from zenalgo_frames import roll
from zenalgo_delta import Bar
from zenalgo_engine import atr
from zenalgo_systems import geometry
import zenalgo_config as C

# Hypotheses identified in this discovery interval. Retest on later data only.
RELAX={'Momentum Scalp':{'cross','extreme'},'Market Regime':{'trend','vein'}}
SUPPORT={f'support_{x:g}':x for x in C.RESEARCH_SUPPORT}
VARIANTS=('common','verified','memory','independent','independent_flow','soft','conditional','strict','no_gap','no_score',*SUPPORT)

def eligible(r,b):
    t=r['t'];q=r['q'];v=r['tape'];end=b.t+60
    if r['bar']!=b.t or v['at']!=end:return 'bar'
    at,basis=timing(r,tape=v)
    if at is None:return basis.lower()
    if t!=at:return 'decision_time'
    if r.get('quality') not in (None,'OK'):return 'data_quality'
    if not end<=r['cycle']<end+60 or not end<=r['decision']<end+60:return 'bar'
    if not end<=q['asof']<end+60:return 'quote'
    if not (q['ask']>=q['bid']>0 and r['oi']['valid'] and q['oi']==v.get('oi')==r['oi']['oi']
            and q['oi']>0 and v.get('quote_time')==r['cycle']):return 'oi'
    if not v.get('valid') or v.get('trades',0)<C.TAPE_MIN_TRADES:return 'trades'
    if not math.isclose(v['volume'],b.v*q['contract'],rel_tol=1e-7) or not v['volume']:return 'volume'
    if not C.TAPE_COVERAGE<=(v['buy']+v['sell'])/v['volume']<=1/C.TAPE_COVERAGE:return 'coverage'
    if not math.isclose(v['buy']-v['sell'],v['delta'],abs_tol=1e-9):return 'delta'
    return None

def permits(r,s,mode):
    x=r['sides'][str(s)];y=r['sides'][str(-s)]
    if x['veto'] or not x['regime']['allowed']:return False
    if mode=='independent_flow':return s*r['tape']['delta']>0
    if mode=='soft' and s*r['tape']['delta']>0:return True
    if mode=='conditional' and x['regime']['mode']=='ALIGNED':return True
    if mode in ('independent','exploratory') or mode in SUPPORT:return True
    score,gap=(65,12) if mode=='strict' else (C.READY_SCORE,C.DIRECTION_GAP)
    # no_gap still requires winning direction, including the original long tie-break.
    return (mode=='no_score' or x['score']>=score) and (
        (x['score'],s)>(y['score'],-s) if mode=='no_gap' else x['score']-y['score']>=gap)

def diagnose(r,counts):
    for s,x in r['sides'].items():
        for name,branches in x['trace'].items():
            best=min(branches,key=lambda item:len(item['missing']))
            miss=best['missing'];a=counts[name]
            a['checks']+=1;a['passed']+=int(not miss)
            if name in RELAX:
                a['distance'][len(miss)]+=1
                a['missing'].update(miss)
                if len(miss)==1:a['sole'].update(miss)
                if len(miss)==2:a['pairs']['+'.join(miss)]+=1

def proposals(r,m,h):
    # Reconstruct geometry only for exploratory alternatives, using closed prefixes.
    plans=[(p,False) for p in r['candidates']]
    if not plans and not any(set(x['trace'][n][0]['missing'])<=keys
          for x in r['sides'].values() for n,keys in RELAX.items()):return []
    k=r['k'];t=r['bar']+60;px=r['q']['price']
    seq=[m[i] for i in range(t-C.MINUTE_HISTORY*60,t,60)]
    f=dict(m1=seq,m5=roll(seq,300),m15=roll(seq,900),h1=[b for b in h if b.t+3600<=t])
    f['atr']=max(atr(f['m5']),r['q']['tick'])
    if abs(px-seq[-1].c)>C.MAX_SIGNAL_DRIFT*f['atr']:return []
    for sign,x in r['sides'].items():
        s=int(sign)
        for n,keys in RELAX.items():
            item=x['trace'][n][0]
            if not item['missing'] or not set(item['missing'])<=keys:continue
            z=x['reversal' if n=='Momentum Scalp' else 'value']
            if not z or s*(px-z['lo' if s>0 else 'hi'])<0:continue
            g=geometry(dict(price=px),f,z,s,n)
            if g:plans.append((dict(g,side=s,zone=z,system=n,family=item['family'],trigger_bar=r['bar']),True))
    return plans

def simulate(rows,bars,rates,start,end):
    books={(n,v):Book() for n in SYSTEMS for v in VARIANTS+(('exploratory',) if n in RELAX else ())}
    prev=BarInputs();used={};cursor=start
    def step(through):
        nonlocal cursor
        while cursor+60<=through:
            for book in books.values():
                for k,p in list(book.open.items()):
                    if cursor<p['opened']:continue
                    old=prev.at(k,cursor)
                    trail=old['anchor']-p['side']*old['atr']*C.ATR_BUFFER
                    book.advance(k,bars[k][cursor],old['q'],rates[k].get(cursor,0),trail,60)
                book.mark()
            cursor+=60
    for r in sorted(rows,key=lambda r:r['t']):
        if not start<=r['t']<end:continue
        at,_=timing(r)
        if at!=r['t'] or not finite(r.get('bar')) or r['bar']+60>r['decision']:continue
        k=r['k'];q=r['q'];step(at);prev.add(at,k,r)
        candidate_at,_=timing(r,tape=r.get('tape',{}))
        if candidate_at!=at or r.get('quality') not in (None,'OK'):continue
        for plan,extra in r['plans']:
            n=plan['system'];side=plan['side']
            p=dict(plan,risk_target=r['sides'][str(side)]['regime']['risk'])
            setup=r['bar'] if p['zone']['name']!='M5' else (r['bar']+60)//300*300-300
            for (name,v),book in books.items():
                if name!=n or extra and v!='exploratory':continue
                if v in SUPPORT and (p.get('support') is None or p['support']<SUPPORT[v]):
                    book.block('SUPPORT');continue
                if v in ('verified','memory') and side*r['tape']['delta']<=0:continue
                if v=='memory' and not p.get('remembered'):continue
                if not permits(r,side,v):book.block('FILTER');continue
                if used.get((n,v,k))==setup:book.block('USED');continue
                if book.enter(k,at,p,q):used[n,v,k]=setup
    step(end)
    result={n:{} for n in SYSTEMS}
    for (n,v),b in books.items():
        s=b.stats()
        result[n][v]={key:s[key] for key in ('executed','open','trades','net','wr','pf','mdd','costs','rejected','mae','mfe','expectancy','average_win','average_loss')}
    return result

def run(root):
    data=json.loads(gzip.decompress((root/'sync.gz').read_bytes()))
    rows=sorted(data['rows'],key=lambda r:r['t']);start=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    counts={n:dict(checks=0,passed=0,distance=Counter(),missing=Counter(),sole=Counter(),pairs=Counter()) for n in SYSTEMS}
    bars={};h={};rates={};sources={}
    for k in C.SYMBOLS:
        raw,q=load(root,k,start-86400,end,60)
        last=end//3600*3600
        hours,qh=load(root,k,last-3600*1600,last,3600)
        if any(rec['missing'] or rec['duplicates'] for rec in (q,qh)):raise ValueError(k)
        sources[k]=[q,qh]
        bars[k]={b[0]:Bar(*b) for b in raw};h[k]=[Bar(*b) for b in hours]
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>start:raise ValueError(k+' funding')
    used=set();bad=Counter();valid=Counter();availability=Counter()
    for r in rows:
        k=r['k'];key=k,r['bar'];r['plans']=[]
        reason='duplicate' if key in used else eligible(r,bars[k][r['bar']])
        if reason:bad[reason]+=1;continue
        used.add(key);valid[k]+=1;availability[timing(r,tape=r['tape'])[1]]+=1;diagnose(r,counts)
        # Recompute the original signal drift from the same closed M5 prefix.
        m=bars[k];t=r['bar']+60
        five=roll([m[i] for i in range(t-6000,t,60)],300)
        radius=C.MAX_SIGNAL_DRIFT*max(atr(five),r['q']['tick'])
        if abs(r['q']['price']-m[r['bar']].c)>radius:
            bad['signal_drift']+=1;continue
        r['plans']=proposals(r,m,h[k])
    cut=[start]+[start+int((end-start)*f/60)*60 for f in C.TEST_WINDOWS]+[end]
    results=simulate(rows,bars,rates,start,end)
    windows=[simulate(rows,bars,rates,a,b) for a,b in zip(cut,cut[1:])]
    for n,variants in results.items():
        for v,stats in variants.items():
            stats['window_closes']=[w[n][v]['trades'] for w in windows]
            stats['window_net']=[w[n][v]['net'] for w in windows]
            stats['sample_ok']=all(x>=y for x,y in zip(stats['window_closes'],C.MIN_CALIBRATION_CLOSES))
    selections={}
    for n in SYSTEMS:
        train=windows[0][n]
        pool=[v for v in train if v!='exploratory' and train[v]['trades']>=C.MIN_CALIBRATION_CLOSES[0]]
        # Never select by validation or final performance.
        best=max(pool,key=lambda v:train[v]['net']-train[v]['mdd'],default=None)
        selections[n]=dict(train_choice=best,status='LOW_SAMPLE' if not best or
            not results[n][best]['sample_ok'] else 'NEEDS_FRESH_VALIDATION')
    return dict(selections=selections,ref=data['ref'],commits=data['commits'],start=start,end=end,cut=cut,total=len(rows),
        accepted=len(used),by_symbol=valid,excluded=bad,availability=availability,sources=sources,detectors=counts,systems=results,
        discovery_only=True,approved=[],funding=json.loads((root/'funding.json').read_text()))

if __name__=='__main__':
    res=run(Path(sys.argv[1]))
    Path('docs/modernization/PAIRED.json').write_text(json.dumps(res,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(res['accepted'],res['excluded'])
    for n,v in res['systems'].items():
        print(n,res['detectors'][n]['passed'],[(k,x['executed'],x['trades'],round(x['net'],4)) for k,x in v.items() if k in ('common','independent','exploratory')])
