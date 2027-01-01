"""Read-only CORE10 risk acceptance on immutable commit snapshots.

Native minute-bar close timestamps are interval labels, not proof that an owner
could release a slot at bar open.  Model the conservative first-commit boundary
instead; never alter the native ledger or claim interval labels as exact fills.
Run with a compact witness JSON, or a local git repository + chronological
manifest of immutable SHAs. No exchange access, trading parameters or writes.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from math import isfinite, isclose
import argparse
import json
from pathlib import Path
import subprocess

import zenalgo_config as C
from zenalgo_engine import exit_value


def finite(*values):
    return all(type(v) in (int, float) and isfinite(v) for v in values)


def key(p):
    return (p['symbol'], p['opened'], p['side'])


def close_order(p, first_commit):
    """A conservative local commit-time release proxy, not a remote receipt or fill."""
    claimed = p.get('closed')
    if not finite(claimed, first_commit, p.get('opened')) or not p['opened'] <= claimed <= first_commit:
        raise ValueError('invalid closure witness chronology')
    return first_commit


def slot_replay(rows, slots, *, use_commit=True, cap=C.RISK_CAP):
    """Fixed observed fills only; closed positions release conservatively.

    Kept rows must provide first committed closure witness (Git committer time, not remote publication). Open positions are
    right-censored. This cannot model unrecorded replacement entries or margin
    at an intracycle order. The old bar-open assumption is an explicit comparator
    for tests only, and is never labelled as an executable allocation.
    """
    kept=[]; rejected=[]; peak=0.
    def release(p):
        if p.get('closed') is None:
            return float('inf')
        return close_order(p,p['first_closed_commit_at']) if use_commit else p['closed']
    for p in sorted(rows,key=lambda x:(x['opened'],x['symbol'],x['side'])):
        # Equality at one-second commit precision is ambiguous; fail closed.
        active=[q for q in kept if release(q)>=p['opened']]
        risk=sum(q['risk'] for q in active)+p['risk']
        if len(active)>=slots or risk>cap+1e-10:
            rejected.append(key(p));continue
        kept.append(p);peak=max(peak,risk)
    return dict(kept=[key(p) for p in kept],rejected=rejected,peak_risk=peak,
                closed_n=sum(p.get('closed') is not None for p in kept),
                net=sum(p['net'] for p in kept if p.get('closed') is not None))


def margin_receipt(v):
    """Verify a native SIZE witness using the original contract arithmetic."""
    x=v.get('size_receipt') or {}
    values=[x.get(k) for k in ('free','loss_per_contract','contracts','minimum','required','shortfall')]
    if v.get('reason')!='SIZE' or x.get('cause')!='FREE_MARGIN' or not finite(*values):
        return False
    free,loss,contracts,minimum,required,shortfall=values
    return (free>=0 and loss>0 and 0<=contracts<minimum and free<required and
            contracts*loss<C.RISK_MIN+1e-10 and minimum*loss>=C.RISK_MIN-1e-10 and
            isclose(required-free,shortfall,abs_tol=1e-8,rel_tol=1e-10))


def _nominal_time(s):
    """The scan start is not information availability; Git committer time is only a local witness."""
    t,p=s['updated'],s['commit_at']
    if not finite(t,p) or not 0<t<=p:
        raise ValueError('invalid scan/commit time')
    return t,p


def project_native(state, sha, commit_at, *, blob=None):
    """Lossless projection of fields used by this audit, immutable source SHA."""
    return dict(sha=sha,blob=blob,commit_at=commit_at,updated=state['updated'],
                revision_sha=state.get('revision_sha'),handoff=state.get('handoff'),
                stats=state['stats'],health=state['health'],limits=state['limits'],
                positions=[dict(p,system=p.get('signal',{}).get('system')) for p in state['positions'].values()],
                lastClosed=[dict(p,system=p.get('signal',{}).get('system')) for p in state['closed']],
                count=len(state['closed']),
                rows=[dict(symbol=k,quote=r.get('quote'),data_quality=r.get('data_quality'),
                           status=r.get('status'),reason=r.get('reason')) for k,r in state['rows'].items()],
                execution_recent=[v for v in state.get('execution_audit',{}).get('recent',[]) if v.get('at')==state['updated']])


def funding_known_asof(pos,quote_asof):
    """A current position funding total must never leak later settlements into a proxy.

    Fail closed if ledger events are missing, duplicated, invalid or coincide
    with/follow the quote; no need to reconstruct future settlements.
    """
    items=pos.get('funding_events');total=pos.get('funding')
    if not isinstance(items,list) or not finite(total,quote_asof,pos.get('opened'),pos.get('checked')):
        return False
    # An entry/assessment around an unreconciled hour cannot borrow later state.
    if quote_asof<pos['opened'] or quote_asof//3600!=pos['checked']//3600:return False
    seen=set();costs=[]
    for item in items:
        if not isinstance(item,dict):return False
        at,cost=item.get('at'),item.get('cost')
        if not finite(at,cost) or not pos['opened']<=at<quote_asof or at in seen:return False
        seen.add(at);costs.append(cost)
    return isclose(sum(costs),total,rel_tol=1e-10,abs_tol=1e-8)


def observed_exit_models(trades, histories):
    """Signal and quote are distinct. An exit can only use a later observed BBO
    while a confirmed position is still open. No extrapolation from bar OHLC or
    a pre-signal quote. Right-censored trades remain separate from realized PnL.
    """
    labels=('WEAKENING','AT_RISK','INVALIDATED')
    models={label:dict(eligible=0,triggered=0,executed_proxy=0,unknown=0,delta_net=None) for label in labels}
    for p in trades:
        if p.get('closed') is None:continue
        raw=histories.get(key(p),[])
        # The source snapshot must show still open, and nominal bar-open can
        # precede some of these facts. Use commit availability instead.
        obs=[(s,pos,row) for s,pos,row in raw if s['commit_at']<p['first_closed_commit_at']]
        for label,m in models.items():
            if not obs or not any(pos.get('health') not in (None,'UNKNOWN') for _,pos,_ in obs):
                m['unknown']+=1;continue
            m['eligible']+=1
            signal=next(((s,pos,row) for s,pos,row in obs if pos.get('health')==label),None)
            if signal is None:continue
            m['triggered']+=1
            reviewed=signal[1].get('reviewed_at')
            if not finite(reviewed) or reviewed>signal[0]['commit_at']:m['unknown']+=1;continue
            triggered_at=max(reviewed,signal[0]['commit_at'])
            matched=False
            for s,pos,row in obs:
                q=row.get('quote') or {};dq=row.get('data_quality') or {}
                ta,tr=q.get('asof'),q.get('received')
                if not finite(ta,tr,q.get('bid'),q.get('ask')) or not triggered_at<ta<=tr<=s['commit_at']:continue
                if dq.get('quality')!='OK' or not 0<q['bid']<=q['ask'] or tr-ta>C.MAX_QUOTE_AGE:continue
                # A later snapshot quote confirms local availability, not an actual
                # exit or a guaranteed fill. Keep this an execution proxy.
                if s['commit_at']>=p['first_closed_commit_at']:continue
                if not funding_known_asof(pos,ta):continue
                try:net=exit_value(pos,(q['bid']+q['ask'])/2,q)[2]
                except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
                m['executed_proxy']+=1;m['delta_net']=(m['delta_net'] or 0.)+net-p['net'];matched=True;break
            if not matched:m['unknown']+=1
    return models


def audit(snapshots):
    if not snapshots:raise ValueError('empty evidence')
    previous_t=previous_commit=0;previous_count=None;previous_ledger=None;seen=set();records={};histories=defaultdict(list)
    slots=Counter();violations=[];health=Counter();receipts={};close_witnesses=[];active_risks=[];free=[]
    for i,s in enumerate(snapshots):
        t,committed=_nominal_time(s)
        if s['sha'] in seen or t<=previous_t or committed<previous_commit:raise ValueError('nonmonotonic or duplicate source')
        if previous_count is not None and s['count']<previous_count:raise ValueError('ledger closure count decreased')
        full_ledger=s['lastClosed'] if len(s['lastClosed'])==s['count'] else None
        if full_ledger is not None and previous_ledger is not None and full_ledger[:previous_count]!=previous_ledger:
            raise ValueError('existing native closed record changed')
        previous_ledger=full_ledger
        seen.add(s['sha']);previous_t=t;previous_commit=committed
        active=s['positions'];positions={key(p):p for p in active};slots[len(active)]+=1
        stats=s['stats'];risk=sum(p['risk'] for p in active);margin=sum(p['margin'] for p in active)
        calc_free=min(stats['balance'],stats['equity'])-margin
        if len(active)>C.SLOTS or risk>C.RISK_CAP+1e-10 or any(not C.RISK_MIN-1e-10<=p['risk']<=C.RISK_MAX+1e-10 or p['leverage']>C.LEVERAGE for p in active):
            violations.append((s['sha'],'RISK_OR_SLOTS'))
        if not all(isclose(a,b,rel_tol=1e-10,abs_tol=1e-8) for a,b in ((risk,stats['risk']),(margin,stats['margin']),(calc_free,stats['free']))):
            violations.append((s['sha'],'ACCOUNTING'))
        if calc_free<-1e-8:violations.append((s['sha'],'FREE_MARGIN_NEGATIVE'))
        active_risks.append(risk);free.append(calc_free)
        row_by={r['symbol']:r for r in s['rows']}
        for pid,pos in positions.items():
            records.setdefault(pid,dict(deepcopy(pos),first_open_commit_at=committed,left_censored=i==0))
            histories[pid].append((s,pos,row_by.get(pos['symbol'],{})))
            health[pos.get('health') or 'UNKNOWN']+=1
        if i:
            newly_closed=s['count']-previous_count
            if newly_closed>len(s['lastClosed']):raise ValueError('truncated new closure witness')
            for pos in (s['lastClosed'][-newly_closed:] if newly_closed else []):
                pid=key(pos)
                prior=records.get(pid,dict(left_censored=True))
                closed=dict(deepcopy(pos),first_closed_commit_at=close_order(pos,committed),**{k:v for k,v in prior.items() if k in ('left_censored','first_open_commit_at')})
                records[pid]=closed
                old=histories.get(pid,[])
                last_open=max((a[1].get('reviewed_at') or a[0]['updated'] for a in old),default=None)
                terminal=pos['side']*(pos['exit']-pos['entry'])*pos['qty']
                gross_excursion=(pos.get('mae'),pos.get('mfe'))
                net=terminal-pos.get('entry_fee',0)-pos.get('exit_fee',0)-pos.get('funding',0)
                close_witnesses.append(dict(key=pid,sha=s['sha'],reason=pos.get('reason'),net=pos['net'],
                    bar_label=pos['closed'],first_closed_commit_at=committed,last_open_review=last_open,
                    label_precedes_open_review=finite(last_open) and pos['closed']<last_open,
                    net_reconciles=isclose(net,pos['net'],abs_tol=1e-8,rel_tol=1e-10),
                    terminal_gross=terminal,mae=gross_excursion[0],mfe=gross_excursion[1],
                    excursion_includes_terminal=finite(*gross_excursion) and gross_excursion[0]-1e-8<=terminal<=gross_excursion[1]+1e-8,
                    excursion_basis=pos.get('excursion_basis'),risk=pos['risk']))
        for v in s.get('execution_recent',[]):
            if v.get('at')!=t or v.get('reason')!='SIZE':continue
            receipt_key=(s['sha'],v['symbol'],v['system'],v['family'],v['side'],v.get('setup_bar',v.get('trigger')))
            if receipt_key in receipts and receipts[receipt_key]!=v:raise ValueError('conflicting duplicate SIZE receipts')
            receipts[receipt_key]=v
        previous_count=s['count']
    verified=[v for v in receipts.values() if margin_receipt(v)]
    mins=[v['size_receipt']['shortfall'] for v in verified]
    row_cycles={(k[0],k[1]) for k,v in receipts.items() if margin_receipt(v)}
    all_positions=list(records.values())
    return dict(source=dict(n=len(snapshots),first=snapshots[0]['sha'],last=snapshots[-1]['sha'],
                            revisions=dict(Counter(s.get('revision_sha') for s in snapshots)),
                            baseline_closed=snapshots[0]['count'],last_closed=snapshots[-1]['count']),
                account=dict(slots=dict(slots),max_risk=max(active_risks),min_free=min(free),
                             violations=violations,http429=sum(s['health'].get('http429',0) for s in snapshots)),
                closure_witnesses=close_witnesses,health_observations=dict(health),
                health_models=observed_exit_models(all_positions,histories),
                margin=dict(size_receipts=len(receipts),verified_free_margin=len(verified),symbol_cycles=len(row_cycles),
                            min_shortfall=min(mins,default=None),max_shortfall=max(mins,default=None)),
                slot_fixed_witnesses={str(n):slot_replay(all_positions,n) for n in (1,2)},
                limitations=['fixed observed entries; no replacement or missed-trade P&L',
                    'first committed closure uses Git committer time, not actual remote receipt or exact execution timestamp',
                    'BBO exit simulations are proxies only; no additional orders or API requests',
                    'left/right censoring and small cohort preclude profitability conclusions'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--witness', type=Path, help='already projected immutable snapshots')
    group.add_argument('--manifest', type=Path, help='ordered JSON objects sha/commit_at')
    parser.add_argument('--repo', type=Path, default=Path('.'))
    args=parser.parse_args()
    if args.witness:
        sources=json.loads(args.witness.read_text())
    else:
        sources=[];previous_sha=None
        for m in json.loads(args.manifest.read_text()):
            sha=m['sha']
            stamp,*parents=subprocess.check_output(['git','-C',str(args.repo),'show','-s','--format=%ct %P',sha],text=True).split()
            if int(stamp)!=m['commit_at']:raise ValueError('Git committer timestamp mismatch')
            if previous_sha is not None and (not parents or parents[0]!=previous_sha):raise ValueError('missing direct predecessor in manifest')
            previous_sha=sha
            raw=subprocess.check_output(['git','-C',str(args.repo),'show',sha+':zenalgo_state.json'])
            # Verify both immutable tree path and blob identity in the local git database.
            blob=subprocess.check_output(['git','-C',str(args.repo),'rev-parse',sha+':zenalgo_state.json'],text=True).strip()
            if m.get('blob') and m['blob']!=blob:raise ValueError('blob mismatch')
            sources.append(project_native(json.loads(raw),sha,m['commit_at'],blob=blob))
    print(json.dumps(audit(sources),indent=2,allow_nan=False,ensure_ascii=False))


if __name__=='__main__':main()
