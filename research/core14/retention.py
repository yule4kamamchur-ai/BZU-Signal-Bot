"""One-way local ledger replay. No network or reconstructed prints."""
from collections import Counter, defaultdict
import json
import subprocess
import sys

from zenalgo_delta import Bar
import zenalgo_passive_codec as codec
import zenalgo_passive_oi as oi

FIRST = 'c69419b4bd7ec618fe03c2f3179cc3358dd436a7'
LAST = '64e71e597affa83d942afc1450bc3c734aa9ffb9'
REV = '3ba3992c30a78f50f454b471df32c8edd60d5a69'
NS = 'moon_passive_data_proof_v1'


def git(*args):
    return subprocess.check_output(['git',*args])


def snapshots(tip):
    history = git('rev-list','--reverse','--first-parent',FIRST+'^..'+tip).decode().split()
    if history[0]!=FIRST or history[-1]!=tip:
        raise ValueError('fetch the full pinned window and its parent')
    for sha in history:
        s=json.loads(git('show',sha+':zenalgo_state.json'))
        yield s['updated'],s['revision_sha'],{
            k:(value,s['measurements'][k],s['rows'][k]['quote'],
               int(s['rows'][k]['data_quality']['decision_timestamp']*1000))
            for k,value in s[NS].items()}


def recover(k,previous,observed,bars,h,q,cut,cap_only):
    """Shadow capacity estimate. Full, earlier witnesses only, never partial rows."""
    available={}
    for bar,row in zip(bars,h[-14:]):
        key=str(bar.t)
        old=previous.get(key,{})
        now=observed.get(key,{})
        if (old.get('status')=='CONFLICT' or now.get('status')=='CONFLICT'
                or row.get('disputed') or row.get('reason') in ('SOURCE_DISAGREEMENT','CONFLICT_ID')
                or ('prints' in old and 'prints' in now and old['prints']!=now['prints'])):
            available[key]={'status':'CONFLICT'}
            continue
        if 'prints' in now:
            receipt=now
        elif now.get('status')=='CAP' or (not cap_only and not now):
            receipt=old
        else:
            continue
        if oi._validate_receipt(receipt,k,bar,row,q['contract'],cut):
            available[key]=receipt
    encoded=codec.encode(available,oi.MAX_SYMBOL_BYTES)
    decoded=codec.decode(encoded,oi.MAX_SYMBOL_BYTES,oi.MAX_MINUTES)
    for key,rec in decoded.items():
        if 'prints' in rec and codec.wire(rec)!=codec.wire(available[key]):
            raise ValueError('lossy round trip')
    size=len(codec.wire(encoded))
    if size>oi.MAX_SYMBOL_BYTES:
        raise ValueError('capacity exceeded')
    return decoded,oi.observed_delta14(k,decoded,bars,h,q['contract'],cut),size


def compare(rows):
    counts=defaultdict(Counter)
    cache=defaultdict(dict)
    last=0
    for at,revision,pairs in rows:
        if revision!=REV or at<=last or len(pairs)!=7:
            raise ValueError('cohort changed')
        last=at
        for k,(entry,h,q,cut) in pairs.items():
            bars=[Bar(r['at']-60,*r['ohlcv']) for r in h[-14:]]
            observed=entry['oi']['minutes']
            stat=counts[k]
            stat['scans']+=1
            stat['cap_scans']+=any(m.get('status')=='CAP' for m in observed.values())
            stat['recorded']+=entry['latest']['oi']['observed_delta14']['status']=='EXACT_OBSERVED_DELTA14'
            for x in h[-2:]:
                m=observed.get(str(x['at']-60),{})
                source=x.get('stream') or x.get('via') or 'unknown'
                stat[source+('_raw' if 'prints' in m else '_missing')]+=1
            for mode in ('cap_only','prior_whole'):
                key=(k,mode)
                cache[key],result,size=recover(k,cache[key],observed,bars,h,q,cut,mode=='cap_only')
                stat[mode+'_peak_B']=max(stat[mode+'_peak_B'],size)
                stat[mode+'_observed']+=result['status']=='EXACT_OBSERVED_DELTA14'
                stat[mode+'_strict14']+=result.get('native_strict_minutes')==14
    return dict(last=last,by_symbol=counts,
                totals={key:sum(c[key] for c in counts.values()) for key in
                        sorted(set().union(*counts.values())) if not key.endswith('_peak_B')})


if __name__=='__main__':
    tip=sys.argv[1] if len(sys.argv)>1 else LAST
    print(json.dumps(dict(first=FIRST,tip=tip,**compare(snapshots(tip))),
                     sort_keys=True,indent=2,allow_nan=False))
