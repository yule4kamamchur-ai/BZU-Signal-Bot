"""Five Elements evidence for the two native branches. No order decisions here."""
from zenalgo_core import sequence,flow_review


def same_watch(a,z,leg):
    if not z or a.get('watch_leg')!=leg:return False
    old=a['zone']
    return (old['name']==z['name'] and
            max(abs(old[i]-z[i]) for i in ('lo','hi'))<=a['buffer'])


def review(a,d,plan,at):
    s=str(a['direction'])
    engine=d['engine']
    votes=engine['sides'][s].get('votes',{})
    suite=d['suite']
    measured=suite['modules']['Engine']['metrics']['research_v2'][s]
    tape=suite['tape']
    fresh=tape.get('valid') and not tape.get('disputed') and tape['at']==d['trigger_bar']+60 and d['data_quality']['quality']=='OK'
    # Basis and USDC/USDT stability are soft votes. Missing data is not opposition.
    factors=dict(volume=votes.get('volume'),
                 delta=measured.get('tape_delta_vote') if fresh else None,
                 oi=measured.get('tape_oi_vote') if fresh and d['oi']['valid'] else None,
                 basis=votes.get('basis') if engine.get('flow',{}).get('basis') is not None else None,
                 stable=votes.get('stable') if engine.get('stable') is not None else None)
    marks=a['confirmation_timestamps']
    core=flow_review(d)
    blocked=a.get('review_blocks',[])
    tests=[('TOUCH','touch' in marks),('REACTION','reaction' in marks),
           ('FLOW','flow' in marks and 'TAPE' not in blocked),
           ('OI','oi' in marks and 'OI' not in blocked and factors['oi'] is True),
           ('ROUTE','ROUTE' not in blocked),('PLAN',bool(plan) and 'PLAN' not in blocked),
           ('REGIME','REGIME' not in blocked),('READINESS','READINESS' not in blocked),
           ('SEQUENCE',bool(plan) and sequence(a,plan,d,at)),
           ('NATIVE',a.get('review_price',{}).get('native_ready')),
           ('DELTA14',core['basis']=='DEALS_14_OI' and factors['delta'] is True),
           ('SCORE',core['passed'][s])]
    return dict(setup=a['setup_id'],family=a['signal_family'],side=int(s),at=at,
                factors=factors,observed=sum(x is not None for x in factors.values()),
                next=next((name for name,ok in tests if not ok),'PRICE_REVIEW'),
                source=core['basis'])
