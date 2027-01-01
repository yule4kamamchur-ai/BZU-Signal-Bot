"""Prospective decision-bound Five Elements evidence, never a trading consumer.

The v6 market receipts deliberately retain hashes, not the original raw pages.
This layer binds each *recorded observation* to its own original decision and
ledger economics, and never claims to authenticate missing exchange data.
"""
import hashlib
import json
import math
import os
from statistics import mean, pstdev

import zenalgo_config as C
from zenalgo_fast_source import clock
from zenalgo_flow_clock import finite_numeric, economic_proof, payload
from zenalgo_market_receipts import received_ms, wire_ms

FLAG = 'MOON_FIVE_CAUSAL_SEQUENCE'
METRIC = 'research_v7_causal_sequence'
RECEIPT = 'five_sequence_receipt'
FIELDS = ('volume', 'delta', 'oi', 'basis', 'stable')
MARKET = ('volume', 'basis', 'stable')


def enabled():
    return os.environ.get(FLAG) == '1'


def prefix(history, end):
    """Use only eligible chronological unique minutes, no future repair."""
    if type(end) is not int or end<=0 or end%60 or not isinstance(history,list):
        return None,'INVALID_HISTORY_TIMESTAMP'
    rows=[]
    for row in history:
        if not isinstance(row,dict):return None,'INVALID_HISTORY_TIMESTAMP'
        at=row.get('at')
        if type(at) is not int or at<=0:return None,'INVALID_HISTORY_TIMESTAMP'
        if at>end:continue
        if at%60:return None,'INVALID_HISTORY_TIMESTAMP'
        rows.append(row)
    if sum(r['at']==end for r in rows)!=1:
        return None,'CURRENT_RECEIPT_MISSING_OR_DUPLICATE'
    if any(a['at']>=b['at'] for a,b in zip(rows,rows[1:])):
        return None,'INVALID_HISTORY_ORDER'
    return rows,None


def rejected(metrics,history,end,reason):
    # A malformed eligible history cannot leave a newly presented current
    # proof claiming all prior distribution clocks are present.
    for row in history if isinstance(history,list) else []:
        if isinstance(row,dict) and row.get('at')==end:
            row.pop(RECEIPT,None)
            row.pop('five_market_receipt',None)
    metrics['research_v6_market_sources']={'status':reason}
    metrics[METRIC]={'status':reason,'authority':'DIAGNOSTIC_ONLY',
                     'independent_exact_oi_flow':'UNKNOWN'}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _bind(symbol,row,field,decision,known,source,body):
    if not (clock(decision) and clock(known) and row['at']*1000<=known<=decision
            and finite_numeric(row.get(field))):return None
    result=dict(known_ms=known,source=source)
    result['sha256']=fingerprint([symbol,row['at'],decision,field,row[field],known,source,body])
    return result


def _quote_point(row,cut):
    # Existing OI point can lack ticker_price when exact OI diagnostic was OFF.
    # The source claim is therefore only a nominal *point*, never exact flow.
    if not finite_numeric(row.get('oi')) or row['oi']<=0:return None
    ex=wire_ms(row.get('exchange_time'));rec=received_ms(row.get('received'))
    if ex is None or rec is None or not ex<=rec<=cut:return None
    return [row['at'],row['oi'],ex,rec]


def _body(symbol,row,field,decision,source,prior):
    if field in MARKET:
        from zenalgo_five_market_proof import _recorded_clock
        if source!='MARKET_CACHE_RECORDED' or not _recorded_clock(row,field,decision,symbol):return None,None
        proof=row['five_market_receipt'][field]
        # Recompute binding against the exact recorded source fields (including
        # original source digest). This detects accidental subsequent mutation,
        # not a forged exchange page or hash supplied with no original raw data.
        return proof['actual_known_ms'],proof
    if field=='delta':
        if source!='STRICT_DELTA14_RECORDED':return None,None
        # The native strict-window witness consists of 14 exact, contiguous
        # observed minutes. Retain a compact fingerprint of all 14 source
        # receipts, not only the final row or its earliest clock.
        group=prior[-C.DELTA_LENGTH+1:]+[row]
        if len(group)!=C.DELTA_LENGTH or any(b['at']-a['at']!=60 for a,b in zip(group,group[1:])):
            return None,None
        proofs=[];clocks=[]
        for r in group:
            proof=economic_proof(r)
            if proof is None or r.get('valid') is not True or r.get('reason') or r.get('disputed'):
                return None,None
            known,recv=proof.get('known_ms'),proof.get('received_ms')
            if not clock(known) or not clock(recv) or not recv<=known<=decision:return None,None
            proofs.append([payload(r),proof]);clocks.append(known)
        return max(clocks),proofs
    if field=='oi':
        if source!='CLOCKED_QUOTE_PAIR_NOT_CONTINUOUS':return None,None
        a=next((r for r in reversed(prior) if finite_numeric(r.get('oi'))),None)
        if a is None:return None,None
        previous=_quote_point(a,decision);current=_quote_point(row,decision)
        if (previous is None or current is None or not previous[2]<current[2] or
                previous[3]>current[3] or current[2]-previous[2]>C.MAX_OI_GAP*1000):return None,None
        return current[3],[previous,current]
    return None,None


def _new_receipt(symbol,row,prior,cutoff,old):
    fields={}
    existing=old.get('source',{})
    for field in FIELDS:
        if field=='oi':
            # A point-pair receipt is insufficient for exact aligned OI flow.
            if existing.get('oi',{}).get('status')!='CLOCKED_QUOTE_PAIR_NOT_CONTINUOUS':continue
            source='CLOCKED_QUOTE_PAIR_NOT_CONTINUOUS'
        elif field=='delta':
            # The existing strict-window witness must have been present at this
            # *decision*. A later repaired row cannot create the earlier claim.
            if existing.get('delta',{}).get('status')!='EXACT_STRICT_WINDOWS_CLOCKED':continue
            source='STRICT_DELTA14_RECORDED'
        else:source='MARKET_CACHE_RECORDED'
        known,body=_body(symbol,row,field,cutoff,source,prior)
        if body is not None:
            bound=_bind(symbol,row,field,cutoff,known,source,body)
            if bound is not None:fields[field]=bound
    return dict(version=1,symbol=symbol,nominal_close=row['at'],decision_ms=cutoff,fields=fields)


def _verified(symbol,row,field,prior,cutoff):
    receipt=row.get(RECEIPT)
    if not isinstance(receipt,dict):return None
    if (receipt.get('version')!=1 or receipt.get('symbol')!=symbol or
            receipt.get('nominal_close')!=row['at'] or not clock(receipt.get('decision_ms')) or
            not row['at']*1000<=receipt['decision_ms']<=cutoff or
            not isinstance(receipt.get('fields'),dict)):return None
    stored=receipt['fields'].get(field)
    if not isinstance(stored,dict):return None
    known,body=_body(symbol,row,field,receipt['decision_ms'],stored.get('source'),prior)
    if body is None:return None
    actual=_bind(symbol,row,field,receipt['decision_ms'],known,stored.get('source'),body)
    return stored if actual==stored else None


def _z(value,rows,field):
    if not finite_numeric(value) or len(rows)<C.MIN_BASIS_SAMPLES:return None
    vals=[r[field] for r in rows];sd=pstdev(vals)
    return (value-mean(vals))/sd if sd else None


def attach(symbol,metrics,eligible,cutoff,old):
    """Attach v7 only after current v6 receipts were generated at this cutoff."""
    current=eligible[-1]
    current.pop(RECEIPT,None)
    try:
        receipt=_new_receipt(symbol,current,eligible[:-1],cutoff,old)
        if receipt['fields']:current[RECEIPT]=receipt
        rows=eligible[:-1];proof={}
        for field in FIELDS:
            native=[(i,r) for i,r in enumerate(rows) if finite_numeric(r.get(field))][-C.BASIS_WINDOW:]
            clocked=[r for i,r in native if _verified(symbol,r,field,rows[:i],cutoff) is not None]
            current_clocked=_verified(symbol,current,field,rows,cutoff) is not None
            all_clocked=bool(current_clocked and len(native)>=C.MIN_BASIS_SAMPLES and len(clocked)==len(native))
            strict_z=_z(current.get(field),clocked,field) if all_clocked else None
            reported=metrics.get('z',{}).get(field)
            matches=bool(all_clocked and finite_numeric(strict_z) and finite_numeric(reported) and
                         math.isclose(strict_z,reported,rel_tol=1e-10,abs_tol=1e-9))
            proof[field]=dict(native_n=len(native),decision_bound_n=len(clocked),current_bound=current_clocked,
                entire_native_distribution_bound=all_clocked,verified_native_z=strict_z if matches else None,
                matches_reported=matches)
        metrics[METRIC]=dict(status='OBSERVED_NOT_ADMISSION',authority='RECORDED_CAUSAL_DIAGNOSTIC_ONLY',
            decision_ms=cutoff,nominal_close=current['at'],bound_current_count=len(receipt['fields']),
            recorded_full_native_z_count=sum(x['matches_reported'] for x in proof.values()),
            independent_exact_oi_flow='UNKNOWN',independent_five_sequence='UNKNOWN',
            raw_historical_source_authentication='UNKNOWN',z_provenance=proof)
    except Exception:
        current.pop(RECEIPT,None)
        metrics[METRIC]={'status':'DIAGNOSTIC_ERROR','independent_exact_oi_flow':'UNKNOWN',
                         'independent_five_sequence':'UNKNOWN'}
