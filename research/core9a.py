"""Read-only, one snapshot per call. python3 -m research.core9a < zenalgo_state.json"""
import json
import sys
from collections import Counter
from zenalgo_receipts import flow_quality
from zenalgo_evidence import window
from zenalgo_config import DELTA_LENGTH, SYMBOLS


def snapshot(s):
    now=s['updated']
    end=now//60*60
    h=s['health']
    w=s.get('watch',{}).get('stats',{})
    positions=s['positions']
    counts=Counter()
    symbols={}
    for k in SYMBOLS:
        d=s['rows'].get(k,{})
        suite=d.get('suite',{})
        t=suite.get('tape',{})
        q=flow_quality(t,end)
        hist=s.get('measurements',{}).get(k,[])
        agg=window(hist,end,DELTA_LENGTH)
        strict=q['strict'] and t.get('minutes',0)>=DELTA_LENGTH
        counts[q['level']]+=1
        counts['exact_m1']+=q['exact']
        counts['strict_m1']+=q['strict']
        counts['strict_chain']+=strict
        counts['aggregate14']+=agg['delta'] is not None
        counts['delta14_oi']+=d.get('core',{}).get('basis')=='DEALS_14_OI'
        symbols[k]=dict(q,aggregate_reason=agg['reason'],chain=strict,
                        regime=d.get('market_state'),status=d.get('status'),reason_at_scan=d.get('reason'))
    fills=[p for p in list(positions.values())+s['closed'] if p.get('entry_cycle')==now]
    latency=[p['signal'].get('execution_review',{}).get('decision_to_fill_ms') for p in fills]
    times={k:w.get(k) for k in ('startDelayMs','planGapMs','planAgeMs','liveBookAgeMs',
        'unbufferedGapMs','unbufferedHandoffMs','fullGapMs','maxReplayDelay','pendingHour')}
    times.update(scan_s=h.get('scan_seconds'),cycle_s=h.get('cycle_seconds'),
        funding_ms=h.get('funding_ms'),job_changed=h.get('job_changed'),decision_to_fill_ms=latency or None)
    return dict(at=now,revision=s.get('revision_sha'),mode=s['mode'],observer_parent=s.get('watch',{}).get('parent'),
        times=times,coverage=counts,symbols=symbols,slots=len(positions),
        risk=sum(p['risk'] for p in positions.values()),by_side=s.get('execution_audit',{}).get('by_side'),
        outcomes=[r for r in s.get('execution_audit',{}).get('recent',[]) if r['at']==now])


if __name__=='__main__':
    print(json.dumps(snapshot(json.load(sys.stdin)),allow_nan=False,indent=2))
