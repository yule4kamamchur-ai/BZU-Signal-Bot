"""Reproduce with zenalgo-state history fetched. No network or mutation."""
import json, math, subprocess, statistics
from pathlib import Path
from collections import Counter, defaultdict
from zenalgo_receipts import exact_minute

ROOT=Path(__file__).parent
END='0de0fc8ac15da8fd9a605ed551b787b251520e86'
REV='3eb89f2e0954e7eb163ae27aed4096df79e953e8'
U='UNKNOWN'


def git(*args):
    return subprocess.check_output(['git',*args])


def read(h):
    return json.loads(git('show',h+':zenalgo_state.json'))


def distribution(xs):
    xs=sorted(xs)
    if not xs:return U
    return dict(n=len(xs),p50=statistics.median(xs),p95=xs[math.ceil(.95*len(xs))-1],maximum=xs[-1])


def metric(group):
    v=[p['net'] for p in group]
    loss=-sum(x for x in v if x<0)
    peak=curve=dd=0
    for x in v:
        curve+=x;peak=max(curve,peak);dd=max(dd,peak-curve)
    def total(k):
        return sum(p[k] for p in group) if all(type(p.get(k)) in (int,float) for p in group) else U
    return dict(n=len(v),net=sum(v),wr=sum(x>0 for x in v)/len(v),ev=statistics.mean(v),
                pf=sum(x for x in v if x>0)/loss if loss else U,closed_only_dd=dd,
                net_r=sum(p['net']/p['risk'] for p in group) if all(p.get('risk') for p in group) else U,
                entry_fees=total('entry_fee'),exit_fees=total('exit_fee'),funding=total('funding'),
                mae=distribution([p['mae'] for p in group if p.get('mae') is not None]),
                mfe=distribution([p['mfe'] for p in group if p.get('mfe') is not None]))


def trades(history,last):
    rows=[];groups=defaultdict(list)
    for p in last['closed']:
        sig=p.get('signal') or {}; a=p.get('scenario') or {};r=sig.get('execution_review') or {}
        t=p.get('entry_cycle',p['opened']);rev=proof=U
        for ts,h in history:
            if not t-5<=ts<=t+120:continue
            state=read(h)
            if state['updated']==t and state['positions'].get(p['symbol'],{}).get('opened')==p['opened']:
                rev=state.get('revision_sha') or U;proof=h;break
        side='LONG' if p['side']==1 else 'SHORT'
        for label in ('all',side,'strategy/'+str(sig.get('system')), 'asset/'+p['symbol'],
                      'regime/'+str(sig.get('market_state')),'flow/'+str(r.get('basis'))):
            groups[rev+'/'+label].append(p)
        fields='symbol opened closed entry initial_sl tp net_rr risk mae mfe reason net funding entry_fee exit_fee'.split()
        rows.append(dict(**{k:p.get(k,U) for k in fields},side=side,revision=rev,proof=proof,
            strategy=sig.get('system',U),regime=sig.get('market_state',U),btc=(sig.get('macro') or {}).get('btc',U),
            trend=(sig.get('trend') or {}).get('regime',U),structure=(p.get('entry_thesis') or {}).get('entry_structure',U),
            setup_created=a.get('created_at',U),ready=next((t for t,k in a.get('state_history',[]) if k in ('READY','STRONG')),U),
            decision_to_fill_ms=r.get('decision_to_fill_ms',U),setup_lag_ms=r.get('execution_lag_ms',U),
            zone_atr=r.get('zone_distance_atr',U),source=r.get('basis',U),confirmation=sig.get('entry_confirmation',U),
            delta=(sig.get('entry_flow') or {}).get('exact_m1',U),oi=(sig.get('oi') or {}).get('tag',U),
            momentum=sig.get('momentum',U),execution_basis=a.get('execution_basis',U),
            health=[h[1] for h in p.get('health_history',[])]))
    return dict(trades=rows,by_entry_revision={k:metric(v) for k,v in groups.items()})


def audit(end=END):
    history=[(int(t),h) for t,h in (l.split() for l in git('log','--format=%ct %H',end).decode().splitlines())]
    last=read(end)
    symbols=defaultdict(Counter);routes=defaultdict(Counter);blocks=Counter();health=Counter()
    scans=[];slots=Counter();gaps=[];pub=[];marked=set();seen=set();seq=set();ids=set();quality=Counter()
    for ts,h in reversed(history[:240]):
        s=read(h)
        if s.get('revision_sha')!=REV or s.get('handoff'):continue
        assert s['ledger']==last['ledger'] and len(s['rows'])==7
        scans.append(s['health']['scan_seconds']);slots[len(s['positions'])]+=1
        pub.append(ts-s['updated'])
        if marked:gaps.append(s['updated']-max(marked))
        marked.add(s['updated'])
        for p in s['positions'].values():health[p.get('health')]+=1
        for k,d in s['rows'].items():
            c=symbols[k];suite=d['suite'];t=suite['tape'];endbar=d['trigger_bar']+60
            delta=suite['modules']['Delta']['metrics']['research_v2']
            exact=exact_minute(t,endbar) is not None
            strict=exact and bool(t['valid'])
            q=d['data_quality'];at=q['decision_timestamp']*1000
            stale=t.get('at')!=endbar or (t.get('known_ms') or math.inf)>at
            oi=d['oi']['valid'];basis=d['core']['basis']=='DEALS_14_OI'
            for name,flag in dict(n=True,exact=exact,strict=strict,strict14=strict and delta.get('contiguous',0)>=14 and delta.get('actual14') is not None,
                     oi=oi,native_pair=basis,missing=not exact,stale=stale,proxy=not basis,
                     low_count=t.get('reason')=='LOW_COUNT',short_chain=d['core'].get('fallback_reason')=='SHORT_CHAIN',
                     book_age_le_500=q['age_ms']<=500,ws=t.get('via')=='WS').items():c[name]+=int(flag)
            quality[d['market_state']]+=1
            for key,item in suite['routes'].items():
                routes[key]['rows']+=1
                for side in ('long','short'):
                    routes[key][side]+=int(bool(item.get(side)))
                    if item.get(side):seen.add((k,endbar,side))
            blocks[d.get('reject') or d.get('status') or U]+=1
            for a in s.get('scenarios',{}).get(k,{}).values():
                ids.add(a['setup_id'])
                if a.get('sequence_confirmed'):seq.add(a['setup_id'])
    return dict(end=end,first=history[239][1],source=REV,scan_seconds=distribution(scans),
        interval_seconds=distribution(gaps),scan_to_commit_s_not_ack=distribution(pub),
        last_watcher=last['watch']['stats']['fastGapMs'],symbols=symbols,slots=slots,health=health,
        routes=routes,distinct_symbol_bar_side=len(seen),scenario_ids=len(ids),complete_ids=len(seq),
        row_status=blocks,regimes=quality,flow_audit_cumulative=last['flow_audit']['systems'],
        **trades(history,last))


if __name__=='__main__':
    print(json.dumps(audit(),ensure_ascii=False,allow_nan=False,indent=1))
