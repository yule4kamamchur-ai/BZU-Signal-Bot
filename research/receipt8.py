"""Inspect decision-time coverage and replay actual entry radii, never place orders."""
from collections import Counter
import json,sys
from pathlib import Path
from research.detectors import git
from research.core54 import entry_atr
from research.study8 import PREV
from zenalgo_config import NEAR_ATR,LEDGER
from zenalgo_systems import in_zone_range


def audit(tip):
    revs=git('rev-list','--reverse',PREV+'..'+tip).decode().split()
    prior={};records=[];fills=[];chains=Counter();stream=Counter();issues=Counter()
    for ref in revs:
        s=json.loads(git('show',ref+':zenalgo_state.json'))
        assert s['mode']=='PAPER' and s['ledger']==LEDGER
        w=s['watch'];stats=w['stats']
        for name in ('errors','workerErrors','http429','reconnects','restErrors','hotQuotes'):
            stream[name]+=stats.get(name,0)
        for ident,r in stats.get('priceChecks',{}).items():
            d=prior[w['parent'],ident]
            records.append(dict(d,n=r['count'],why=r['reasons'],max_gap=r['maxGap'],
                first_after_decision=round(r['first']-d['decision']*1000),end=r['last'],
                survey=stats.get('planSurvey',{}).get(ident),source=ref))
        for k,d in s['rows'].items():
            at=d['trigger_bar']+60
            tail={r['at']:r for r in s['measurements'][k] if at-840<r['at']<=at}
            missing=Counter()
            for t in range(at-780,at+1,60):
                x=tail.get(t,{})
                if not x:missing['GAP']+=1
                elif not x.get('valid') or x.get('disputed'):missing[x.get('reason') or 'dispute']+=1
            issues.update(missing)
            chains[','.join(sorted(missing)) or 'ok']+=1
            if d['core']['basis']=='DEALS_14_OI':assert not missing
            for a in s['scenarios'].get(k,{}).values():
                if a.get('watch_ready'):
                    prior[s['updated'],a['setup_id']]=dict(k=k,system=a['strategy_id'],direction=a['direction'],
                        now=s['updated'],decision=a['updated_at'],missing=missing,basis=d['core']['basis'],
                        minutes=d['core']['minutes'],status=d['status'],reason=d.get('reason'),
                        occupied=list(s['positions']),origin=ref)
            p=s['positions'].get(k)
            if not p or p['entry_cycle']!=s['updated']:continue
            sig=p['signal'];z=sig['zone'];q=sig['execution_review']
            scale=entry_atr(d['suite']['visual']['tail']['M5'],at,d['quote']['tick'])
            px=q['ask'] if p['side']>0 else q['bid']
            accepted=in_zone_range(z,NEAR_ATR*scale,px,q['price'])
            fills.append(dict(k=k,system=sig['system'],scale=scale,lo=z['lo'],hi=z['hi'],mid=q['price'],
                px=px,scan=d['price'],allowed=accepted,source=ref,cycle=s['updated']))
    print('CHAINS8',chains,issues,stream)
    for x in records:print('PLAN8',json.dumps(x))
    for x in fills:print('RADIUS8',json.dumps(x))
    Path('receipts.json').write_text(json.dumps(dict(chains=chains,issues=issues,stream=stream,
        plans=records,fills=fills),allow_nan=False))

if __name__=='__main__':audit(sys.argv[1])
