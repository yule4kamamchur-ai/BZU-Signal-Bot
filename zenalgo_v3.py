"""MOON decision journal. Only the existing PAPER owner can size, fill or exit."""
from copy import deepcopy
import os
from math import isfinite
import zenalgo_config as C
from zenalgo_systems import zone_side_ok, setup_time
from zenalgo_five import same_watch,review

TTL = {'TV':600, 'CV':900, 'PBV':1800}
LOCATION = {'Avenger Flow':'value','Trend Rider':'value','Market Regime':'value',
            'Sniper Entry':'sniper','Breakout Expansion':'release','Starter':'level',
            'Momentum Scalp':'reversal','Swing Map':'swing','Orderflow':'orderflow'}
FINAL = {'EXPIRED','CLOSED','INVALIDATED'}
STAGES = 'SCANNING WATCH DIRECTION_READY ZONE_IDENTIFIED ZONE_REACHED REACTION_DETECTED CONFIRMATION_PENDING READY STRONG EXECUTION_PENDING EXECUTED MANAGING'.split()


def quality(d,now):
    q=d['quote']
    t=q.get('asof')
    received=q.get('received')
    bar=d.get('trigger_bar')
    closed=bar is not None and bar+60<=now
    frames=d.get('suite',{}).get('mtf',{})
    bad=[k for k in ('M1','M5','M15','H1','H4')
         if not frames.get(k,{}).get('valid') or frames[k]['asof']>now]
    ok=bool(t and received and isfinite(t) and isfinite(received) and
            0<t<=received<=now and now-t<=C.MAX_QUOTE_AGE and
            0<q['bid']<=q['ask'] and closed and now-bar-60<=C.SIGNAL_AGE and not bad)
    return dict(exchange_timestamp=t,received_timestamp=received,decision_timestamp=now,
                age_ms=round((now-t)*1000) if t and isfinite(t) else None,
                source='MEXC_REST',is_closed=closed,missing_frames=bad,
                quality='OK' if ok else 'UNKNOWN')


def context(d):
    e=d.get('engine')
    if not e or not d.get('suite') or d['data_quality']['quality']!='OK':return 'UNKNOWN'
    m=d['suite']['modules']
    sq=m['Squeeze']['metrics'].get('research_v2',{})
    if sq.get('expansion'):return 'EXPANSION'
    if sq.get('compressed'):return 'SQUEEZE'
    if m['Waves']['metrics']['extreme'] and e['flow']['vector'].startswith('CLIMAX'):
        return 'EXHAUSTION'
    trend=d['trend']['regime']
    if 'BULL' in trend and e['tilt']>0:return 'TREND_UP'
    if 'BEAR' in trend and e['tilt']<0:return 'TREND_DOWN'
    return 'RANGE' if abs(e['tilt'])<=C.CHANNEL_TILT else 'TRANSITION'


def audit_direction(d,side):
    e=d['engine']; x=e['sides'][str(side)]
    missing=[]
    if not d['oi'].get('valid'):missing.append('oi')
    if e['flow'].get('basis') is None:missing.append('basis')
    if e['stable'] is None:missing.append('stable')
    votes=x['votes']
    other=e['sides'][str(-side)]['votes']
    return dict(score=x['score'],supporting_modules=[k for k,v in votes.items() if v],
                opposing_modules=[k for k,v in votes.items() if not v and other[k]],
                missing_modules=missing,agreement=sum(votes.values()),
                unconfirmed=[k for k,v in votes.items() if not v and not other[k] and k not in missing])


def transition(a,stage,at):
    if a.get('current_state')==stage:return
    a['current_state']=stage
    a['state_history'].append([at,stage])
    del a['state_history'][:-32]


def advance_setup(a,at,bar,px,hit,reaction,flow,oi,missing,ready,strong,*,touch_at=None):
    """Only post-touch evidence qualifies. A confirmation belongs to one scenario."""
    if a['current_state'] in FINAL or bar<=a.get('last_bar',-1) or bar+60>at:return
    a.update(updated_at=at,last_bar=bar)
    s=a['direction']
    if at>=a['expires_at']:
        transition(a,'EXPIRED',at);return
    if s*(px-a['invalidation_level'])<=0:
        a['invalidated_conditions']=['structure']
        transition(a,'INVALIDATED',at);return
    marks=a['confirmation_timestamps']
    for name in ('flow','oi','reaction'):
        if name in marks and at-marks[name]>min(300,a['expires_at']-a['created_at']):
            del marks[name]
    # Consume a new explicit retest even if the old proof expired while inside.
    if 'touch' in marks and at-marks['touch']>300:
        marks.clear()
        if a.get('inside') and touch_at is None:hit=False
        a['inside']=False
    if touch_at is not None and not max(a['created_at'],at-300)<=touch_at<=bar:
        hit=False
    if hit and not a.get('inside',False):
        a['zone']['tests']+=1
        marks.clear()
        # Never extend an observed retest by the time it took to analyse it.
        marks['touch']=at if touch_at is None else touch_at
        transition(a,'ZONE_REACHED',at)
    if hit:a['inside']=True
    elif px<a['zone']['lo']-a['buffer'] or px>a['zone']['hi']+a['buffer']:a['inside']=False
    if 'touch' in marks and reaction:
        if 'reaction' not in marks:transition(a,'REACTION_DETECTED',at)
        marks.setdefault('reaction',at)
    if 'reaction' in marks:
        # Migrate pre-upgrade marks conservatively. A candle estimate was not a trade.
        if 'flow' in marks and a.get('verified_flow_at')!=marks['flow']:
            marks.pop('flow')
        for k,v in [('flow',flow),('oi',oi)]:
            if v is True:marks.setdefault(k,at)
            elif v is False:marks.pop(k,None)
    if flow is True and 'flow' in marks:
        # Bind this proof to the last confirmed minute, so a correction of
        # that minute cannot be inherited by a different setup.
        a['flow_close']=bar+60
        marks['flow']=at
    elif 'flow' not in marks:a.pop('flow_close',None)
    a['verified_flow_at']=marks.get('flow')
    a.update(confirmed_conditions=sorted(marks),pending_conditions=list(missing))
    a['sequence_confirmed']=all(k in marks for k in ('touch','reaction','flow','oi'))
    if 'reaction' not in marks:
        transition(a,'ZONE_REACHED' if 'touch' in marks else 'ZONE_IDENTIFIED',at)
    elif not ready or missing or not a['sequence_confirmed']:
        transition(a,'CONFIRMATION_PENDING',at)
    else:
        transition(a,'STRONG' if strong and 'oi' in marks else 'READY',at)


def setup(k,name,family,s,z,at,d,atr):
    center=(z['lo']+z['hi'])/2
    edge=z['lo'] if s>0 else z['hi']
    return dict(setup_id=f"{k}/{name}/{family}/{s}/{at}/{center:g}",symbol=k,strategy_id=name,
        signal_family=family,direction=s,market_regime=d['market_state'],timeframe='M1',
        created_at=at,updated_at=at,expires_at=at+TTL[family],current_state='ZONE_IDENTIFIED',
        state_history=[[at,'WATCH'],[at,'DIRECTION_READY'],[at,'ZONE_IDENTIFIED']],
        zone=dict(z,center=center,tests=0,created_at=at),buffer=.25*atr,
        invalidation_level=edge-s*C.ATR_BUFFER*atr,confirmed_conditions=[],pending_conditions=[],
        invalidated_conditions=[],confirmation_timestamps={},entry_plan=None,risk_plan=None,
        data_quality=d['data_quality']['quality'])


def intermediate(a,b,latest,now,receipt):
    """An already-known zone can react between scans. Never backdate an order."""
    if (b.t+60!=latest or b.t<a['created_at'] or b.t<=a.get('last_bar',-1) or b.t+60<=a['updated_at']
            or latest+60>now or now>=a['expires_at'] or now-b.t-60>300):return
    z=a['zone'];s=a['direction']
    hit=b.l<=z['hi'] and b.h>=z['lo']
    touch_at=None
    if (a.get('fast_touch',0)>a.get('consumed_touch',0) and
            max(a['created_at'],now-300)<=a['fast_touch']<=b.t):
        hit=True;touch_at=a['consumed_touch']=a['fast_touch']
    reaction=(b.c-b.o)*s>0 and s*(b.c-z['hi' if s>0 else 'lo'])>=0
    flow=None
    # Preserve the CORE9B #51 known-time cutoff even when strict mode is OFF.
    # Strict candidate also requires a real, finite, positive clock.
    known=receipt.get('known_ms') if receipt else None
    causal=(os.environ.get('MOON_CAUSAL_INTERMEDIATE_FLOW')!='1' or
            (type(known) in (int,float) and isfinite(known) and 0<known<=(b.t+60)*1000))
    if causal and receipt and receipt.get('valid') and not receipt.get('disputed') and receipt['at']==b.t+60 and receipt.get('recovered_at',0)<=b.t+60 and (
            receipt.get('known_ms',0)<=(b.t+60)*1000 and
            receipt.get('flow_received_ms') is not None and receipt['flow_received_ms']<=(b.t+60)*1000):
        flow=receipt['delta']*s>0
    # Only the price and M1 flow existed at this close. Never copy the newer OI,
    # ATR, regime, route votes or account limits backwards into this step.
    advance_setup(a,b.t+60,b.t,b.c,hit,reaction,flow,None,['INTERMEDIATE'],False,False,touch_at=touch_at)
    a['intermediate']=dict(close=b.t+60,observed=now,touch=hit,
                           reaction=reaction and 'reaction' in a['confirmation_timestamps'],flow=flow)


def observe(state,k,d,frame,now):
    d['data_quality']=quality(d,now)
    d['market_state']=context(d)
    book=state.setdefault('scenarios',{}).setdefault(k,{})
    recent=state.setdefault('scenario_log',[])
    def retire(key,reason):
        old=book.pop(key)
        transition(old,reason,now)
        recent.append([old['setup_id'],now,reason])
        del recent[:-160]
    for key,a in list(book.items()):
        a['watch_ready']=False
        a.pop('five',None)
        if a['expires_at']<=now:
            retire(key,'EXPIRED');continue
        if any(event.get('setup_id')==a['setup_id'] and event.get('status')=='ZONE_INVALID'
               and a['created_at']*1000<=event['t']<=now*1000
               and a['direction']*(event['x']-a['invalidation_level'])<=0
               for event in state.get('watch',{}).get('events',[])):
            retire(key,'INVALIDATED')
    if not d.get('engine') or not d.get('suite'):return
    e=d['engine'];suite=d['suite'];bar=frame['m1'][-1];atr=frame['atr']
    e.update(long_readiness=e['long'],short_readiness=e['short'],
             direction_audit={str(s):audit_direction(d,s) for s in (1,-1)})
    tape=suite['tape']
    if d['market_state']=='UNKNOWN':
        d['confirmation_source']='UNKNOWN'
        return
    if os.environ.get('MOON_DORMANT_SETUP_INVALIDATION')=='1':
        # Some native detectors report only the currently selected family
        # (e.g. Orderflow PBV vs CV). Their dormant sibling is not visited by
        # advance_setup, but it must not survive an observed structure breach.
        # Leave still-valid dormant setup IDs/TTL, active-family processing and
        # all native admission checks alone; never infer a breach from a gap.
        emitted={f"{name}/{branch['family']}/{side}"
                 for side,x in e['sides'].items()
                 for name,branches in x['checks'].items() for branch in branches}
        px=d.get('price')
        if type(px) in (int,float) and isfinite(px) and px>0:
            for key,a in list(book.items()):
                level=a.get('invalidation_level');s=a.get('direction')
                if (key not in emitted and type(s)==int and s in (-1,1) and
                        type(level) in (int,float) and isfinite(level) and
                        s*(px-level)<=0):
                    a['invalidated_conditions']=['structure']
                    retire(key,'INVALIDATED')
    prev_sample=next((r for r in reversed(state.get('measurements',{}).get(k,[]))
                      if r['at']==bar.t),None)
    trusted=tape.get('valid') and not tape.get('disputed') and tape.get('at')==bar.t+60
    flow=tape['delta'] if trusted else None
    d['confirmation_source']='DEALS' if trusted else 'OHLCV_PROXY'
    for side,x in e['sides'].items():
        s=int(side); ev=x['evidence']
        for name,checks in x['checks'].items():
            for branch in checks:
                family=branch['family']; key=f'{name}/{family}/{side}'
                chosen=next((z for n,f,z in x['choices'] if n==name and f==family),None)
                loc=LOCATION.get(name,'break' if family=='TV' else 'reversal')
                z=chosen or ev.get(loc)
                if not z and name in ('Avenger Flow','Trend Rider','Market Regime'):
                    near=x['zone']
                    if near and any(v in near['name'] for v in ('VWAP','FVG','POC','VA')):
                        z=near
                a=book.get(key)
                if name=='Five Elements':
                    leg=frame['m5'][-1].t if family=='TV' else None
                    eligible=ev['trend'] if family=='TV' else not ev['steep_against']
                    early=ev.get('watch_'+loc) if eligible and not z else None
                    if a and 'watch_leg' in a:
                        if not eligible or not same_watch(a,z or early,leg):
                            retire(key,'INVALIDATED');a=None
                        elif z and a.get('provisional'):
                            a['provisional']=False
                            a['reaction_zone_at']=now
                    if not a and early:
                        a=book[key]=setup(k,name,family,s,early,now,d,atr)
                        a.update(provisional=True,watch_leg=leg)
                if a and chosen and (a['zone']['name']!=chosen['name'] or
                        max(abs(a['zone'][i]-chosen[i]) for i in ('lo','hi'))>a['buffer']):
                    retire(key,'INVALIDATED');a=None
                if not a:
                    if not z or not (chosen or (ev['trend'] if family!='CV' else not ev['steep_against'])):continue
                    a=book[key]=setup(k,name,family,s,z,now,d,atr)
                zone=a['zone'];r=C.NEAR_ATR*atr
                if a.get('flow_close'):
                    receipt=next((m for m in reversed(state['measurements'][k]) if m['at']==a['flow_close']),None)
                    if not receipt or not receipt.get('valid') or receipt.get('disputed') or receipt['delta']*s<=0:
                        a['confirmation_timestamps'].pop('flow',None)
                        a.pop('flow_close',None)
                        a['verified_flow_at']=None
                        a['sequence_confirmed']=False
                # Do not backdate a retest to a candle closed before zone creation.
                touch=bar.t>=a['created_at'] and bar.l<=zone['hi'] and bar.h>=zone['lo']
                for event in state.get('watch',{}).get('events',[]):
                    if (event.get('setup_id')==a['setup_id'] and event.get('status')=='ZONE_TOUCH'
                        and a['created_at']*1000<=event['t']<=now*1000
                        and zone['lo']<=event['x']<=zone['hi']):
                        a['fast_touch']=event['t']/1000
                # Preserve a late observed touch until a subsequent closed candle.
                react=(bar.c-bar.o)*s>0 and s*(bar.c-zone['hi' if s>0 else 'lo'])>=-r*.25
                same=bool(z and zone['name']==z['name'] and abs(zone['center']-(z['lo']+z['hi'])/2)<=a['buffer'])
                if len(frame['m1'])>1:
                    intermediate(a,frame['m1'][-2],bar.t,now,prev_sample)
                    if a['current_state'] in FINAL:
                        retire(key,a['current_state']);continue
                touch_at=None
                if a.get('consumed_touch',0)<a.get('fast_touch',0)<=bar.t and now-a['fast_touch']<=300:
                    touch=True;touch_at=a['consumed_touch']=a['fast_touch']
                oi=suite['modules']['Engine']['metrics']['research_v2'][side]['tape_oi_vote'] if d['oi']['valid'] else None
                a.update(distance=abs(d['price']-zone['center']),flow_source=d['confirmation_source'])
                missing=list(branch['missing'])
                if chosen and not zone_side_ok(d['price'],chosen,s):missing.append('zone_side')
                if flow is None:missing.append('TAPE_UNKNOWN')
                if oi is None:missing.append('OI_UNKNOWN')
                advance_setup(a,now,bar.t,d['price'],touch,react,flow*s>0 if flow is not None else None,oi,
                              missing,same and bool(chosen),x['score']>=C.TIER_A,touch_at=touch_at)
                if a['current_state'] in FINAL:
                    retire(key,a['current_state']);continue
                c=next((p for p in suite['candidates'] if p['system']==name and p['side']==s and
                        p['family']==family and p['zone']==chosen),None)
                a['entry_plan']={i:c.get(i) for i in ('entry','sl','tp','reject')} if c else None
                a['risk_plan']={i:c.get(i) for i in ('net_rr','cost_r','risk_usdt','reward_usdt')} if c else None
                # A missing sample can preserve history but cannot authorize a fast check.
                guards=[]
                if not a.get('sequence_confirmed'):guards.append('SEQUENCE')
                if flow is None or flow*s<=0:guards.append('TAPE')
                if oi is not True:guards.append('OI')
                if not same or not chosen or max(abs(zone[i]-chosen[i]) for i in ('lo','hi'))>a['buffer'] or a['current_state'] not in ('STRONG','READY'):guards.append('ROUTE')
                if not c or c.get('reject') or c.get('risk_usdt') is None:guards.append('PLAN')
                if not x['regime']['allowed'] or x['veto']:guards.append('REGIME')
                if x['score']<C.READY_SCORE or x['score']-e['sides'][str(-s)]['score']<C.DIRECTION_GAP:
                    guards.append('READINESS')
                a['review_blocks']=guards
                a['watch_ready']=not guards
                # Mirror the owner's current geometry separately from the original
                # stored zone. Never change the sequence or grant a new permission.
                a.pop('review_price',None)
                if a['watch_ready']:
                    a['review_price']=dict(setup_bar=setup_time(frame,chosen),close=bar.c,
                        atr=atr,zone={i:chosen[i] for i in ('name','lo','hi')},
                        native_ready=bool(e.get('ready') and d.get('side')==s and d.get('status')=='READY'))
                if name=='Five Elements':
                    a['five']=review(a,d,c,now)
    if book:
        def rank(a):
            return (a['strategy_id']==d.get('system') and a['direction']==d.get('side')
                    and a['signal_family']==d.get('family'),not a.get('provisional'),STAGES.index(a['current_state']),
                    -a.get('distance',float('inf')))
        d['scenario']=deepcopy(max(book.values(),key=rank))


def thesis(p):
    sig=p['signal'];e=sig.get('engine') or {};side=str(p['side'])
    return dict(entry_market_regime=sig.get('market_state') or sig.get('regime'),
        entry_direction=p['side'],entry_zone=sig.get('zone'),entry_structure=sig.get('abc'),
        entry_delta=sig.get('entry_flow') or e.get('flow'),entry_oi=sig.get('oi'),
        entry_vector=(e.get('flow') or {}).get('vector'),entry_readiness=e.get('long' if p['side']>0 else 'short'),
        entry_confirmations=e.get('sides',{}).get(side,{}).get('votes'),
        entry_invalidation=p.get('initial_sl'),entry_target=p.get('tp'))


def manage_thesis(p,d,now):
    if 'entry_thesis' not in p:p['entry_thesis']=deepcopy(thesis(p))
    if os.environ.get('MOON_POSITION_REVIEW_V2')=='1':
        from zenalgo_position_review import update
        return update(p,d,now,_legacy_manage_thesis)
    # No stale v2 receipt can be displayed as a fresh assessment after rollback.
    p.pop('position_review',None)
    return _legacy_manage_thesis(p,d,now)


def _legacy_manage_thesis(p,d,now):
    if 'entry_thesis' not in p:p['entry_thesis']=deepcopy(thesis(p))
    old=p['entry_thesis'];s=p['side'];e=d.get('engine')
    health='UNKNOWN';reasons=[]
    if e and d.get('data_quality',{}).get('quality')=='OK':
        own=e['sides'][str(s)];opp=e['sides'][str(-s)]
        zone=old['entry_zone'];px=d['price']
        tape=d['suite']['tape']
        real=tape.get('valid') and not tape.get('disputed') and tape.get('at')==d['trigger_bar']+60
        flow=tape['delta'] if real else None
        waves=d['suite']['modules']['Waves']['metrics']
        broken=zone and (px-zone['lo' if s>0 else 'hi'])*s<0
        against=opp['score']>=C.TIER_A and bool(opp['choices'])
        if broken:reasons.append('ZONE')
        if old.get('entry_market_regime') in ('TREND_UP','TREND_DOWN') and d['market_state']!=old['entry_market_regime']:
            reasons.append('REGIME_CHANGE')
        absorption=d['suite']['modules']['Heavy Delta']['metrics'].get('research_v2',{}).get('absorption')
        if absorption==-s:reasons.append('ABSORPTION')
        if opp['votes']['structure']:reasons.append('STRUCTURE')
        if not own['regime']['allowed']:reasons.append('REGIME')
        if own['score']<opp['score']:reasons.append('DIRECTION')
        if real and flow*s<0:reasons.append('DELTA')
        votes=d['suite']['modules']['Engine']['metrics'].get('research_v2',{})
        oi_for=votes.get(str(s),{}).get('tape_oi_vote')
        if votes.get(str(-s),{}).get('tape_oi_vote'):reasons.append('OI')
        if waves['divergence'].get('regular')==-s:reasons.append('DIVERGENCE')
        if against:reasons.append('OPPOSITE')
        if (p['tp']-px)*s<=0:reasons.append('TARGET')
        if old['entry_invalidation'] is not None and (px-old['entry_invalidation'])*s<=0:
            health='INVALIDATED';reasons.append('INVALIDATION')
        elif not d['oi'].get('valid') or not real or oi_for is None:reasons.append('MISSING')
        elif broken and opp['votes']['structure'] and flow*s<0:health='INVALIDATED'
        elif against or len(reasons)>=3:health='AT_RISK'
        elif reasons or own['score']<(old['entry_readiness'] or 0):health='WEAKENING'
        elif own['score']>(old['entry_readiness'] or 0) and oi_for and flow*s>0:health='STRONG'
        else:health='VALID'
        p['review']=dict(score=own['score'],regime=d['market_state'],delta=flow,
                         source=d['confirmation_source'],oi=d['suite']['modules']['Advanced Open Interest']['metrics'].get('research_v2',{}).get('tag_by_tape'),distance_tp=(p['tp']-px)*s)
    else:
        reasons.append('MISSING')
        p.pop('review',None)
    history=p.setdefault('health_history',[])
    if not history or history[-1][1]!=health:
        history.append([now,health,reasons]);del history[:-100]
    p.update(health=health,health_group='HEALTHY' if health in ('STRONG','VALID') else health,
             health_reasons=reasons,reviewed_at=now)


def link(state,k,p,d,now):
    sig=p['signal'];key=f"{sig.get('system')}/{sig.get('family')}/{p['side']}"
    a=state.get('scenarios',{}).get(k,{}).pop(key,None)
    if a and a.get('current_state') not in FINAL:
        review=d.get('execution_review',{})
        a['execution_basis']='NATIVE_SEQUENCE' if review.get('sequence')==a['setup_id'] else 'NATIVE'
        # Attach evidence only to the actual winning plan, including a size fallback.
        matched=next((c for c in d.get('suite',{}).get('candidates',[])
                      if (c['system'],c['family'],c['side'])==(sig.get('system'),sig.get('family'),p['side'])
                      and c.get('zone')==sig.get('zone')),None)
        if matched and matched.get('confirmation',{}).get('setup')==a['setup_id']:
            sig['entry_confirmation']=deepcopy(matched['confirmation'])
        for stage in ('EXECUTION_PENDING','EXECUTED','MANAGING'):transition(a,stage,now)
        a['entry_plan']=dict(entry=p['entry'],sl=p['sl'],tp=p['tp'])
        a['risk_plan']=dict(risk_usdt=p['risk'],net_rr=p['net_rr'],cost_r=p['cost_r'])
        p['scenario']=a
        d['scenario']=deepcopy(a)
    manage_thesis(p,d,now)


def count_funnel(state,rows,now):
    log=state.setdefault('funnel_v3',dict(since=now,last={},systems={}))
    log.setdefault('verified_since',now)
    tape_log=log.setdefault('tape_counts',{})
    for k,d in rows.items():
        bar=d.get('trigger_bar')
        if bar is None or log['last'].get(k,-1)>=bar:continue
        log['last'][k]=bar
        tape=d['suite']['tape']
        label='DEALS' if tape.get('valid') else tape.get('reason') or 'UNKNOWN'
        counts=tape_log.setdefault(k,{})
        counts[label]=counts.get(label,0)+1
        book=state.get('scenarios',{}).get(k,{})
        p=state['positions'].get(k)
        filled=p and p.get('entry_cycle')==now
        for side,x in d['engine']['sides'].items():
            for n,branches in x['checks'].items():
                for b in branches:
                    f=b['family'];id_=f'{n}/{f}/{side}'
                    row=log['systems'].setdefault(id_,{})
                    owned=filled and p['side']==int(side) and p['signal']['system']==n and p['signal']['family']==f
                    a=(p.get('scenario') if owned else book.get(id_)) or {}
                    marks=a.get('confirmation_timestamps',{})
                    c=next((v for v in d['suite']['candidates'] if v['system']==n and v['family']==f and v['side']==int(side)),None)
                    good=d.get('data_quality',{}).get('quality')=='OK'
                    flags=dict(scanned=True,valid=good,direction=good and x['score']>=C.READY_SCORE and
                        x['score']-d['engine']['sides'][str(-int(side))]['score']>=C.DIRECTION_GAP,
                        zone=bool(a),touch='touch' in marks,reaction='reaction' in marks,
                        sequence=a.get('sequence_confirmed'),native=not b['missing'],
                        geometry=bool(c),economic=c and not c.get('reject'),executed=owned)
                    # Separate the new common/independent comparison from legacy totals.
                    flags.update(deals=good and d.get('confirmation_source')=='DEALS',
                                 watch_ready=good and a.get('watch_ready'),
                                 independent_plan=good and c and not c.get('reject') and
                                     x['regime']['allowed'] and not x['veto'],
                                 common_plan=good and c and not c.get('reject') and flags['direction']
                                     and x['regime']['allowed'] and not x['veto'])
                    for key,value in flags.items():row[key]=row.get(key,0)+int(bool(value))
