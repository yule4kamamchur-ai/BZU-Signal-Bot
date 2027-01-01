"""P0.3 frozen actual ledger associations and exact native detector replay.

Input is a read-only compact projection of immutable commits recorded in
strategy_evidence.json. No market calls, synthetic trade fills or threshold fit.
"""
from collections import defaultdict
from pathlib import Path
from statistics import mean
import json
from zenalgo_channel import swings
from zenalgo_delta import Bar
from zenalgo_engine import atr
from zenalgo_systems import reaction
import zenalgo_config as C


def bars(raw):
    return [Bar(*x, 0) for x in raw]


def metrics(rows):
    nets=[r['net'] for r in rows]
    wins=[x for x in nets if x>0]; losses=[x for x in nets if x<0]
    def avg(k):
        values=[r[k] for r in rows if isinstance(r.get(k),(int,float))]
        return dict(n=len(values), mean=mean(values) if values else None)
    return dict(n=len(rows),wins=len(wins),losses=len(losses),breakeven=len(nets)-len(wins)-len(losses),
                net=sum(nets),net_r=sum(r['net']/r['risk'] for r in rows) if rows else None,
                wr_pct=len(wins)/len(rows)*100 if rows else None,
                pf=sum(wins)/-sum(losses) if losses else None,
                ev=mean(nets) if nets else None,mfe=avg('mfe'),mae=avg('mae'),
                positive_trades_if_excluded=len(wins),positive_net_if_excluded=sum(wins))


def reasons(r):
    c=r.get('confirmation')
    return c.get('reasons') if isinstance(c,dict) and isinstance(c.get('reasons'),list) else None


def h1(r):
    if r.get('btc') not in (-1,0,1):return None
    return r['side']==-1 and r['btc']==1


def h2(r):
    if r.get('regime') in (None,'UNKNOWN'):return None
    return r['side']==-1 and r['regime']=='SQUEEZE'


def h4(r):
    return {'OHLCV_PROXY':True,'DEALS_14_OI':False}.get(r.get('source'))


def h5(r):
    q=reasons(r)
    if q is None:return None
    return bool({'OI_MISSING','OI_UNCONFIRMED'} & set(q))


def h6(r):
    q=reasons(r)
    return 'NO_TOUCH' in q if q is not None else None


def h7(r):
    # Descriptive clock bucket, not a proposed limit or ready-to-decision lag.
    return r['lag_ms']>=60_000 if isinstance(r.get('lag_ms'),(int,float)) else None


def h8(r):
    return r['regime']=='EXHAUSTION' if r.get('regime') not in (None,'UNKNOWN') else None


def groups(rows,fn):
    return {name:metrics([r for r in rows if fn(r) is value]) for name,value in [('true',True),('false',False),('unknown',None)]}


def replay_loss(r):
    a,b=bars(r['reaction_frame']); z=r['zone']; side=r['side'];
    assert a.t+60==b.t==r['trigger'] and b.t+60<=r['decision']
    radius=max(atr(bars(r['atr_m5_tail'])),r['quote_tick'])*C.NEAR_ATR
    exact=[x.t for x in (a,b) if x.l<=z['hi'] and x.h>=z['lo']]
    near=[x.t for x in (a,b) if x.l<=z['hi']+radius and x.h>=z['lo']-radius]
    return dict(symbol=r['symbol'],sha=r['sha'],radius=radius,exact_touches=exact,
        tolerant_touches=near,reaction=reaction(z,a,b,side,radius),native_raw=r['trace'],
        post_creation_m1=any(x.t>=r['scenario_created'] for x in (a,b)),
        decision=r['decision'],scenario_created=r['scenario_created'],zone=z,bar=r['reaction_frame'])


def replay_ob(r):
    a,b=bars(r['m1']); first,impulse=bars(r['m5'])
    assert first.t+300==impulse.t and a.t+60==b.t==r['trigger'] and b.t+60<=r['decision']
    assert r['block']==r['zone'] and r['zone']['start']==first.t
    # Frozen production block already demonstrates native derivation. Only
    # test post-formation timing here; archived display has no M5 volume.
    radius=max(atr(bars(r['atr_m5_tail'])),r['quote_tick'])*C.NEAR_ATR
    return dict(symbol=r['symbol'],route=r['route'],sha=r['proof'],net=r['net'],
        known_at=impulse.t+300,first_m1=a.t,legacy=reaction(r['zone'],a,b,r['side'],radius),
        causal=reaction(dict(r['zone'],known_at=impulse.t+300),a,b,r['side'],radius))


def replay_geometry(r):
    # Only valid when saved tail contains all original M15 bars. Any
    # short/duplicate/mismatched tail is unknown and not a proof of rejection.
    raw=r['m15']; side=r['side']; b=r['zone']['lo' if side>0 else 'hi']
    if not r['mtf']['valid'] or len(raw)!=r['mtf']['bars'] or raw[-1][0]+900!=r['mtf']['asof'] or any(y[0]-x[0]!=900 for x,y in zip(raw,raw[1:])):
        return dict(symbol=r['symbol'],system=r['system'],sha=r['sha'],status='UNKNOWN_INCOMPLETE_TAIL')
    piv=swings(bars(raw)); want='L' if side>0 else 'H'; recent=[]; all_pairs=[]
    for i,a,k in reversed(piv):
        if k.endswith(want):continue
        xs=[(j,x) for j,x,l in piv if j<i and l.endswith(want) and side*(a-x)>0]
        if not xs:continue
        j,x=xs[-1]
        if side*(b-x)>0 and side*(a-b)>0:recent.append([raw[j][0],x,raw[i][0],a])
        for j,x in xs:
            if side*(b-x)>0 and side*(a-b)>0:all_pairs.append([raw[j][0],x,raw[i][0],a])
    return dict(symbol=r['symbol'],system=r['system'],side=side,sha=r['sha'],zone=b,
        status='REPRODUCED' if not recent and r['cause']=='ZONE_OUTSIDE_IMPULSE' else 'MISMATCH',
        all_earlier_eligible_pairs=len(all_pairs),native_nearest_eligible_pairs=len(recent),
        pivots=len(piv),target_pivot_prices=[x for _,x,k in piv if not k.endswith(want)],
        farthest_confirmed_A=max((side*x for _,x,k in piv if not k.endswith(want)),default=None))


def run(d):
    rows=d['trades']; byrev=defaultdict(list)
    for r in rows:byrev[r['revision']].append(r)
    hypotheses={'H1_SHORT_BTC_UP':h1,'H2_SHORT_SQUEEZE':h2,'H4_PROXY_BASIS':h4,
                'H5_OI_MISSING_OR_UNCONFIRMED':h5,'H6_NO_TOUCH_SEQUENCE':h6,
                'H7_CLOSED_BAR_TO_FILL_GE60S':h7,'H8_EXHAUSTION_LABEL':h8}
    return dict(source=d['latest_sha'],updated=d['updated'],n=len(rows),
                association_all_versions=metrics(rows),
                by_execution={basis:metrics([r for r in rows if r.get('execution_basis','UNKNOWN')==basis]) for basis in sorted({r.get('execution_basis','UNKNOWN') for r in rows})},
                by_strategy={name:metrics([r for r in rows if r['system']==name]) for name in sorted({r['system'] for r in rows})},
                hypotheses={k:groups(rows,f) for k,f in hypotheses.items()},
                by_revision={rev:{'all':metrics(rr),'hypotheses':{k:groups(rr,f) for k,f in hypotheses.items()}} for rev,rr in byrev.items()},
                generic_sequence_hypothesis=groups(rows,lambda r: not r['confirmation']['ready'] if isinstance(r.get('confirmation'),dict) and isinstance(r['confirmation'].get('ready'),bool) else None),
                avenger_short=groups([r for r in rows if r['system']=='Avenger Flow' and r['side']==-1],h6),
                native_loss_replay=[replay_loss(r) for r in d['loss_reactions']],
                geometry_replay=[replay_geometry(r) for r in d['geometry']],
                ob_replay=[replay_ob(r) for r in d['ob_reactions']],
                unavailable=['H3 unrestricted native reaction evidence except two frozen entry receipts','H9 structural support','H10 structural resistance','MARKET counterfactual alternatives and fills','independent holdout'])


if __name__=='__main__':
    p=Path(__file__).with_name('strategy_evidence.json')
    print(json.dumps(run(json.loads(p.read_text())),indent=1,allow_nan=False))
