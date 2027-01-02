"""Read-only closed ledger, entry admission replay and next-BBO evidence."""
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import json
import math
import subprocess
from zoneinfo import ZoneInfo

import zenalgo_defensive as gates
from zenalgo_suite import SYSTEMS

FIRST='c69419b4bd7ec618fe03c2f3179cc3358dd436a7'
BEFORE='1ad7d0148911ffd67512f6ebae0d64a1d126e0e2'
CHECK='5d74654065b74ce08375584ba494ca8a3897d252'
TIP='90c3e7a069f5aafbdff35f26d29b6c47eaf62a31'
MAIN='3ba3992c30a78f50f454b471df32c8edd60d5a69'
START=1798796455
FLAGS={gates.BTC_FLAG:True,gates.OI_FLAG:False,gates.DELTA_FLAG:False}


def git(*args):
    return subprocess.check_output(['git',*args])


def state(sha):
    return json.loads(git('show',sha+':zenalgo_state.json'))


def local(t):
    return datetime.fromtimestamp(t,ZoneInfo('Europe/Kyiv')).isoformat()


def require(ok,msg):
    if not ok:
        raise ValueError(msg)


def same(x,y):
    return math.isclose(x,y,abs_tol=1e-8,rel_tol=1e-10)


def phase(p):
    if p['opened']<START:
        return 'inherited_or_prior'
    r=p['signal'].get('defensive_admission',{})
    if (r.get('flags')==FLAGS and r.get('side')==p['side'] and r.get('reasons')==[]
            and r.get('evaluated_at')==p['signal']['data_quality']['execution_timestamp']):
        return 'btc_only'
    return 'unverified'


def stats(rows):
    seq=[p['net'] for p in sorted(rows,key=lambda p:p['closed'])]
    n=len(seq)
    win=sum(x for x in seq if x>0)
    loss=-sum(x for x in seq if x<0)
    peak=dd=net=0
    for x in seq:
        net+=x
        peak=max(peak,net)
        dd=max(dd,peak-net)
    return dict(n=n,wins=sum(x>0 for x in seq),net=net if n else None,
                pf=win/loss if loss else None,wr=sum(x>0 for x in seq)/n if n else None,
                ev=net/n if n else None,closed_dd=dd if n else None,
                without_best=net-max(seq) if win and n>1 else None)


def summarize(rows):
    out=stats(rows)
    for side,key in [(1,'long'),(-1,'short')]:
        out[key]=stats([p for p in rows if p['side']==side])
    return out


def by_route(key,rows):
    group=[p for p in rows if p['signal']['system']==key]
    return dict(all=summarize(group),
                btc_only=summarize([p for p in group if phase(p)=='btc_only']),
                at_43=stats([p for p in rows[:43] if p['signal']['system']==key]),
                observed_proxy=stats([p for p in group if
                    p['signal'].get('entry_flow',{}).get('source')=='OHLCV_PROXY']),
                missing_source=sum(not p['signal'].get('entry_flow',{}).get('source') for p in group),
                macro_up_short=stats([p for p in group if p['side']==-1
                    and p['signal'].get('macro',{}).get('btc')==1]))


def threshold(rows):
    return len(rows)>=50 or math.fsum(p['net'] for p in rows)<=-45


def ledger(s):
    require(s['mode']=='PAPER' and s['slots']==2,'wrong ledger')
    closed=s['closed']
    active=list(s['positions'].values())
    allp=closed+active
    require(len({(p['symbol'],p['opened']) for p in allp})==len(allp),'duplicate position')
    for p in allp:
        ev=p['funding_events']
        require(len({e['at'] for e in ev})==len(ev) and
                all(p['opened']<=e['at']<=p.get('closed',s['updated']) for e in ev)
                and same(math.fsum(e['cost'] for e in ev),p['funding']),'funding')
    for p in closed:
        require(same((p['exit']-p['entry'])*p['side']*p['qty']-p['entry_fee']-p['exit_fee']
                     -p['funding'],p['net']),'trade result')
    equity_base=s['start']+s['paper_credit_20270101']['amount']+math.fsum(p['net'] for p in closed)
    open_net=math.fsum(p['unrealized'] for p in active)
    require(same(equity_base+open_net,s['stats']['equity']) and
            same(equity_base-sum(p['entry_fee']+p['funding'] for p in active),s['stats']['balance']),
            'wallet')
    return dict(at=local(s['updated']),realized=stats(closed),open_net=open_net,
                balance=s['stats']['balance'],equity=s['stats']['equity'],mdd=s['stats']['mdd'],
                fees=sum(p['entry_fee']+p.get('exit_fee',0) for p in allp),
                funding=sum(p['funding'] for p in allp),events=sum(len(p['funding_events']) for p in allp),
                pending=sum(bool(p.get('funding_recovery')) for p in allp),
                review=threshold(closed),gates=s.get('defensive_admissions_v1'))


def snapshot(index,at):
    for t,sha in index:
        if at<=t<=at+120:
            s=state(sha)
            if s['updated']==at and not s.get('handoff'):
                return sha,s
    raise ValueError('no canonical snapshot '+str(at))


def review(index,p):
    k=p['symbol']
    sha,s=snapshot(index,p['entry_cycle'])
    original=s['positions'][k]
    require(original['opened']==p['opened'] and original['signal']==p['signal'],'entry changed')
    d=s['rows'][k].copy()
    previous=state(sha+'^')
    prior=previous['prior'][k]
    require(prior['ts']==previous['updated'],'prior gap')
    d['defensive_oi']=gates.build_oi_receipt(prior,previous['rows'][k]['quote'],d['quote'],s['updated'])
    at=p['signal']['data_quality']['execution_timestamp']
    require(at==d['data_quality']['execution_timestamp'],'owner clock')
    r=gates.evaluate(d,p['side'],at,{key:True for key in gates.FLAG_NAMES})
    if phase(p)=='btc_only':
        require(r['btc']==p['signal']['defensive_admission']['btc'],'btc mismatch')
    t=d['suite']['tape']
    return dict(sha=sha,revision=s.get('revision_sha'),symbol=k,side=p['side'],phase=phase(p),
                system=p['signal']['system'],entered=local(p['opened']),open_slots_used=len(s['positions']),
                closed=local(p['closed']) if 'closed' in p else None,reason=p.get('reason'),
                result=p.get('net'),funding=p['funding'],status=p['health'],regime=d['market_state'],
                entry_source=p['signal']['entry_flow']['source'],native_tag=d['oi']['tag'],
                macro_btc=p['signal']['macro']['btc'],trades=t.get('trades'),delta=t.get('delta'),
                replay=r)


def next_bbo(p,at,s):
    k=p['symbol']
    old=s['positions'].get(k,{})
    if (old.get('opened')!=p['opened'] or old.get('funding_recovery') or p.get('funding_recovery')
            or 'closed' not in p or s.get('handoff')):
        return None
    q=s['rows'][k]['quote']
    if not (at<q['asof']<=q['received']<p['closed'] and q['received']-at<=150
            and q['received']-q['asof']<=90 and 0<q['bid']<=q['ask'] and q['tick']>0 and q['fee']>=0):
        return None
    direction=p['side']
    px=Decimal(str(q['bid' if direction==1 else 'ask']))
    tick=Decimal(str(q['tick']))
    fill=float((px*(1-direction*Decimal('0.0002'))/tick).to_integral_value(
        rounding=ROUND_FLOOR if direction==1 else ROUND_CEILING)*tick)
    funding=sum(e['cost'] for e in p['funding_events'] if e['at']<=q['received'])
    net=(fill-p['entry'])*direction*p['qty']-p['entry_fee']-fill*p['qty']*q['fee']-funding
    return dict(model_net=net,difference=net-p['net'],winner=p['net']>0)


def invalidated(index,p):
    hits=[t for t,level,*_ in p.get('health_history',[]) if level=='INVALIDATED']
    if not hits:
        return None
    at=min(hits)
    k=p['symbol']
    for i,(ts,sha) in enumerate(index):
        if at-10<=ts<=at+90:
            row=state(sha)['positions'].get(k,{})
            if row.get('opened')==p['opened'] and row.get('reviewed_at')==at and row['health']=='INVALIDATED':
                for _,nxt in index[i+1:]:
                    s=state(nxt)
                    if not s.get('handoff'):
                        return dict(symbol=k,trigger=sha,next_scan=nxt,at=local(at),
                                    seconds_to_close=p.get('closed',at)-at if 'closed' in p else None,
                                    result=next_bbo(p,at,s),still_open=s['positions'].get(k,{}).get('opened')==p['opened'])
    return dict(symbol=k,at=local(at),result=None)


def run():
    index=[(int(ts),sha) for ts,sha in (line.split() for line in
           git('log','--first-parent','--reverse','--format=%ct %H',TIP).decode().splitlines())]
    final=state(TIP)
    require(final['revision_sha']==MAIN and state(FIRST)['updated']==START,'phase')
    closed=final['closed']
    active=list(final['positions'].values())
    require(len(closed)==44 and all(p['signal']['system'] in SYSTEMS for p in closed),'scope')
    allp=closed+active
    first=next(n for n in range(1,len(closed)+1) if threshold(closed[:n]))
    trigger=None
    for t,sha in index:
        if closed[first-1]['closed']<=t<=closed[first-1]['closed']+180:
            s=state(sha)
            if threshold(s['closed']):
                trigger=sha
                break
    require(trigger and not threshold(state(trigger+'^')['closed']),'crossing')
    require(all(phase(p)!='unverified' for p in allp),'phase unknown')
    return dict(main=MAIN,start=FIRST,end=TIP,threshold_scan=trigger,
                ledgers={sha:ledger(state(sha)) for sha in (BEFORE,trigger,CHECK,TIP)},
                entries=[review(index,p) for p in closed[39:]+active],
                invalidated=[ev for p in closed[39:]+active if (ev:=invalidated(index,p))],
                full=summarize(closed),new_four=stats(closed[39:43]),
                phases={tag:summarize([p for p in closed if phase(p)==tag]) for tag in ('btc_only','inherited_or_prior')},
                systems={key:by_route(key,closed) for key in SYSTEMS},
                hourly_since_first_observed_entry=dict(
                    prior=sum(phase(p)=='inherited_or_prior' for p in allp)*3600/(START-min(p['opened'] for p in allp)),
                    btc_only=sum(phase(p)=='btc_only' for p in allp)*3600/(final['updated']-START)))


if __name__=='__main__':
    print(json.dumps(run(),ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False))
