"""Immutable post-CORE11 cohort, no provider API or trade changes.
Run with local zenalgo-state Git history containing END and PRIOR.
"""
from collections import Counter, defaultdict
import hashlib
import json
import math
import statistics
import subprocess
from pathlib import Path
import sys
from zenalgo_receipts import exact_minute
import zenalgo_config as C

PRIOR='0de0fc8ac15da8fd9a605ed551b787b251520e86'
END='bf4480a6fd336e455efd3cde96cb7c6a7bec357b'


def git(*argv):
    return subprocess.check_output(['git',*argv])


def finite(x):return type(x) in (int,float) and math.isfinite(x)


def evaluate(s):
    result={}
    for symbol,row in s['rows'].items():
        end=row['trigger_bar']+60;tape=row['suite']['tape'];core=row['core'];w=row['suite'].get('windows',{}).get('14',{});m=row['suite']['modules']['Five Elements']['metrics'];cut=row['data_quality']['decision_timestamp']*1000
        known=tape.get('known_ms');exact=exact_minute(tape,end) is not None and finite(known) and end*1000<=known<=cut
        strict=bool(exact and tape.get('valid'))
        strict_native=core.get('basis')=='DEALS_14_OI'
        w_ok=(w.get('end')==end and not w.get('reason') and w.get('minutes')==14 and all(finite(w.get(k)) for k in ('buy','sell','delta','unmatched')) and min(w['buy'],w['sell'],w['unmatched'])>=0 and math.isclose(w['buy']-w['sell'],w['delta'],abs_tol=1e-8,rel_tol=1e-10))
        numeric=all(finite(m.get('z',{}).get(k)) for k in ('delta','volume','oi','basis','stable'))
        result[symbol]=dict(n=1,exact_m1=int(exact),strict_m1=int(strict),low_count=int(tape.get('reason')=='LOW_COUNT'),native_strict_delta14_oi=int(strict_native),reported_exact_aggregate14=int(w_ok),native_oi_valid=int(bool(row.get('oi',{}).get('valid'))),ws_latest=int(tape.get('via')=='WS'),five_numeric=int(numeric),five_independent_exact_proof_present=int(m.get('research_v6_market_sources',{}).get('independent_exact_oi_flow')=='VERIFIED' and m.get('research_v6_market_sources',{}).get('combined_current_factor_clock_count')==5))
    return result


def audit(directory=None):
    history=git('rev-list','--reverse',PRIOR+'..'+END).decode().splitlines()
    if not history:raise ValueError('empty history')
    cohorts=defaultdict(lambda:defaultdict(Counter));manifest=[];excluded=[];scan=[];errors=Counter();last=None;prev=None;ordered=True
    for sha in history:
        raw=(Path(directory)/(sha+'.json')).read_bytes() if directory else git('show',sha+':zenalgo_state.json')
        if directory:
            # Bind extracted bytes to the immutable Git tree.
            obj=git('ls-tree',sha,'zenalgo_state.json').decode().split()[2]
            actual=hashlib.sha1(('blob '+str(len(raw))+'\0').encode()+raw).hexdigest()
            if obj!=actual:raise ValueError('immutable blob mismatch '+sha)
        s=json.loads(raw)
        if s.get('handoff'):
            excluded.append(dict(sha=sha,ts=s['updated'],reason='HANDOFF_NOT_ORDINARY_SCAN'));continue
        if set(s.get('rows',{}))!=set(C.SYMBOLS):raise ValueError('universe mismatch')
        ts=s['updated'];ordered=ordered and (prev is None or ts>prev);prev=ts
        counts=evaluate(s);cohort=cohorts[s['revision_sha']]
        for sym,v in counts.items():cohort[sym].update(v)
        manifest.append(dict(sha=sha,ts=ts,source=s['revision_sha'],sha256=hashlib.sha256(raw).hexdigest()));scan.append(s['health']['scan_seconds']);errors['http429']+=s['health']['http429'];last=s
    if not ordered:raise ValueError('nonmonotone native scans')
    return dict(scope='Native read-only point-in-time evidence; no new activated coverage or exact raw quote-interval OI certification. Five numeric is not independent source clock proof. Raw source archives not persisted on these revisions.',prior=PRIOR,end=END,cohorts={k:{'by_asset':{sym:dict(v) for sym,v in q.items()},'total':{name:sum(v[name] for v in q.values()) for name in next(iter(q.values()))}} for k,q in cohorts.items()},manifest=manifest,excluded=excluded,scan=dict(n=len(scan),median_s=statistics.median(scan),p95_s=sorted(scan)[math.ceil(.95*len(scan))-1],max_s=max(scan)),errors=dict(errors),latest=dict(balance=last['stats']['balance'],equity=last['stats']['equity'],trades=len(last['closed']),closed_net=sum(x['net'] for x in last['closed']),risk=last['stats']['risk'],open_count=len(last['positions'])))

if __name__=='__main__':print(json.dumps(audit(sys.argv[1] if len(sys.argv)>1 else None),indent=2))
