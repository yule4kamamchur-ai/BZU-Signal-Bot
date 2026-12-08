"""Independent PAPER money geometry 5/7. No private orders, no retroactive migration.
Up to five independent reservations; structural stop and target are never stretched.
Historical transfer is weak evidence; exact-policy shadow probes remain distinct.
"""
from __future__ import annotations
import math, os
from mexc_risk_v172 import (MAX_RISK, MIN_LEVERAGE, MAX_LEVERAGE,
                            REFERENCE_BALANCE, REFERENCE_MAX_RISK, REFERENCE_MAX_LEVERAGE)
import mexc_universe_v1718 as universe
from copy import deepcopy
import mexc_profit_v167 as prev
import mexc_supertrend_v166 as st
import mexc_entry_v1683 as entries
import mexc_potential_v1684 as potential
import mexc_setups_v1684 as setups
import mexc_shadow_quota_v1685 as quota
import mexc_smc_v1686 as smc
import mexc_confluence_v170 as confluence
import mexc_early_v1687 as early
import mexc_decision_v1688 as decision
import mexc_asset_dna_v171 as dna
import mexc_quality_v173 as quality_model
import mexc_geometry_trend_v174 as geometry_trend
import mexc_btc_impulse_v175 as btc_impulse
import mexc_position_v1715 as position
import mexc_manual_v17165 as manual
import mexc_paper_session_reset as paper_session
from mexc_direction import closed_prefix
from mexc_equity_v165 import equity
from mexc_geometry import POLICY, directional_round
from mexc_opportunity import MODEL_SCHEMA, cost_r, funding_accrual
from mexc_portfolio_intelligence import size as contract_size

PROFILE='V168_PROFIT_5_7'
ORIGINAL_ROUTES=('ST_M15_CONTROL','RETEST_12','MEMORY_RETEST','LIQUIDITY_SWEEP')
ROUTES=ORIGINAL_ROUTES+entries.ROUTES+smc.ROUTES+early.ROUTES
RESEARCH_ROUTES=setups.ROUTES
ALL_ROUTES=ROUTES+RESEARCH_ROUTES
# The original _1 schema mixed target policies in the supplied v16.8.1 patch.
# Keep it recognized for funding/settlement of existing positions, never as exact new evidence.
OLD_SCHEMAS=tuple('MEXC_V168_'+r+'_1' for r in ORIGINAL_ROUTES)
TP_BANDS=('BASE','EXT_30','EXT_35','EXT_40')
def schema_for(route,band):return 'MEXC_V168_'+route+'_2_'+band
DYNAMIC_BANDS=('EXT_50','EXT_60','EXT_80','EXT_120','EXT_TAIL')
SCHEMAS=tuple(schema_for(r,b) for b in TP_BANDS+DYNAMIC_BANDS for r in ALL_ROUTES)+OLD_SCHEMAS
# New policy variants do not borrow the original route/target history.
def potential_schema(route,band,variant='STRUCTURE'):
    return 'MEXC_V1684_'+route+'_'+band+'_'+variant
SCHEMAS+=tuple(potential_schema(r,b,v) for r in ALL_ROUTES for b in TP_BANDS+DYNAMIC_BANDS for v in ('STRUCTURE','LIMIT','M15','H1','H4','SMC_ORDER_BLOCK','SMC_FVG','SMC_ACCUMULATION','SMC_SWEEP_MSS','MEASURED_MOVE'))

SCHEMAS+=tuple(prefix+cls+"_"+r+"_"+b for prefix in ("MEXC_V171_",dna.SCHEMA_PREFIX) for cls in ("OIL","METAL","ALT") for r in ROUTES for b in TP_BANDS+DYNAMIC_BANDS)

DAY=86400000
MIN_RISK=0.0
INITIAL_BALANCE=1000.
POSITION_MARGIN=100.
MAX_POSITIONS=5
PORTFOLIO_RISK=MAX_POSITIONS*MAX_RISK
CAPITAL_KEY="v172_capital"
MIN_TP=7.
MIN_STOP=.002
MAX_RR=4.0  # legacy helper only; current structural targets have no fixed R ceiling
EXTRA_SLIP=.0004  # planning reserve, not a guarantee
MIN_FUND=.0006
GOOD_FUND='FUNDING_SETTLED_RATE_MARK_PROXY'

def enabled():return os.getenv('BZU_V168_PAPER','false').lower() in ('true','1','yes')
def drain_h1():return os.getenv('BZU_V168_H1_DRAIN','false').lower() in ('true','1','yes')
def slot(sym):return 'v168_'+sym.lower()
def rows(b,suffix):return prev.rows(b,suffix)
def positions(b):return prev.positions(b)
def route(c):
    if c.get('setup') in entries.ROUTES+smc.ROUTES+early.ROUTES+RESEARCH_ROUTES:return c['setup']
    if c.get('setup')=='SUPERTREND_M15_M1_PULLBACK':return ROUTES[0]
    if c.get('research_variant') in ROUTES[1:3] and c.get('family')=='BREAKOUT_RETEST':return c['research_variant']
    if c.get('family')=='LIQUIDITY_SWEEP' and not c.get('research_variant'):return ROUTES[3]
    return None

def migrate_capital(book, now):
    """One cash adjustment: start the new policy with 1000 USDT cash, not fabricated PnL.
    Preserve existing trades, historical PnL and old drawdown; never resize active trades.
    """
    if CAPITAL_KEY in book:return
    bal,mark=equity(book, initial=100.)
    if not all(math.isfinite(x) for x in (bal,mark)):raise ValueError('Invalid main account history')
    prior=bal-100.
    book[CAPITAL_KEY]=dict(effective_ts=now,starting_balance_usdt=INITIAL_BALANCE,
        pre_upgrade_realised_usdt=prior,cash_adjustment_usdt=INITIAL_BALANCE-bal,
        prior_peak_usdt=book.get('peak',100.),prior_mdd_usdt=book.get('mdd',0.))
    book['peak']=INITIAL_BALANCE+mark-bal
    book['mdd']=0.

def account_equity(book):
    offset=float(book.get(CAPITAL_KEY,{}).get('pre_upgrade_realised_usdt',0.))
    return equity(book, initial=INITIAL_BALANCE-offset)

def budget(book):
    bal,mark=account_equity(book)
    capital=max(0.,min(INITIAL_BALANCE,bal,mark)) if math.isfinite(bal) and math.isfinite(mark) else 0.
    return dict(deposit_usdt=capital,equity_usdt=mark if math.isfinite(mark) else None,
        balance_usdt=bal if math.isfinite(bal) else None,risk_pct=100*PORTFOLIO_RISK/INITIAL_BALANCE,
        risk_usd=min(PORTFOLIO_RISK,capital),notional_usd=min(MAX_POSITIONS*POSITION_MARGIN*MAX_LEVERAGE,capital*MAX_LEVERAGE),
        max_leverage=MAX_LEVERAGE,min_leverage=MIN_LEVERAGE,max_positions=MAX_POSITIONS,position_margin_usdt=POSITION_MARGIN,
        max_trade_risk_usdt=MAX_RISK,initial_balance_usdt=INITIAL_BALANCE)

def capacity_reason(book, symbol, cap, now, reserved=None):
    active=positions(book)
    if any(a['symbol']==symbol for a in active):return 'V168_SYMBOL_BUSY'
    if len(active)>=MAX_POSITIONS:return 'V172_MAX_POSITIONS'
    used,nom,margin=reserved if reserved is not None else reservations(book,now)
    if not all(math.isfinite(x) for x in (used,nom,margin)):return 'V168_MARGIN'
    if used>=cap['risk_usd']-1e-8:return 'V172_PORTFOLIO_RISK'
    if nom>=cap['notional_usd']-1e-8 or margin>=cap['deposit_usdt']-1e-8:return 'V168_MARGIN'
    return None

def funding_rate_reserve(c):
    f=float(c.get('funding_rate') or 0.)
    if not math.isfinite(f):return math.inf
    # Adverse funding stress: up to 18 hourly events over lifecycle's 18h horizon.
    return max(MIN_FUND,18*max(0.,int(c['side'])*f))

def price_cost(c,exit_price,fund_rate):
    return cost_r(c,exit_price,partial=False)*float(c['risk'])+EXTRA_SLIP*max(float(c['entry']),exit_price)+fund_rate*float(c['entry'])

def exposure(a,now):
    """Current planned stop loss, not original stop; no release on stale/gap/funding uncertainty."""
    z=a.get('sizing') or {}; e=float(a['entry']); n=float(z['position_usdt']); lev=float(z['v168_leverage']); qty=n/e
    if not all(math.isfinite(x) and x>0 for x in (e,n,lev,qty)) or lev>5:return math.inf,math.inf,math.inf
    base=float(z['portfolio_reserved_risk_usd']); margin=n/lev+qty*price_cost(a,float(a.get('initial_stop',a['stop'])),float(z['v168_funding_reserve_rate']))
    if a.get('phase')=='PENDING_LIMIT':return base,n,margin
    s=int(a['side']); stop=float(a['stop']); fund=float(z['v168_funding_reserve_rate']); accrued=max(0.,float(a.get('funding_r',0.)))*float(a['risk'])
    loss=max(0.,qty*(s*(e-stop)+price_cost(a,stop,fund)+accrued))
    # To release risk require fresh executable quote, complete settled-funding data,
    # observed chronological bars and a stop actually effective before/as of now.
    from mexc_runner_v1713 import release_ready,enabled as retention_enabled
    observed=a.get('quality')=='OBSERVED_M1' or release_ready(a,now)
    protected=(a.get('v168_checked_ts')==now and a.get('funding_status')==GOOD_FUND and not a.get('data_gap') and observed and a.get('be_armed') and int(a.get('stop_effective_ts',now+1))<=now)
    if a.get('v171_runner') and retention_enabled():
        a['v1713_release_status']=('RELEASED' if protected and loss<=1e-8 else 'STOP_NOT_NET_PROTECTED' if not a.get('be_armed') or loss>1e-8 else 'STALE_QUOTE_OR_BARS' if a.get('v168_checked_ts')!=now else 'FUNDING_UNCERTAIN' if a.get('funding_status')!=GOOD_FUND else 'EXECUTION_QUALITY' if not observed or a.get('data_gap') else 'STOP_NOT_EFFECTIVE')
    return (loss if protected else max(base,loss)),n,margin

def reservations(book,now):
    e=[exposure(a,now) for a in positions(book)]
    return sum(x[0] for x in e),sum(x[1] for x in e),sum(x[2] for x in e)

def reference_size(c, *, research=False):
    """Exact legacy standalone cash/risk/contract sizing at full 100-USDT capital.
    This virtual account is never debited, reserved or added to PAPER history.
    Research may bypass the money floors, just as in the old implementation.
    """
    return _size(c, {}, research=research, reference=True)


def size(c,book,cap=None,*,research=False):
    """Admit on the old economics first; size real PAPER risk independently.
    Called again by the execution path, so a stale/forged sizing cannot skip the gate.
    Existing OPEN/PENDING_LIMIT records are never resized here.
    """
    if not research:
        # The real exchange policy cannot execute below its minimum integer leverage.
        try: exchange_lev=float((c.get('contract_spec') or {}).get('maxLeverage',MAX_LEVERAGE))
        except (TypeError,ValueError,OverflowError):exchange_lev=math.nan
        if not math.isfinite(exchange_lev) or exchange_lev<MIN_LEVERAGE:
            c['alpha_execution_reason']='V168_CONTRACT_LEVERAGE';return None
    ref=reference_size(c,research=research)
    if research or ref is None:return ref
    actual=_size(c,book,cap)
    if actual is not None:
        actual.update(reference_net_tp_usd=ref['v168_net_tp_usd'],
                      reference_planned_loss_usd=ref['portfolio_reserved_risk_usd'],
                      reference_position_usdt=ref['position_usdt'])
    return actual


def _size(c,book,cap=None,*,research=False,reference=False):
    """Shared geometry, stressed costs, exchange rounding and original money floors."""
    def fail(reason):c['alpha_execution_reason']=reason;return None
    if c.get('target_kind')=='SMC_PLACEHOLDER':return fail('SMC_NO_STRUCTURAL_TARGET')
    if not research and c.get('v167_route') in RESEARCH_ROUTES:return fail('V1684_RECONSTRUCTED_RESEARCH')
    if reference:
        cap={'deposit_usdt':REFERENCE_BALANCE,'risk_usd':REFERENCE_MAX_RISK,
             'notional_usd':REFERENCE_MAX_LEVERAGE*REFERENCE_BALANCE}
        used=nom=margin=0.
    else:
        cap=cap or budget(book); now=int(book.get('_v168_asof',0))
        used,nom,margin=reservations(book,now)
        reason=capacity_reason(book,c['symbol'],cap,now,(used,nom,margin))
        if reason:return fail(reason)
    e,stop,tp,d=map(float,(c['entry'],c['stop'],c['tp'],c['risk']));s=int(c['side'])
    if not all(math.isfinite(x) and x>0 for x in (e,stop,tp,d)) or s not in (-1,1) or abs(s*(e-stop)-d)>1e-8*e:return fail('V168_INVALID_GEOMETRY')
    try:
        tick=float(c['tick']);floor=stop_floor(c)
        if not math.isfinite(tick) or tick<=0:raise ValueError('invalid tick')
    except (KeyError,ValueError,TypeError,OverflowError):return fail('V168_INVALID_STOP_SPEC')
    if d+1e-12*e<max(floor*e,2*tick):return fail('V168_STOP_TOO_TIGHT')
    rr=s*(tp-e)/d
    if not math.isfinite(rr) or rr<1.8-1e-8:return fail('V168_TARGET_R_RANGE')
    if rr>MAX_RR+1e-8 and not (c.get('target_kind') in ('V1684_CONFIRMED_ZONE','V1688_MEASURED_MOVE') and c.get('model_schema') in SCHEMAS and str(c.get('model_schema')).startswith(('MEXC_V1684_','MEXC_V171_',dna.SCHEMA_PREFIX))):return fail('V168_TARGET_R_RANGE')
    f=funding_rate_reserve(c); loss_cost=price_cost(c,stop,f); gain_cost=price_cost(c,tp,f)
    if not all(math.isfinite(x) and x>=0 for x in (f,loss_cost,gain_cost)):return fail('V168_INVALID_COST')
    spec=c.get('contract_spec') or {}
    try: exchange_lev=float(spec.get('maxLeverage',MAX_LEVERAGE))
    except (ValueError,TypeError,OverflowError):return fail('V168_CONTRACT_LEVERAGE')
    if reference:
        # Identical to the original size(): fractional exchange cap and cash cost buffer.
        if not math.isfinite(exchange_lev) or exchange_lev<=0:return fail('V168_CONTRACT_LEVERAGE')
        lev=min(REFERENCE_MAX_LEVERAGE,exchange_lev)
        nb=min(cap['notional_usd'],cap['deposit_usdt']/(1/lev+loss_cost/e))
        risk_cap=REFERENCE_MAX_RISK
    else:
        if not math.isfinite(exchange_lev) or exchange_lev<MIN_LEVERAGE:return fail('V168_CONTRACT_LEVERAGE')
        lev=min(MAX_LEVERAGE,math.floor(exchange_lev))
        # Actual capital allocation retains the current integer-leverage policy.
        room=max(0.,cap['deposit_usdt']-margin)
        margin_limit=min(POSITION_MARGIN,room/(1+lev*loss_cost/e))
        nb=min(cap['notional_usd']-nom,margin_limit*lev)
        risk_cap=MAX_RISK
    z,reason=contract_size(e,stop,min(risk_cap,cap['risk_usd']-used),nb,loss_cost/(e+stop),spec,require_contract=True,min_risk_budget=0.)
    if z is None:return fail(reason)
    planned=z['reserve_usd'];net_tp=z['qty']*(s*(tp-e)-gain_cost)
    if planned<=0 or planned>risk_cap+1e-8:return fail('V168_RISK_OVER_5' if reference else 'V172_RISK_OVER_15')
    if not research and c.get('v171_runner') and net_tp<dna.minimum_tp(c)-1e-8:return fail('V171_NET_TP_LT_8' if dna.asset_class(c['symbol'])=='ALT' else 'V168_NET_TP_LT_7')
    if not research and c.get('v171_runner') and dna.full_risk_required(c) and planned<dna.RISK_TARGET-1e-8:return fail('V171_FULL_RISK_UNAVAILABLE')
    if not research and net_tp<MIN_TP-1e-8:return fail('V168_NET_TP_LT_7')
    if not reference:
        lev=min(lev,max(MIN_LEVERAGE,math.ceil(z['notional']/margin_limit-1e-12)))
    if (not reference and z['notional']/lev>POSITION_MARGIN+1e-8) or z['notional']/lev+margin+z['qty']*loss_cost>cap['deposit_usdt']+1e-8:return fail('V168_MARGIN')
    c.pop('alpha_execution_reason',None)
    return dict(**({'v171_risk_target':dna.RISK_TARGET,'v171_risk_status':'FULL' if planned>=dna.RISK_TARGET-1e-8 else 'MARGIN_OR_CONTRACT_CAPPED'} if c.get('v171_runner') else {}),deposit_usdt=cap['deposit_usdt'],risk_pct=100*planned/POSITION_MARGIN,account_risk_pct=100*planned/cap['deposit_usdt'],max_leverage=MAX_LEVERAGE,min_leverage=MIN_LEVERAGE,position_usdt=z['notional'],risk_usd=z['risk_usd'],effective_leverage=z['notional']/cap['deposit_usdt'] if reference else lev,target_profit_usd=z['qty']*s*(tp-e),portfolio_reserved_risk_usd=planned,contracts=z['contracts'],contract_size=z['contract_size'],contract_step=z['contract_step'],portfolio_capped=True,v168_net_tp_usd=net_tp,v168_leverage=lev,v168_funding_reserve_rate=f,v168_margin_usd=z['notional']/lev,v172_margin_limit_usdt=POSITION_MARGIN,sl_pct=100*d/e,tp_pct=100*s*(tp-e)/e)

def stop_floor(c):
    # Exchange contract metadata normally does not contain strategy stop floors.
    # Use the instrument's detector configuration, never min(global, instrument).
    from mexc_multi_scanner import INSTRUMENTS
    spec=next((x for x in INSTRUMENTS if x['symbol']==c.get('symbol')), {})
    contract=c.get('contract_spec') or {}
    vals=[MIN_STOP,float(spec.get('min_stop_pct',MIN_STOP)),float(contract.get('min_stop_pct',MIN_STOP)),float(c.get('v168_min_stop_pct',MIN_STOP))]
    if not all(math.isfinite(v) and 0<v<1 for v in vals):raise ValueError('invalid stop floor')
    return max(vals)


def tp_band(rr):
    if not math.isfinite(rr) or rr<1.8-1e-8:return None
    for edge,name in zip((2.5,3.,3.5,4.,5.,6.,8.,12.),TP_BANDS+DYNAMIC_BANDS):
        if rr<=edge+1e-8:return name
    return 'EXT_TAIL'


def tag_target(c,barriers=0):
    out=dict(c);e,d,s=float(c['entry']),float(c['risk']),int(c['side'])
    rr=s*(float(c['tp'])-e)/d;band=tp_band(rr)
    out.update(rr=rr,net_rr=rr-cost_r(out,out['tp'],partial=False),v168_tp_band=band,v168_barrier_count=barriers,v168_barrier_class=str(min(2,barriers)))
    out['net_rr_estimate']=out['net_rr']
    if band:out['model_schema']=schema_for(out['v167_route'],band)
    return out


def transfer_rows(books,ledger):
    control=books.get('ST_M15_CONTROL',{})
    return [(h,'CONTROL_PAPER') for k in ('oil','cm','metal') for h in control.get(k+'_history',[])]+[(h,'LEGACY_SHADOW') for h in ledger if h.get('source')=='SHADOW' and h.get('shadow_variant')=='CONTROL_EXIT']

def estimate(c,history,probes,transfers,unfilled,now,probe_unfilled=()):
    """Separate policy evidence and discounted transfers; never treat shadow as PAPER.
    Exact initial geometry, side, route, quality, settled funding and known past.
    """
    history=[h for h in history if not manual.is_manual(h)]
    r=c['v167_route'];schema=c['model_schema'];side=c['side'];order=c['order_type'];groups={}
    band=tp_band(side*(float(c['tp'])-float(c['entry']))/float(c['risk']))
    is_new=str(schema).startswith('MEXC_V1684_')
    schema_matches=bool(band and (schema==schema_for(r,band) or schema==potential_schema(r,band,c.get('v1684_policy','STRUCTURE'))))
    extended=band not in (None,'BASE');barrier=c.get('v168_barrier_class','0')
    for h,src in [(x,'OWN_PAPER') for x in history]+[(x,'OWN_SHADOW') for x in probes]+list(transfers):
        end=h.get('closed_ts');start=h.get('opened_ts');v=h.get('net_r')
        cs=h.get('cost_status')
        if src.startswith('OWN') and cs!=GOOD_FUND:continue
        if not src.startswith('OWN') and cs not in (GOOD_FUND,'FUNDING_HISTORY_UNAVAILABLE','NOT_MODELED',None):continue
        if h.get('side')!=side or h.get('route')!=order or (h.get('quality')!='OBSERVED_M1' and not (is_new and order=='LIMIT' and src.startswith('OWN') and h.get('quality')=='AMBIGUOUS_LIMIT_FILL')) or not isinstance(start,int) or not isinstance(end,int) or not start<end<now or now-end>21*DAY or not isinstance(v,(int,float)) or not math.isfinite(v):continue
        if src.startswith('OWN'):
            if not schema_matches or h.get('model_schema')!=schema or h.get('v167_route')!=r or h.get('alpha_exit_policy')!='V168_STRUCTURAL':continue
            if h.get('v168_tp_band')!=band or ((extended or is_new) and h.get('v168_barrier_class')!=barrier):continue
            try:
                e=float(h['entry']);d=side*(e-float(h['initial_stop']));target=float(h['tp']);x=float(h['exit'])
                if e<=0 or d<=0 or x<=0 or not all(math.isfinite(q) for q in (e,d,target,x)) or tp_band(side*(target-e)/d)!=band:continue
                if is_new and abs(side*(target-e)/d-side*(float(c['tp'])-float(c['entry']))/float(c['risk']))>max(.25,.15*side*(float(c['tp'])-float(c['entry']))/float(c['risk'])):continue
                # Same stressed execution assumption for both own PAPER and own Shadow labels.
                v-=EXTRA_SLIP*max(e,x)/d
            except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
            w=1. if src=='OWN_PAPER' else .35
            if h.get('quality')=='AMBIGUOUS_LIMIT_FILL':w*=.4
        else:
            if is_new or extended or band!='BASE' or h.get('model_schema')!=MODEL_SCHEMA or h.get('tp1_hit'):continue
            if src=='CONTROL_PAPER':
                if r!=ROUTES[0] or h.get('alpha_exit_policy')!='V166_STATIC' or h.get('alpha_profile')!='ST_M15_CONTROL':continue
                w=.35  # different structural protection and sizing; not exact-policy results
            else:
                variant=h.get('research_variant'); actual=variant if variant in ROUTES[1:3] else ROUTES[3] if variant=='ACTIVE_DETECTOR' and h.get('family')=='LIQUIDITY_SWEEP' else None
                if actual!=r or h.get('tp1_enabled') or h.get('time_stop_enabled') or h.get('idea_review_enabled') or set(h.get('rejection_codes') or [])-{'RESEARCH_ONLY','CLUSTER_BUSY','PORTFOLIO_BUDGET','SLOT_BUSY'}:continue
                w=.20
            try:
                e=float(h['entry']);d=side*(e-float(h['initial_stop']));target=float(h['tp']) if src=='LEGACY_SHADOW' or h.get('tp') is not None else e+side*2.5*d;x=float(h['exit'])
                # The old static control did not record TP in every row; its documented
                # target is 2.5R, rounded toward entry. Never transfer it to extended TP.
                if e<=0 or d<=0 or not all(math.isfinite(q) for q in (e,d,target,x)) or x<=0 or d/e+1e-12<stop_floor(h) or tp_band(side*(target-e)/d)!=band:continue
                v-= (EXTRA_SLIP+(st.EXTRA_SPREAD if src=='LEGACY_SHADOW' else 0.)+(MIN_FUND if cs!=GOOD_FUND else 0.))*max(e,x)/d
            except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
        key=h.get('signal_event_key') or h.get('trade_id')
        if not key:continue
        w*=2**(-(now-end)/(7*DAY))*(1. if h.get('symbol')==c['symbol'] else .65)*(1. if h.get('regime')==c.get('regime') else .7)
        hit=(h.get('reason')=='TAKE_PROFIT') if src.startswith('OWN') and h.get('reason') else None
        # Prefer execution over probes of the same episode, even when recency weights differ.
        priority=(src=='OWN_PAPER',src=='OWN_SHADOW',w)
        if key not in groups or priority>groups[key][4]:groups[key]=(w,max(-4.,min(4.,v)),src,hit,priority)
    vals=list(groups.values());weight=sum(w for w,_,_,_,_ in vals);total=sum(w*v for w,v,_,_,_ in vals)
    hit_weight=sum(w for w,_,_,hit,_ in vals if hit is True);observed_weight=sum(w for w,_,_,hit,_ in vals if hit is not None)
    # Descriptive, shrunk target-hit rate, not a calibrated forecast. No label => unknown.
    p_target=(1+hit_weight)/(2+observed_weight) if observed_weight>0 else None
    # Eight zero-edge pseudo-observations; uncertainty is explicit, no fake edge.
    exp=total/(8+weight);n=len(vals)
    paper_fill=prev.estimate({**c,'alpha_exit_policy':'V168_STRUCTURAL'},[h for h in history if not extended or h.get('v168_barrier_class')==barrier],[h for h in unfilled if not extended or h.get('v168_barrier_class')==barrier],now)
    fill=paper_fill['p_fill']; shadow_fills=shadow_misses=0.
    if order=='LIMIT':
        # Do not double count a PAPER attempt and its parallel Shadow variant.
        seen=set()
        for h,filled in [(x,True) for x in history]+[(x,False) for x in unfilled]:
            end=h.get('closed_ts' if filled else 'ts');start=h.get('placed_ts');key=h.get('signal_event_key') or h.get('signal_id')
            if key and h.get('model_schema')==schema and h.get('side')==side and h.get('v167_route')==r and (not extended or h.get('v168_barrier_class')==barrier) and (h.get('route') if filled else h.get('order_type'))=='LIMIT' and isinstance(start,int) and isinstance(end,int) and start<end<now and now-end<=21*DAY and h.get('quality') in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR'):
                seen.add(key)
        for h,filled in [(x,True) for x in probes]+[(x,False) for x in probe_unfilled]:
            end=h.get('closed_ts' if filled else 'ts'); start=h.get('placed_ts');key=h.get('signal_event_key') or h.get('signal_id')
            if not key or key in seen or h.get('model_schema')!=schema or (extended and h.get('v168_barrier_class')!=barrier) or h.get('side')!=side or h.get('v167_route')!=r or (h.get('route') if filled else h.get('order_type'))!='LIMIT' or not isinstance(start,int) or not isinstance(end,int) or not start<end<now or now-end>21*DAY or h.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR'):continue
            seen.add(key);w=.20*2**(-(now-end)/(7*DAY))*(1. if h.get('symbol')==c['symbol'] else .5)
            if filled:shadow_fills+=w
            else:shadow_misses+=w
        fill=(2+paper_fill['fill_weight']+shadow_fills)/(4+paper_fill['fill_weight']+paper_fill['miss_weight']+shadow_fills+shadow_misses)
    counts={src:sum(s==src for _,_,s,_,_ in vals) for src in ('OWN_PAPER','OWN_SHADOW','CONTROL_PAPER','LEGACY_SHADOW')}
    enough=schema_matches and n>=3 and weight>=.5 and (not extended or hit_weight>0 and observed_weight>=.5)
    # A changed target/entry policy needs its own observations; analogues are not execution evidence.
    if is_new:enough=enough and n>=12 and weight>=3 and hit_weight>0 and observed_weight>=3
    if r in RESEARCH_ROUTES:enough=False
    return dict(expected_r=exp,p_fill=fill,p_target=p_target,target_hit_weight=hit_weight,target_observed_weight=observed_weight,tp_band=band,barrier_class=barrier,n=n,effective_n=weight,source_counts=counts,shadow_fill_weight=shadow_fills,shadow_miss_weight=shadow_misses,uncertainty='HIGH' if weight<8 else 'UNVALIDATED',status='SHRUNK_COMPATIBLE_PRIOR' if enough else 'INSUFFICIENT_COMPATIBLE_PRIOR',eligible=enough and exp>0)


def structural_tp(c,m15,h1,now):
    """Return base and nearest confirmed structural target per extended R band.
    Closed, consecutive three-bar pivots only; merge nearby levels into zones.
    The caller sizes/ranks all variants by their own observed net expectancy.
    Unknown extended policies remain Shadow; never pick the farthest by default.
    """
    if c.get('status')!='READY':return []
    e,d,s,tick=float(c['entry']),float(c['risk']),int(c['side']),float(c['tick'])
    if not all(math.isfinite(v) and v>0 for v in (e,d,tick)) or s not in (-1,1):return []
    levels=[]
    for bars,step,keep in ((m15,900000,60),(h1,3600000,48)):
        rows=closed_prefix(bars or [],step,now)[-keep:]
        for a,b,z in zip(rows,rows[1:],rows[2:]):
            if b.ts-a.ts!=step or z.ts-b.ts!=step:continue
            x=float(b.high if s==1 else b.low);neighbors=(a.high,z.high) if s==1 else (a.low,z.low)
            if math.isfinite(x) and x>0 and s*(x-e)>tick and all(s*(x-y)>=tick*.5 for y in neighbors):
                levels.append(s*(x-e))
    # Use nearest edge of each zone; no lookahead or fabricated resistance levels.
    zones=[];tol=max(2*tick,.15*d)
    for dist in sorted(levels):
        if not zones or dist-zones[-1]>tol:zones.append(dist)
    def barriers(tp):return sum(dist+tol<s*(tp-e) for dist in zones)
    base=tag_target(c,barriers(c['tp']));out=[base];seen={base['v168_tp_band']}
    if c.get('setup')!='SUPERTREND_M15_M1_PULLBACK':return out
    # v1683 alternatives keep the first structural target; no new untested TP extension.
    for dist in zones:
        tp=directional_round(e+s*dist,tick,-s)
        rr=s*(tp-e)/d;band=tp_band(rr)
        if tp<=0 or band in (None,'BASE') or band in seen or s*(tp-c['tp'])<=tick*.5:continue
        seen.add(band)
        out.append(tag_target({**c,'tp':tp,'target_kind':'V168_CONFIRMED_SWING'},barriers(tp)))
    return out

def potential_targets(c,series,now,smc_zones=()):
    """Structural candidates for every route, with separate policy schemas.
    Retain the existing policy as control. All changed targets are new evidence.
    """
    out=[];seen=set()
    for x in potential.levels(c,series,now,smc_zones):
        x=tag_target(x,x.get('v1684_barriers',0));band=x['v168_tp_band']
        if band is None:continue
        # Current path only allows >4R at an actual observed level.
        if x['rr']>4.0+1e-8 and x.get('target_kind') not in ('V1684_CONFIRMED_ZONE','V1688_MEASURED_MOVE'):continue
        changed=x.get('target_kind') in ('V1684_CONFIRMED_ZONE','V1688_MEASURED_MOVE') or c.get('v1684_entry_optimizer') or c.get('v1684_reconstructed') or c.get('v1684_deferred_target')
        if changed:
            policy='MEASURED_MOVE' if x.get('target_kind')=='V1688_MEASURED_MOVE' else c.get('setup_timeframe','M15') if c.get('v1684_reconstructed') else 'SMC_'+x['v1686_target_zone'] if x.get('v1686_target_zone') else 'LIMIT' if c.get('v1684_entry_optimizer') else 'STRUCTURE'
            x.update(v1684_policy=policy,model_schema=potential_schema(x['v167_route'],band,policy))
        # Keep multiple real zones in a band: the nearest may miss the $7 floor.
        key=(x['model_schema'],x['order_type'],x['tp'])
        if key in seen:continue
        seen.add(key);out.append(x)
    return out


def prepare(sc,base,raw,history,unfilled,consumed,now,m1,m5,m15,h1,spec):
    name=route(raw)
    if not name:return None
    # Reuse existing safety, passive recovery, and causal detector geometry.
    c=prev.prepare(sc,base,raw,history,[],consumed,now,m1,m5,m15,h1,spec,{},supertrend_route=name in entries.ROUTES+smc.ROUTES+early.ROUTES+RESEARCH_ROUTES,defer_target=True)
    if c is None:return None
    c.update(v168=True,v167=False,model_schema=schema_for(name,'BASE'),v168_min_stop_pct=float(spec['min_stop_pct']),alpha_profile=PROFILE,v167_route=name,alpha_exit_policy='V168_STRUCTURAL',risk_multiplier=1.,geometry_policy=POLICY,trail_start_r=1.5,tp1_enabled=False,tp1=None,time_stop_enabled=False,idea_review_enabled=False,be_trigger=None)
    c=tag_target(c)
    # A TP change must not bypass LIMIT retry protections: include old and other
    # target variants of the same entry route when checking the previous attempt.
    relevant=[{**h,'model_schema':c['model_schema']} for h in unfilled if h.get('v167_route')==name]
    if not prev.recover_ok(c,relevant,now,m1,sc.atr,base['ask'] if c['side']==1 else base['bid']):return None
    return c

# Shadow probes have identical levels and lifecycle, but no portfolio capital.
# Retain bounded event IDs and model labels for cold-start learning only.
def probe_advance(sc,book,data,now):
    pending=book.setdefault('v168_probes',{});out=book.setdefault('v168_probe_history',[])
    for k,a in list(pending.items()):
        if a['symbol'] not in data:continue
        item=data[a['symbol']][0];res=sc.advance(a,item,now,round_price=sc.round_price,legacy_cursor=book.get('last_run_ts',0))
        if not res:
            if a.get('opened_ts') is not None:funding_accrual(a,item,now)
            continue
        del pending[k]
        if res['reason'].startswith('LIMIT_'):
            misses=book.setdefault('v168_probe_unfilled',[]);misses.append({**{f:a.get(f) for f in ('symbol','side','model_schema','v167_route','signal_event_key','signal_id','placed_ts','order_type','v168_tp_band','v168_barrier_class','v1684_policy')},'source':'SHADOW','quality':res['quality'],'ts':res['closed_ts'],'reason':res['reason']})
            from mexc_storage_v1716 import stage
            stage(book,'v168_probe_unfilled',misses[:-1200]);del misses[:-1200]
            continue
        fund,status=funding_accrual(a,item,res['closed_ts']);e=a['entry'];d=a['risk'];x=res['exit']
        net=a['side']*(x-e)/d-cost_r(a,x,partial=False)-fund
        out.append({**{f:a.get(f) for f in ('symbol','side','family','regime','model_schema','v167_route','signal_event_key','signal_id','opened_ts','placed_ts','alpha_exit_policy','entry','initial_stop','risk','tp','v168_tp_band','v168_barrier_count','v168_barrier_class','v1684_policy','v1684_predicted_tp','v1684_raw_tp','v1684_reject_reason','setup_timeframe','v1685_features','v1686_zone','v1686_target_zone','v171_runner','v171_asset_class','v171_entry','v1713_policy','v1713_migrated','spread_cost_rate')},**({'v172_quality':a['v172_quality']} if 'v172_quality' in a else {}),**({btc_impulse.KEY:a[btc_impulse.KEY]} if btc_impulse.KEY in a else {}),'source':'SHADOW','route':a['order_type'],'exit':x,'reason':res['reason'],'net_r':net,'quality':'AMBIGUOUS_OHLC' if a.get('ambiguous_ohlc') else res['quality'],'cost_status':status,'closed_ts':res['closed_ts']})
    from mexc_storage_v1716 import stage
    stage(book,'v168_probe_history',out[:-1800]);del out[:-1800]

def probe_start(book,c,now):
    k=c['symbol']+':'+c['model_schema']+':'+c['order_type']+':'+c.get('v168_barrier_class','0');pending=book.setdefault('v168_probes',{});seen=book.setdefault('v168_probe_seen',{})
    event=c.get('signal_event_key') or c.get('signal_id');identity=k+':'+str(event)
    ev=quota.event(c)
    if k in pending or not event or identity in seen:return
    # The same episode may not repeatedly consume capacity after a probe closes.
    prior={i for i in seen if i.split(':',4)[0]==ev[0] and len(i.split(':',4))==5 and i.split(':',4)[4]==ev[1]}
    if not quota.can_add(pending,ev,spent=len(prior)):return
    if c.get('v167_route') in RESEARCH_ROUTES and sum(a.get('v167_route') in RESEARCH_ROUTES for a in pending.values())>=100:return
    seen[identity]=now
    fields=('symbol','side','entry','stop','tp','risk','tick','order_type','signal_id','signal_event_key','family','regime','model_schema','alpha_exit_policy','v167_route','fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','geometry_policy','trail_start_r','trail_atr_m5','alpha_limit_strict','funding_rate','v168_tp_band','v168_barrier_count','v168_barrier_class','v1684_policy','v1684_predicted_tp','v1684_raw_tp','v1684_reject_reason','setup_timeframe','v1685_features','v1686_zone','v1686_target_zone','v171_runner','v171_asset_class','v171_entry','v1713_policy')
    a={f:c[f] for f in fields if f in c};limit=c['order_type']=='LIMIT'
    q=(c.get('v167_expected') or {}).get('v172_quality')
    if q is not None:a['v172_quality']={'version':q['version'],'features':q['features'],'score':q['score']}
    bq=(c.get('v167_expected') or {}).get(btc_impulse.KEY)
    if bq is not None:a[btc_impulse.KEY]=dict(bq)
    a.update(v168_funding_reserve_rate=funding_rate_reserve(c),phase='PENDING_LIMIT' if limit else 'OPEN',opened_ts=None if limit else now,placed_ts=now,initial_stop=c['stop'],processed_until_ts=now,stop_effective_ts=now,trail_start_ts=now,expires_ts=now+int(c.get('limit_ttl_min') or 8)*60000,quality='OBSERVED_M1',peak_r=0.,be_armed=False,tp1_enabled=False,idea_review_enabled=False,time_stop_enabled=False)
    pending[k]=a

def research_review(history,now):
    """Research gate report, not automatic activation. Separate exact policies.
    Only observed, cost-complete, explicitly stressed records; first episode
    attempt per group, never choose the winning TP in hindsight.
    """
    groups={};seen=set()
    for h in sorted(history,key=lambda a:(a.get('placed_ts') or 0,str(a.get('signal_id') or ''),str(a.get('tp') or ''))):
        name=h.get('v167_route');end=h.get('closed_ts');start=h.get('opened_ts');v=h.get('net_r');spread=h.get('spread_cost_rate')
        if name not in RESEARCH_ROUTES or h.get('source')!='SHADOW' or h.get('quality')!='OBSERVED_M1' or h.get('cost_status')!=GOOD_FUND or not isinstance(start,int) or not isinstance(end,int) or not start<end<now or now-end>21*DAY:continue
        if not isinstance(v,(float,int)) or not math.isfinite(v) or not isinstance(spread,(float,int)) or not math.isfinite(spread) or spread<st.EXTRA_SPREAD:continue
        if not h.get('signal_event_key') or not h.get('model_schema') or h.get('alpha_exit_policy')!='V168_STRUCTURAL' or h.get('side') not in (-1,1) or h.get('route') not in ('MARKET','LIMIT'):continue
        key=(name,h['model_schema'],h['side'],h['route'],h.get('v168_barrier_class'))
        ev=(key,h.get('symbol'),h['signal_event_key'])
        if ev in seen:continue
        try:
            e=float(h['entry']);x=float(h['exit']);d=float(h['risk']);
            if not all(math.isfinite(a) and a>0 for a in (e,x,d)):continue
            net=v-EXTRA_SLIP*max(e,x)/d
        except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
        seen.add(ev);groups.setdefault(key,[]).append(net)
    out={}
    for (name,schema,side,route,barrier),vals in groups.items():
        win=sum(v>0 for v in vals);loss=sum(v<0 for v in vals);gp=sum(v for v in vals if v>0);gl=-sum(v for v in vals if v<0);pf=gp/gl if gl else None
        out.setdefault(name,[]).append(dict(schema=schema,side=side,order=route,barrier=barrier,n=len(vals),wins=win,losses=loss,pf=pf,net_r=sum(vals),review_ready=len(vals)>=30 and win>0 and loss>0 and pf is not None and pf>1.15))
    return {'min_n':30,'min_pf_strict':1.15,'automatic_paper':False,'routes':out,'review_ready_routes':sum(any(v['review_ready'] for v in vals) for vals in out.values())}


def admission_quality(c):
    """Existing rank tier and score, without the R:R/tie-break components.
    Missing legacy entry evidence is not an invented zero-quality reference.
    """
    meta=c.get('v167_expected') or {}
    if c.get('v171_runner'):
        value=meta.get('v171_rank')
    elif meta.get('structural_pilot'):
        value=meta['structural_pilot'].get('rank_score')
    else:
        value=meta.get('expected_usd')
    try:
        if value is None or not math.isfinite(float(value)):return None
        # The legacy floor must use the legacy score even after an experimental
        # position has been opened; otherwise disabling the new rating deadlocks it.
        if c.get('v171_runner'):return (2,float(value))
        tier,score,_=decision.rank(c)
        return (tier,score) if math.isfinite(score) else None
    except (KeyError,TypeError,ValueError,OverflowError):
        return None


def admit_ranked(sc,book,pool,diag,now,*,allow_new=True,independent_quality=False):
    """Best executable new reservation per fresh scan, not a slot-filling loop.
    Asset-DNA uses independent ranking of structurally eligible candidates.
    Legacy profiles retain their previous active-position floor.
    """
    selected=set()
    if not allow_new:return selected
    floor=None if independent_quality else max((q for a in positions(book) if (q:=admission_quality(a)) is not None),default=None)
    ranked=sorted(pool,key=lambda c:(tuple(-v for v in decision.rank(c)),c.get('v1684_barrier_strength',0),c.get('v168_barrier_count',0),c['rr'],c['symbol']))
    for pick in ranked:
        sym=pick['symbol'];k=slot(sym);cap=budget(book)
        reason='V172_SYMBOL_RETIRED' if sym in universe.RETIRED_SYMBOLS else capacity_reason(book,sym,cap,now)
        quality=admission_quality(pick)
        if not reason and floor is not None and (quality is None or quality<floor):
            reason='V168_NOT_SELECTED'
        if reason:
            if reason!='V168_SYMBOL_BUSY':
                d=diag[sym]
                if reason not in d['rejections']:d['rejections'].insert(0,reason)
                for o in d['target_options']:
                    if o.get('eligible'):o.update(eligible=False,reason=reason,portfolio_reason=reason)
                if d['entry_routes'].get(pick['v167_route'])=='ELIGIBLE':d['entry_routes'][pick['v167_route']]=reason
            continue
        sc._advance_single_slot(k,sc._slot_group(pick['cluster']),{'instruments':[pick]},book,now_ms=now,budget=cap)
        if book.get(k+'_active'):
            position.register(book,book[k+'_active'],now)
            selected.add(id(pick));book['admissions']=book.get('admissions',0)+1
            diag[sym]['entry_routes'][pick['v167_route']]='SELECTED'
            break  # Re-run the full ranking on the next scan, never fill down the list.
        elif pick.get('alpha_execution_reason'):
            reason=pick['alpha_execution_reason'];d=diag[sym]
            if reason not in d['rejections']:d['rejections'].insert(0,reason)
    return selected


def update(sc,book,state,inputs,transfers=(),allow_new=True,manual_requests=()):
    now=int(state['updated_ts']);book.setdefault('started_ts',now)
    if book.get('last_run_ts',-1)>=now:raise ValueError('Non-monotonic v16.8 time')
    specs={s['symbol']:s for s in sc.INSTRUMENTS};specs.update({r['symbol']:sc.instrument_spec(r['symbol']) for r in state['instruments'] if r['symbol'] not in specs});book['_v167_slots']=universe.slots(book,[slot(s['symbol']) for s in sc.INSTRUMENTS]);book['_v168_asof']=now
    migrate_capital(book,now)
    book['consumed_signals']={k:v for k,v in book.get('consumed_signals',{}).items() if 0<=now-v<DAY}
    book['v168_probe_seen']={k:v for k,v in book.get('v168_probe_seen',{}).items() if 0<=now-v<quota.TTL}
    data={};diag={}
    for row in state['instruments']:
        sym=row['symbol'];raw=deepcopy(inputs.get(sym) or {});base={**deepcopy(row),**{k:v for k,v in raw.items() if k!='_alpha_candidates' and not k.startswith('_v164_')}}
        for k in ('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4','contract_spec','quote_valid','analysis_fresh','trend_tick_valid','quote_ts','bid','ask','price'):
            if k in row:base[k]=deepcopy(row[k])
        # BTC context must come from this scan, not an alternate candidate.
        base['relative_strength']=deepcopy(row.get('relative_strength'))
        fund=raw.get('_v164_funding_fields')
        if fund is not None:
            for k in ('funding_events','funding_data_status','funding_history_incomplete'):base.pop(k,None)
            base.update(fund)
        data[sym]=(base,raw.get('_alpha_candidates',[]),*[closed_prefix(prev.bars(sc,row.get('_potential_series',{}).get(tf,row.get(k,[]))),step,now) for k,step,tf in (('candles_1m',60000,'Min1'),('candles_5m',300000,'Min5'),('candles_15m',900000,'Min15'),('_trend_h1',3600000,'Min60'),('_trend_h4',14400000,'Hour4'))])
    manual_selected,manual_results=manual.prepare_requests(book,manual_requests,now,positions(book),rows(book,"_history")) if manual_requests else ({},{})
    for a in positions(book):position.register(book,a,now)
    position.compare_advance(sc,book,data,now)
    for sym,(base,*_) in data.items():
        k=slot(sym)
        a=book.get(k+'_active')
        if a and a.get('phase')=='PENDING_LIMIT':
            z=a.get('sizing') or {}
            if (dna.enabled() and not a.get('v171_runner')) or not (0<float(z.get('portfolio_reserved_risk_usd',0))<=MAX_RISK+1e-8 and float(z.get('v168_net_tp_usd',0))>=(dna.minimum_tp(a) if a.get('v171_runner') else MIN_TP)-1e-8):
                book.setdefault(k+'_unfilled',[]).append({**{f:a.get(f) for f in ('symbol','signal_id','signal_event_key','placed_ts','entry','stop','tp','sizing','model_schema','v167_route','order_type')},'ts':now,'reason':'LIMIT_V168_POLICY_CHANGE','quality':'ADMIN_CANCEL'})
                book[k+'_active']=None
        if book.get(k+'_active'):
            position.register(book,book[k+'_active'],now)
            sc._advance_single_slot(k,sc._slot_group(base['cluster']),{'instruments':[deepcopy(base)]},book,now_ms=now,advance_only=True,**({"manual_request":manual_selected[sym]} if sym in manual_selected else {}))
            a=book.get(k+'_active')
            if a:position.register(book,a,now)
            if a and base.get('quote_valid') and 0<=now-base.get('quote_ts',0)<=60000 and 0<=now-int(a.get('processed_until_ts',0))<=120000 and (not a.get('v1713_policy') or base.get('quote_ts',0)>=int(a.get('stop_effective_ts') or 0)):a['v168_checked_ts']=now
    reset_result=None
    if paper_session.requested():
        reset_result=paper_session.attempt(sc,book,data,now)
        # Never open a new position on the explicit reset cycle.
        allow_new=False
    probe_advance(sc,book,data,now)
    # Rebuild the dedup index from recent real attempts before administrative pruning.
    # This also protects migrated books whose seen index is missing/incomplete.
    for a in list(book.get('v168_probes',{}).values())+book.get('v168_probe_history',[])+book.get('v168_probe_unfilled',[]):
        ev=a.get('signal_event_key') or a.get('signal_id');placed=a.get('placed_ts')
        if ev and isinstance(placed,int) and 0<=now-placed<quota.TTL and a.get('model_schema') and a.get('symbol'):
            key=':'.join((a['symbol'],a['model_schema'],a.get('order_type') or a.get('route') or '',a.get('v168_barrier_class') or '0',str(ev)))
            book['v168_probe_seen'].setdefault(key,placed)
    quota.retire(book,book.setdefault('v168_probes',{}),book.get('v168_probe_history',[]),now,field='v168_quota_cancelled')
    history=rows(book,'_history');learning_history=[h for h in history if not manual.is_manual(h)];unfilled=rows(book,'_unfilled');pool=[];watch_pool=[];cap=budget(book)
    dna_history=learning_history+book.get('v168_probe_history',[])
    dna_cache=dna.EvidenceCache(dna_history,now)
    geometry_enabled=dna.enabled() and geometry_trend.enabled() and allow_new
    geometry_pairs=[]
    btc_enabled=geometry_enabled and btc_impulse.enabled()
    btc_summary=None
    quality=quality_model.QualityModel(dna_history,now) if not geometry_enabled and dna.enabled() and quality_model.enabled() and allow_new else None
    for sym,(base,raw,m1,m5,m15,h1,h4) in data.items():
        series=(m1,m5,m15,h1,h4)
        market_context=quality_model.market_context(m1,m5,now) if quality is not None else None
        event_index=None
        geometry_context=None;geometry_context_ready=False;btc_context=None
        d=diag[sym]=dict(disposition='WATCH',candidates=0,rejections=[],target_options=[],entry_routes={},detected=0)
        if base.get('retired_symbol') or sym in universe.RETIRED_SYMBOLS:
            d['entry_routes']=dict.fromkeys(ALL_ROUTES,'DRAIN_ONLY');continue
        if not allow_new or not (base.get('analysis_fresh') and base.get('quote_valid') and base.get('trend_tick_valid') and base.get('contract_spec') and 0<=now-base.get('quote_ts',0)<=60000):
            d['entry_routes']=dict.fromkeys(ALL_ROUTES,'DATA_UNAVAILABLE' if allow_new else 'DRAIN_ONLY');continue
        if not 0<float(base['bid'])<=float(base['ask']) or not math.isfinite(float(base['ask'])):
            d['entry_routes']=dict.fromkeys(ALL_ROUTES,'DATA_UNAVAILABLE');continue
        stc=st.select(sc,base,[],book['consumed_signals'],now,'ST_M15_CONTROL',m1=m1,m15=m15,h1=h1,contract=base['contract_spec'],spec=specs[sym]);d['st_reason']=stc.get('st166',{}).get('reason')
        new,route_reasons=entries.select(sc,base,book['consumed_signals'],now,m1=m1,m5=m5,m15=m15,h1=h1,spec=specs[sym],defer_target=True)
        smc_zones=smc.structure_map(series,now,float(base['tick']))
        early_new,early_reasons,local=early.select(sc,base,book['consumed_signals'],now,m1=m1,m5=m5,m15=m15,h1=h1,spec=specs[sym])
        smc_new,smc_reasons=smc.select(sc,base,series,specs[sym],now,book['consumed_signals'],smc_zones,local=local)
        d['local_structure']=local
        d['smc_zones']=[{k:z[k] for k in ('kind','side','low','high','known','step','touches')} for z in sorted(smc_zones,key=lambda z:abs((z['low']+z['high'])/2-float(base['price'])))[:16]] if base.get('price') else []
        d['asset_dna']=universe.adaptive_profile(sym,m5,h1,float(base['bid']),float(base['ask']),now)
        rebuilt,research_diag=setups.select(sc,base,series,specs[sym],now,book['consumed_signals'])
        d['research24']=research_diag
        candidates=[r for r in raw if route(r) and route(r) not in entries.ROUTES]+[stc]; alternatives=[]
        d['entry_routes']={**dict.fromkeys(ROUTES[1:4],'NO_PATTERN'),ROUTES[0]:d['st_reason'] or 'NO_PATTERN',**route_reasons,**smc_reasons,**early_reasons}
        for r in candidates:
            name=route(r)
            if name and name!=ROUTES[0]:d['entry_routes'][name]='DETECTED'
        # Existing passive recovery applies only to legacy retest/sweep candidates.
        for r in candidates:
            if not route(r) or r.get('order_type')!='MARKET' or route(r)==ROUTES[0]:continue
            x={**base,**r};x['rejection_codes']=[v for v in x.get('rejection_codes',[]) if v!='RESEARCH_ONLY']
            a=prev.passive(sc,x,base,specs[sym],m1,m5,m15,h1,now,force_alt=True)
            if a is not None:alternatives.append(a)
        seen=set()
        htf_ctx = st.context(m15, h1, now) if confluence.enabled() or dna.enabled() else None
        raw_dir_pool = [{'side': r.get('side'), 'v167_route': route(r)} for r in candidates + alternatives + new + smc_new + early_new if route(r) and route(r) not in RESEARCH_ROUTES and r.get('side') in (1, -1) and r.get('status') in ('READY', 'WATCH')]
        agree_map, oppose_map = confluence.direction_map(raw_dir_pool) if confluence.enabled() else ({1: set(), -1: set()}, {1: set(), -1: set()})
        for rawc in candidates+alternatives+new+smc_new+early_new+rebuilt:
            name=route(rawc)
            if not name:continue
            route_diag=d['research24'] if name in RESEARCH_ROUTES else d['entry_routes']
            rejections=[] if name in RESEARCH_ROUTES else d['rejections']
            key=(name,rawc.get('signal_id'),rawc.get('order_type'),rawc.get('entry'),rawc.get('stop'),rawc.get('tp'))
            if key in seen:continue
            seen.add(key);d['detected']+=1
            c=prepare(sc,base,rawc,history,unfilled,book['consumed_signals'],now,m1,m5,m15,h1,specs[sym])
            if c is None:
                rejections.append('V168_ROUTE_REVALIDATION');
                if route_diag.get(name) not in ('GEOMETRY_OK','SHADOW','ELIGIBLE'):route_diag[name]='V168_ROUTE_REVALIDATION'
                continue
            if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]='GEOMETRY_OK'
            entry_variants=[c]
            use_dna=dna.enabled() and name not in RESEARCH_ROUTES
            if use_dna and dna.asset_class(sym)=='ALT':
                entry_variants,why=dna.displaced(c,series,smc_zones,now)
                if not entry_variants:
                    route_diag[name]=why;rejections.append(why);continue
                entry_variants=[x for x in entry_variants if prev.recover_ok(x,[{**h,'model_schema':x['model_schema']} for h in unfilled if h.get('v167_route')==name],now,m1,sc.atr,base['ask'] if x['side']==1 else base['bid'])]
            passive=None if use_dna else potential.passive_alternative(c,base,m1,m5,specs[sym],now)
            if passive is not None:
                relevant=[{**h,'model_schema':passive['model_schema']} for h in unfilled if h.get('v167_route')==name]
                if prev.recover_ok(passive,relevant,now,m1,sc.atr,base['ask'] if passive['side']==1 else base['bid']):entry_variants.append(passive)
            targets=[v for x in entry_variants for v in potential_targets(x,series,now,smc_zones)]
            if not targets:
                route_diag[name]='SMC_NO_STRUCTURAL_TARGET' if name in smc.ROUTES+early.ROUTES else 'V168_TARGET_R_RANGE'
                rejections.append(route_diag[name])
            for c in targets:
                if use_dna:c=dna.tag(c)
                # Each structural variant is sized on its actual target; no stretching SL.
                z=reference_size(c,research=True)
                option=dict(route=c['v167_route'],rr=c['rr'],tp=c['tp'],entry=c['entry'],stop=c['stop'],side=c['side'],order_type=c['order_type'],band=c.get('v168_tp_band'),barriers=c.get('v168_barrier_count',0),barrier_strength=c.get('v1684_barrier_strength',0),barrier_levels=c.get('v1684_barrier_levels',[])[:20],entry_zone=c.get('v1686_zone'),target_zone=c.get('v1686_target_zone'),target_kind=c.get('target_kind'),projection=c.get('v1688_projection'),stop_pct=100*c['risk']/c['entry'],research_only=name in RESEARCH_ROUTES,eligible=False,money_ok=False)
                d['target_options'].append(option)
                # Learn on economically rejected, but structurally and contract-valid, ideas.
                c['v1685_features']=potential.features(c,series,now)
                if use_dna:
                    if z is None:
                        option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);continue
                    option.update(reference_net_tp_usd=z['v168_net_tp_usd'],reference_planned_loss_usd=z['portfolio_reserved_risk_usd'],money_basis='LEGACY_100_RISK_5')
                    d['candidates']+=1
                    meta=dna.admission(c,z,dna_history,now,htf_ctx,local,evidence_cache=dna_cache);c['v167_expected']=meta
                    if quality is not None:
                        q=quality.score(c,z,market_context)
                        if q is not None:
                            meta['v172_quality']=q
                            option['v172_quality']={k:v for k,v in q.items() if k!='features'}
                    option.update(v171_asset_class=c['v171_asset_class'],v171_entry=c.get('v171_entry'),v171_evidence=meta['v171_evidence'],v171_preferred=meta['v171_preferred'],net_tp_usd=z['v168_net_tp_usd'],planned_loss_usd=z['portfolio_reserved_risk_usd'],risk_status=z.get('v171_risk_status'),expected_usd=None)
                    watch_pool.append(c)
                    actual=size(c,book,cap)
                    option['money_ok']=z['v168_net_tp_usd']>=dna.minimum_tp(c)-1e-8 and (z['portfolio_reserved_risk_usd']>=dna.RISK_TARGET-1e-8 or not dna.full_risk_required(c))
                    option['decision_rank']=list(decision.rank(c))
                    option.update(v1711_regime=meta['v1711_regime'],v1711_local_expansion=meta['v1711_local_expansion'])
                    if actual is not None:option.update(net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd'],risk_status=actual.get('v171_risk_status'),money_basis='ACTUAL_PAPER')
                    if actual is None or not meta['eligible']:
                        portfolio_reason=c.get('alpha_execution_reason') if actual is None else None
                        standalone_reason=('V171_NET_TP_LT_8' if dna.asset_class(sym)=='ALT' else 'V168_NET_TP_LT_7') if z['v168_net_tp_usd']<dna.minimum_tp(c)-1e-8 else 'V171_FULL_RISK_UNAVAILABLE' if dna.full_risk_required(c) and z['portfolio_reserved_risk_usd']<dna.RISK_TARGET-1e-8 else None
                        reason=meta['status'] if not meta['eligible'] else standalone_reason or portfolio_reason
                        option.update(reason=reason,portfolio_reason=portfolio_reason,standalone_reason=standalone_reason,analysis_reason=meta['status']);rejections.append(reason)
                        if route_diag.get(name)!='ELIGIBLE':route_diag[name]=reason
                        continue
                    c['sizing']=actual;meta.update(reference_net_tp_usd=z['v168_net_tp_usd'],reference_planned_loss_usd=z['portfolio_reserved_risk_usd'],net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd']);c['rank_score']=decision.rank(c)[1];option.update(eligible=True,admission=meta['status'],decision_rank=list(decision.rank(c)))
                    if geometry_enabled and dna.asset_class(sym)=='ALT':
                        if not geometry_context_ready:
                            geometry_context=geometry_trend.context(m5,m15,now);geometry_context_ready=True
                            if btc_enabled:btc_context=btc_impulse.context(base,m15,now,state.get('btc_macro'))
                        g=geometry_trend.score(c,geometry_context)
                        if g is not None:
                            meta['v174_geometry_trend']=g
                            if btc_enabled:
                                q=btc_impulse.score(g['score'],c['side'],btc_context)
                                if q is not None:meta[btc_impulse.KEY]=q
                        geometry_pairs.append((c,option))
                    pool.append(c);route_diag[name]='ELIGIBLE';d['expected']=meta;continue
                forecast=potential.analogues(c,series,now)
                option['horizons']=forecast
                option['forecast_features']=c['v1685_features']
                f=forecast.get('1080')
                c['v1684_raw_tp']=f['p_tp'] if f and c['v1685_features'] else None
                c['v1684_predicted_tp'],cal_n=potential.calibrate(c,c['v1684_raw_tp'],learning_history+book.get('v168_probe_history',[]),now)
                option.update(analogue_p_tp=c['v1684_raw_tp'],forecast_p_tp=c['v1684_predicted_tp'],calibration_n=cal_n)
                option['barrier_strength']=c.get('v1684_barrier_strength',0)
                if z is None:
                    option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=option['reason']
                    continue
                option.update(reference_net_tp_usd=z['v168_net_tp_usd'],reference_planned_loss_usd=z['portfolio_reserved_risk_usd'],money_basis='LEGACY_100_RISK_5')
                d['candidates']+=1;meta=estimate(c,learning_history,book.get('v168_probe_history',[]),transfers,unfilled,now,book.get('v168_probe_unfilled',[]))
                meta.update(expected_usd=meta['p_fill']*z['risk_usd']*meta['expected_r'],net_tp_usd=z['v168_net_tp_usd'],planned_loss_usd=z['portfolio_reserved_risk_usd']);c['v167_expected']=meta
                option.update(expected_usd=meta['expected_usd'],p_target=meta['p_target'],net_tp_usd=meta['net_tp_usd'],effective_n=meta['effective_n'],planned_loss_usd=z['portfolio_reserved_risk_usd'],eligible=False)
                if name not in RESEARCH_ROUTES and ('expected' not in d or meta['expected_usd']>d['expected']['expected_usd']):d['expected']=meta
                watch_pool.append(c)
                money_reason='V168_NET_TP_LT_7' if z['v168_net_tp_usd']<MIN_TP-1e-8 else None
                option['money_ok']=money_reason is None
                if money_reason:
                    c['v1684_reject_reason']=money_reason;option.update(reason=money_reason,eligible=False);rejections.append(money_reason)
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=money_reason
                    continue
                if route_diag.get(name)!='ELIGIBLE':route_diag[name]='SHADOW'
                if name in RESEARCH_ROUTES:
                    option.update(reason='V1684_RECONSTRUCTED_RESEARCH',eligible=False);route_diag[name]='SHADOW';continue
                if confluence.enabled() and not meta['eligible']:
                    ev=confluence.route_evidence(name,int(c['side']),learning_history,book.get('v168_probe_history',[]),now)
                    conf=confluence.score_candidate(c,z,htf_ctx,agree_map.get(int(c['side']),set()),oppose_map.get(int(c['side']),set()),ev)
                    option['confluence']=conf
                    if not conf['eligible']:
                        option['reason']=conf['reason'];rejections.append(conf['reason']);continue
                    meta.update(expected_r=conf['expected_r'],expected_usd=conf['expected_usd'],confluence=conf,status='V170_UNIFIED_CONFLUENCE',eligible=True)
                    option.update(expected_usd=conf['expected_usd'],admission='V170_UNIFIED_CONFLUENCE',confluence_score=conf['score'])
                if not meta['eligible']:
                    pilot=smc.analogue_edge(forecast,z,meta,c['v1685_features'])
                    if pilot is None:
                        trial=None
                        if decision.enabled():
                            if event_index is None:event_index=decision.event_index(sc,series,now,float(base['tick']))
                            conditional=decision.conditioned(c,event_index,z,now)
                            trial=decision.structural_pilot(c,z,meta,conditional)
                        if trial is None:
                            if decision.enabled():
                                reason=('V1688_NEGATIVE_POLICY' if meta['n']>=12 and meta['effective_n']>=3 and meta['expected_r']<=0 else 'V1688_UNGROUNDED_TARGET' if c.get('target_kind') not in decision.TARGET_KINDS else 'V1688_INVALID_STRUCTURAL_PILOT')
                            else:reason='V168_NEGATIVE_EVIDENCE' if meta['n']>=3 and meta['effective_n']>=.5 and meta['expected_r']<=0 else 'V168_FORECAST_UNCERTAIN'
                            option['reason']=reason;rejections.append(reason);continue
                        # Exploratory PAPER is not a calibrated positive forecast.
                        meta.update(structural_pilot=trial,status='PAPER_STRUCTURAL_EXPLORATION',eligible=True)
                        option.update(structural_pilot=trial,p_target=None,expected_usd=None,admission='PAPER_STRUCTURAL_EXPLORATION')
                    else:
                        meta.update(expected_r=pilot['expected_r'],expected_usd=pilot['expected_usd'],paper_analogue=pilot,status='PAPER_ANALOGUE_LOWER_BOUND',eligible=True)
                        option.update(expected_usd=pilot['expected_usd'],paper_analogue=pilot,p_target=pilot['p_lower'])
                actual=size(c,book,cap)
                if actual is None:
                    option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=option['reason']
                    continue
                option['eligible']=True
                c['sizing']=actual
                # Rank on the reference dollars, not on newly enlarged capital.
                meta.update(expected_usd=meta['p_fill']*z['risk_usd']*meta['expected_r'],reference_net_tp_usd=z['v168_net_tp_usd'],reference_planned_loss_usd=z['portfolio_reserved_risk_usd'],net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd'])
                option.update(net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd'],money_basis='ACTUAL_PAPER')
                c['rank_score']=decision.rank(c)[1];option['decision_rank']=list(decision.rank(c));pool.append(c);route_diag[name]='ELIGIBLE'
            d['target_options']=sorted(d['target_options'],key=lambda o:(bool(o.get('research_only')),not bool(o.get('eligible') and o.get('money_ok')),not bool(o.get('money_ok')),tuple(-v for v in decision.option_rank(o)),o.get('rr') or math.inf))[:64]
        d['rejections']=list(dict.fromkeys(d['rejections']))[:12]
    if btc_enabled:
        pool,btc_summary=btc_impulse.screen(pool,geometry_pairs,diag)
        geometry_applied=btc_summary['applied']
    else:
        geometry_applied=geometry_trend.apply_pool(pool) if geometry_enabled else False
    if geometry_applied:
        # Keep the original bounded diagnostic list, then restore any eligible
        # variant pruned by the old rank before sorting on the new scale.
        option_ids={sym:{id(o) for o in d['target_options']} for sym,d in diag.items()}
        for c,option in geometry_pairs:
            r=decision.rank(c);c['rank_score']=r[1];option['decision_rank']=list(r)
            if id(option) not in option_ids[c['symbol']]:
                diag[c['symbol']]['target_options'].append(option)
                option_ids[c['symbol']].add(id(option))
        for d in diag.values():
            d['target_options']=sorted(d['target_options'],key=lambda o:(bool(o.get('research_only')),not bool(o.get('eligible') and o.get('money_ok')),not bool(o.get('money_ok')),tuple(-v for v in decision.option_rank(o)),o.get('rr') or math.inf))[:64]
    # One best new reservation per scan, ranked independently for Asset-DNA.
    # A protected trade or pending LIMIT still occupies one of five slots.
    selected=admit_ranked(sc,book,pool,diag,now,allow_new=allow_new and not bool(manual_selected),independent_quality=quality is not None)
    # Fair bounded probe allocation: one per policy per symbol and no duplicate episode.
    for c in quota.fair_candidates(watch_pool,RESEARCH_ROUTES):
        if id(c) not in selected:probe_start(book,c,now)
    receipts=manual.finalize_requests(book,manual_requests,manual_results,rows(book,'_history'),now) if manual_requests else []
    book['last_run_ts']=now;book['cycles']=book.get('cycles',0)+1
    for k in book['_v167_slots']:
        h=book.get(k+'_history',[])
        if len(h)>180:
            old=h[:-180];manual.archive_manual(book,old);from mexc_storage_v1716 import stage
            universe.add_stats(book.setdefault('v1718_archived_asset_stats',{}),old)
            stage(book,k+'_history',old);book[k+'_history']=h[-180:];arc=book.setdefault('archived',{});vals=[x['net_usd'] for x in old]
            for name,v in dict(net=sum(vals),trades=len(vals),wins=sum(x>0 for x in vals),gross_profit=sum(x for x in vals if x>0),gross_loss=-sum(x for x in vals if x<0)).items():arc[name]=arc.get(name,0)+v
            book['archived_last_closed_ts']=max(book.get('archived_last_closed_ts',0),max(x['closed_ts'] for x in old))
        for suffix,n in (('_unfilled',240),('_prior_daily',60)):
            if k+suffix in book:book[k+suffix]=book[k+suffix][-n:]
    hist=rows(book,'_history');vals=[h['net_usd'] for h in hist];arc=book.get('archived',{});net=sum(vals)+arc.get('net',0);n=len(vals)+arc.get('trades',0);wins=sum(v>0 for v in vals)+arc.get('wins',0);gp=sum(v for v in vals if v>0)+arc.get('gross_profit',0);gl=-sum(v for v in vals if v<0)+arc.get('gross_loss',0)
    active=positions(book);bal,eq=account_equity(book);book['peak']=max(book.get('peak',INITIAL_BALANCE),eq);book['mdd']=max(book.get('mdd',0),book['peak']-eq);used,nom,margin=reservations(book,now);cap=budget(book);cut=now-7*DAY;covered=book.get('archived_last_closed_ts',0)<cut
    for a in active:diag.setdefault(a['symbol'],{}).update(disposition='PENDING_LIMIT' if a['phase']=='PENDING_LIMIT' else 'IN_TRADE',route=a.get('v167_route'),expected=a.get('v167_expected'))
    summary=dict(mode='PAPER_SEPARATE_ACCOUNT',started_ts=book['started_ts'],asof_ts=now,cycles=book['cycles'],initial_deposit=INITIAL_BALANCE,balance_usdt=bal,equity_usdt=eq,realised_usdt=net,policy_realised_usdt=net-book[CAPITAL_KEY]['pre_upgrade_realised_usdt'],capital_migration=dict(book[CAPITAL_KEY]),trades=n,wins=wins,wr_pct=100*wins/n if n else None,pf=gp/gl if gl else None,scan_mdd_usdt=book['mdd'],reserved_usdt=used,risk_budget_usdt=cap['risk_usd'],risk_policy='V172_MULTI_POSITION',max_positions=MAX_POSITIONS,position_margin_usdt=POSITION_MARGIN,max_trade_risk_usdt=MAX_RISK,free_slots=max(0,MAX_POSITIONS-len(active)),free_margin_usdt=max(0.,cap['deposit_usdt']-margin),reserved_notional_usdt=nom,margin_used_usdt=margin,notional_cap_usdt=cap['notional_usd'],over_cap=len(active)>MAX_POSITIONS or used>cap['risk_usd']+1e-6 or nom>cap['notional_usd']+1e-6 or margin>cap['deposit_usdt']+1e-6,open_count=len(active),open_positions=[{**{k:a.get(k) for k in ('symbol','side','entry','stop','tp','phase','pnl_usd','v167_route','v167_expected','v168_tp_band','v168_barrier_count','v171_runner','v171_asset_class','v171_entry','v171_locked','v1713_runner_state','v1713_release_status','v1713_policy','v1715_decision','v1715_policy')},'planned_loss_usd':exposure(a,now)[0],'net_tp_usd':a['sizing']['v168_net_tp_usd']} for a in active],recent_closed=sorted(hist,key=lambda h:h['closed_ts'],reverse=True)[:3],weekly_closed_usdt=sum(h['net_usd'] for h in hist if h['closed_ts']>=cut) if covered else None,weekly_full=covered and book['started_ts']<=cut,v168=diag,shadow_open=len(book.get('v168_probes',{})),shadow_closed=len(book.get('v168_probe_history',[])),allow_new=allow_new,admissions=book.get('admissions',0),extra_spread_bps=4)
    if geometry_enabled:summary['geometry_trend_ranking']={'version':geometry_trend.VERSION,'applied':geometry_applied,'scored':sum('v174_geometry_trend' in c['v167_expected'] for c,_ in geometry_pairs),'candidates':len(geometry_pairs) if btc_enabled else len(pool),'validated':False}
    if btc_summary is not None:summary['btc_impulse_ranking']=btc_summary
    if quality is not None:summary['entry_quality']={'version':quality_model.VERSION,'episodes':len(quality.rows),'scored':len(quality.cache),'independent':True,'validated':False}
    summary['dna_evidence_cache']={'hits':dna_cache.hits,'misses':dna_cache.misses}
    if position.enabled():summary['position_exit_comparison']=position.compare_summary(book)
    summary['asset_stats']=universe.asset_stats(book,hist)
    summary['close_origin_stats']=manual.origin_stats(book,hist,n,wins,net)
    summary['manual_results']=receipts
    summary['potential_calibration']=potential.calibration([h for h in hist if not manual.is_manual(h)]+book.get('v168_probe_history',[]),now)
    summary['potential_policy']='V1711_ASSET_DNA_PAPER' if dna.enabled() else 'V170_UNIFIED_CONFLUENCE_PAPER' if confluence.enabled() else 'V1688_CONDITIONED_STRUCTURE_PAPER'
    summary['structural_pilot_enabled']=decision.enabled()
    summary['structural_pilot_closed']=sum(h.get('v167_expected',{}).get('status')=='PAPER_STRUCTURAL_EXPLORATION' for h in hist)
    summary['shadow_quota']={'per_event':quota.PER_EVENT,'per_symbol':quota.PER_SYMBOL,'admin_cancelled_total':book.get('v168_quota_cancelled_total',0)}
    summary['research24_count']=len(RESEARCH_ROUTES)
    summary['research24_validation']=research_review(book.get('v168_probe_history',[]),now)
    paper_session.present(book,summary,hist,now)
    if reset_result is not None:summary['financial_reset_result']=reset_result
    book['last_summary']=summary;return summary
