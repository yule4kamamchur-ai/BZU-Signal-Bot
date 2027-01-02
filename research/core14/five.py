"""Read-only first-sighting audit of the native Five M1 delta baseline."""
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from hashlib import sha256
import json
import math
import subprocess

FIRST = 'c69419b4bd7ec618fe03c2f3179cc3358dd436a7'
LAST = '64e71e597affa83d942afc1450bc3c734aa9ffb9'
REV = '3ba3992c30a78f50f454b471df32c8edd60d5a69'
NS = 'moon_passive_data_proof_v1'


def git(*args):
    return subprocess.check_output(['git', *args])


def snapshots():
    history = git('rev-list','--reverse','--first-parent',FIRST+'^..'+LAST).decode().split()
    if history[0]!=FIRST or history[-1]!=LAST:
        raise ValueError('fetch pinned state commits and parent')
    for sha in history:
        s=json.loads(git('show',sha+':zenalgo_state.json'))
        pairs={}
        for symbol,proof in s[NS].items():
            d=s['rows'][symbol]
            pairs[symbol]=(proof,s['measurements'][symbol],d['quote']['contract'],
                           int(d['data_quality']['decision_timestamp']*1000),
                           d['suite']['modules']['Five Elements']['metrics']['z']['delta'])
        yield s['updated'],s['revision_sha'],pairs


def numeric(x):
    return type(x) in (float,int) and math.isfinite(x)


def close(a,b):
    return numeric(a) and numeric(b) and math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-9)


def stamp(x):
    return type(x) is int and 0<x<2**53


def raw_delta(k,row,receipt,contract,cut):
    """Re-sum distinct signed prints in base units. No imported strategy code."""
    if not isinstance(receipt,dict) or 'prints' not in receipt:
        return None
    try:
        body={key:v for key,v in receipt.items() if key!='sha256'}
        digest=sha256(json.dumps(body,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        end=row['at']*1000
        prices=row['ohlcv']
        clocks=[receipt[x] for x in ('m1_received_ms','deals_received_ms','native_known_ms')]
        seen=receipt['observed_ms']
        if (receipt['sha256']!=digest or receipt['symbol']!=k or receipt['minute']!=row['at']-60
                or receipt['contract']!=contract or not numeric(contract) or contract<=0
                or prices!=receipt['ohlcv'] or receipt['native_strict'] is not True
                or 'source' in receipt or 'ws' in receipt or row.get('disputed')
                or row.get('reason') or row['valid'] is not True or not stamp(cut) or not stamp(seen)
                or not all(stamp(t) and end<=t<=seen<=cut for t in clocks)
                or not stamp(row['known_ms']) or not clocks[-1]<=row['known_ms']<=cut
                or not stamp(row['flow_received_ms']) or row['flow_received_ms']>row['known_ms']):
            return None
        ids=set()
        buy,sell=[],[]
        for ident,at,side,qty,px in receipt['prints']:
            if (not isinstance(ident,str) or not ident.strip() or ident in ids or len(ident)>128
                    or not stamp(at) or not end-60000<=at<end or type(side) is not int
                    or side not in (1,2) or not numeric(qty) or qty<=0
                    or not numeric(px) or not 0<prices[2]<=px<=prices[1]):
                return None
            ids.add(ident)
            (buy if side==1 else sell).append(qty)
        b,s=math.fsum(buy),math.fsum(sell)
        if (type(row['trades']) is int and 10<=len(ids)==row['trades']<=1000
                and close(b,row['buy']) and close(s,row['sell']) and close(b+s,prices[4])
                and abs(b-s)>prices[4]*1e-10 and close(b-s,row['delta'])):
            return b-s,ids
    except (KeyError,ValueError,TypeError,OverflowError,IndexError):
        pass
    return None


def normalize(prior,current):
    if not 24<=len(prior)<=30 or not all(numeric(v) for v in prior+[current]):
        return None
    with localcontext() as ctx:
        ctx.prec=40
        values=[Decimal(str(x)) for x in prior]
        m=sum(values)/len(values)
        var=sum((x-m)**2 for x in values)/len(values)
        if var:
            return float((Decimal(str(current))-m)/var.sqrt())


def baseline(h):
    if not h or any(a['at']>=b['at'] for a,b in zip(h,h[1:])):
        raise ValueError('unsorted or duplicate minute')
    return [r for r in h[:-1] if numeric(r.get('delta'))][-30:]


def replay(k,window,archive,contract,cut):
    ids=set()
    series=[]
    for row in window:
        item=archive.get(row['at'])
        if not item:
            return None
        rec,first_cut=item
        if not stamp(first_cut) or first_cut>cut or rec.get('observed_ms')!=first_cut:
            return None
        result=raw_delta(k,row,rec,contract,cut)
        if not result or ids.intersection(result[1]):
            return None
        ids.update(result[1])
        series.append(result[0])
    return normalize(series[:-1],series[-1])


def binding_reason(k,h,t,proof,cut,original):
    # Use the actual binding checker solely to attribute missing PR65 evidence.
    # The separate calculation of z above has no production dependencies.
    from zenalgo_passive_data import _verified
    rec=proof['five'].get(str(t))
    i=next(i for i,r in enumerate(h) if r['at']==t)
    if not rec or 'd' not in rec[1]:
        return 'evicted'
    if _verified(k,h[i],h[:i],'delta',rec,cut):
        return 'retained'
    group=h[max(0,i-13):i+1]
    if len(group)!=14 or [x['at'] for x in group]!=[x['at'] for x in original]:
        return 'group_incomplete'
    if any(x.get('known_ms',0)>t*1000+rec[0] for x in group):
        if any(a.get('ohlcv')!=b.get('ohlcv') or a.get('trades')!=b.get('trades')
               or a.get('valid')!=b.get('valid') or a.get('reason')!=b.get('reason')
               or any(not close(a.get(field),b.get(field)) for field in ('buy','sell','delta'))
               for a,b in zip(group,original)):
            return 'later_economic_change'
        if any((a.get('via'),a.get('stream'))!=(b.get('via'),b.get('stream'))
               for a,b in zip(group,original)):
            return 'later_source_same_values'
        return 'later_clock_same_values'
    return 'other_changed_binding'


def minute_receipts(stored):
    """Read #65 and bounded #71. Never mistake unavailable decoding for missing IDs."""
    if not isinstance(stored,dict):
        raise ValueError('invalid minute table')
    if '_minutes_zlib_v1' not in stored:
        return stored
    try:
        from zenalgo_passive_codec import decode
    except ModuleNotFoundError as exc:
        if exc.name!='zenalgo_passive_codec':
            raise
        raise ValueError('compressed evidence requires the PR71 decoder') from exc
    from zenalgo_passive_oi import MAX_SYMBOL_BYTES, MAX_MINUTES
    return decode(stored,MAX_SYMBOL_BYTES,MAX_MINUTES)


def evaluate(stream):
    archive=defaultdict(dict)
    scans=defaultdict(dict)
    counts=defaultdict(Counter)
    last=0
    for at,revision,pairs in stream:
        if revision!=REV or at<=last or len(pairs)!=7:
            raise ValueError('cohort changed')
        last=at
        for k,(proof,h,contract,cut,reported) in pairs.items():
            five=proof['latest']['five']
            bound=five['z_provenance']['delta']
            current=h[-1]['at']
            prior=baseline(h)
            if (not stamp(cut) or current>at or current<=at-60 or current!=five['nominal_close'] or cut!=five['decision_ms']
                    or len(prior)!=bound['native_n'] or scans[k] and current!=max(scans[k])+120):
                raise ValueError('inconsistent sample')
            acc=counts[k]
            acc['scans']+=1
            acc['strict_current_binding']+=bound['current_bound']
            acc['native_z_bound']+=bound['matches_reported']
            acc['other_four_bound']+=all(v['matches_reported'] for f,v in five['z_provenance'].items() if f!='delta')
            # First sight at a real scan, without inventing an intermediate decision.
            previous=max(scans[k],default=current-120)
            minutes=minute_receipts(proof['oi']['minutes'])
            for r in h:
                t=r['at']
                rec=minutes.get(str(t-60),{})
                if previous<t<=current and numeric(r.get('delta')):
                    acc['first_numeric_m1']+=1
                    if rec.get('observed_ms')==cut and raw_delta(k,r,rec,contract,cut):
                        archive[k][t]=(rec,cut)
                        acc['first_raw_m1']+=1
                if t in archive[k] and (rec.get('status')=='CONFLICT' or r.get('disputed')
                           or r.get('reason') in ('CONFLICT_ID','SOURCE_DISAGREEMENT')
                           or 'prints' in rec and rec['prints']!=archive[k][t][0]['prints']):
                    del archive[k][t]
            scans[k][current]=h[-14:] if bound['current_bound'] else None
            if reported is None:
                acc['z_missing']+=1
                continue
            acc['numeric_z']+=1
            acc['sample_positions']+=len(prior)
            acc['still_bound']+=bound['bound_n']
            historical=kept=0
            for r in prior:
                t=r['at']
                if t<min(scans[k]):
                    acc['pre_window']+=1
                elif t not in scans[k]:
                    acc['between_scans']+=1
                elif not scans[k][t]:
                    acc['unbound_at_scan']+=1
                else:
                    historical+=1
                    reason=binding_reason(k,h,t,proof,cut,scans[k][t])
                    if reason=='retained':
                        kept+=1
                    else:
                        acc[reason]+=1
            if historical<bound['bound_n'] or kept!=bound['bound_n']:
                raise ValueError('unexpected prior binding')
            acc['bound_then_lost']+=historical-bound['bound_n']
            acc['with_between_scan_sample']+=any(min(scans[k])<r['at'] and r['at'] not in scans[k] for r in prior)
            actual=replay(k,prior+[h[-1]],archive[k],contract,cut)
            if actual is not None:
                acc['raw_z_matched' if close(actual,reported) else 'raw_z_mismatch']+=1
            else:
                acc['raw_z_incomplete']+=1
    for c in counts.values():
        if (c['sample_positions']!=sum(c[x] for x in ('between_scans','bound_then_lost','pre_window',
                                                      'still_bound','unbound_at_scan'))
                or c['numeric_z']!=c['raw_z_incomplete']+c['raw_z_matched']+c['raw_z_mismatch']):
            raise ValueError('incomplete attribution')
    return dict(first=FIRST,last=LAST,main=REV,totals=sum(counts.values(),Counter()),by_symbol=counts)


if __name__=='__main__':
    print(json.dumps(evaluate(snapshots()),indent=2,sort_keys=True))
