"""Bound counterfactual research, not PAPER orders or completed outcomes.
Quota cancellation is administrative, never a training label or a fill.
"""
from collections import Counter, defaultdict, deque

PER_SYMBOL=24
PER_EVENT=3
from mexc_universe_v1718 import ACTIVE_SYMBOLS
GLOBAL=len(ACTIVE_SYMBOLS)*PER_SYMBOL
TTL=48*3600000


def event(row, fallback=''):
    return (str(row.get('symbol','')),str(row.get('signal_event_key') or row.get('signal_id') or row.get('pair_id') or fallback))


def prune(pending, resolved=(), *, paired=False):
    """Select whole pairs, preferring an already resolved counterpart, then oldest.
    For independent probes retain baseline then diverse order/TP bands per episode.
    Never use subsequent profit or price for selection.
    """
    groups=defaultdict(list)
    for key,row in pending.items():
        groups[(event(row,key),row.get('pair_id') if paired and row.get('pair_id') else key)].append((key,row))
    completed={r.get('pair_id') for r in resolved if r.get('pair_id')}
    def priority(g):
        items=g[1];a=items[0][1]
        return (not (paired and a.get('pair_id') in completed),
                bool(a.get('v1684_reject_reason')) if not paired else False,
                a.get('v168_tp_band') not in ('BASE',None) if not paired else False,
                min(x.get('created_ts',x.get('placed_ts',0)) for _,x in items),str(g[0]))
    by_event=Counter();by_symbol=Counter();kept=set()
    for (ev,_),items in sorted(groups.items(),key=priority):
        n=len(items)
        if by_event[ev]+n>PER_EVENT or by_symbol[ev[0]]+n>PER_SYMBOL or len(kept)+n>GLOBAL:continue
        kept.update(k for k,_ in items);by_event[ev]+=n;by_symbol[ev[0]]+=n
    dropped=[]
    for k in list(pending):
        if k in kept:continue
        a=pending.pop(k)
        dropped.append({'id':k,'symbol':a.get('symbol'),'event':event(a,k)[1],'pair_id':a.get('pair_id'),'placed_ts':a.get('placed_ts',a.get('created_ts')),'reason':'ADMIN_SHADOW_QUOTA'})
    return dropped


def retire(owner, pending, resolved, now, *, paired=False, field='quota_cancelled'):
    dropped=prune(pending,resolved,paired=paired)
    records=owner.setdefault(field,[])
    records.extend({**r,'ts':now} for r in dropped)
    # Kept only for replay prevention/audit; not in resolved or missed fills.
    owner[field]=[r for r in records if now-int(r.get('ts',now))<TTL][-2000:]
    owner[field+'_total']=owner.get(field+'_total',0)+len(dropped)
    return len(dropped)


def can_add(pending, ev, count=1, *, spent=0):
    return (len(pending)+count<=GLOBAL and
            sum(a.get('symbol')==ev[0] for a in pending.values())+count<=PER_SYMBOL and
            spent+count<=PER_EVENT and
            sum(event(a,k)==ev for k,a in pending.items())+count<=PER_EVENT)


def fair_candidates(candidates, research_routes=()):
    """Round robin across symbols; choose money-compatible core ideas first.
    Preserve distinct policy/entry/target bands before repeating an episode.
    Only information known at scan time participates.
    """
    buckets=defaultdict(list)
    for c in candidates:buckets[c['symbol']].append(c)
    def rank(c):
        m=c.get('v167_expected',{})
        return (c.get('v167_route') in research_routes,bool(c.get('v1684_reject_reason')),
                c.get('v168_tp_band')!='BASE',-float(m.get('expected_usd') or 0),
                -float(c.get('v1684_predicted_tp') or 0),c.get('v168_barrier_count',0),c.get('rr',0),str(c.get('signal_id','')))
    for sym in buckets:buckets[sym]=deque(sorted(buckets[sym],key=rank))
    while buckets:
        for sym in sorted(list(buckets)):
            yield buckets[sym].popleft()
            if not buckets[sym]:del buckets[sym]
