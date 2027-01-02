"""Offline chronological replay of unmodified #65 receipts. Never feeds PAPER."""
from collections import Counter,defaultdict
import json
import math
import subprocess

from zenalgo_m1_origin import add,unpack,wire,KEY

FIRST='1ad7d0148911ffd67512f6ebae0d64a1d126e0e2'
LAST='90c3e7a069f5aafbdff35f26d29b6c47eaf62a31'
MAIN='3ba3992c30a78f50f454b471df32c8edd60d5a69'
NS='moon_passive_data_proof_v1'


def snapshots():
    def git(*args):
        return subprocess.check_output(['git',*args])
    for sha in git('rev-list','--reverse','--first-parent',FIRST+'..'+LAST).decode().split():
        s=json.loads(git('show',sha+':zenalgo_state.json'))
        if s['revision_sha']!=MAIN or len(s['rows'])!=7:
            raise ValueError('different cohort')
        yield [(k,s['measurements'][k],s[NS][k],d['trigger_bar'],
                int(d['data_quality']['decision_timestamp']*1000),
                d['suite']['modules']['Five Elements']['metrics']['z']['delta'],d['quote']['contract'])
               for k,d in s['rows'].items()]


def quadrant(q):
    a,b=q['start'],q['end']
    if not (a['exchange_ms']<b['exchange_ms']<=b['received_ms']<=q['known_ms']
            and a['exchange_ms']<=a['received_ms']<b['received_ms']):
        raise ValueError('quote clocks')
    price,oi=[100*(b[x]-a[x])/a[x] for x in ('price','oi')]
    if not all(math.isclose(x,y,abs_tol=1e-10) for x,y in
               ((price,q['price_pct']),(oi,q['oi_pct']))):
        raise ValueError('percentage mismatch')
    if price==0 or oi==0:
        return 'NEUTRAL'
    if oi<0:
        return 'SHORT_CLOSE' if price>0 else 'LONG_CLOSE'
    return 'LONG_ENTER' if price>0 else 'SHORT_ENTER'


def audit(stream):
    counts=defaultdict(Counter)
    prior={}
    peak=pair=cycles=0
    for scan in stream:
        cycles+=1
        current={}
        for k,h,v,trigger,cut,z,contract in scan:
            if h[-1]['at']!=trigger+60 or v['latest']['five']['decision_ms']!=cut or KEY in v:
                raise ValueError('different baseline or clock')
            before=wire(v)
            add(k,v,prior.get(k,{}),h,contract,z,cut,36864)
            if wire({f:x for f,x in v.items() if f!=KEY})!=before:
                raise ValueError('modified evidence')
            current[k]=v
            pair=max(pair,len(wire(v)))
            p=v.get(KEY,{})
            stat=counts[k]
            stat['scans']+=1
            stat['numeric_delta_z']+=z is not None
            stat[p.get('reason',p.get('status','NO_SPACE'))]+=1
            if p.get('status')=='OBSERVED_M1_Z':
                if z is None or not math.isclose(p['z'],z,abs_tol=1e-9,rel_tol=1e-10):
                    raise ValueError('incorrect score')
                end,stamp,items=unpack(k,p)
                if stamp!=cut or end!=trigger+60:
                    raise ValueError('incorrect clock')
                baseline=[x for x in h[:-1] if x.get('delta') is not None][-30:]
                used=[items[str(r['at'])] for r in baseline+[h[-1]]]
                if len(baseline)<24 or any(x=='CONFLICT' or x[-1]=='CONFLICT' for x in used):
                    raise ValueError('unproven baseline')
                stat['with_revision']+=any(x[-1] for x in used)
                stat['with_intervening']+=any(x[3]-x[4][1][0]*1000>=60000 for x in used)
            q=v['latest']['oi']
            raw=q['observed_delta14']
            if raw['status']=='EXACT_OBSERVED_DELTA14':
                stat['observed_14']+=1
                stat['also_strict_14']+=raw['native_strict_minutes']==14
            if q['status']=='EXACT_OBSERVED_INTERVAL':
                if quadrant(q)!=q['tag'] or q['known_ms']>cut:
                    raise ValueError('OI quadrant')
                stat[q['tag']]+=1
        prior=json.loads(wire(current))
        peak=max(peak,len(wire({NS:current})))
        if len(current)!=7 or pair>36864 or peak>262144:
            raise ValueError('size or coverage')
    return dict(first_exclusive=FIRST,last=LAST,revision=MAIN,cycles=cycles,peak_bytes=peak,
                peak_symbol_bytes=pair,totals=sum(counts.values(),Counter()),by_symbol=counts)


if __name__=='__main__':
    print(json.dumps(audit(snapshots()),sort_keys=True,indent=2))
