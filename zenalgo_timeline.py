"""Causal close-by-close diagnostics. Never backdate a PAPER fill."""
from zenalgo_frames import roll
from zenalgo_systems import evaluate,missing_plan
import zenalgo_config as C
import os
import json
import math
from hashlib import sha256

def between(h1,d,frame,last):
    # Rebuild missed confirmations from the prefix only. No prior snapshot is
    # reconstructed from a later quote, OI, USDC, or a later hourly close.
    if not last or not d.get('engine') or not frame.get("m1"):return []
    seq=frame['m1'];seen=[]
    for i in range(max(1,len(seq)-1-C.CATCHUP_BARS),len(seq)-1):
        b=seq[i];cut=b.t+60
        if cut<=last:continue
        if h1[-1].t+3600>cut or cut//86400!=frame['now']//86400:
            seen.append(dict(close=cut,status='DATA_UNAVAILABLE',reason='ANCHOR_CHANGE'));continue
        minute=seq[:i+1]
        past=dict(m1=minute,m5=roll(minute,300),m15=roll(minute,900),now=cut,
                  spot={t:v for t,v in frame['spot'].items() if t+60<=cut},
                  calendar=frame['calendar'],symbol=frame['symbol'],stable=None,
                  contract=frame['contract'],market_breadth=dict(returns=frame['market_breadth']['returns'],moni={}))
        context={key:d[key] for key in ('trend','macro','vwap','channel','fvg','profile','quote_tick','atr','bar')}
        context.update(price=b.c,oi=dict(valid=False,tag='UNKNOWN',oi_pct=None))
        try:
            obs=evaluate(h1,context,past)
        except (ValueError,IndexError,ZeroDivisionError):
            seen.append(dict(close=cut,status='DATA_UNAVAILABLE',reason='WARMUP'));continue
        evidence=[dict(system=name,family=family,side=int(side),zone=z['name'])
                  for side,x in obs.get('engine',{}).get('sides',{}).items() for name,family,z in x['choices']]
        seen.append(dict(close=cut,price=b.c,observed=frame['now'],status='CONFIRMED' if evidence else 'WATCHING',
                        signals=evidence,proxy=True))
    return seen

def account(state,rows,now):
    tracking=os.getenv("MOON_ROUTE_RECEIPTS_ENABLED")=="1"
    book=state.setdefault('execution_audit',dict(since=now,counts={},latest={},recent=[],missed=0))
    for k,d in rows.items():
        events=d.get("suite",{}).get("intermediate",[])
        if tracking and book.get('route_cycles',{}).get(k)==now:
            continue
        if tracking:
            book.setdefault('route_cycles',{})[k]=now
        book['missed']+=sum(len(x.get('signals',[])) for x in events)
        current=d.get('trigger_bar',d['bar'])
        p=state['positions'].get(k)
        filled=bool(p and p.get('entry_cycle',p['opened'])==now)
        repeat=book['latest'].get(k)==current
        admission=d.get('defensive_admission') or {}
        receipt=d.get('execution_review') or {}
        owner_at=admission.get('evaluated_at') if isinstance(admission,dict) else None
        review_at=receipt.get('at') if isinstance(receipt,dict) else None
        decision_at=(d.get('data_quality') or {}).get('decision_timestamp')
        valid_owner=bool(tracking and isinstance(admission,dict) and
            type(owner_at) in (int,float) and math.isfinite(owner_at) and
            now<=owner_at<now+C.CYCLE_SECONDS and
            isinstance(admission.get('reasons'),list) and
            all(reason in ('SHORT_BTC_UP','SHORT_LONG_CLOSE','M1_DELTA_UNCONFIRMED')
                for reason in admission['reasons']) and (bool(admission['reasons']) or filled) and
            ((review_at==owner_at and type(decision_at) in (int,float) and
              math.isfinite(decision_at) and now<=decision_at<=owner_at) or
             (review_at is None and owner_at==now)) and
            admission.get('side')==d.get('side'))
        fills=book.setdefault('last_fill',{})
        if repeat and (not filled or fills.get(k)==now) and not valid_owner:continue
        book['latest'][k]=current
        e=d.get('engine')
        if not e:continue
        attributed=False
        seen=set()
        for side,x in e['sides'].items():
            for name,family,z in x['choices']:
                if tracking:
                    payload=[k,current,name,family,int(side),z]
                    cid=sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()[:24]
                    if cid in seen:
                        continue
                    seen.add(cid)
                    selected=(name,family,int(side),z)==tuple(d.get(key) for key in ('system','family','side','zone'))
                ideas=[i for i in d['suite']['candidates'] if i['system']==name and
                           i['family']==family and i['side']==int(side) and i['zone']==z]
                idea=ideas[0] if ideas else None
                preview_reasons=[]
                if tracking:
                    for i in ideas:
                        reason=i.get('reject')
                        if reason is not None and not isinstance(reason,str):
                            reason='UNKNOWN_PREVIEW_REASON'
                        if reason not in preview_reasons:preview_reasons.append(reason)
                owned=not attributed and p and p.get("entry_cycle",p["opened"])==now and p['signal']['system']==name and p['side']==int(side) and p['signal']['family']==family and p['signal'].get('zone',z)==z
                if repeat and not owned and not (tracking and selected and valid_owner):continue
                if owned:fills[k]=now
                # A successful lower-ranked plan must not replace an earlier
                # refusal (nor can the last refusal explain all alternatives).
                matches=[(index,r) for index,r in enumerate(d.get('plan_checks',())) if
                    (r['system'],r['family'],r['side'],r['zone'])==(name,family,int(side),z)]
                review=(matches[-1 if tracking else 0][1] if matches else {})
                owner_defensive=bool(tracking and selected and valid_owner)
                owner_terminal=bool(owned or owner_defensive)
                terminal_reason=(admission.get('reasons') or [None])[0] if owner_defensive and not owned else None
                detail={key:review[key] for key in ('quote_age_ms','checked_at','distance_atr',
                        'bid','ask','exchange','received','participation','size_receipt') if key in review}
                if owned:stage,reason,attributed='EXECUTED',None,True
                elif tracking and terminal_reason:
                    stage,reason='CONFIRMATION',terminal_reason
                elif not idea:
                    reason=missing_plan(d,z,int(side))
                    stage='LOCATION' if reason=='ZONE_SIDE' else 'GEOMETRY'
                    for r in d['suite'].get('geometry_rejections',[]):
                        if (r['system'],r['family'],r['side'],r['zone'])!=(name,family,int(side),z):continue
                        detail={i:r[i] for i in ('zone','cause','edge','distance') if i in r}
                        a=state.get('scenarios',{}).get(k,{}).get(f'{name}/{family}/{side}')
                        if (a and a['symbol']==k and a['last_bar']==current and a['zone']['name']==z['name']
                            and max(abs(a['zone'][i]-z[i]) for i in ('lo','hi'))<=a['buffer']):
                            detail['setup_id']=a['setup_id']
                        break
                elif review.get('reason'):
                    reason=review['reason']
                    if reason in ('ZONE_SIDE','DISTANCE'):stage='LOCATION'
                    elif reason in ('USED','MARGIN','RISK_CAP'):stage='RISK'
                    elif reason in ('SIZE','SL','COST_R','NET_TP','NET_RR','SYMBOL'):stage='ECONOMICS'
                    else:stage='CONFIRMATION'
                elif tracking and len(preview_reasons)>1 and not review and not (selected and d.get('execution_review')):
                    stage,reason='NOT_EVALUATED','AMBIGUOUS_PREVIEW'
                elif tracking and not selected and not review and not idea.get('reject'):
                    stage,reason='NOT_EVALUATED','RANK' if filled or d.get('execution_review') else 'NOT_EVALUATED'
                elif idea.get('reject') and not (tracking and selected and (d.get('execution_review') or d.get('defensive_admission'))):stage,reason='ECONOMICS',idea['reject']
                elif tracking and not selected:
                    stage,reason='NOT_EVALUATED','RANK'
                elif tracking and selected and d.get('reason') in ('SHORT_BTC_UP','SHORT_LONG_CLOSE','M1_DELTA_UNCONFIRMED') and not owner_defensive:
                    stage,reason='NOT_EVALUATED','OWNER_RECEIPT_UNCONFIRMED'
                elif d.get('reason'):
                    reason=d['reason']
                    if reason in ('SLOTS','RISK_CAP','MARGIN','USED'):stage='RISK'
                    elif reason in ('SIZE','SL','COST_R','NET_TP','NET_RR','SYMBOL'):stage='ECONOMICS'
                    elif reason in ('ZONE_SIDE','DISTANCE'):stage='LOCATION'
                    else:stage='CONFIRMATION'
                elif p:stage,reason='RISK','OCCUPIED' if p.get('entry_cycle',p['opened'])!=now else 'RANK'
                else:stage,reason='CONFIRMATION','SIDE'
                if tracking:
                    receipt=d.get('execution_review') or {}
                    evaluated=bool(owner_terminal or review)
                    did=f'{now}/{cid}'
                    plans=[dict(plan_check_id=f'{did}/plan/{index}',index=index,
                                checked_at=r.get('checked_at'),reason=r.get('reason'))
                           for index,r in matches]
                    detail.update(candidate_id=cid,decision_id=did,cycle_id=now,
                        owner_evaluation_id=f'{did}/owner' if owner_terminal else None,
                        owner_kind='DEFENSIVE' if owner_defensive else 'FILL' if owned else None,
                        owner_evaluated_at=owner_at if owner_defensive else None,
                        repeated_trigger=repeat,
                        plan_check_id=plans[-1]['plan_check_id'] if plans else None,
                        plan_checks=plans,preview_reasons=preview_reasons,
                        setup_id=receipt.get('sequence') if selected else detail.get('setup_id'),
                        detected=True,confirmed=bool(idea),evaluated=evaluated,
                        outcome='EXECUTED' if owned else 'NOT_EVALUATED' if stage=='NOT_EVALUATED' else 'REJECTED')
                count=book['counts'].setdefault(name,dict(detected=0,confirmed=0,executed=0,rejected=0,reasons={}))
                # A fresh terminal owner decision on an already detected trigger
                # remains in recent receipts, but must not inflate route funnel.
                if not (tracking and repeat and not owned):
                    count['detected']+=1;count['confirmed']+=int(bool(idea))
                    if owned:count['executed']+=1
                    else:
                        count['rejected']+=1
                        count['reasons'][reason]=count['reasons'].get(reason,0)+1
                    direction=book.setdefault('by_side',{}).setdefault('LONG' if int(side)>0 else 'SHORT',{})
                    direction[stage]=direction.get(stage,0)+1
                detail.update(regime=d.get('market_state'),flow=d.get('entry_flow',{}).get('quality'),
                              positions_after=len(state['positions']),setup_bar=d.get('setup_bar') if owned else None)
                if owned:detail['decision_to_fill_ms']=d.get('execution_review',{}).get('decision_to_fill_ms')
                book['recent'].append(dict(system=name,side=int(side),family=family,symbol=k,stage=stage,reason=reason,
                                          at=now,trigger=current,lag=now-current-60,**detail))
    book['recent']=book['recent'][-C.RESEARCH_HISTORY:]
