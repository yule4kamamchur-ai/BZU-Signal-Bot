#!/usr/bin/env python3
"""Read-only exact native data audit. Pass a directory of <commit>.json blobs."""
import collections
import hashlib
import json
import pathlib
import statistics
import sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from zenalgo_receipts import exact_minute

MANIFEST=pathlib.Path(__file__).with_name('market_manifest.txt')
REVISION='3eb89f2e0954e7eb163ae27aed4096df79e953e8'


def audit(directory):
    states=[]
    for line in MANIFEST.read_text().splitlines():
        sha,blob=line.split()
        raw=(directory/(sha+'.json')).read_bytes()
        if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:
            raise ValueError('blob mismatch '+sha)
        s=json.loads(raw)
        if s.get('revision_sha')!=REVISION or s.get('handoff'):raise ValueError('different revision')
        states.append((sha,s))
    states.sort(key=lambda pair:pair[1]['updated'])
    if any(b[1]['updated']-a[1]['updated']!=120 for a,b in zip(states,states[1:])):
        raise ValueError('nonconsecutive')
    counts=collections.Counter();reasons=collections.Counter();streams=collections.Counter()
    by_symbol=collections.defaultdict(collections.Counter);watch=collections.Counter()
    old={};pre=[];post=[];examples=[];seen=set();repeated=0;tag_available=0
    for sha,s in states:
        counts['cycles']+=1
        watch['http429']+=s['health'].get('http429',0)
        for key in ('reconnects','errors','duplicate','stale'):
            watch[key]+=s.get('watch',{}).get('stats',{}).get(key,0)
        for k,d in s['rows'].items():
            suite=d['suite'];t=suite['tape'];end=d['trigger_bar']+60;c=by_symbol[k]
            counts['rows']+=1;c['rows']+=1
            if (k,end) in seen:repeated+=1
            seen.add((k,end))
            exact=exact_minute(t,end) is not None
            for n,yes in [('strict_m1',t['valid']),('exact_m1',exact),('thin_exact_m1',not t['valid'] and exact),
                         ('strict14_oi',d['core']['basis']=='DEALS_14_OI'),('oi_valid',d['oi']['valid']),
                         ('spot_perp',suite['modules']['Bender']['metrics']['research_v2']['agreement'] is not None)]:
                if yes:counts[n]+=1;c[n]+=1
            reasons[str(d['core'].get('fallback_reason'))]+=1
            streams[str(t.get('via'))+'/'+str(t.get('stream'))]+=1
            if k in old and d['oi']['valid'] and d['oi'].get('bars'):
                a,b=old[k],d['quote'];start=end-d['oi']['bars']*60
                pre.append(a['asof']-start);post.append(b['asof']-end)
                tag=suite['modules']['Advanced Open Interest']['metrics']['research_v2']['tag_by_tape']
                if tag is not None:tag_available+=1
                if d['core']['basis']=='DEALS_14_OI':
                    examples.append(dict(sha=sha,symbol=k,nominal_start=start,nominal_end=end,
                        previous_ticker=a['asof'],current_ticker=b['asof'],previous_offset=pre[-1],current_offset=post[-1]))
            old[k]=d['quote']
    def describe(values):
        return dict(n=len(values),min=min(values),median=statistics.median(values),max=max(values))
    return dict(first_sha=states[0][0],last_sha=states[-1][0],first=states[0][1]['updated'],
                last=states[-1][1]['updated'],revision=REVISION,
                counts=dict(counts),fallback=dict(reasons),streams=dict(streams),
                symbols={k:dict(v) for k,v in by_symbol.items()},watch=dict(watch),
                same_minute_repeats=repeated,nominal_oi_start_offset_seconds=describe(pre),
                nominal_oi_end_offset_seconds=describe(post),strict14_examples=examples,
                aligned_tag_available=tag_available,raw_trade_ids='UNAVAILABLE_IN_STATE',
                exact_aligned_interval_live='UNKNOWN',new_exchange_get=0)

if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit(__doc__)
    print(json.dumps(audit(pathlib.Path(sys.argv[1])),indent=2,sort_keys=True,allow_nan=False))
