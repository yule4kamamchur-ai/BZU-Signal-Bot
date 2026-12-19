"""Independent PAPER tournament. Every profile has its own memory, risk, history and learner."""
from __future__ import annotations
import logging,math,os
from copy import deepcopy
from mexc_regime_v164 import PROFILES,choose,regime_features,economic_geometry
from mexc_microstructure_v164 import fresh,record
from mexc_tail_research_v1622 import slot_order
import mexc_cost_v165 as v165
import mexc_supertrend_v166 as v166

SLOTS=('oil','cm','metal')
KEEP_TRADES=120
KEY='parallel_v164'

def enabled():return os.getenv('BZU_V164_PAPER','false').lower() in ('1','true','yes')
def flow_enabled():return enabled() and os.getenv('BZU_V164_FLOW','true').lower() in ('1','true','yes')

def positions(memory):
    books=memory.get(KEY,{}).get("books",{})
    from mexc_position_v1715 import compare_positions,enabled as position_enabled
    comparisons=compare_positions(books.get('V168_PROFIT_5_7',{})) if position_enabled() else []
    from mexc_paired_entry_v178 import positions as pair_positions
    return comparisons+pair_positions(books.get('V168_PROFIT_5_7',{}))+[b[k+'_active'] for b in books.values() for k in b.get("_v167_slots",SLOTS) if b.get(k+'_active')]+[a for b in books.values() for a in b.get("v168_probes",{}).values()]

def bars(sc,rows):
    return [sc.Bar(int(b['t'])*1000,float(b['o']),float(b['h']),float(b['l']),float(b['c']),float(b.get('v',0))) for b in rows]

def stats(rows):
    vals=[float(h['net_usd']) for h in rows]
    return {'trades':len(vals),'wins':sum(x>0 for x in vals),'gross_profit':sum(x for x in vals if x>0),'gross_loss':-sum(x for x in vals if x<0),'net':sum(vals),'risk':sum(float(h.get('risk_usd',0)) for h in rows)}

def total(book):
    out=stats(sum((book.get(k+'_history',[]) for k in SLOTS),[]))
    for k,v in book.get('archived',{}).items():out[k]+=v
    return out

def compact(book):
    for k in SLOTS:
        rows=book.get(k+'_history',[])
        if len(rows)>KEEP_TRADES:
            if str(book.get('last_summary',{}).get('route','')).startswith('SUPERTREND') or book.get('st166_book'):
                book['archived_last_closed_ts']=max(book.get('archived_last_closed_ts',0),max((h.get('closed_ts',0) for h in rows[:-KEEP_TRADES]),default=0))
            from mexc_storage_v1716 import stage
            stage(book,k+'_history',rows[:-KEEP_TRADES])
            old=stats(rows[:-KEEP_TRADES]);book[k+'_history']=rows[-KEEP_TRADES:]
            a=book.setdefault('archived',{})
            for key,v in old.items():a[key]=a.get(key,0)+v
        for suffix,cap in (('_unfilled',240),('_prior_daily',60)):
            key=k+suffix
            if key in book:book[key]=book[key][-cap:]

def update_latency(root,state):
    start=int(state['scan_started_ts']);now=int(state['updated_ts']);expected=int(state['health']['expected_interval_sec']);d=root.setdefault('latency',{})
    prior=d.get('last_start');interval=(start-prior)/1000 if prior is not None and start>prior else None
    if prior is None or start>prior:
        d['last_start']=start
        if interval is not None:
            d.setdefault('intervals',[]).append(round(interval,3));d['intervals']=d['intervals'][-720:]
        d['last_scan_sec']=round((now-start)/1000,3)
    rows=sorted(d.get('intervals',[]));n=len(rows)
    return {'expected_sec':expected,'last_interval_sec':interval,'samples':n,'median_sec':rows[n//2] if n else None,
            'p95_sec':rows[max(0,math.ceil(.95*n)-1)] if n else None,'over_180_sec':sum(x>180 for x in rows),'last_scan_sec':d.get('last_scan_sec')}

def update(sc,root,state,inputs,flow,allow_new=True,legacy_ledger=(),primary_profit=False,manual_requests=(),allow_new_primary=None):
    """root is a transactional copy owned by caller. No writes to main slots."""
    now=int(state['updated_ts']);books=root.setdefault('books',{});latency=update_latency(root,state);result={};observations={}
    # Use a fixed hypothetical $100 per account. Parent sizing defaults may be
    # smaller; never permit this experiment to exceed either risk/notional cap.
    defaults={'deposit_usdt':100.,'risk_pct':3.,'max_leverage':5.}
    budget={'deposit_usdt':100.,'risk_pct':3.,'risk_usd':3.,'notional_usd':500.}
    if budget['risk_usd']>3.000001:raise ValueError('Parallel risk must not exceed 3 USDT')
    by_sym={r['symbol']:r for r in state['instruments']}
    oi_book=root.setdefault('last_oi',{})
    for sym,row in by_sym.items():
        snap=fresh(flow.get(sym),now);m=bars(sc,row.get('candles_1m',[]));f=regime_features(m,now,row['tick'])
        # Live ticker fields are added only when explicitly present and valid.
        raw=inputs.get(sym,{})
        oi=raw.get('_v164_oi') if row.get('quote_valid') and 0<=now-int(row.get('quote_ts',0))<=60000 else None
        prev=oi_book.get(sym);delta=None
        if isinstance(oi,(int,float)) and math.isfinite(oi) and oi>0:
            if prev and 0<now-prev[0]<=600000 and prev[1]>0:delta=round(100*(oi/prev[1]-1),5)
            oi_book[sym]=[now,oi]
        observations[sym]={'regime':f['state'],'side':f['side'],'change':round(f['change'],4),'vol_ratio':round(f['vol_ratio'],4),
             'oi':oi,'oi_delta_pct':delta,'funding':raw.get('_v164_funding'),**snap}
    record(root,now,observations)
    new_on=allow_new and os.getenv("BZU_V165_PAPER","false").lower() in ("true","1","yes")
    risk5_on=new_on and os.getenv('BZU_V165_RISK5_PAPER','false').lower() in ('true','1','yes')
    st_on=allow_new and os.getenv('BZU_V166_PAPER','false').lower() in ('true','1','yes')
    profiles=(*PROFILES,*(p for p in v165.LIVE_PROFILES if (risk5_on if p.startswith('EQ5') else new_on) or p in books),*(p for p in v166.PROFILES if st_on or p in books))
    for profile in profiles:
        is_st=profile in v166.PROFILES
        is_new=profile in v165.CONFIGS or is_st
        profile_allow=st_on if is_st else allow_new and (not is_new or (risk5_on if profile.startswith('EQ5') else new_on))
        if not profile_allow and profile not in books:continue
        try:
            book=deepcopy(books.get(profile,{}));book.setdefault('started_ts',now)
            if is_st:book['st166_book']=True
            if book.get('last_run_ts',-1)>=now:raise ValueError('Non-monotonic PAPER timestamp')
            history=sum((book.get(k+'_history',[]) for k in SLOTS),[]);items=[];contexts=book.setdefault('contexts',{})
            policy=v166.budget if is_st else (lambda b:v165.budget(b,profile)) if is_new else None
            st_diagnostics={}
            cap=policy(book) if policy else budget
            for sym,row in by_sym.items():
                base=deepcopy(inputs.get(sym) or {})
                candidates=base.pop('_alpha_candidates',[])
                base.pop('_v164_oi',None);base.pop('_v164_funding',None);funding=base.pop('_v164_funding_fields',None)
                if not base:base={**deepcopy(row),'status':'WATCH','status_ua':'ПАУЗА PAPER'};candidates=[]
                # Never admit stale data or use a main-account selected trade as a research signal.
                if not profile_allow or not row.get('analysis_fresh') or not row.get('quote_valid') or not row.get('trend_tick_valid') or not row.get('contract_spec'):
                    candidates=[];base['status']='WATCH'
                for key in ('candles_1m','candles_5m','funding_events','funding_data_status','funding_history_incomplete','contract_spec','require_contract_spec'):
                    if key in row:base[key]=deepcopy(row[key])
                if funding is not None:
                    for key in ('funding_events','funding_data_status','funding_history_incomplete'):base.pop(key,None)
                    base.update(funding)
                m1=bars(sc,base.get('candles_1m',[]));m5=bars(sc,base.get('candles_5m',[]))
                snap=fresh(flow.get(sym),now)
                if is_st:
                    # Market/funding data come from the same scan, not from another account's signal.
                    st_base={**base,**{k:row.get(k) for k in ('analysis_fresh','quote_valid','trend_tick_valid','quote_ts','bid','ask')}}
                    if not profile_allow:st_base['analysis_fresh']=False
                    item=v166.select(sc,st_base,history,book.get('consumed_signals',{}),now,profile,m1=m1,m15=bars(sc,row.get('candles_15m',[])),h1=bars(sc,row.get('_trend_h1',[])),contract=row.get('contract_spec'),spec=sc.instrument_spec(sym))
                    if profile=='ST_M15_HYBRID' and profile_allow and candidates:
                        # Keep all legacy detector families and existing shadow-only restrictions.
                        legacy=v165.choose(base,v166.stress_legacy(candidates),history,book.get('consumed_signals',{}),now,'EQ3_COST',m1=m1,m5=m5,atr_fn=sc.atr,contract=row.get('contract_spec'),available_risk=max(0.,cap['risk_usd']-sc._reserved(book)[0]),flow=snap)
                        item=v166.hybrid(item,legacy)
                    st_diagnostics[sym]=item.get('st166',{})
                else:
                    chooser=v165.choose if is_new else choose
                    item=chooser(base,candidates,history,book.get('consumed_signals',{}),now,profile,m1=m1,m5=m5,atr_fn=sc.atr,contract=row.get('contract_spec'),available_risk=max(0.,cap['risk_usd']-sc._reserved(book)[0]),flow=snap)
                if row.get('retired_symbol'):item.update(status='WATCH',score=0)
                # Candidate generator uses parent budget; recompute under fixed account defaults.
                if item.get('status')=='READY':
                    item['sizing']=sc.compute_sizing(item['entry'],item['stop'],item['tp'],deposit=100.,risk_pct=3.*float(item['risk_multiplier']),max_leverage=5.)
                items.append(item)
            def admission(pick,*unused):
                key=pick.get('signal_id');ctx=observations[pick['symbol']]
                if key:contexts[key]={'regime':ctx['regime'],'side':ctx['side'],'change':ctx['change'],'vol_ratio':ctx['vol_ratio'],'trade_imbalance':ctx.get('trade_imbalance'), 'flow_used':bool(pick.get('v164_flow_used')),'economic':pick.get('v164_economic'),'experiment_variant':pick.get('experiment_variant')}
                if is_new:
                    reserve=float(pick['sizing']['portfolio_reserved_risk_usd'])
                    book['max_admitted_reserve']=max(float(book.get('max_admitted_reserve',0.)),reserve)
                    book['admission_count']=int(book.get('admission_count',0))+1
                    if key:contexts[key].update(cost_v165=pick.get('v165_economic'),family_prior_v165=pick.get('v165_family_prior'),flow_confidence_v165=pick.get('v165_flow_confidence'))
            ordering=(lambda cs,g:slot_order(cs,g,'CROSS_PRIOR_RANK')) if profile=='ALPHA_CROSS_PRIOR' else None
            trial={'instruments':items,'defaults':defaults};sc.update_dual_paper_slots(trial,book,now_ms=now,candidate_order=ordering,admission_observer=admission,budget_policy=policy or (lambda b:budget))
            if is_st:
                for row in trial['instruments']:
                    d=st_diagnostics.get(row['symbol'],{});d.update(disposition=row['status'],execution_reason=row.get('alpha_execution_reason') or (row.get('rejection_codes') or [None])[-1])
            for k in SLOTS:
                for h in book.get(k+'_history',[]):
                    key=h.get('trade_id')
                    if key in contexts:h['v164_context']=contexts.pop(key)
            active=[book[k+'_active'] for k in SLOTS if book.get(k+'_active')]
            liveids={a.get('trade_id') for a in active};book['contexts']={k:v for k,v in contexts.items() if k in liveids}
            compact(book);s=total(book);r,n=sc._reserved(book)
            cap=policy(book) if policy else budget
            if not is_new and (r>budget['risk_usd']+1e-6 or n>500+1e-6):raise AssertionError('PAPER budget')
            eq=100+s['net']+sum(float(p.get('pnl_usd',0)) for p in active)
            book['peak']=max(float(book.get('peak',100)),eq);book['mdd']=max(float(book.get('mdd',0)),book['peak']-eq);book['cycles']=int(book.get('cycles',0))+1
            summary={'mode':'PAPER_SEPARATE_ACCOUNT','started_ts':book['started_ts'],'asof_ts':now,'cycles':book['cycles'],'initial_deposit':100.,'equity_usdt':round(eq,4),'realised_usdt':round(s['net'],4),'trades':s['trades'],'wins':s['wins'],'wr_pct':100*s['wins']/s['trades'] if s['trades'] else None,'pf':s['gross_profit']/s['gross_loss'] if s['gross_loss'] else None,'scan_mdd_usdt':round(book['mdd'],4),'reserved_usdt':r,'risk_budget_usdt':cap['risk_usd'],'open_count':len(active),'open_positions':[{k:p.get(k) for k in ('symbol','side','entry','stop','tp','phase','pnl_usd','alpha_profile','opened_ts')} for p in active],'recent_closed':sorted(sum((book.get(k+'_history',[]) for k in SLOTS),[]),key=lambda h:h['closed_ts'],reverse=True)[:3]}
            if is_new:summary.update(risk_policy=cap['risk_policy'],risk_pct=cap['risk_pct'],notional_cap_usdt=cap['notional_usd'],reserved_notional_usdt=n,over_cap=r>cap['risk_usd']+1e-6 or n>cap['notional_usd']+1e-6,allocation='FLEX_SHARED' if cap['flex_allocation'] else 'THREE_CLUSTER',max_trade_risk_usdt=float(book.get('max_admitted_reserve',0.)),admissions=int(book.get('admission_count',0)))
            if is_st:
                cutoff=now-7*86400000;weekly=sum((book.get(k+'_history',[]) for k in SLOTS),[]);weekly=[h for h in weekly if h['closed_ts']>=cutoff]
                covered=book.get('archived_last_closed_ts',0)<cutoff
                summary.update(st166=st_diagnostics,allow_new=profile_allow,extra_spread_bps=4,route='SUPERTREND_PLUS_LEGACY' if profile=='ST_M15_HYBRID' else 'SUPERTREND_ONLY',weekly_closed_usdt=round(sum(h['net_usd'] for h in weekly),4) if covered else None,weekly_full=covered and book['started_ts']<=cutoff)
            book['last_summary']=summary;books[profile]=book;result[profile]=summary
        except Exception as exc:
            logging.exception('v16.4 independent PAPER failed: %s',profile);result[profile]={'mode':'ERROR','error':type(exc).__name__,'previous':books.get(profile,{}).get('last_summary')}
    # v16.7 runs as a separate transactional book. Controls above are untouched.
    import mexc_profit_v167 as profit
    profit_on=allow_new and profit.enabled()
    if profit_on or profit.PROFILE in books:
        try:
            book=deepcopy(books.get(profit.PROFILE,{}))
            summary=profit.update(sc,book,state,inputs,allow_new=profit_on)
            import json
            json.dumps(book,allow_nan=False);json.dumps(summary,allow_nan=False)
            books[profit.PROFILE]=book;result[profit.PROFILE]=summary
        except Exception as exc:
            logging.exception('v16.7 independent PAPER failed')
            result[profit.PROFILE]={'mode':'ERROR','error':type(exc).__name__,'previous':books.get(profit.PROFILE,{}).get('last_summary')}
    # v16.8: distinct account; existing controls and main account remain unchanged.
    import mexc_profit_v168 as v168
    primary_allow = allow_new if allow_new_primary is None else bool(allow_new_primary)
    v168_on=(primary_allow and os.getenv("BZU_V168_PAPER","true").lower() in ("true","1","yes")) if primary_profit else allow_new and v168.enabled()
    if primary_profit or v168_on or v168.PROFILE in books:
        try:
            book=deepcopy(books.get(v168.PROFILE,{}))
            summary=v168.update(sc,book,state,inputs,v168.transfer_rows(books,legacy_ledger),allow_new=v168_on,flow=flow,**({"manual_requests":manual_requests} if primary_profit and manual_requests else {}))
            import json
            json.dumps(book,allow_nan=False);json.dumps(summary,allow_nan=False)
            books[v168.PROFILE]=book;result[v168.PROFILE]=summary
        except Exception as exc:
            logging.exception('v16.8 independent PAPER failed')
            result[v168.PROFILE]={'mode':'ERROR','error':type(exc).__name__,'previous':books.get(v168.PROFILE,{}).get('last_summary')}
    return {'mode':'PARALLEL_PAPER_ONLY' if allow_new else 'DRAIN_ONLY','accounts':result,'latency':latency,'flow':observations,'samples':len(root.get('samples',[])),'discarded_samples':root.get('discarded_samples',0),'sample_bytes':root.get('sample_bytes',0),'historical_flow':'UNAVAILABLE'}
