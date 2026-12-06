"""v16.7 experimental profit selection. Isolated PAPER, not a fitted model.
No changes to v16.6 controls or main account. All decision features are causal.
"""
from __future__ import annotations
import math, os
import mexc_universe_v1718 as universe
from copy import deepcopy
from mexc_direction import closed_prefix, trigger_age_limit, contiguous
from mexc_geometry import geometry, directional_round, POLICY
from mexc_opportunity import cost_r, rates
from mexc_equity_v165 import limits
from mexc_portfolio_intelligence import size as contract_size
from mexc_alpha_selection_v161 import clip, entry_context
from mexc_adaptive_alpha_v163 import momentum_evidence
from mexc_regime_v164 import regime_features, economic_geometry
import mexc_supertrend_v166 as st

PROFILE='V167_PROFIT'
ST_SCHEMA='MEXC_V167_SUPERTREND_1'
LEGACY_SCHEMA='MEXC_V167_LEGACY_1'
SCHEMAS=(ST_SCHEMA,LEGACY_SCHEMA)
DAY=86400000
FAMILY_ARCH={**dict.fromkeys(('MOMENTUM','STRUCTURE_CONTINUATION'),'TREND'),**dict.fromkeys(('BREAKOUT_RETEST','TREND_PULLBACK'),'RETEST'),**dict.fromkeys(('LIQUIDITY_SWEEP','FAILED_BREAKOUT','EXHAUSTION','EARLY_STRUCTURE_SHIFT','COUNTERTREND_WAVE'),'REVERSAL')}
KEEP=180

def enabled():return os.getenv('BZU_V167_PAPER','false').lower() in ('true','1','yes')
def slot(sym):return 'v167_'+sym.lower()
def cap(book):return limits(book,pct=3.,leverage=5.,flex=True,resize=True)
def rows(book,suffix):return [h for k in book.get('_v167_slots',[]) for h in book.get(k+suffix,[])]
def positions(book):return [book[k+'_active'] for k in book.get('_v167_slots',[]) if book.get(k+'_active')]
def bars(sc,data):return [sc.Bar(int(b['t'])*1000,float(b['o']),float(b['h']),float(b['l']),float(b['c']),float(b.get('v',0))) for b in data or []]

def estimate(c,history,unfilled,now):
    """Conditional return from same model, direction, route and exit archetype.
    Shrink toward zero; no positive edge assumed for a cold start. Modeled LIMIT
    fills are down-weighted because their OHLC order/queue is uncertain.
    """
    n=0;weight=total=0.;seen=set();schema=c['model_schema'];route=c['order_type'];arch=c['alpha_exit_policy'];side=c['side']
    for h in sorted(history,key=lambda x:x.get('closed_ts') or 0,reverse=True):
        if h.get('close_origin')=='MANUAL' or h.get('reason')=='MANUAL_CLOSE':continue
        end=h.get('closed_ts');start=h.get('opened_ts');key=h.get('signal_event_key') or h.get('trade_id')
        if (not key or key in seen or h.get('source','PAPER')!='PAPER' or h.get('model_schema')!=schema or h.get('side')!=side or h.get('route')!=route or h.get('alpha_exit_policy')!=arch or not isinstance(end,int) or not isinstance(start,int) or not start<end<now or now-end>21*DAY):continue
        if h.get('cost_status') in ('FUNDING_HISTORY_UNAVAILABLE','FUNDING_MARK_PROXY_PARTIAL'):continue
        quality=h.get('quality');w=1. if quality=='OBSERVED_M1' else .25 if route=='LIMIT' and quality=='AMBIGUOUS_LIMIT_FILL' else 0.
        v=h.get('net_r')
        if not w or not isinstance(v,(int,float)) or not math.isfinite(v):continue
        seen.add(key);w*=2**(-(now-end)/(7*DAY));w*=1. if h.get('family')==c.get('family') else .4;w*=1. if h.get('symbol')==c['symbol'] else .55;w*=1. if h.get('regime')==c.get('regime') else .6
        weight+=w;total+=w*clip(v,-4,4);n+=1
    # Filled/cancelled attempts: actual PAPER policy only; no shadow or future labels.
    fills=misses=0.;attempts=set()
    if route=='LIMIT':
        for h,filled in [(h,True) for h in history]+[(h,False) for h in unfilled]:
            end=h.get('closed_ts') if filled else h.get('ts');start=h.get('placed_ts');key=(h.get('signal_id') or h.get('trade_id'),start)
            if (not key[0] or key in attempts or h.get('source','PAPER')!='PAPER' or h.get('model_schema')!=schema or h.get('side')!=side or h.get('alpha_exit_policy')!=arch or (h.get('route') if filled else h.get('order_type'))!='LIMIT' or not isinstance(end,int) or not isinstance(start,int) or not start<end<now or now-end>21*DAY):continue
            if h.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR'):continue
            attempts.add(key);w=(.25 if h.get('quality')=='PARTIAL_ENTRY_BAR' else 1.)*2**(-(now-end)/(7*DAY))*(1. if h.get('symbol')==c['symbol'] else .5)
            if filled:fills+=w
            else:misses+=w
    # Beta(2,2) neutral LIMIT assumption, explicitly not calibrated; MARKET
    # PAPER assumes immediate executable quote, not a real fill guarantee.
    p=1. if route=='MARKET' else (2+fills)/(4+fills+misses)
    return {'expected_r':total/(12+weight),'p_fill':p,'effective_n':weight,'n':n,'fill_weight':fills,'miss_weight':misses,'status':'SHRUNK_PAPER' if n else 'COLD_START_NEUTRAL'}

def exit_policy(c):
    a='TREND' if c['model_schema']==ST_SCHEMA else FAMILY_ARCH[c['family']]
    c.update(alpha_exit_policy='V167_'+a,tp1_enabled=False,tp1=None,time_stop_enabled=False,idea_review_enabled=False,be_trigger=None)
    e,d,s,t=float(c['entry']),float(c['risk']),int(c['side']),float(c['tick'])
    # Cap, never extend past the detector's structural liquidity target.
    max_r={'TREND':2.5,'RETEST':2.5,'REVERSAL':2.0}[a]
    original=float(c['tp'])
    if c['model_schema']!=ST_SCHEMA:
        candidate=directional_round(e+s*min(max_r*d,s*(original-e)),t,-s)
        # Do not reject an otherwise valid original target just because the
        # experimental archetype's shorter target is uneconomic after costs.
        if s*(candidate-e)/d-cost_r(c,candidate,partial=False)>=1.15:c['tp']=candidate
    c['rr']=s*(c['tp']-e)/d;c['net_rr']=c['rr']-cost_r(c,c['tp'],partial=False);c['net_rr_estimate']=c['net_rr']
    c['trail_start_r']=1.5 if a=='RETEST' else 1.25 if a=='REVERSAL' else 2.5
    # TREND/REVERSAL fixed targets; RETEST structural trailing only after 1.5R.
    c['geometry_policy']=POLICY if a=='RETEST' else None
    if a=='REVERSAL':c.update(idea_review_enabled=True) # existing causal thesis-decay review
    return c

def correlation(a,b):
    """Pearson on synchronized closed M5 returns, no bridging session gaps."""
    def returns(xs):return {y.ts:math.log(y.close/x.close) for x,y in zip(xs,xs[1:]) if y.ts-x.ts==300000 and x.close>0 and y.close>0}
    x,y=returns(a),returns(b);keys=sorted(x.keys()&y.keys())[-60:]
    if len(keys)<24:return None
    u=[x[k] for k in keys];v=[y[k] for k in keys];mu=sum(u)/len(u);mv=sum(v)/len(v);u=[z-mu for z in u];v=[z-mv for z in v];den=math.sqrt(sum(z*z for z in u)*sum(z*z for z in v))
    return clip(sum(i*j for i,j in zip(u,v))/den,-1.,1.) if den else None

def size(c,book,budget,reserved):
    """One gross shared risk + notional budget, contract-rounded DOWN.
    Correlation is a soft exposure discount, never a hedge-credit to gross risk.
    """
    if not budget:return None
    ur,un=reserved(book);e=float(c['entry']);stp=float(c['stop']);d=abs(e-stp)
    if not all(math.isfinite(x) for x in (ur,un,e,stp,d)) or min(e,stp,d)<=0:return None
    related=0.
    for p in positions(book):
        if p['symbol']==c['symbol']:return None
        rho=c.get('v167_correlations',{}).get(p['symbol'])
        if rho is None:rho=.65 if p.get('cluster')==c.get('cluster')=='CRYPTO' else .25
        adverse=max(0.,rho*c['side']*p['side'])
        related+=adverse*float((p.get('sizing') or {}).get('portfolio_reserved_risk_usd') or 0.)
    br=budget['risk_usd'];weight=clip(float(c.get('risk_multiplier',1.)),.10,1.);discount=1/(1+related/max(br*.5,1e-12))
    rb=min(br-ur,br*weight*discount);nb=budget['notional_usd']-un
    cost=max((float(c.get('fee_rate',0))+float(c.get('slippage_rate',0)))*(2+d/e)+float(c.get('spread_cost_rate',0))*(1+d/e),cost_r(c,stp,partial=False)*d/e)
    z,reason=contract_size(e,stp,rb,nb,cost*e/(e+stp),c.get('contract_spec'),require_contract=True)
    if z is None:c['alpha_execution_reason']=reason;return None
    return {**(c.get('sizing') or {}),'deposit_usdt':budget['deposit_usdt'],'risk_pct':budget['risk_pct'],'max_leverage':budget['max_leverage'],'position_usdt':z['notional'],'risk_usd':z['risk_usd'],'effective_leverage':z['notional']/budget['deposit_usdt'],'target_profit_usd':z['qty']*abs(c['tp']-e),'portfolio_reserved_risk_usd':z['reserve_usd'],'contracts':z['contracts'],'contract_size':z['contract_size'],'contract_step':z['contract_step'],'portfolio_capped':True,'v167_correlation_discount':discount}

def recover_ok(c,unfilled,now,m1,atr_fn,quote):
    prior=[h for h in unfilled if h.get('symbol')==c['symbol'] and h.get('side')==c['side'] and h.get('family')==c['family'] and h.get('model_schema')==c['model_schema'] and isinstance(h.get('ts'),int) and 0<=now-h['ts']<=15*60000]
    if not prior:return True
    h=max(prior,key=lambda x:x['ts']);known=c.get('signal_known_ts',0);tick=c['tick'];level=h['entry'];s=c['side']
    # Structural review is a deliberate cancellation, not an observed miss.
    # Allow a genuinely new episode immediately; do not impose a 15m cooldown.
    if h.get('reason')=='LIMIT_THESIS_INVALIDATED' and h.get('quality')=='REVIEW_CANCEL':
        return known>h['ts'] and c.get('signal_event_key')!=h.get('signal_event_key')
    if h.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR') or known<=h['ts'] or c.get('signal_event_key')==h.get('signal_event_key'):return False
    closed=closed_prefix(m1,60000,now);a=max(tick,atr_fn(closed));tol=min(.35*h['risk'],max(2*tick,.35*a));after=[b for b in closed if b.ts>=h['ts']]
    return bool(after and abs(c['entry']-level)<=tol and abs(quote-level)<=tol and any(b.low-tick<=level<=b.high+tick for b in after) and s*(after[-1].close-after[-1].open)>0)

def passive(sc,c,base,spec,m1,m5,m15,h1,now,force_alt=False):
    """Only rescue price/geometry refusals through passive retest; never MARKET.
    Rebuild geometry at level and retain all unrelated invalidation guards.
    """
    reasons=set(c.get('rejection_codes') or []);safe={'GEOMETRY_OR_EXECUTION','CHASE_DISTANCE','NEAR_LIQUIDITY'}
    if not reasons<=safe or (not force_alt and not reasons&{'CHASE_DISTANCE','NEAR_LIQUIDITY'}) or c.get('retest_level') is None:return None
    if force_alt and c.get('order_type')!='MARKET':return None
    s=c['side'];tick=c['tick'];level=directional_round(c['retest_level'],tick,-s);q=base['ask' if s==1 else 'bid'];a5=sc.atr(m5);a15=sc.atr(m15)
    if not (contiguous(m1,60000,3) and 0<=now-m1[-1].ts-60000<180000 and max(2*tick,.15*a5)<=s*(q-level)<=.8*a5 and s*(level-c['structural_stop'])>0 and s*(m1[-1].close-level)>0):return None
    a1=max(tick,sc.atr(m1[:-1]));last=m1[-1]
    if s*(last.close-last.open)<-.8*a1:return None
    costs=rates(c['symbol'],'LIMIT');fee=(costs['entry_fee_rate']+costs['exit_fee_rate'])/2;slip=(costs['entry_slip_rate']+costs['exit_slip_rate'])/2
    g=geometry(spec,c,level,s,tick,a5,a15,m15,h1,fee,slip,c.get('alignment_tier')=='ALIGNED')
    if not g['valid'] or g['net_rr']<1.15 or base['ask']-base['bid']>.20*g['risk']:return None
    return {**c,**g,**costs,'entry':level,'order_type':'LIMIT','fee_rate':fee,'slippage_rate':slip,'spread_cost_rate':max(0.,(base['ask']-base['bid'])/(2*level)),'maker_pullback':True,'limit_ttl_min':15,'status':'READY','rejection_codes':[],'v167_recovery':'PASSIVE_RETEST'}

def prepare(sc,base,raw,history,unfilled,consumed,now,m1,m5,m15,h1,spec,correlations,*,supertrend_route=False,defer_target=False):
    c={**base,**raw};c.pop('_alpha_candidates',None)
    reasons=list(c.get('rejection_codes') or []);is_st=supertrend_route or c.get('setup')=='SUPERTREND_M15_M1_PULLBACK'
    if is_st and c.get('status')!='READY':return None
    if not is_st:
        # Activate original shadow-only detector families in this experimental account only.
        if c.get('research_variant') in ('STRUCTURE_CONTINUATION','COUNTERTREND_WAVE','RETEST_12','MEMORY_RETEST'):
            c['v167_variant']=c.pop('research_variant');reasons=[x for x in reasons if x!='RESEARCH_ONLY']
        if c.get('research_variant') or c.get('family') not in FAMILY_ARCH:return None
        # Existing M5 context requirement may be replaced by a fresh, strong
        # closed M1 reaction; never override invalidation, spread or chase.
        if c.get('trigger_tf')=='M1' and contiguous(m1,60000,3) and 0<=now-c.get('signal_known_ts',0)<60000 and 'M1_NO_M5_CONTEXT' in reasons:
            last=m1[-1];a=max(c['tick'],sc.atr(m1[:-1]));side=c['side'];anchor=c.get('structural_stop');ref=c.get('reference')
            if anchor is not None and ref is not None and side*(last.close-last.open)>=.45*a and side*(last.close-ref)>=-.15*a and side*(last.close-anchor)>0:
                reasons=[r for r in reasons if r not in ('M1_NO_M5_CONTEXT','NO_LOCAL_SHIFT_EVIDENCE')];c['risk_multiplier']=float(c.get('risk_multiplier',1.))*.65;c['v167_early_m1']=True
        # In v1684 only, retain an otherwise valid entry whose sole defect is the initial TP.
        if defer_target and 'NEAR_LIQUIDITY' in reasons and set(reasons)<= {'NEAR_LIQUIDITY','GEOMETRY_OR_EXECUTION'}:
            e,stop,d,q,tick=map(float,(c['entry'],c['stop'],c['risk'],base['ask' if c['side']==1 else 'bid'],c['tick']))
            side=c['side'];anchor=float(c['structural_stop'])
            safe=e>0 and stop>0 and d>tick and side*(anchor-stop)>=-1e-9 and side*(q-anchor)>0 and base['ask']-base['bid']<=.20*d and (c['order_type']=='LIMIT' and side*(q-e)>=tick*.5 or c['order_type']=='MARKET' and abs(q-float(c['reference']))<=float(c['chase_cap']))
            if safe:c['valid']=True;reasons=[];c['v1684_deferred_target']=True
        c['rejection_codes']=reasons
        if reasons:
            c=passive(sc,c,base,spec,m1,m5,m15,h1,now)
            if c is None:return None
        if not c.get('valid'):return None
        c['spread_cost_rate']=max(0.,(float(base['ask'])-float(base['bid']))/(2*float(c['entry'])))+st.EXTRA_SPREAD
    known=c.get('signal_known_ts',0)
    if not 0<=now-known<trigger_age_limit(c.get('trigger_tf')) or c.get('signal_id') in consumed or c.get('signal_event_key') in consumed:return None
    if known<=max((h['closed_ts'] for h in history if h.get('symbol')==c['symbol']),default=0):return None
    c.update(v167=True,model_schema=ST_SCHEMA if is_st else LEGACY_SCHEMA,alpha_profile=PROFILE,v167_route='SUPERTREND' if is_st else 'LEGACY',alpha_execution=True,alpha_limit_strict=True,contract_spec=base['contract_spec'],v167_correlations=correlations,status='READY',rejection_codes=[])
    quote=base['ask' if c['side']==1 else 'bid'];tick=c['tick']
    if c['order_type']=='MARKET' and not is_st and abs(quote-float(c['reference']))>float(c['chase_cap'])+1e-9:return None
    if c['order_type']=='LIMIT' and c['side']*(quote-c['entry'])<tick*.5:return None
    if not recover_ok(c,unfilled,now,m1,sc.atr,quote):return None
    if not is_st and c['family']=='MOMENTUM':
        f=momentum_evidence(c,m1,m5,now,quote,sc.atr);c['v167_momentum']=f
        if f['lost'] or f['reversed_impulse']:return None
        if c['order_type']=='MARKET' and (f['late'] or f['fading']):return None
        c['risk_multiplier']=float(c.get('risk_multiplier',1.))*clip(.65+.35*f['quality'],.5,1.)
    c=exit_policy(c);loss=1+cost_r(c,c['stop'],partial=False)
    if min(c['entry'],c['stop'],c['tp'],c['risk'])<=0 or c['side']*(c['entry']-c['stop'])<=0 or (c['net_rr']<(1.5*loss if is_st else 1.15) and not (defer_target and c.get('v1684_deferred_target'))):return None
    feat=regime_features(m1,now,tick);pot=economic_geometry(c,feat);c['v167_potential']=pot
    # Soft regime sizing, never a family gate. Unknown prior remains neutral.
    arch=c['alpha_exit_policy'];aligned=feat['side']==c['side'];w=1.
    if feat['state']=='RANGE' and arch!='V167_REVERSAL':w=.75
    elif feat['state']=='TREND' and not aligned:w=.70
    elif feat['state']=='TRANSITION':w=.85
    if not is_st and c.get('v167_variant') in ('STRUCTURE_CONTINUATION','COUNTERTREND_WAVE'):w*=.65
    c['risk_multiplier']=clip(float(c.get('risk_multiplier',1.))*w,.10,1.)
    meta=estimate(c,history,unfilled,now)
    if meta['effective_n']>=8:c['risk_multiplier']*=clip(1.+.25*meta['expected_r'],.70,1.)
    c['v167_expected']=meta;c['meta']={'expected_r_estimate':meta['expected_r'],'effective_n':meta['effective_n']}
    # Only a tie-breaker, not part of the estimated return or a hard rejection.
    reach=pot['historical_reach_net_r'];c['v167_tie']=clip((float(c.get('score',0))-78)/200,-.10,.10)+(.03*clip(reach,-1,1) if reach is not None else 0.)
    return c

def update(sc,book,state,inputs,allow_new=True):
    now=int(state['updated_ts']);book.setdefault('started_ts',now)
    if book.get('last_run_ts',-1)>=now:raise ValueError('Non-monotonic v16.7 time')
    specs={s['symbol']:s for s in sc.INSTRUMENTS};specs.update({r['symbol']:sc.instrument_spec(r['symbol']) for r in state['instruments'] if r['symbol'] not in specs});book['_v167_slots']=universe.slots(book,[slot(s['symbol']) for s in sc.INSTRUMENTS])
    book['consumed_signals']={k:v for k,v in book.get('consumed_signals',{}).items() if 0<=now-v<DAY}
    by={r['symbol']:r for r in state['instruments']};data={};diag={}
    for sym,row in by.items():
        raw=deepcopy(inputs.get(sym) or {});base={**deepcopy(row),**{k:v for k,v in raw.items() if k!='_alpha_candidates' and not k.startswith('_v164_')}}
        for k in ('candles_1m','candles_5m','candles_15m','_trend_h1','contract_spec','quote_valid','analysis_fresh','trend_tick_valid','quote_ts','bid','ask','price'):
            if k in row:base[k]=deepcopy(row[k])
        fund=raw.get('_v164_funding_fields')
        if fund is not None:
            for k in ('funding_events','funding_data_status','funding_history_incomplete'):base.pop(k,None)
            base.update(fund)
        data[sym]=(base,raw.get('_alpha_candidates',[]),*[closed_prefix(bars(sc,row.get(k,[])),step,now) for k,step in (('candles_1m',60000),('candles_5m',300000),('candles_15m',900000),('_trend_h1',3600000))])
    # All old reservations are advanced before any new admission. Use copies so
    # lifecycle projection cannot overwrite new raw candidate prices.
    for sym,(base,*_) in data.items():
        if book.get(slot(sym)+'_active'):sc._advance_single_slot(slot(sym),sc._slot_group(base['cluster']),{'instruments':[deepcopy(base)]},book,now_ms=now,advance_only=True)
    history=rows(book,'_history');unfilled=rows(book,'_unfilled');pool=[]
    for sym,(base,raw,m1,m5,m15,h1) in data.items():
        diag[sym]={'disposition':'WATCH','candidates':0,'detected':len(raw),'rejections':[]}
        if base.get('retired_symbol') or not allow_new or book.get(slot(sym)+'_active') or not (base.get('analysis_fresh') and base.get('quote_valid') and base.get('trend_tick_valid') and base.get('contract_spec') and 0<=now-base.get('quote_ts',0)<=60000):continue
        if not (0<float(base['bid'])<=float(base['ask']) and math.isfinite(float(base['ask']))):continue
        co={other:correlation(m5,d[3]) for other,d in data.items() if other!=sym}
        stc=st.select(sc,base,[],book['consumed_signals'],now,'ST_M15_ADAPTIVE',m1=m1,m15=m15,h1=h1,contract=base['contract_spec'],spec=specs[sym])
        diag[sym]['st_reason']=stc.get('st166',{}).get('reason')
        alternatives=[]
        for r in raw:
            if r.get('order_type')!='MARKET':continue
            x={**base,**r};x['rejection_codes']=[v for v in x.get('rejection_codes',[]) if v!='RESEARCH_ONLY']
            alt=passive(sc,x,base,specs[sym],m1,m5,m15,h1,now,force_alt=True)
            if alt is not None:alternatives.append(alt)
        seen_routes=set()
        for candidate in [*raw,*alternatives,stc]:
            c=prepare(sc,base,candidate,history,unfilled,book['consumed_signals'],now,m1,m5,m15,h1,specs[sym],co)
            if c is not None:
                key=(c.get('signal_id'),c['order_type'],c['entry'],c['stop'],c['tp'])
                if key not in seen_routes:seen_routes.add(key);pool.append(c);diag[sym]['candidates']+=1
            else:
                diag[sym]['rejections'].extend(candidate.get('rejection_codes') or ['V167_ROUTE_OR_ECONOMY_REVALIDATION'])
        diag[sym]['rejections']=list(dict.fromkeys(diag[sym]['rejections']))[:12]
    # Recompute executable risk and USD EV after each admission, across ALL
    # instruments/routes. No cluster slot order and no double-use of a signal.
    while pool:
        ranked=[];budget=cap(book)
        for c in pool:
            if book.get(slot(c['symbol'])+'_active') or c.get('signal_id') in book['consumed_signals'] or c.get('signal_event_key') in book['consumed_signals']:continue
            z=size(c,book,budget,sc._reserved)
            if z is None:
                d=diag[c['symbol']];d['budget_reason']=c.get('alpha_execution_reason','PORTFOLIO_BUDGET');continue
            c['sizing']=z;m=c['v167_expected'];ev=m['p_fill']*z['risk_usd']*m['expected_r'];c['v167_expected']={**m,'expected_usd':ev,'risk_usd':z['risk_usd']};c['rank_score']=ev
            ranked.append(c)
        if not ranked:break
        pick=max(ranked,key=lambda c:(c['rank_score'],c['v167_tie'],c['net_rr'],c['symbol'],c.get('signal_id') or ''))
        sym=pick['symbol'];key=slot(sym)
        sc._advance_single_slot(key,sc._slot_group(pick['cluster']),{'instruments':[pick]},book,now_ms=now,budget=budget)
        if book.get(key+'_active'):
            a=book[key+'_active'];book['admissions']=book.get('admissions',0)+1;diag[sym].update(disposition='IN_TRADE',expected=a.get('v167_expected'),route=a.get('v167_route'),exit=a.get('alpha_exit_policy'))
            pool=[c for c in pool if c['symbol']!=sym]
        else:pool=[c for c in pool if c is not pick]
    book['last_run_ts']=now;book['cycles']=book.get('cycles',0)+1
    for k in book['_v167_slots']:
        h=book.get(k+'_history',[])
        if len(h)>KEEP:
            old=h[:-KEEP];book[k+'_history']=h[-KEEP:];arc=book.setdefault('archived',{})
            vals=[x['net_usd'] for x in old]
            for name,val in dict(net=sum(vals),trades=len(vals),wins=sum(v>0 for v in vals),gross_profit=sum(v for v in vals if v>0),gross_loss=-sum(v for v in vals if v<0)).items():arc[name]=arc.get(name,0)+val
            book['archived_last_closed_ts']=max(book.get('archived_last_closed_ts',0),max(x['closed_ts'] for x in old))
        for suf,n in (('_unfilled',240),('_prior_daily',60)):
            if k+suf in book:book[k+suf]=book[k+suf][-n:]
    hist=rows(book,'_history');vals=[h['net_usd'] for h in hist];arc=book.get('archived',{});net=sum(vals)+arc.get('net',0);trades=len(vals)+arc.get('trades',0);wins=sum(v>0 for v in vals)+arc.get('wins',0);gp=sum(v for v in vals if v>0)+arc.get('gross_profit',0);gl=-sum(v for v in vals if v<0)+arc.get('gross_loss',0)
    active=positions(book);eq=100+net+sum(a.get('pnl_usd',0) for a in active);book['peak']=max(book.get('peak',100),eq);book['mdd']=max(book.get('mdd',0),book['peak']-eq);r,n=sc._reserved(book);budget=cap(book);cut=now-7*DAY;covered=book.get('archived_last_closed_ts',0)<cut
    for a in active:diag.setdefault(a['symbol'],{}).update(disposition='IN_TRADE',expected=a.get('v167_expected'),route=a.get('v167_route'),exit=a.get('alpha_exit_policy'))
    result={'mode':'PAPER_SEPARATE_ACCOUNT','started_ts':book['started_ts'],'asof_ts':now,'cycles':book['cycles'],'initial_deposit':100.,'equity_usdt':eq,'realised_usdt':net,'trades':trades,'wins':wins,'wr_pct':100*wins/trades if trades else None,'pf':gp/gl if gl else None,'scan_mdd_usdt':book['mdd'],'reserved_usdt':r,'risk_budget_usdt':budget['risk_usd'],'risk_pct':3.,'risk_policy':'EQUITY_CAPPED','reserved_notional_usdt':n,'notional_cap_usdt':budget['notional_usd'],'over_cap':r>budget['risk_usd']+1e-6 or n>budget['notional_usd']+1e-6,'allocation':'V167_GLOBAL_CORRELATION','open_count':len(active),'open_positions':[{k:a.get(k) for k in ('symbol','side','entry','stop','tp','phase','pnl_usd','alpha_profile','alpha_exit_policy','v167_route','v167_expected')} for a in active],'recent_closed':sorted(hist,key=lambda h:h['closed_ts'],reverse=True)[:3],'weekly_closed_usdt':sum(h['net_usd'] for h in hist if h['closed_ts']>=cut) if covered else None,'weekly_full':covered and book['started_ts']<=cut,'v167':diag,'allow_new':allow_new,'admissions':book.get('admissions',0),'extra_spread_bps':4}
    book['last_summary']=result;return result
