"""Read-only paired study on frozen PAPER decisions, post-decision M1 only."""
from collections import Counter, defaultdict
from pathlib import Path
from math import ceil
import json, gzip, sys
from research.synchronized import collect
from research.detectors import git
from research.paired import run
from research.funding import download
from research.regime_v3 import compare
from research.download import load
from zenalgo_engine import grid


def audit(rows,root):
    grouped=defaultdict(list)
    for r in rows:grouped[r['commit']].append(r)
    reasons=defaultdict(Counter)
    flow=Counter()
    reviews=defaultdict(dict)
    seen=set()
    end=rows[-1]['t']//60*60
    bars={k:{x[0]:x for x in load(root,k,rows[0]['t']//60*60-86400,end,60)[0]}
          for k in set(r['k'] for r in rows)}
    for rev,group in grouped.items():
        state=json.loads(git('show',rev+':zenalgo_state.json'))
        t=state['updated']
        for k,p in state['positions'].items():
            if p.get('health') in ('INVALIDATED','AT_RISK','WEAKENING'):
                reviews[k,p['opened']].setdefault(p['health'],(t,p['unrealized']))
        for r in group:
            k=r['k'];d=state['rows'][k];v=r['tape']
            flow['valid' if v['valid'] else 'missing']+=1
            if v['valid']:
                flow['opposite']+=int(v['delta']*v['proxy']<0)
            for p in r['candidates']:
                key=f"{p['system']}/{p['family']}/{p['side']}"
                a=state.get('scenarios',{}).get(k,{}).get(key) or state['positions'].get(k,{}).get('scenario') or {}
                p['remembered']=bool(a.get('sequence_confirmed') and a.get('strategy_id')==p['system']
                    and a.get('direction')==p['side'] and a.get('signal_family')==p['family']
                    and a.get('flow_source')=='DEALS' and a.get('zone',{}).get('name')==p['zone']['name'])
        for e in state['execution_audit']['recent']:
            if e['at']!=t or not e['reason']:continue
            k=e['symbol'];s=e['side'];key=(k,s,e['system'],e['family'],e['trigger'])
            if key in seen:continue
            seen.add(key)
            a=reasons[e['reason']];a['total']+=1
            d=state['rows'][k]
            p=next((c for c in d['suite']['candidates'] if (c['system'],c['family'],c['side'])==(e['system'],e['family'],s)),None)
            if not p:
                a['no_plan']+=1;continue
            tick=d['quote']['tick']
            sl,tp=[grid(p[j],tick,s<0) for j in ('sl','tp')]
            start=ceil(max(t,d['quote']['asof'],d['data_quality']['decision_timestamp'])/60)*60
            outcome='unresolved'
            for at in range(start,end,60):
                _,_,hi,lo,*_=bars[k][at]
                stop=lo<=sl if s>0 else hi>=sl
                target=hi>=tp if s>0 else lo<=tp
                if stop or target:
                    outcome='both' if stop and target else 'sl' if stop else 'tp'
                    break
            a[outcome]+=1
    delta=defaultdict(list)
    for p in state['closed']:
        for stage,(at,value) in reviews.get((p['symbol'],p['opened']),{}).items():
            if at<p['closed']:delta[stage].append(round(value-p['net'],5))
    return dict(flow=flow,blocks=reasons,first_mark_minus_close=delta)


def main(ref,root):
    root.mkdir(exist_ok=True)
    archive=root/'sync.gz'
    collect(ref,archive,142)
    data=json.loads(gzip.decompress(archive.read_bytes()))
    download(root,data['rows'][0]['t'])
    result=audit(data['rows'],root)
    archive.write_bytes(gzip.compress(json.dumps(data).encode()))
    print('AUDIT',json.dumps(result),flush=True)
    result['regime']=compare(root)
    print('REGIME',result['regime']['events'],[(n,r['trades'],r['net']) for n,r in result['regime']['models'].items()],flush=True)
    result['paired']=r=run(root)
    print('QUALITY',r['total'],r['accepted'],r['excluded'])
    for name,variants in r['systems'].items():
        print('BOOK',name,[(k,v['trades'],round(v['net'],4)) for k,v in variants.items()
                            if k in ('common','independent','verified','memory')])
    (root/'final.json').write_text(json.dumps(result,allow_nan=False,indent=2))

if __name__=='__main__':main(sys.argv[1],Path(sys.argv[2]))
