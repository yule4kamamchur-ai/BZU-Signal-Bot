"""Causal tape diagnostics. Neither thin windows nor missing votes grant permission."""
import math
from collections import Counter
import zenalgo_config as C


def window(history,end,minutes,*,cutoff_ms=None,economics=False):
    """Contiguous one-minute observations, ending at the specified exchange close."""
    if minutes not in (1,2,3,5,C.DELTA_LENGTH):raise ValueError('window')
    from zenalgo_flow_clock import positive_clock,economic_proof
    first=end-60*(minutes-1)
    rows={};n=0;buy=sell=unmatched=0.;thin=0
    def missing(reason):
        return dict(minutes=minutes,end=end,reason=reason,delta=None,direction=None)
    if economics and cutoff_ms is None:return missing('UNKNOWN_AVAILABILITY')
    if cutoff_ms is not None and not positive_clock(cutoff_ms):return missing('UNKNOWN_AVAILABILITY')
    for r in history:
        t=r.get('at')
        if t is None or not first<=t<=end:continue
        if t in rows:return missing('DUPLICATE')
        rows[t]=r
    for t in range(first,end+1,60):
        r=rows.get(t)
        if not r:return missing('GAP')
        if r.get('disputed'):return missing('SOURCE_DISAGREEMENT')
        if r.get('reason') in ('SOURCE_DISAGREEMENT','CONFLICT_ID','AMBIGUOUS'):return missing(r['reason'])
        if cutoff_ms is not None:
            known=r.get('known_ms')
            if not positive_clock(known):return missing('UNKNOWN_AVAILABILITY')
            if economics:
                proof=economic_proof(r)
                if proof is None:return missing('UNVERIFIED')
                known=proof['known_ms']
            if max(t*1000,known)>cutoff_ms:return missing('NOT_YET_KNOWN')
        try:
            b,s,c=r['buy'],r['sell'],r['trades']
            vol=r['ohlcv'][4]
            if (not all(math.isfinite(x) for x in (b,s,vol)) or min(b,s)<0 or vol<=0
                    or type(c)!=int or c<1 or not math.isfinite(b+s)):return missing('INVALID')
            if not C.TAPE_COVERAGE<=(b+s)/vol<=1/C.TAPE_COVERAGE:return missing('COVERAGE')
            if c<C.TAPE_MIN_TRADES:thin+=1
            elif not r.get('valid') or not math.isclose(b-s,r['delta'],abs_tol=1e-9):return missing('INVALID')
        except (TypeError,KeyError,IndexError,ValueError,OverflowError):return missing('INVALID')
        if minutes==C.DELTA_LENGTH:
            # Research only. Low-count minutes require exact volume from one
            # source. Never rescale trades, combine overlaps or infer gaps.
            if r.get('via') not in ('REST','WS') or r.get('disputed'):return missing('UNVERIFIED')
            if not math.isclose(b+s,vol,rel_tol=1e-10,abs_tol=0):return missing('COVERAGE')
            if c<C.TAPE_MIN_TRADES and r.get('reason')!='LOW_COUNT':return missing('INVALID')
        n+=c;buy+=b;sell+=s;unmatched+=abs(vol-b-s)
    dx=buy-sell
    result=dict(minutes=minutes,end=end,trades=n,thin=thin,unmatched=unmatched,
                buy=buy,sell=sell,delta=None,direction=None,reason=None)
    if n<C.TAPE_MIN_TRADES:result['reason']='LOW_COUNT'
    elif abs(dx)<=unmatched+1e-10*max(1,buy+sell):result['reason']='AMBIGUOUS'
    else:result.update(delta=dx,direction=1 if dx>0 else -1)
    return result


def causes(a,side,tape,engine):
    if not a:return ['NO_SCENARIO']
    marks=a.get('confirmation_timestamps',{})
    result=[]
    if 'touch' not in marks:result.append('NO_TOUCH')
    elif 'reaction' not in marks:result.append('NO_REACTION')
    if tape.get('disputed'):result.append('SOURCE_DISAGREEMENT')
    elif not tape.get('valid'):result.append(tape.get('reason') or 'NO_TAPE')
    elif tape['delta']*side<=0:result.append('DELTA_AGAINST')
    vote=engine.get(str(side),{}).get('tape_oi_vote')
    if vote is not True:result.append('OI_MISSING' if vote is None else 'OI_UNCONFIRMED')
    for code in a.get('review_blocks',[]):
        if code in ('REGIME','READINESS','PLAN'):result.append(code)
    if not result and not a.get('watch_ready'):result.append('ROUTE_OR_SEQUENCE')
    return result


def evidence(state,k,d):
    if not d.get('suite') or not d.get('engine'):return
    t=d['trigger_bar']+60
    suite=d['suite'];tape=suite['tape']
    history=state['measurements'][k]
    suite['windows']={str(n):window(history,t,n) for n in (1,2,3,5,C.DELTA_LENGTH)}
    # Opt-in decision-cutoff diagnostic. No trading consumer reads it; the
    # native windows and measured vote remain unchanged.
    from zenalgo_flow_clock import enabled,positive_clock
    if enabled():
        at=d['data_quality'].get('decision_timestamp')
        cutoff=at*1000 if positive_clock(at) else 0
        suite['economic_windows']={str(n):window(history,t,n,cutoff_ms=cutoff,economics=True)
                                   for n in (1,2,3,5,C.DELTA_LENGTH)}
    signals=suite['modules']['Engine']['metrics']['research_v2']
    book=state.get('scenarios',{}).get(k,{})
    for p in suite.get('candidates',[]):
        key=f"{p['system']}/{p['family']}/{p['side']}"
        a=book.get(key)
        reasons=causes(a,p['side'],tape,signals) if tape.get('at')==t else ['STALE']
        if not a or a.get('last_bar')!=d['trigger_bar'] or d['data_quality']['quality']!='OK':
            reasons=['DATA_OR_SCENARIO']
        p['confirmation']=dict(setup=a.get('setup_id') if a else None,reasons=reasons,
                               ready=not reasons,source=tape['source'])


def record(state,rows,now):
    report=state.setdefault('flow_audit',dict(since=now,last={},systems={},recent=[],windows={}))
    for k,d in rows.items():
        suite=d.get('suite',{})
        bar=d.get('trigger_bar')
        if not suite.get('windows') or bar is None or report['last'].get(k,-1)>=bar:continue
        report['last'][k]=bar
        # One record per branch, asset and closed minute. Include the winning
        # setup removed from the watch book when ownership moved to a position.
        active=list(state.get('scenarios',{}).get(k,{}).values())
        pos=state.get('positions',{}).get(k,{})
        if pos.get('entry_cycle')==now and pos.get('scenario'):active.append(pos['scenario'])
        for a in active:
            f=a.get('five')
            if not f or f['at']!=d['data_quality']['decision_timestamp'] or a['last_bar']!=bar:continue
            audit=report.setdefault('five',dict(since=now,branches={}))
            branch=f['family']+'/'+str(f['side'])
            totals=audit['branches'].setdefault(branch,dict(samples=0,provisional=0,next={},unknown={}))
            totals['samples']+=1
            totals['provisional']+=int(bool(a.get('provisional')))
            counts=totals['next']
            counts[f['next']]=counts.get(f['next'],0)+1
            for name,value in f['factors'].items():
                if value is None:totals['unknown'][name]=totals['unknown'].get(name,0)+1
        if 'core' in d:
            counters=report.setdefault('core',dict(since=now))
            if d['core'].get('fallback_reason'):
                bucket=report.setdefault('fallback',dict(since=now,counts={}))['counts']
                key=d['core']['fallback_reason']
                bucket[key]=bucket.get(key,0)+1
            for label in [d['core']['basis'],d.get('reason'),('SEQUENCE_FILL' if d.get('execution_review',{}).get('sequence') else 'NATIVE_FILL')
                          if state.get('positions',{}).get(k,{}).get('entry_cycle')==now else None]:
                if label:counters[label]=counters.get(label,0)+1
        for n,w in suite['windows'].items():
            counts=report['windows'].setdefault(n,{})
            label=w['reason'] or ('AGGREGATED' if w['thin'] else 'COMPLETE')
            counts[label]=counts.get(label,0)+1
        for p in suite.get('candidates',[]):
            # Initial sizing can fail even when the owner subsequently entered
            # at a fresh price. Attribute only the exact executed geometry.
            pos=state.get('positions',{}).get(k,{})
            sig=pos.get('signal',{})
            filled=(pos.get('entry_cycle')==now and pos.get('side')==p['side'] and
                    all(sig.get(i)==p.get(i) for i in ('system','family','zone')))
            initial_failure=p.get('reject') or ('SIZE' if p.get('risk_usdt') is None else None)
            repriced=any((r['system'],r['family'],r['side'],r['zone'])==
                (p['system'],p['family'],p['side'],p['zone']) for r in d.get('plan_checks',()))
            if initial_failure and not filled and not repriced:continue
            side=p['side'];name=p['system'];a=dict(p['confirmation'])
            x=d['engine']['sides'][str(side)]
            common=(not x['veto'] and x['regime']['allowed'] and x['score']>=C.READY_SCORE and
                    x['score']-d['engine']['sides'][str(-side)]['score']>=C.DIRECTION_GAP)
            outcome=next((r for r in reversed(state['execution_audit']['recent']) if r['at']==now and
                          (r['symbol'],r['system'],r['family'],r['side'])==(k,name,p['family'],side)),None)
            execution=(outcome['reason'] or 'EXECUTED') if outcome else 'UNATTRIBUTED'
            if filled:execution='EXECUTED'
            if initial_failure:a.update(initial_reject=initial_failure,repriced=True)
            if execution=='EXECUTED' and d.get('execution_review'):
                a['execution_review']=d['execution_review']
            result=report['systems'].setdefault(name,dict(plans=0,common=0,ready=0,execution={},conditions={}))
            result['plans']+=1;result['common']+=int(common);result['ready']+=int(a['ready'])
            for field,keys in [('execution',[execution]),('conditions',a['reasons'])]:
                counts=Counter(result[field]);counts.update(keys);result[field]=dict(counts)
            report['recent'].append(dict(symbol=k,at=now,bar=bar,system=name,family=p['family'],side=side,
                common=common,execution=execution,**a))
    del report['recent'][:-80]
