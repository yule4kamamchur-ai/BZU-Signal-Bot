#!/usr/bin/env python3
"""Read-only audit of immutable native state files (no exchange/API calls).

Usage: python research/mike_core10/market_audit.py /path/to/verified/snapshots
Each file is named <commitSHA>.json. Its blob SHA is checked against frozen
market_manifest.txt; the original source commit is not altered.
"""
import collections
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from zenalgo_evidence import window
from zenalgo_receipts import exact_minute
from zenalgo_flow_clock import retain, equivalent, payload

BASE = '3eb89f2e0954e7eb163ae27aed4096df79e953e8'
WINDOWS = (1, 2, 3, 5, 14)
MANIFEST = pathlib.Path(__file__).with_name('market_manifest.txt')


def audit(directory):
    manifest = [line.split() for line in MANIFEST.read_text().splitlines()]
    snapshots = []
    for sha, blob in manifest:
        raw = (directory / f'{sha}.json').read_bytes()
        digest = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\x00' + raw).hexdigest()
        if digest != blob:
            raise ValueError('blob mismatch '+sha)
        s = json.loads(raw)
        if s.get('revision_sha') != BASE or s.get('handoff'):
            raise ValueError('wrong snapshot '+sha)
        snapshots.append((sha,s))
    snapshots.sort(key=lambda x:x[1]['updated'])
    stamps = [s['updated'] for _,s in snapshots]
    if len(stamps) != len(set(stamps)) or any(b-a !=120 for a,b in zip(stamps,stamps[1:])):
        raise ValueError('nonconsecutive')
    counts=collections.Counter(); per=collections.defaultdict(collections.Counter)
    windows=collections.defaultdict(collections.Counter); momentum=collections.Counter()
    old={}; shifts=collections.Counter(); mismatches=[]; momentum_checks={}
    for sha,s in snapshots:
        counts['cycles']+=1
        for k,d in s['rows'].items():
            counts['rows']+=1; p=per[k]; suite=d['suite']; t=suite['tape']; end=d['trigger_bar']+60
            delta=suite['modules']['Delta']['metrics']['research_v2']
            five=suite['modules']['Five Elements']['metrics']['research_v2']
            m5=suite['modules']['Heavy Delta']['metrics']['research_v2']
            cut=d['data_quality']['decision_timestamp']*1000
            exact=exact_minute(t,end) is not None
            for name,yes in [('strict_m1',t['valid']),('exact_m1',exact),
                    ('thin_exact_m1',not t['valid'] and exact),
                    ('strict_delta14',delta['actual14'] is not None),
                    ('strict_m5',m5['actual_m5'] is not None),
                    ('spot_perp_pair',suite['modules']['Bender']['metrics']['research_v2']['agreement'] is not None),
                    ('five_complete',five['coverage']==5),('oi_valid',d['oi']['valid']),
                    ('core_DEALS',d['core']['basis']=='DEALS_14_OI')]:
                if yes:counts[name]+=1;p[name]+=1
            for name in ('fallback_reason',):counts['fallback/'+str(d['core'][name])]+=1
            counts['macro/'+d['macro']['tag']]+=1
            counts['quality/'+d['data_quality']['quality']]+=1
            for n,x in suite['windows'].items():
                windows[n][x['reason'] or 'PASS']+=1
                causal=window(s['measurements'][k],end,int(n),cutoff_ms=cut)
                if causal!=x:
                    mismatches.append(dict(sha=sha,symbol=k,window=n,old=x,new=causal,
                        unknown=[r['at'] for r in s['measurements'][k] if
                            end-60*(int(n)-1)<=r['at']<=end and r.get('known_ms') is None]))
            for branch,rec in s.get('momentum_events',{}).get(k,{}).items():
                for name in ('sequence_ready','paths','after_timing','common'):
                    if rec.get(name):momentum[f'{branch}/{name}']+=1
            if t.get('known_ms') is None:counts['current_unknown_clock']+=1
            elif t['known_ms']>cut:counts['current_future_clock']+=1
            for side in ('-1','1'):
                checks=d['engine']['sides'][side]['checks']['Momentum Scalp']
                stage=s.get('momentum_events',{}).get(k,{}).get(side+'/1',{})
                if len(checks)==1 and stage.get('last') is not None:
                    momentum_checks[(k,side,stage['last'])]=checks[0]['missing']
            for r in s['measurements'][k]:
                key=k,r['at']; prev=old.get(key,{}); current=dict(r)
                if prev and prev.get('known_ms')!=current.get('known_ms'):
                    shifts['clock_changed']+=1
                    if equivalent(payload(prev),payload(current)):
                        shifts['same_exact_economics']+=1
                        shifts[f"{prev.get('via')}/{prev.get('stream')}->{current.get('via')}/{current.get('stream')}"]+=1
                    else:shifts['different_or_unknown']+=1
                proof=retain(prev,current)
                if proof is not None:current['economic_receipt']=proof
                old[key]=current
    final=snapshots[-1][1]
    restored=collections.defaultdict(collections.Counter)
    for sha,s in snapshots:
        for k,d in s['rows'].items():
            cut=d['data_quality']['decision_timestamp']*1000; end=d['trigger_bar']+60
            old_rows=s['measurements'][k]
            final_rows=final['measurements'][k]
            reconstructed=[old[k,r['at']] for r in final_rows]
            for n in WINDOWS:
                asof=window(old_rows,end,n,cutoff_ms=cut)
                if asof['reason'] is not None:continue
                restored[str(n)]['asof_pass']+=1
                later=window(final_rows,end,n,cutoff_ms=cut)
                if later['reason'] is None:continue
                restored[str(n)]['later_'+later['reason']]+=1
                econ=window(reconstructed,end,n,cutoff_ms=cut,economics=True)
                if econ['reason'] is None and abs(econ['delta']-asof['delta'])<=1e-8*max(1,abs(asof['delta'])):
                    restored[str(n)]['restored_same_delta']+=1
                else:restored[str(n)]['remaining_'+str(econ['reason'])]+=1
    momentum_missing=collections.Counter()
    for m in momentum_checks.values():momentum_missing.update(m)
    return dict(base=BASE,first=stamps[0],last=stamps[-1],first_sha=snapshots[0][0],last_sha=snapshots[-1][0],
                counts=dict(counts),per_symbol={k:dict(v) for k,v in per.items()},
                windows={k:dict(v) for k,v in windows.items()},momentum=dict(momentum),clock_changes=dict(shifts),
                momentum_unique_m5=dict(n=len(momentum_checks),ready=sum(not m for m in momentum_checks.values()),
                    missing=dict(momentum_missing),note='latest observed check per symbol, side, closed M5; overlapping labels'),
                native_cutoff_mismatches=mismatches,retrospective_clock_loss={k:dict(v) for k,v in restored.items()},
                # This reconstruction is a counterfactual replay of a diagnostic
                # on immutable earlier records, not a repaired active ledger.
                mode='RESEARCH_ONLY',new_exchange_GET=0)

if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit(__doc__)
    print(json.dumps(audit(pathlib.Path(sys.argv[1])),indent=2,ensure_ascii=False,sort_keys=True,allow_nan=False))
