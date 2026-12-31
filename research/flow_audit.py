"""Matched counterfactuals on frozen MEXC snapshots. Never modify the runtime."""
import json,math,sys
from pathlib import Path
from collections import Counter,defaultdict
from research.detectors import git
from research.download import load
from research.funding import download
from research.replay import Book,BarInputs
from zenalgo_delta import Bar
from zenalgo_engine import size
from zenalgo_evidence import causes,window
from zenalgo_suite import SYSTEMS
import zenalgo_config as C

MODES=('common','independent','m1','w2','w3','w5','oi2')
def frames(ref,count,observer=None):
    out=[];quality=defaultdict(Counter);seen=set();audit=[];codes=Counter()
    for rev in git('rev-list','--reverse',f'--max-count={count}',ref).decode().split():
        st=json.loads(git('show',rev+':zenalgo_state.json'))
        if st.get('ledger')!=C.LEDGER or st.get('mode')!='PAPER':continue
        if observer:observer.snapshot(st)
        now=st['updated'];codes[st.get('revision_sha') or 'unknown']+=1
        for k,d in st['rows'].items():
            suite=d.get('suite',{});v=suite.get('tape');eng=d.get('engine');q=d.get('quote')
            if not v or not eng or not q or 'trigger_bar' not in d:continue
            bar=d['trigger_bar'];end=bar+60
            if (k,bar) in seen:continue
            decision=d.get('data_quality',{}).get('decision_timestamp',now)
            at=math.ceil(decision)
            if not (end==v['at'] and end<=now<end+60 and end<=q['asof']<=at and at-q['asof']<=C.MAX_QUOTE_AGE
                    and v.get('quote_time')==now and v.get('oi')==q['oi'] and d['oi'].get('valid')
                    and d.get('data_quality',{}).get('quality','OK')=='OK'):continue
            if not now<=decision or not q['asof']<=q.get('received',q['asof'])<=decision:continue
            if v.get('known_ms',0)>decision*1000:continue
            seen.add((k,bar))
            history=st.get('measurements',{}).get(k,[])
            # Legacy rows are used only from that exact frozen snapshot.
            cutoff=int(decision*1000) if any('known_ms' in r for r in history) else None
            windows={n:window(history,end,n,cutoff_ms=cutoff) for n in (1,2,3,5)}
            for n,w in windows.items():quality[n][w['reason'] or ('THIN_WINDOW' if w['thin'] else 'COMPLETE')]+=1
            if observer:observer.inspect(st,k,d,at)
            plans=[]
            for p in suite.get('candidates',[]):
                s=p['side'];x=eng['sides'][str(s)]
                if not x['regime']['allowed'] or x['veto']:continue
                plan=dict(p,risk_target=x['regime']['risk'])
                if not size(plan,q,C.START):continue
                common=x['score']>=C.READY_SCORE and x['score']-eng['sides'][str(-s)]['score']>=C.DIRECTION_GAP
                flags={'independent'}
                if common:
                    flags.add('common')
                    for n,w in windows.items():
                        if w['direction']==s:flags.add('m1' if n==1 else 'w'+str(n))
                    if 'w2' in flags and d['oi'].get('bars')==2 and s*(d['oi'].get('price_pct') or 0)>C.PRICE_FLAT and abs(d['oi'].get('oi_pct') or 0)>C.OI_FLAT:
                        flags.add('oi2')
                if observer:observer.classify(st,k,d,plan,flags)
                plans.append((plan,flags))
                if st.get('funnel_v3',{}).get('verified_since') and common:
                    key=f"{p['system']}/{p['family']}/{s}"
                    a=st['scenarios'].get(k,{}).get(key)
                    pos=st['positions'].get(k,{})
                    if pos.get('entry_cycle')==now and pos.get('side')==s and pos['signal'].get('system')==p['system'] and pos['signal'].get('family')==p['family']:
                        a=pos.get('scenario')
                    reasons=causes(a,s,v,suite['modules']['Engine']['metrics']['research_v2'])
                    audit.append((k,p['system'],now,reasons))
            out.append(dict(k=k,t=at,cycle=now,score=max(eng['long'],eng['short']),bar=bar,q=q,anchor=d['vwap']['anchors']['D'],atr=d['atr'],plans=plans,
                        comparable=all(w['reason'] not in ('NOT_YET_KNOWN','UNKNOWN_AVAILABILITY','GAP','DUPLICATE','CONFLICT_ID','SOURCE_DISAGREEMENT','INVALID','COVERAGE') for w in windows.values()),
                        volume=v.get('volume'),close=v.get('ohlcv',[None]*4)[3]))
    return sorted(out,key=lambda r:r['t']),quality,audit,codes


def replay(rows,bars,rates,start,end,modes=MODES):
    books={(n,v):Book() for n in SYSTEMS for v in modes}
    used={};prev=BarInputs();cursor=start
    def step(through):
        nonlocal cursor
        while cursor+60<=through:
            for b in books.values():
                for k,p in list(b.open.items()):
                    if p['opened']>cursor:continue
                    old=prev.at(k,cursor)
                    trail=old['anchor']-p['side']*C.ATR_BUFFER*old['atr']
                    b.advance(k,bars[k][cursor],old['q'],rates[k].get(cursor,0),trail,60)
                b.mark()
            cursor+=60
    for r in rows:
        if not start<=r['t']<end:continue
        step(r['t']);k=r['k'];prev.add(r['t'],k,r)
        for p,flags in r['plans']:
            ident=r['bar'] if p['zone']['name']!='M5' else (r['bar']+60)//300*300-300
            for v in flags:
                key=p['system'],v,k
                if used.get(key)==ident:continue
                if books[key[:2]].enter(k,r['t'],p,r['q']):used[key]=ident
    step(end)
    result=defaultdict(dict)
    for (n,v),book in books.items():
        stats=book.stats()
        stats['daily']=stats['executed']*86400/(end-start)
        stats['average_net_rr']=sum(p['net_rr'] for p in book.closed)/len(book.closed) if book.closed else None
        stats['ids']=[(p['symbol'],p['opened'],p['side'],p['closed'],round(p['net'],6)) for p in book.closed]
        result[n][v]=stats
    return result


def main(ref,count,root):
    root.mkdir(exist_ok=True)
    rows,quality,audit,codes=frames(ref,count)
    start=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    print('FLOW',len(rows),start,end,json.dumps(quality),flush=True)
    print('BLOCKS',json.dumps(audit),flush=True)
    download(root,start)
    bars={};rates={};source={}
    for k in C.SYMBOLS:
        raw,info=load(root,k,start-120,end,60)
        if info['missing'] or info['duplicates']:raise ValueError(k)
        bars[k]={b[0]:Bar(*b) for b in raw};source[k]=info
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>start:raise ValueError(k+' funding')
    rejected=0
    for r in rows:
        b=bars[r['k']][r['bar']]
        if (not r['volume'] or not math.isclose(r['volume'],b.v*r['q']['contract'],rel_tol=1e-7)
             or (r['close'] and r['close']!=b.c) or abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*r['atr']):
            r['plans']=[];rejected+=1
    # Estimate missing-data selection explicitly. Keep marks/exits on all rows.
    full=replay(rows,bars,rates,start,end)
    for r in rows:
        if not r['comparable']:r['plans']=[]
    result=replay(rows,bars,rates,start,end)
    print('MATCHED',sum(r['comparable'] for r in rows),len(rows))
    for n,models in result.items():
        x=models['common']
        print('EXIT',n,x['exits'],round(x['costs'],4),round(x['gross'],4),x['ids'])
    cut=[start]+[start+int((end-start)*f/60)*60 for f in C.TEST_WINDOWS]+[end]
    parts=[replay(rows,bars,rates,a,b) for a,b in zip(cut,cut[1:])]
    for n,items in result.items():
        for v,x in items.items():
            x['splits']=[(w[n][v]['trades'],round(w[n][v]['net'],4)) for w in parts]
            x['eligible_sample']=all(k[0]>=minimum for k,minimum in zip(x['splits'],C.MIN_CALIBRATION_CLOSES))
        print('SPLIT',n,items['common']['splits'])
        print('COMPARE',n,json.dumps([[v,x['executed'],x['trades'],round(x['net'],4)] for v,x in items.items()]))
    print('EXCLUDED',rejected,'CODES',codes)
    print('BASE',json.dumps({n:[x['common'][f] for f in ('wr','pf','expectancy','mdd','average_net_rr','daily')] for n,x in result.items()}))
    report=dict(ref=ref,commits=codes,rows=len(rows),quality=quality,excluded=rejected,sources=source,cut=cut,
                conditions=audit,all_rows=full,systems=result,approved=[],funding=json.loads((root/'funding.json').read_text()))
    (root/'flow.json').write_text(json.dumps(report,allow_nan=False,indent=2))
if __name__=='__main__':main(sys.argv[1],int(sys.argv[2]),Path(sys.argv[3]))
