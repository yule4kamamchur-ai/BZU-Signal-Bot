"""Reprice saved scan quotes only. Rejected refreshed BBOs are not in older ledgers."""
import json
import sys
from zenalgo_config import LEVERAGE, RISK_MIN
from zenalgo_engine import size, grid


def capacity(d,free):
    q=d['quote']
    p={key:d[key] for key in ('sl','tp','side','risk_target')}
    trial=dict(p)
    if size(trial,q,free) is not None:return dict(result='OK')
    if trial.get('reject')!='SIZE':return dict(result=trial.get('reject'))
    uncapped=size(dict(p),q,float('inf'))
    if not uncapped:return dict(result='OTHER_SIZE')
    loss=uncapped['risk']/uncapped['contracts']
    cost=q['contract']*uncapped['entry']*(1/min(LEVERAGE,q['max_lev'])+q['fee'])
    available=grid(free/cost,q['step'])
    needed=max(q['min_qty'],grid(RISK_MIN/loss,q['step'],True))
    if available>=needed or needed>uncapped['contracts']:return dict(result='OTHER_SIZE')
    # Recheck through the actual sizing implementation bracketing the boundary.
    extra=cost*q['step']*.01
    if size(dict(p),q,needed*cost-extra) or not size(dict(p),q,needed*cost+extra):
        return dict(result='BOUNDARY')
    return dict(result='MARGIN_AT_SCAN',free=free,required=needed*cost,
                gap=needed*cost-free,contracts=available,minimum=needed,risk=available*loss)


def audit(tip):
    from research.detectors import git
    from research.study8 import PREV
    from collections import Counter
    from pathlib import Path
    from zenalgo_config import LEDGER
    counts=Counter();rows=[];symbols=Counter()
    for ref in git('rev-list','--reverse',PREV+'..'+tip).decode().split():
        s=json.loads(git('show',ref+':zenalgo_state.json'))
        if s.get('ledger')!=LEDGER or s.get('mode')!='PAPER':raise ValueError('ledger')
        for k,d in s['rows'].items():
            if d.get('reason')!='SIZE':continue
            # End-of-scan free margin can reflect other fills later in the same scan.
            # Exclude such scans from the attribution.
            result=(dict(result='OTHER_FILL') if any(p['entry_cycle']==s['updated'] for p in s['positions'].values())
                    else capacity(d,s['stats']['free']))
            counts[result['result']]+=1
            if result['result']=='MARGIN_AT_SCAN':symbols[k]+=1
            rows.append(dict(source=ref,symbol=k,system=d['system'],cycle=s['updated'],occupied=list(s['positions']),**result))
    print('CAP8',len(rows),counts,symbols)
    selected=[x for x in rows if x['result']=='MARGIN_AT_SCAN']
    if selected:
        import statistics
        print('GAP8',statistics.median(x['gap'] for x in selected),Counter(len(x['occupied']) for x in selected),
              Counter(x['system'] for x in selected))
    Path('capacity.json').write_text(json.dumps(rows,allow_nan=False))

if __name__=='__main__':audit(sys.argv[1])
