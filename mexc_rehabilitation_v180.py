"""Promote only a prospectively confirmed, validated B/C order to primary PAPER.
No migration of A, no historical fill, no new risk/sizing policy.
"""
import os
import math
import mexc_setup_optimizer_v179 as opt

VERSION='V180_SCENARIO_REHABILITATION_1'
LEGACY_REASONS={'V171_SHADOW_QUARANTINE','V171_NEGATIVE_EXACT_POLICY','V1711_PRIOR_ROUTE_WEAK',
                'V171_CALIB_LIMIT_ONLY','V171_CALIB_NEEDS_TREND','V171_CALIB_NEEDS_STRONG_EXPANSION',
                'V171_PROBATION_NEEDS_EXPANSION'}
COST_FIELDS=('fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate')

def enabled():
    return opt.enabled() and os.getenv('BZU_V180_REHABILITATION','true').lower() in ('true','1','yes')

def marker(h):
    return (h.get('v167_expected') or {}).get('v180_activation') or {}

def context_key(pair,arm):
    return '|'.join(map(str,(*opt._key(pair,2),arm)))

def ready(rec):
    return (rec.get('state')=='RESEARCH_READY' and rec.get('choice') in ('B','C') and
            rec.get('depth') in (1,2) and rec.get('train_n',0)>=opt.MIN_TRAIN and rec.get('holdout_n',0)>=opt.MIN_VALID)

def last_failure(history,key):
    # Separate actual primary outcomes by exact optimized scenario context.
    # Two consecutive losses require fresh evidence after the second loss.
    rows=sorted((h for h in history if marker(h).get('key')==key and h.get('close_origin')!='MANUAL'
                 and isinstance(h.get('net_r'),(int,float)) and isinstance(h.get('closed_ts'),int)),key=lambda h:h['closed_ts'])
    # Persist the most recent failure even if later rows exist.
    return max((b['closed_ts'] for a,b in zip(rows,rows[1:]) if a['net_r']<0 and b['net_r']<0),default=0)

def record_failures(book,history,now):
    cuts=book.setdefault('v180_failure_cutoffs',{})
    for key in {marker(h).get('key') for h in history if marker(h).get('key')}:
        cut=last_failure(history,key)
        if cut:cuts[key]=max(cuts.get(key,0),cut)
    # No training label can be older than 90 days; older cuts are obsolete.
    book['v180_failure_cutoffs']={k:v for k,v in cuts.items() if 0<=now-v<=90*opt.DAY}

def candidates(book,original,history,now):
    """Only independent B/C that transitioned to a resting order *this scan*.
    Fresh detector must still match the frozen episode, context and geometry.
    An arm that already filled or a previously submitted shadow order cannot
    be copied into the primary account.
    """
    if not enabled():return
    research=book.get('v178_pairs',{})
    for identity,p in research.get('active',{}).items():
        rec=p.get('v179_recommendation') or {}
        if p.get('source')!='INDEPENDENT' or not ready(rec):continue
        arm=rec['choice'];a=p['arms'].get(arm) or {}; base=p['arms'].get('A') or {}
        if a.get('status') or a.get('phase')!='PENDING_LIMIT' or a.get('opened_ts') is not None or a.get('placed_ts')!=now:continue
        remain=math.ceil((a['expires_ts']-now)/60000)
        if remain<1 or a.get('data_gap'):continue
        if (original.get('symbol'),original.get('side'),original.get('v167_route'),original.get('order_type'))!=(p['symbol'],p['side'],p['route'],p.get('original_order_type')):continue
        if (original.get('signal_event_key') or original.get('signal_id'))!=(base.get('signal_event_key') or base.get('signal_id')):continue
        ctx=original.get('v178_context') or {};old=p.get('context') or {}
        if any(ctx.get(k)!=old.get(k) for k in ('htf_state','relative')):continue
        plan=opt.plan(original,now)
        if not plan or any(plan.get(k)!=(p.get('v179_plan') or {}).get(k) for k in ('version','tf','scale_source','level','mode')):continue
        if original.get('v178_origin',{}).get('level')!=base.get('v178_origin',{}).get('level'):continue
        tick=original['tick']
        if any(not math.isclose(float(original[k]),float(a[k]),rel_tol=0,abs_tol=tick*1e-6) for k in ('entry','stop','tp','risk')):continue
        # No transfer of a recommendation across a newly adverse performance
        # period. Recompute strictly from labels known before registration.
        key=context_key(p,arm);cut=max(last_failure(history,key),book.get('v180_failure_cutoffs',{}).get(key,0))
        if cut and p['placed_ts']<=cut:continue
        rows=[r for r in research.get('results',[]) if not cut or r.get('placed_ts',0)>cut]
        checked=opt.recommend(rows,p,p['placed_ts'])
        if not ready(checked) or checked['choice']!=arm:continue
        # Confirm current quote, passive side, fresh data; zero retroactive fills.
        bid,ask=original.get('bid'),original.get('ask');ts=original.get('quote_ts')
        if not (original.get('quote_valid') and isinstance(ts,int) and 0<=now-ts<=60000 and 0<bid<=ask):continue
        side=original['side'];q=bid if side==1 else ask
        if side*(q-a['entry'])<tick*.5 or ask-bid>.20*a['risk']:continue
        if any(isinstance(original.get(k),(int,float)) and isinstance(a.get(k),(int,float)) and original[k]>a[k]+1e-12 for k in ('entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate')):continue
        x={**original,**{k:a[k] for k in COST_FIELDS if k in a},
           'order_type':'LIMIT','maker_pullback':True,'alpha_limit_strict':True,'limit_ttl_min':int(remain)}
        z=a.get('sizing') or {}
        activation=dict(version=VERSION,key=key,arm=arm,identity=identity,original_order_type=p['original_order_type'],
                        confirmed_ts=a.get('v179_confirmed_ts') if arm=='C' else a.get('v178_confirmed_ts'),
                        trained_before=p['placed_ts'],train_n=checked['train_n'],holdout_n=checked['holdout_n'],
                        holdout=checked['holdout'],contracts=z.get('contracts'),contract_size=z.get('contract_size'),
                        risk_usd=p['risk_usd'],expires_ts=a['expires_ts'])
        if not activation['contracts'] or not activation['contract_size'] or activation['confirmed_ts'] is None:continue
        yield x,activation

def matching_size(z,activation):
    if not z:return False
    return all(math.isclose(float(z.get(k,0)),float(activation.get(k,-1)),rel_tol=1e-10,abs_tol=1e-10)
               for k in ('contracts','contract_size','risk_usd'))

def summary(book,routes,history,now):
    research=book.get('v178_pairs',{});out={}
    # Evidence-ready context is reported separately from legacy quarantine.
    allpairs=list(research.get('active',{}).values())+research.get('results',[])
    for route in routes:
        ps=[p for p in allpairs if p.get('route')==route and p.get('source')=='INDEPENDENT' and p.get('v179_plan')]
        contexts={}
        for p in sorted(ps,key=lambda x:x['placed_ts']):
            rec=p.get('v179_recommendation') or {}
            if ready(rec):
                key=context_key(p,rec['choice']);cut=max(last_failure(history,key),book.get('v180_failure_cutoffs',{}).get(key,0))
                contexts[key]=dict(arm=rec['choice'],state='REVALIDATION_REQUIRED' if cut else 'EVIDENCE_READY',
                                   train_n=rec['train_n'],holdout_n=rec['holdout_n'])
        hs=[h for h in history if h.get('v167_route')==route and marker(h)]
        out[route]=dict(state='EVIDENCE_READY' if any(x['state']=='EVIDENCE_READY' for x in contexts.values()) else 'COLLECTING',
                        contexts=dict(list(contexts.items())[-12:]),primary_closed=len(hs),primary_wins=sum(h.get('net_r',0)>0 for h in hs))
    return dict(version=VERSION,enabled=enabled(),mode='PAPER_PROBATION_ONLY',routes=out)
