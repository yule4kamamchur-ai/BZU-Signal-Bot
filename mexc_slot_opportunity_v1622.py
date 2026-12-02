"""Admission-time Shadow competition ledger, independent of the active learner.
All alternatives are sized against the identical pre-placement budget.
A pair is a counterfactual static bracket, not a realised trade or independent sample.
"""
from copy import deepcopy
import math
import json
from mexc_execution_shadow_v162 import M, ready, make_pair, advance_arm, pair_result
from mexc_direction import trigger_age_limit
from mexc_opportunity import objective,cost_r

# Live memory only. Research replay explicitly opts out of historical pruning.
MAX_PENDING=240; MAX_RESOLVED=400; MAX_DECISIONS=200
MAX_LIVE_BYTES=4*1024*1024

def live_bytes(book):
    """UTF-8 bytes as written by the scanner's indent=2 memory writer.
    Includes the enclosing key/object; only this Shadow section, not the full file.
    """
    return len(json.dumps({'slot_opportunity_v1622':book},ensure_ascii=False,indent=2).encode('utf-8'))

def trim_live(book):
    """FIFO retention of settled observations; never discard a pending pair.
    All cumulative counters remain monotonic. Old decisions may be archived
    independently of their pairs (each pair contains its own decision features).
    If legacy pending data alone exceeds the byte budget, pause new admissions
    until resolution frees space rather than destroy unfinished observations.
    """
    counts=book.setdefault('counts',{})
    resolved=book.setdefault('resolved',[]);decisions=book.setdefault('decisions',[])
    def drop(rows,n,key):
        if n>0:
            del rows[:n];counts[key]=counts.get(key,0)+n
    drop(resolved,max(0,len(resolved)-MAX_RESOLVED),'retention_dropped_resolved')
    drop(decisions,max(0,len(decisions)-MAX_DECISIONS),'retention_dropped_decisions')
    # Compute the exact serialized size, including multibyte Ukrainian text.
    # Remove in small batches under pressure instead of serializing the whole
    # book once per discarded record. Prefer the paired results over old
    # standalone decision summaries; both contain the entry-time features.
    size=live_bytes(book)
    while size>MAX_LIVE_BYTES and (decisions or resolved):
        rows,key=(decisions,'retention_dropped_decisions') if decisions else (resolved,'retention_dropped_resolved')
        n=min(len(rows),max(1,min(32,(size-MAX_LIVE_BYTES)//4096)))
        drop(rows,n,key);size=live_bytes(book)
    return size

FEATURES=('score','base_score','rvol','net_rr','net_rr_estimate','rr','reference','retest_level','trail_atr_m5','trail_start_r','trigger_offset','signal_age_sec','alignment_tier','risk_multiplier','local_support','relative_support','funding_regime','meta')

def identity(c):
    return (c.get('symbol'),c.get('signal_id'),c.get('order_type'),c.get('entry'),c.get('stop'),c.get('tp'))

def raw_rank(c,row):
    """Prior-only rank: same formula and passive penalty, no historical adjustment."""
    if c.get('raw_rank_score') is not None:return float(c['raw_rank_score'])
    rr=c.get('net_rr')
    if rr is None:rr=c.get('net_rr_estimate')
    if rr is None or c.get('score') is None:return None
    r=objective({'expected_r_estimate':0.},c['score'],rr,c['order_type'],c.get('rvol'),row.get('market_state',{}).get('phase'),c['side'])
    if 'альтернативний ретест LIMIT' in str(c.get('reason_ua','')):
        a=max(float(c.get('trail_atr_m5') or c['tick']),float(c['tick']))
        q=row.get('ask' if c['side']==1 else 'bid')
        if q is None:return None
        r-=.04+c['side']*(q-c['entry'])/a*.04
        return round(r,4)
    return round(r,3)

def snapshot(items,now):
    """Only full, fresh, valid diagnostic routes, including per-symbol runners-up.
    Copy independent data; never inherit another candidate's geometry or sizing.
    """
    out=[]
    for row in items:
        q=row.get('quote_ts')
        if not (row.get('analysis_fresh') and row.get('quote_valid') and isinstance(q,int) and 0<=now-q<=M):continue
        diagnostics=row.get('candidate_diagnostics') or []
        for c in diagnostics:
            if not ready(c):continue
            if not c.get('sizing'):continue
            x=deepcopy(c)
            x.update(symbol=row['symbol'],cluster=row['cluster'],quote_ts=q,alpha_execution=bool(row.get('alpha_execution')),alpha_limit_strict=bool(row.get('alpha_limit_strict')),alpha_profile=row.get('alpha_profile'),contract_spec=deepcopy(row.get('contract_spec')))
            x['raw_rank_score']=raw_rank(c,row);x['post_meta_rank_score']=c.get('rank_score')
            x['offered_to_slot']=row.get('status')=='READY' and identity(x)==identity(row)
            x['relative_strength']=deepcopy(row.get('relative_strength') or {})
            x['market_phase']=(row.get('market_state') or {}).get('phase')
            x['price']=row.get('price')
            out.append(x)
    return out

def eligible(c,memory,now):
    used=memory.get('consumed_signals',{});known=c.get('signal_known_ts');q=c.get('quote_ts')
    if not ready(c) or not isinstance(known,int) or not 0<=now-known<trigger_age_limit(c.get('trigger_tf')):return False
    if not isinstance(q,int) or not 0<=now-q<=M:return False
    if c['signal_id'] in used or c['signal_event_key'] in used:return False
    return known>max((h.get('closed_ts',0) for k in ('oil_history','cm_history','metal_history') for h in (memory.get(k) or []) if h.get('symbol')==c['symbol']),default=0)

def describe(c,size):
    d={k:deepcopy(c.get(k)) for k in FEATURES if k in c}
    d.update(raw_rank_score=c.get('raw_rank_score'),post_meta_rank_score=c.get('post_meta_rank_score',c.get('rank_score')),offered_to_slot=bool(c.get('offered_to_slot')),relative_strength=deepcopy(c.get('relative_strength') or {}),market_phase=c.get('market_phase'),price=c.get('price'),risk_pct=100*c['risk']/c['entry'],cost_r_at_stop=cost_r(c,c['stop'],partial=False),executable_sizing=deepcopy(size))
    a=c.get('trail_atr_m5');level=c.get('retest_level')
    d['distance_level_atr']=c['side']*(c['entry']-level)/a if isinstance(a,(int,float)) and a>0 and isinstance(level,(int,float)) else None
    return d

def record_admission(book,pre,pick,memory,budget,group,now,*,cap_size,reserved,slot_group,research=False):
    """Called after the actual winner is sized, BEFORE it reserves funds.
    Recalculate each alternative's size using copies and the same free budget.
    """
    if budget is None or not pick.get('sizing') or not ready(pick):return
    pending=book.setdefault('pending',{});seen=book.setdefault('seen',{});counts=book.setdefault('counts',{});decisions=book.setdefault('decisions',[])
    chosen=next((c for c in pre if identity(c)==identity(pick)),None)
    if chosen is None:
        counts['unmatched_chosen']=counts.get('unmatched_chosen',0)+1;return
    event=':'.join((group,pick['signal_id'],pick['order_type'],str(now)))
    if event in seen:return
    seen[event]=now;counts['admissions']=counts.get('admissions',0)+1
    used_r,used_n=reserved(memory)
    decision={'decision_key':event,'decision_ts':now,'group':group,'chosen_symbol':pick['symbol'],'chosen_signal_id':pick['signal_id'],'chosen_route':pick['order_type'],'free_risk_usdt':max(0.,budget['risk_usd']-used_r),'free_notional_usdt':max(0.,budget['notional_usd']-used_n),'eligible_alternatives':0,'excluded_budget':0,'pairs_registered':0,'chosen_features':describe(chosen,pick['sizing'])}
    seen_candidates=set()
    # Preserve unresolved observations even when legacy data is oversized.
    # Trim old settled records before accepting new live observations.
    # Check the pending-only payload too, so new pending arms cannot by
    # themselves exhaust the entire memory budget. Research is not pruned.
    if not research:trim_live(book)
    pending_bytes=live_bytes({'pending':pending}) if not research else 0
    for c in pre:
        if identity(c)==identity(chosen) or slot_group(c['cluster'])!=group or not eligible(c,memory,now):continue
        if identity(c) in seen_candidates:continue
        seen_candidates.add(identity(c))
        trial=deepcopy(c);size=cap_size(trial,memory,budget)
        if size is None:
            decision['excluded_budget']+=1;continue
        decision['eligible_alternatives']+=1
        if len(pending)>=MAX_PENDING:
            counts['capacity_skipped']=counts.get('capacity_skipped',0)+1;continue
        key=event+':ALT:'+str(decision['eligible_alternatives'])
        p=make_pair('SLOT_ALTERNATIVE',key,chosen,c,pick['symbol'],c['symbol'],now,pick['order_type'])
        p.update(decision_key=event,is_cross_asset=pick['symbol']!=c['symbol'],chosen_tf=chosen['trigger_tf'],alt_tf=c['trigger_tf'],same_signal_event=chosen['signal_event_key']==c['signal_event_key'],alt_offered_to_slot=c['offered_to_slot'],free_risk_usdt=decision['free_risk_usdt'],free_notional_usdt=decision['free_notional_usdt'])
        for arm,x,z in (('CHOSEN',chosen,pick['sizing']),('ALTERNATIVE',c,size)):
            f=describe(x,z);p['arms'][arm].update(raw_rank_score=f['raw_rank_score'],post_meta_rank_score=f['post_meta_rank_score'],decision_features=f)
        if not research:
            # Single-entry size overestimates its increment (extra wrappers).
            # Leave space for seen keys and cumulative counters.
            extra=live_bytes({'pending':{key:p}})
            if pending_bytes+extra>MAX_LIVE_BYTES-64*1024:
                counts['capacity_skipped_bytes']=counts.get('capacity_skipped_bytes',0)+1;continue
            pending_bytes+=extra
        pending[key]=p;decision['pairs_registered']+=1;counts['registered_total']=counts.get('registered_total',0)+1
    if decision['eligible_alternatives']:counts['competitive_admissions']=counts.get('competitive_admissions',0)+1
    decisions.append(decision)
    book['seen']={k:v for k,v in seen.items() if now-v<48*60*M}
    if not research:trim_live(book)

def advance_book(book,items,now,*,research=False):
    pending=book.setdefault('pending',{});resolved=book.setdefault('resolved',[]);counts=book.setdefault('counts',{})
    by={r['symbol']:sorted([(int(b['t'])*1000,float(b['o']),float(b['h']),float(b['l']),float(b['c'])) for b in r.get('candles_1m',[])],key=lambda b:b[0]) for r in items}
    for key,p in list(pending.items()):
        for a in p['arms'].values():advance_arm(a,by.get(a['symbol'],[]),now)
        result=pair_result(p)
        if result is None:continue
        if result['usable']:
            a,b=(result['arms'][k] for k in ('CHOSEN','ALTERNATIVE'))
            result['delta_usdt_at_own_size']=b['result']['net_r']*b['decision_features']['executable_sizing']['risk_usd']-a['result']['net_r']*a['decision_features']['executable_sizing']['risk_usd']
            counts['usable_total']=counts.get('usable_total',0)+1
            if result['is_cross_asset']:counts['usable_cross_asset_total']=counts.get('usable_cross_asset_total',0)+1
        resolved.append(result);pending.pop(key);counts['resolved_total']=counts.get('resolved_total',0)+1
    book['seen']={k:v for k,v in book.get('seen',{}).items() if now-v<48*60*M}
    if not research:trim_live(book)

def summary(book,*,research=False):
    usable=[p for p in book.get('resolved',[]) if p['usable']]
    cross=[p for p in usable if p['is_cross_asset']];offered=[p for p in cross if p['alt_offered_to_slot']]
    result={'mode':'ADMISSION_SHADOW_ONLY','active_learning':False,'funding':'NOT_MODELED','pending':len(book.get('pending',{})),'retained_usable':len(usable),'retained_usable_decisions':len({p['decision_key'] for p in usable}),'retained_cross_asset':len(cross),'retained_cross_asset_decisions':len({p['decision_key'] for p in cross}),'retained_cross_asset_offered':len(offered),**book.get('counts',{})}
    if not research:
        size=live_bytes(book)
        result['retention']={'max_resolved':MAX_RESOLVED,'max_decisions':MAX_DECISIONS,'max_pending':MAX_PENDING,'target_bytes':MAX_LIVE_BYTES,'section_bytes':size,'over_target':size>MAX_LIVE_BYTES,'retained_resolved':len(book.get('resolved',[])),'retained_decisions':len(book.get('decisions',[])),'pending_never_pruned':True}
    return result
