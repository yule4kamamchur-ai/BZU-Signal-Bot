"""Read-only causal financial replay from immutable MOON PAPER observations.

Native ledger point reconciliation is neither strategy backtesting nor market
execution. The independent recorded-path simulator refuses missing source
coverage; a valid fixture is still a model, never an exchange fill. No market
client, active state writer, or runtime import of this research module.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha1, sha256
from math import ceil, isclose, isfinite
from pathlib import Path
import argparse
import json
import re

import zenalgo_config as C
from zenalgo_credit import credited, KEY as CREDIT
from zenalgo_engine import size, exit_value, grid
from zenalgo_fast import apply, quote

BOUNDARY = '0de0fc8ac15da8fd9a605ed551b787b251520e86'
END = 'bf4480a6fd336e455efd3cde96cb7c6a7bec357b'
SHA = re.compile(r'[0-9a-f]{40}\Z')
DIGEST = re.compile(r'[0-9a-f]{64}\Z')
SPECS = ('tick', 'contract', 'step', 'min_qty', 'max_qty', 'max_lev', 'fee')
ECON = ('entry','initial_sl','tp','qty','contracts','risk','net_rr','cost_r','margin','leverage','entry_fee','fee_rate','spread_cost','slippage_cost')
TERMINAL = ('exit','exit_fee','net','closed','reason','funding','spread_cost','slippage_cost','mae','mfe')


def numeric(x):
    return type(x) in (int,float) and isfinite(x)


def close(a,b):
    return isclose(a,b,rel_tol=1e-10,abs_tol=1e-8) if numeric(a) and numeric(b) else type(a)==type(b) and a==b


def key(p):
    return (p['symbol'],p['opened'],p['side'])


def spec_ok(q):
    return all(numeric(q.get(k)) and q[k]>0 for k in SPECS[:-1]) and numeric(q.get('fee')) and q['fee']>=0 and q['min_qty']<=q['max_qty'] and q.get('enabled') is True


def account(closed, held, cash=0.):
    net=sum(p['net'] for p in closed)
    balance=C.START+cash+net-sum(p['entry_fee']+p['funding'] for p in held)
    equity=C.START+cash+net+sum(p['unrealized'] for p in held)
    margin=sum(p['margin'] for p in held)
    return dict(balance=balance,equity=equity,margin=margin,free=min(balance,equity)-margin,risk=sum(p['risk'] for p in held))


def funds_asof(p,at):
    """Recorded ledger events only. Not a proof of provider completeness."""
    try:
        rows=p['funding_events']; seen=set(); last=-1; total=0.
        if not isinstance(rows,list) or not numeric(p['funding']) or not numeric(at):return False
        for r in rows:
            t,cost,rate=r['at'],r['cost'],r['rate']
            if not all(numeric(x) for x in (t,cost,rate)) or not p['opened']<=t<=at or t<=last or t in seen:return False
            last=t;seen.add(t);total+=cost
        return close(total,p['funding'])
    except (KeyError,TypeError,ArithmeticError):return False


def entry_witness(p,spec,free):
    """Recompute native PAPER initial sizing from the owner's captured final quote.

    `free` must be independently reconstructed from the same state transition
    after closures/management, before this admission. Later ticker price is
    never substituted for the original execution receipt. Contract rules are
    the original *same-cycle* spec point used by native code, not an external
    historical venue-wide effective-date proof.
    """
    result=dict(id=key(p),state='UNKNOWN',reason=None)
    try:
        r=p['signal']['execution_review']; d=p['signal']['data_quality']; s=p['side']
        at,ex,recv=r['at'],r['exchange'],r['received']; dec=d['decision_timestamp']
        if not all(numeric(x) for x in (at,ex,recv,dec,p['opened'],r['bid'],r['ask'],r['price'],free)) or not (dec<=ex<=recv<=at<=p['opened'] and ceil(at)==p['opened'] and 0<=at-ex<=C.WATCH_MAX_AGE_MS/1000 and 0<r['bid']<=r['ask'] and close(r['price'],(r['bid']+r['ask'])/2) and d['quality']=='OK' and d['execution_timestamp']==at and r['via'] in ('push.depth.full','push.ticker','continuous/push.depth.full','continuous/push.ticker','REST','BBO')):
            return dict(result,reason='ORIGINAL_EXECUTION_CLOCK')
        if not spec_ok(spec) or not all(numeric(spec.get(x)) for x in ('asof','received')) or not spec['asof']<=spec['received']<=at:
            return dict(result,reason='SPEC_POINT_UNKNOWN_AT_ENTRY')
        plan=dict(side=s,sl=p['signal']['sl'],tp=p['signal']['tp'],risk_target=p['signal']['engine']['sides'][str(s)]['regime']['risk'])
        q=dict(spec,bid=r['bid'],ask=r['ask'],price=r['price'],asof=ex,received=recv)
        rebuilt=size(plan,q,free)
        if not rebuilt:return dict(result,reason=plan.get('reject','SIZE'))
        fields={k:close(rebuilt[k],p[k]) for k in ECON if k in rebuilt and k in p}
        # Entry-only p is compared: 'sl' may change later; initial_sl cannot.
        return dict(result,state='NATIVE_PAPER_ENTRY_MODEL_RECONCILED' if len(fields)==len(ECON) and all(fields.values()) else 'MISMATCH',
                    reason=None if all(fields.values()) else 'NATIVE_SIZE_FIELDS',match=fields,free_before=free,
                    risk=rebuilt['risk'],contracts=rebuilt['contracts'],qty=rebuilt['qty'],entry=rebuilt['entry'],
                    net_rr=rebuilt['net_rr'],cost_r=rebuilt['cost_r'],margin=rebuilt['margin'],fee=rebuilt['fee_rate'],
                    exchange=ex,received=recv,owner_at=at,quote_age_ms=(at-ex)*1000,original_book=[r['bid'],r['ask']],
                    spec_basis='SAME_CYCLE_NATIVE_SPEC_POINT_NOT_EFFECTIVE_DATE_HISTORY')
    except (KeyError,TypeError,ValueError,ArithmeticError,OverflowError):return dict(result,reason='MALFORMED_OR_MISSING_ENTRY_RECEIPT')


def fee_stress(p, extra_per_side):
    """Fixed actual PAPER fills only: added fee burden, not strategy replay."""
    if not numeric(extra_per_side) or extra_per_side<0:raise ValueError('fee stress')
    return p['net']-extra_per_side*p['qty']*(p['entry']+p['exit'])


def close_witness(p,prior,spec,source_cutoff,prior_mark):
    """A verified terminal fast-tick point is reproducible, not a full quote path.

    Native reconcile consumes the next scan's fee/tick spec. If its observed
    clock is after the terminal quote, do not claim a contemporaneous venue
    spec. Prior open and source commit must be distinct and chronological.
    """
    result=dict(id=key(p),state='UNKNOWN',full_market_path='UNKNOWN',funding_provider_completeness='UNKNOWN')
    try:
        gross=p['side']*(p['exit']-p['entry'])*p['qty']
        net=gross-p['entry_fee']-p['exit_fee']-p['funding']
        points=dict(gross=gross,net=p['net'],net_fields_match=close(net,p['net']),funding_ledger_match=funds_asof(p,p['closed']),
                    fee_stress_fixed_fills={str(bp):fee_stress(p,bp/10000) for bp in (0,6,12)},actual_exchange_execution='NOT_APPLICABLE_PAPER_SIMULATION')
        result.update(points)
        if not prior or key(prior)!=key(p) or not spec_ok(spec):return dict(result,reason='NO_PRIOR_OPEN_OR_SPEC')
        events=p.get('fast_events') or []; prev_events=prior.get('fast_events') or []
        if events[:len(prev_events)]!=prev_events:return dict(result,reason='EVENT_PREFIX_MISMATCH')
        fresh=events[len(prev_events):]
        if len(fresh)!=1:return dict(result,reason='MISSING_OR_MULTIPLE_TERMINAL_EVENTS')
        event=fresh[0]; tick=event['tick']; ex,recv,bid,ask=tick
        if not event['terminal'] or event['opened']!=p['opened'] or event['action']!=p['reason'] or not quote(tick,recv) or not (prior['checked']*1000<ex<=recv<=source_cutoff*1000 and close(p['closed'],ex/1000)):
            return dict(result,reason='TERMINAL_EVENT_CLOCK')
        if ex//3600000!=prior['checked']//3600 or not close(prior['funding'],p['funding']) or not funds_asof(prior,ex/1000):return dict(result,reason='FUNDING_WINDOW_UNRESOLVED')
        trial=deepcopy(prior); trail=prior_mark['vwap']['anchors']['D']-trial['side']*C.ATR_BUFFER*prior_mark['atr']
        modeled=apply(trial,spec,tick,trail)
        fields={k:close(trial.get(k),p.get(k)) for k in TERMINAL}
        exact=modeled==event and all(fields.values()) and points['net_fields_match'] and points['funding_ledger_match']
        return dict(result,state='NATIVE_PAPER_TERMINAL_POINT_RECONCILED' if exact else 'MISMATCH',reason=None if exact else 'TERMINAL_FIELDS',
                    match=fields,quote_exchange_ms=ex,quote_receive_ms=recv,quote=[bid,ask],close_label=p['closed'],
                    spec_clock_after_event=spec.get('received',float('inf'))>ex/1000,spec_basis='NATIVE_RECONCILIATION_SPEC_NOT_VENUE_HISTORY')
    except (KeyError,TypeError,ValueError,ArithmeticError,IndexError):return dict(result,reason='MALFORMED_TERMINAL')


def read_manifest(root,manifest):
    entries=[]; seen=set(); t=-1
    for line in manifest.read_text().splitlines():
        sha,blob=line.split()
        if not SHA.fullmatch(sha) or not SHA.fullmatch(blob) or sha in seen:raise ValueError('manifest')
        b=(root/(sha+'.json')).read_bytes()
        if sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()!=blob:raise ValueError('blob mismatch')
        s=json.loads(b)
        if s['mode']!='PAPER' or s['ledger']!=C.LEDGER or type(s['updated']) is not int or t>=s['updated'] or set(s['rows'])!=set(C.SYMBOLS):raise ValueError('identity/time')
        seen.add(sha);t=s['updated'];entries.append((sha,blob,s))
    return entries


def audit(entries):
    """Verify out-of-time native ledger transitions, not counterfactual paths."""
    if len(entries)<2:raise ValueError('insufficient observations')
    if any(b[2]['updated']-a[2]['updated']!=C.CYCLE_SECONDS for a,b in zip(entries,entries[1:])):raise ValueError('noncontiguous native replay')
    counts=Counter();bad=[];entry_points=[];close_points=[];credit_events=[]; peak=0.;minfree=None
    for i,(sha,blob,s) in enumerate(entries):
        held=list(s['positions'].values());keys=[key(p) for p in held];closed_keys=[key(p) for p in s['closed']]
        amounts=account(s['closed'],held,credited(s));counts['observations']+=1;counts['slots_'+str(len(held))]+=1
        flags=[]
        if len(keys)!=len(set(keys)) or len(set(p['symbol'] for p in held))!=len(keys) or len(closed_keys)!=len(set(closed_keys)) or set(keys)&set(closed_keys):flags.append('POSITION_IDENTITY')
        if len(keys)>C.SLOTS or amounts['risk']>C.RISK_CAP+1e-8 or any(not C.RISK_MIN-1e-8<=p['risk']<=C.RISK_MAX+1e-8 or not 0<p['leverage']<=C.LEVERAGE for p in held):flags.append('RISK_OR_SLOTS')
        if any(not close(v,s['stats'].get(k)) for k,v in amounts.items()):flags.append('ACCOUNT_ARITHMETIC')
        if any(not funds_asof(p,p['checked']) for p in held):flags.append('FUNDING_LEDGER')
        if amounts['free']<0:counts['negative_free_mark_observations']+=1
        if flags:bad.append(dict(sha=sha,flags=flags))
        peak=max(peak,amounts['risk']);minfree=amounts['free'] if minfree is None else min(minfree,amounts['free'])
        if not i:continue
        a=entries[i-1][2]; previous=a['positions']; pc=len(a['closed'])
        if s['closed'][:pc]!=a['closed']:raise ValueError('ledger history rewritten')
        if CREDIT in a and s.get(CREDIT)!=a[CREDIT]:raise ValueError('credit mutated')
        if CREDIT not in a and CREDIT in s:credit_events.append(dict(sha=sha,receipt=s[CREDIT]))
        nc=s['closed'][pc:]
        for p in nc:
            prior=previous.get(p['symbol']);counts['new_recorded_closures']+=1
            point=close_witness(p,prior,s['rows'][p['symbol']]['quote'],s['rows'][p['symbol']]['data_quality']['decision_timestamp'],a['rows'][p['symbol']])
            point['sha']=sha;point['recorded_net']=p['net'];point['left_censored_entry']=p['opened']<=entries[0][2]['updated'];close_points.append(point)
            if point['state']=='MISMATCH' or point.get('net_fields_match') is False or point.get('funding_ledger_match') is False:bad.append(dict(sha=sha,flags=['TERMINAL_ECONOMIC_MISMATCH']))
        disappeared={key(p) for p in previous.values()}-set(keys)
        if not disappeared<=set(key(p) for p in nc):raise ValueError('unexplained disappeared position')
        old_ids={key(p) for p in previous.values()};new=[p for p in held if key(p) not in old_ids]
        old=[p for p in held if key(p) in old_ids]
        # Every survivor mark is from this cycle, because management precedes
        # admission. Credit is applied *after* admission, so use prior cash.
        ordered=sorted(new,key=lambda p:p['signal'].get('execution_review',{}).get('at',float('inf')))
        if len(ordered)>1 and len({p['signal'].get('execution_review',{}).get('at') for p in ordered})!=len(ordered):raise ValueError('ambiguous admission order')
        for p in ordered:
            counts['new_recorded_admissions']+=1
            if p['entry_cycle']!=s['updated'] or p['symbol'] in {q['symbol'] for q in nc}:raise ValueError('non-native entry cycle/close collision')
            free=account(s['closed'],old,credited(a))['free'];r=entry_witness(p,s['rows'][p['symbol']]['quote'],free);r['sha']=sha
            r['portfolio_risk_after']=sum(q['risk'] for q in old)+p['risk'];r['slots_after']=len(old)+1
            if r['portfolio_risk_after']>C.RISK_CAP+1e-8 or r['slots_after']>C.SLOTS:raise ValueError('admission cap')
            entry_points.append(r);old.append(p)
            if r['state']=='MISMATCH':bad.append(dict(sha=sha,flags=['ENTRY_ECONOMIC_MISMATCH']))
    return dict(scope='NATIVE_PAPER_LEDGER_POINT_RECONCILIATION_NOT_EXECUTION_BACKTEST',
        first_sha=entries[0][0],last_sha=entries[-1][0],start=entries[0][2]['updated'],end=entries[-1][2]['updated'],
        counts=dict(counts),risk_peak=peak,min_recorded_free=minfree,violations=bad,credit_receipts=credit_events,
        actual_entries=entry_points,actual_closures=close_points,anchored_history=entries[0][2]['stats']['trades'],final_trades=entries[-1][2]['stats']['trades'],
        full_independent_execution_replay={'status':'UNKNOWN','n':None,'pf':None,'wr':None,'ev':None,'mdd':None,'reason':['NO_CONTINUOUS_VERIFIED_MARKET_PATH','NO_EFFECTIVE_DATED_CONTRACT_HISTORY','NO_PROVIDER_COMPLETE_FUNDING_SCHEDULE']})


def bar_touch(p, bar, received_ms, cutoff_ms, step=60):
    """Chart-only conservative ordering, never generates a closure/P&L label."""
    try:
        t,o,h,l,c=bar
        if type(t) is not int or type(step) is not int or step<=0 or t%step or not all(numeric(v) for v in (o,h,l,c)) or not 0<l<=min(o,c)<=max(o,c)<=h or not (t+step)*1000<=received_ms<=cutoff_ms:return 'UNRESOLVED_BAR'
        if not all(type(v) is int and v>0 for v in (received_ms,cutoff_ms)) or type(p.get('side')) is not int or p['side'] not in (-1,1) or not all(numeric(p.get(k)) and p[k]>0 for k in ('entry','sl','tp','opened')) or p['side']*(p['tp']-p['entry'])<=0 or p['side']*(p['tp']-p['sl'])<=0:return 'UNRESOLVED_BAR'
        s=p['side']
        if s*(p['entry']-p['sl'])<=0 and not (p.get('stop_reason') in ('BE_STOP','PROFIT_LOCK_STOP') and numeric(p.get('initial_sl')) and p['initial_sl']>0 and s*(p['entry']-p['initial_sl'])>0 and s*(p['sl']-p['initial_sl'])>0):return 'UNRESOLVED_BAR'
        if t<=p['opened']:return 'ENTRY_BAR_UNRESOLVED'
        stop=s*((l if s>0 else h)-p['sl'])<=0;target=s*((h if s>0 else l)-p['tp'])>=0
        if stop and target:return 'STOP_FIRST_CHART_PROXY'
        if stop:return 'STOP_TOUCH_CHART_PROXY'
        if target:return 'TP_TOUCH_CHART_PROXY'
        return 'NO_LEVEL_TOUCH_CHART_PROXY'
    except (KeyError,TypeError,ValueError):return 'UNRESOLVED_BAR'


def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--manifest',type=Path,required=True);a=p.parse_args()
    out=audit(read_manifest(a.root,a.manifest));out['manifest_sha256']=sha256(a.manifest.read_bytes()).hexdigest();print(json.dumps(out,allow_nan=False,indent=2))


if __name__=='__main__':main()
