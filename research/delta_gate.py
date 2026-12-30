"""Read-only attribution of the Delta vote. Read saved PAPER snapshots as JSON lines."""
import json
import sys
from collections import Counter
import zenalgo_config as C


def extract(s):
    for k,r in s['rows'].items():
        sides=r['engine']['sides']
        yield k,dict(w=r['suite']['windows']['14'],m=r['suite']['windows']['1'],
            t=r['trigger_bar']+60,q=r['data_quality']['quality'],b=r['core']['basis'],
            v=[[sides[x]['score'],sides[x]['votes']['delta']] for x in ('1','-1')],
            reason=r.get('reason'),plans=[p['side'] for p in r['suite']['candidates']
                if not p.get('reject') and p.get('risk_usdt') is not None])


def gate(long,short):
    if long>=C.READY_SCORE and long-short>=C.DIRECTION_GAP:return 1
    if short>=C.READY_SCORE and short-long>=C.DIRECTION_GAP:return -1
    return 0


def compare(r):
    w,m=r['w'],r['m']
    if r['q']!='OK' or r['t']!=w['end'] or r['t']!=m['end']:return
    if w['reason'] or w['minutes']!=14 or m['minutes']!=1 or m['reason'] not in (None,'LOW_COUNT'):return
    last=m['buy']-m['sell']
    if abs(last)<=m['unmatched']+1e-10*max(1,m['buy']+m['sell']):return
    # Hold OI and every other native vote fixed. Only the last M1 and
    # cumulative Delta must agree with a side for it to earn the 18 points.
    original=[score for score,_ in r['v']]
    revised=[score+C.WEIGHTS['delta']*((last*s>0 and w['delta']*s>0)-vote)
             for s,(score,vote) in zip((1,-1),r['v'])]
    return gate(*original),gate(*revised)


def audit(samples):
    seen=set()
    counts=Counter()
    for sample in sorted(samples,key=lambda x:x['at']):
        for k,r in sample['rows'].items():
            key=k,r['t']
            if key in seen:continue
            seen.add(key)
            counts['total']+=1
            if r['t']>sample['at']:continue
            pair=compare(r)
            if pair is None:continue
            before,after=pair
            counts['paired']+=1
            counts['thin' if r['w']['thin'] else 'dense']+=1
            if before==after:continue
            counts['changed']+=1
            counts['lost' if not after else 'gained' if not before else 'reversed']+=1
            if after and after in r['plans']:counts['new_side_has_plan']+=1
            if before and before in r['plans']:counts['old_side_has_plan']+=1
            if r.get('reason')=='READINESS':counts['changed_readiness']+=1
    return dict(counts)


if __name__=='__main__':
    print(json.dumps(audit([dict(at=s['updated'],rows=dict(extract(s)))
        for s in map(json.loads,sys.stdin)]),sort_keys=True))
