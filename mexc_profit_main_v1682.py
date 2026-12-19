"""Primary PAPER presentation for the existing V168 book; no order execution.
Legacy is drain-only. Preserve separate ledgers, never merge or copy trades.
"""
import mexc_decision_v1688 as decision
import mexc_universe_v1718 as universe
import mexc_asset_dna_v171 as dna
from mexc_risk_v172 import REFERENCE_BALANCE, REFERENCE_MAX_RISK
from mexc_paper_session_reset import session_history
from mexc_profit_v168 import PROFILE, MIN_RISK, MAX_RISK, MIN_TP, budget, positions, rows, MAX_POSITIONS, MAX_UNPROTECTED, locked_profit, POSITION_MARGIN, INITIAL_BALANCE, PORTFOLIO_RISK, MIN_LEVERAGE, MAX_LEVERAGE, RISK_SCALE, recorded_scale, compatible_reservation, REFERENCE_MIN_TP

GROUPS=(('oil','OIL'),('cm','CRYPTO'),('metal','METAL'))

def drain_legacy_pending(memory,now):
    for key,_ in GROUPS:
        a=memory.get(key+'_active')
        if a and a.get('phase')=='PENDING_LIMIT':
            memory.setdefault(key+'_unfilled',[]).append({**{k:a.get(k) for k in ('symbol','signal_id','signal_event_key','placed_ts','entry','stop','tp','sizing','model_schema')},'ts':now,'reason':'LIMIT_LEGACY_RETIRED','quality':'ADMIN_CANCEL'})
            memory[key+'_active']=None


def publish(sc,state,memory):
    """Publish only the selected account, even when it is empty or fails.
    Group cards are display groupings, not allocations. All active assets remain visible.
    """
    state['legacy_paper']={'mode':'DRAIN_ONLY','allow_new':False,'portfolio':state.get('portfolio'),
        'slots':{k:state.get(k+'_slot',{}) for k,_ in GROUPS},'closed_history':state.get('closed_history',[])}
    state['main_profile']=PROFILE
    state['slot_layout']='V172_MULTI_POSITION'  # retain dashboard contract, one unprotected risk, multiple protected OPENs
    state['main_policy']={'reference_balance_usdt':REFERENCE_BALANCE,'reference_max_risk_usdt':REFERENCE_MAX_RISK,'min_risk_usd':MIN_RISK,'max_risk_usd':MAX_RISK,'risk_scale':RISK_SCALE,'min_net_tp_usd':dna.MIN_TP if dna.enabled() else MIN_TP,'reference_min_net_tp_usd':dna.MIN_TP if dna.enabled() else MIN_TP,'reference_target_risk_usd':dna.RISK_TARGET if dna.enabled() else None,'target_risk_usd':None,'sizing_policy':'FIXED_100_RISK_CEILING','strict_risk':dna.strict_risk() if dna.enabled() else False,'max_leverage':MAX_LEVERAGE,'min_leverage':MIN_LEVERAGE,'max_unprotected':MAX_UNPROTECTED,'max_positions':MAX_POSITIONS,'position_margin_usdt':POSITION_MARGIN,'initial_balance_usdt':INITIAL_BALANCE,'trade_allocation_usdt':POSITION_MARGIN}
    summary=state.get('parallel_v164',{}).get('accounts',{}).get(PROFILE,{})
    book=memory.get('parallel_v164',{}).get('books',{}).get(PROFILE,{})
    now=state['updated_ts']; valid=summary.get('mode')=='PAPER_SEPARATE_ACCOUNT' and summary.get('asof_ts')==now
    state['main_status']='OK' if valid else 'ERROR'
    if not valid and state.get('health',{}).get('status')=='OK':
        state['health']['status']='DEGRADED'
        state['health']['main_profile_error']=summary.get('error','PROFILE_UNAVAILABLE')
    state['main_summary']=summary if valid else {'mode':'ERROR','error':summary.get('error','PROFILE_UNAVAILABLE')}
    active=positions(book); hist=session_history(book,rows(book,'_history')); by_sym={a['symbol']:a for a in active}
    diag=summary.get('v168',{}) if valid else {}
    groups={s['symbol']:sc._slot_group(s['cluster']) for s in sc.INSTRUMENTS};groups.update(XPT_USDT='METAL',UKOIL_USDT='OIL',ATOM_USDT='CRYPTO')
    day=sc._kyiv_day(now)
    all_hist=[]
    for k,g in GROUPS:
        ah=[a for a in active if groups.get(a['symbol'])==g]
        ah.sort(key=lambda a:(a.get('placed_ts') or a.get('opened_ts') or 0),reverse=True)
        hh=sorted(({**h,'slot':g} for h in hist if groups.get(h['symbol'])==g),key=lambda h:h['closed_ts'])
        all_hist.extend(hh);today=[h for h in hh if sc._kyiv_day(h['closed_ts'])==day]
        daily=dict(day=day,trades=len(today),wins=sum(h['net_usd']>0 for h in today),losses=sum(h['net_usd']<0 for h in today),net_r=round(sum(h.get('net_r',0) for h in today),4),net_usd=round(sum(h['net_usd'] for h in today),2))
        state[k+'_slot']=dict(occupied=bool(ah),active=ah[0] if ah else None,active_positions=ah,daily=daily,daily_all=daily,last_closed=hh[-1] if hh else None,history=hh[-50:])
    state['closed_history']=sorted(all_hist,key=lambda h:h['closed_ts'],reverse=True)[:120]
    from mexc_profit_v168 import ROUTES as V168_ROUTES, old_evidence as v168_old_evidence
    _q_hist=[h for h in rows(book,'_history') if v168_old_evidence(h)]+[h for h in book.get('v168_probe_history',[]) if v168_old_evidence(h)]
    state['quarantine_monitor']=dna.quarantine_monitor_update(V168_ROUTES,_q_hist,now,memory)
    _rehab=summary.get('v180_rehabilitation',{}) if valid else {}
    for r in state['quarantine_monitor']['routes']:
        if r['route'] in _rehab.get('routes',{}):
            r['v180_rehabilitation']=_rehab['routes'][r['route']]
            if r['in_quarantine'] and _rehab.get('enabled'):
                r['reason_ua']+=' · A/B/C: '+('сценарій готовий до PAPER-випробування' if r['v180_rehabilitation']['state']=='EVIDENCE_READY' else 'навчання окремого сценарію')
    state['quarantine_monitor']['v180_enabled']=bool(_rehab.get('enabled'))
    cap=budget(book)
    state['main_policy']['initial_balance_usdt']=cap['initial_balance_usdt']
    state['defaults']={'deposit_usdt':cap['deposit_usdt'],'risk_pct':100*MAX_RISK/POSITION_MARGIN,'max_leverage':MAX_LEVERAGE,'min_leverage':MIN_LEVERAGE,'position_margin_usdt':POSITION_MARGIN,'max_positions':MAX_POSITIONS}
    state['portfolio']={**cap,'risk_policy':'V168_SINGLE_RISK','allocation':'ONE_UNPROTECTED_ASSET','used_risk_usd':summary.get('reserved_usdt') if valid else None,'used_notional_usd':summary.get('reserved_notional_usdt') if valid else None,'margin_used_usdt':summary.get('margin_used_usdt') if valid else None,'open_count':len(active),'free_slots':summary.get('free_slots',0) if valid else 0,'protected_count':summary.get('protected_count',0) if valid else 0,'unprotected_count':summary.get('unprotected_count',len(active)) if valid else len(active),'free_margin_usdt':summary.get('free_margin_usdt') if valid else None,'status':('OVER_CAP' if summary.get('over_cap') else 'OK') if valid else 'ERROR'}
    for row in state['instruments']:
        sym=row['symbol']; a=by_sym.get(sym); d=diag.get(sym,{})
        # Strip old trade/idea fields and never expose a legacy READY or position.
        row.update(main_profile=PROFILE,status='WATCH',status_ua='СПОСТЕРІГАЄМО',side=0,side_ua='—',setup=None,setup_ua=None,family=None,entry=None,stop=None,tp=None,rr=None,sizing=None,order_type=None,phase=None,signal_id=None,signal_event_key=None,opened_ts=None,stop_effective_ts=None,be_trigger=None,be_armed=False,tp1=None,tp1_enabled=False,tp1_hit=False,stale_tightened=False,action_alert=None,time_stop_countdown_min=None,research_variant=None,geometry_reason=None,min_rr=None,cluster_locked=False,rejection_codes=[],candidate_count=d.get('candidates',0),reason_ua='Очікуємо структурну можливість',score=0)
        for f in ('profit_lock_trigger_price','profit_lock_peak_r','profit_lock_trigger_r','grandfathered_5_7'):row.pop(f,None)
        row['v168_diagnostics']=d
        if d.get('limit_cancelled'):row['limit_cancelled']=d['limit_cancelled']
        else:row.pop('limit_cancelled',None)
        if not valid:
            row.update(analysis_fresh=False,reason_ua='Профіль 5/7 не оновлено',status_ua='ДАНІ НЕСВІЖІ',rejection_codes=['V168_PROFILE_UNAVAILABLE'])
        else:
            row['rejection_codes']=d.get('rejections',[])
            opts=[o for o in d.get('target_options',[]) if not o.get('research_only') and o.get('net_tp_usd') is not None]
            if opts:
                best=max(opts,key=lambda o:(bool(o.get('eligible')),bool(o.get('money_ok')),tuple(o.get('decision_rank') or decision.option_rank(o)),-float(o.get('barrier_strength') or 0),-float(o.get('barriers') or 0)))
                row['v168_best_potential']=best
                if best.get('reason'):row['rejection_codes']=[best['reason']]
                elif best.get('eligible'):row['rejection_codes']=['V168_NOT_SELECTED']
            if not row['rejection_codes'] and d.get('entry_routes') and all(v=='DATA_UNAVAILABLE' for v in d['entry_routes'].values()):
                row['reason_ua']='Недостатньо свіжих даних для перевірки маршрутів'
                row['rejection_codes']=['ST_DATA_UNAVAILABLE']
            elif not row['rejection_codes'] and d.get('entry_routes'):
                states=list(d['entry_routes'].values())
                reason=next((k for k in ('LOCAL_BREAK_FAILED','LOCAL_M5_OPPOSING','SMC_COUNTER_LOCAL_WAIT_REACTION','SMC_WAIT_RETEST','INVALIDATED','OPPOSITE_IMPULSE','CHASE_OR_REVERSED','STOP_OR_SPREAD','SMC_NO_STRUCTURAL_TARGET','DATA_GAP_AFTER_TRIGGER','SMC_NO_LIVE_ZONE') if k in states), 'V168_NO_CONFIRMED_ROUTE')
                row['reason_ua']='Очікуємо структурну можливість'
                row['rejection_codes']=[reason]
            elif not row['rejection_codes'] and d.get('st_reason'):row['rejection_codes']=[d['st_reason']]
        if a:
            fields=('phase','side','side_ua','setup','setup_ua','family','entry','stop','initial_stop','tp','rr','risk','peak_r','sizing','order_type','score','signal_id','signal_event_key','opened_ts','opened_kyiv','stop_effective_ts','be_trigger','be_armed','tp1','tp1_enabled','tp1_hit','action_alert','stale_tightened','time_stop_countdown_min','geometry_policy','target_kind','trail_reason','model_schema','trigger_tf','trigger_offset','v167_route','v167_expected','v168_tp_band','v1686_zone','v1686_target_zone','alpha_profile','funding_regime','funding_pct','risk_multiplier','v171_runner','v171_asset_class','v171_entry','v171_locked','v1713_runner_state','v1712_post_target_policy','v1713_release_status','v1713_policy','v1715_decision','v1715_policy')
            row.update({k:a[k] for k in fields if k in a})
            row.update(status='IN_TRADE',status_ua='ЛІМІТКА ОЧІКУЄ' if a.get('phase')=='PENDING_LIMIT' else 'В УГОДІ',reason_ua='V168_PROFIT_5_7 · '+str(a.get('v167_route',''))+(' · PAPER: структурний вхід, прогноз невалідований' if (a.get('v167_expected') or {}).get('structural_pilot') else ''),lifecycle_quality=a.get('quality'))
            row['v168_locked_profit_usd']=locked_profit(a,now) if valid else None
            z=a.get('sizing') or {};row['grandfathered_5_7']=float(z.get('deposit_usdt',0))>POSITION_MARGIN+1e-8 or not compatible_reservation(a)
            if a.get('v171_runner') and not (a.get('v1713_policy') or a.get('v1715_policy')) and a.get('risk') and a.get('entry') and a.get('side') in (-1,1):
                from mexc_geometry import directional_round
                from mexc_adaptive_profit_lock import trigger_r
                threshold=trigger_r(a)
                row['profit_lock_trigger_price']=directional_round(float(a['entry'])+int(a['side'])*threshold*float(a['risk']),float(a['tick']),int(a['side']))
                row['profit_lock_peak_r']=float(a.get('peak_r') or 0.)
                row['profit_lock_trigger_r']=threshold
            if not valid:row['analysis_fresh']=False
    # Same eligibility and opportunity ranking as the global selection pool.
    # No price/edge is invented for symbols without a qualified candidate.
    def opportunity_key(r):
        o=r.get('v168_best_potential') or {};rank=tuple(o.get('decision_rank') or decision.option_rank(o)) if o else ()
        return (not bool(o.get('eligible')),not bool(o.get('money_ok')),not bool(o),tuple(-v for v in rank),o.get('barrier_strength') or 0,o.get('barriers') or 0,o.get('rr') or 0,r['symbol'])
    ranked=sorted((r for r in state['instruments'] if not r.get('retired_symbol')),key=opportunity_key)
    for i,r in enumerate(ranked,1):r['opportunity_rank']=i
    state['instruments']=[r for r in state['instruments'] if not r.get('retired_symbol') or r['status']=='IN_TRADE']
    state['instruments'].sort(key=lambda r:(r['status']!='IN_TRADE',r.get('opportunity_rank',999),r['symbol']))
    state['top_pick']=next((r for r in state['instruments'] if r['status']=='IN_TRADE'),None)
    state['ready_count']=0;state['watch_count']=sum(r['status']=='WATCH' for r in state['instruments'])
