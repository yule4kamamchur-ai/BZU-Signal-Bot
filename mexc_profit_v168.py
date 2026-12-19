"""Independent PAPER money geometry 5/7. No private orders, no retroactive migration.
One unprotected OPEN or PENDING_LIMIT risk at a time; protected OPENs retain margin.
Historical transfer is weak evidence; exact-policy shadow probes remain distinct.
"""
from __future__ import annotations
import math, os
import mexc_universe_v1718 as universe
import mexc_manual_v17165 as manual
import mexc_paper_session_reset as paper_session
from mexc_risk_v172 import (MAX_LEVERAGE, MIN_LEVERAGE, MAX_RISK,
    REFERENCE_MAX_RISK, REFERENCE_BALANCE, RISK_SCALE, TRADE_ALLOCATION)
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
import mexc_pending_priority as pending_priority
import mexc_signal_gate_v176 as gate
import mexc_btc_impulse_v175 as v175
import mexc_paired_entry_v178 as paired
import mexc_setup_optimizer_v179 as optimizer
import mexc_rehabilitation_v180 as rehab
from mexc_microstructure_v164 import fresh as flow_fresh
from mexc_direction import closed_prefix
from mexc_equity_v165 import equity
from mexc_geometry import POLICY, directional_round
from mexc_opportunity import MODEL_SCHEMA, cost_r, funding_accrual
from mexc_portfolio_intelligence import size as contract_size

PROFILE='V168_PROFIT_5_7'
ORIGINAL_ROUTES=('ST_M15_CONTROL','RETEST_12','MEMORY_RETEST','LIQUIDITY_SWEEP')
ROUTES=ORIGINAL_ROUTES+entries.ROUTES+smc.ROUTES+early.ROUTES+setups.ROUTES
RESEARCH_ROUTES=()
ALL_ROUTES=ROUTES+RESEARCH_ROUTES
# The original _1 schema mixed target policies in the supplied v16.8.1 patch.
# Keep it recognized for funding/settlement of existing positions, never as exact new evidence.
OLD_SCHEMAS=tuple('MEXC_V168_'+r+'_1' for r in ORIGINAL_ROUTES)
TP_BANDS=('BASE','EXT_30','EXT_35','EXT_40')

def _quiet_hours_window():
    enabled = os.getenv('BZU_QUIET_HOURS_ENABLED', 'true').lower() in ('true', '1', 'yes')
    try:
        start_h = int(os.getenv('BZU_QUIET_START_HOUR', '0')) % 24
        end_h = int(os.getenv('BZU_QUIET_END_HOUR', '7')) % 24
    except ValueError:
        start_h, end_h = 0, 7
    return enabled, start_h, end_h


def _bval(b, k_short, k_long, idx):
    if isinstance(b, dict):
        v = b.get(k_short)
        return v if v is not None else b.get(k_long)
    return b[idx]


def _bar_dir(bars, side, n=3):
    if not isinstance(bars, list) or len(bars) < n + 1:
        return None
    try:
        closes = [float(_bval(b, 'c', 'close', 4)) for b in bars[-(n + 1):]]
    except (TypeError, ValueError, IndexError):
        return None
    if not closes or closes[0] <= 0:
        return None
    move = (closes[-1] - closes[0]) / closes[0]
    opp_bars = sum(1 for i in range(1, len(closes)) if side * (closes[i] - closes[i - 1]) < 0)
    if side * move < -0.0015 and opp_bars >= max(2, n - 1):
        return -1
    if side * move < 0 or opp_bars >= max(2, n - 1):
        return 0
    return 1


def _bar_structure_break(bars, side, lookback=6):
    if not isinstance(bars, list) or len(bars) < lookback + 2:
        return 0
    try:
        prev = bars[-(lookback + 1):-1]
        last_c = float(_bval(bars[-1], 'c', 'close', 4))
        if side == 1:
            lvl = min(float(_bval(b, 'l', 'low', 3)) for b in prev)
            return 2 if last_c < lvl else (1 if last_c <= lvl * 1.002 else 0)
        lvl = max(float(_bval(b, 'h', 'high', 2)) for b in prev)
        return 2 if last_c > lvl else (1 if last_c >= lvl * 0.998 else 0)
    except (TypeError, ValueError, IndexError):
        return 0


def update_reversal_risk(a, btc_macro, now_ms, inst=None):
    if not isinstance(a, dict) or a.get('phase') == 'PENDING_LIMIT':
        return None
    m15_ts = (int(now_ms) // 900000) * 900000
    if a.get('v177_reversal_risk_ts') == m15_ts and a.get('v177_reversal_risk') is not None and a.get('v177_reversal_risk_v') == 2:
        return int(a['v177_reversal_risk'])
    s = int(a.get('side') or 1)
    dec = a.get('v1715_decision') or {}
    run = a.get('v1713_runner_state') or {}
    d5 = dec.get('m5_direction')
    d15 = dec.get('m15_direction')
    dh = dec.get('h1_direction')
    imp = str(dec.get('impulse') or run.get('impulse') or '')
    st = str(dec.get('state') or '')
    rsn = str(dec.get('reason') or '')

    # Fallback directly to closed M5/M15 candles when v1715_decision is absent
    c5 = (inst or {}).get('candles_5m') if isinstance(inst, dict) else None
    c15 = (inst or {}).get('candles_15m') if isinstance(inst, dict) else None
    if d5 is None:
        d5 = _bar_dir(c5, s, n=4)
    if d15 is None:
        d15 = _bar_dir(c15, s, n=3)

    score = 0
    # 1) Short-term momentum (M5, max 25)
    if d5 == -1 or imp in ('REVERSAL_RISK', 'EXHAUSTED'):
        score += 25
    elif d5 == 0 or imp == 'WEAKENING':
        score += 12
    # 2) Working TF structure (M15/H1, max 25)
    if d15 == -1:
        score += 25
    elif d15 == 0 and dh == -1:
        score += 18
    elif d15 == 0:
        score += 10
    # 3) Structure break / decision state (max 20)
    if st == 'EXIT' or rsn in ('STRUCTURE_BREAK', 'LOCAL_REVERSAL_CONFIRMED', 'THESIS_INVALIDATED'):
        score += 20
    elif st == 'REVIEW' and rsn == 'STRUCTURE_AT_RISK':
        score += 12
    else:
        brk = _bar_structure_break(c15, s, lookback=6)
        if brk == 2:
            score += 20
        elif brk == 1:
            score += 10
    # 4) Position drawdown from peak or entry (max 15)
    peak = float(a.get('peak_r') or 0.0)
    cur_r = float(a.get('pnl_r') or 0.0)
    if peak >= 0.7:
        lost = (peak - cur_r) / peak
        if lost >= 0.5:
            score += 15
        elif lost >= 0.3:
            score += 8
    elif cur_r <= -0.5:
        score += 15
    elif cur_r <= -0.2 or (peak >= 0.3 and cur_r < 0):
        score += 10
    elif cur_r < 0:
        score += 5
    # 5) BTC headwind (max 15) — read real btc_macro.pressure keys first
    bm = btc_macro if isinstance(btc_macro, dict) else {}
    bp = bm.get('pressure') if isinstance(bm.get('pressure'), dict) else {}
    r15 = bp.get('ret_15m')
    r1h = bp.get('ret_1h')
    if r15 is None:
        r15 = bm.get('btc_ret_15m_pct')
    if r1h is None:
        r1h = bm.get('btc_ret_1h_pct')
    if r15 is None and isinstance(bm.get('metrics'), dict):
        r15 = bm['metrics'].get('btc_ret_15m_pct')
        r1h = bm['metrics'].get('btc_ret_1h_pct')
    opp15 = isinstance(r15, (int, float)) and s * float(r15) < 0
    opp1h = isinstance(r1h, (int, float)) and s * float(r1h) < 0
    if opp15 and opp1h:
        score += 15
    elif opp15:
        score += 8
    val = int(max(0, min(100, round(score))))
    a['v177_reversal_risk'] = val
    a['v177_reversal_risk_ts'] = m15_ts
    a['v177_reversal_risk_v'] = 2
    hist = a.setdefault('v177_risk_history', [])
    if not hist or hist[-1].get('ts') != m15_ts:
        hist.append({'ts': m15_ts, 'risk': val})
        if len(hist) > 12:
            del hist[:-12]
    return val

def is_quiet_hours(now_ms):
    enabled, start_h, end_h = _quiet_hours_window()
    if not enabled or start_h == end_h:
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    h = datetime.fromtimestamp(int(now_ms) / 1000, tz=ZoneInfo('Europe/Kyiv')).hour
    if start_h < end_h:
        return start_h <= h < end_h
    return h >= start_h or h < end_h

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
INITIAL_BALANCE=100.  # default for a genuinely new ledger; never reset existing cash
POSITION_MARGIN=TRADE_ALLOCATION  # fixed 100 USDT per position, including costs
MAX_POSITIONS=len(universe.ACTIVE_SYMBOLS)  # one position per active symbol
MAX_UNPROTECTED=1
PORTFOLIO_RISK=MAX_RISK
CAPITAL_KEY='v172_capital' 
REFERENCE_MIN_TP=7.
MIN_TP=REFERENCE_MIN_TP  # reference economics, NOT a new dollar target
MIN_STOP=.002
MAX_RR=4.0  # legacy helper only; current structural targets have no fixed R ceiling
EXTRA_SLIP=.0004  # planning reserve, not a guarantee
MIN_FUND=.0006
GOOD_FUND='FUNDING_SETTLED_RATE_MARK_PROXY'

def enabled():return os.getenv('BZU_V168_PAPER','false').lower() in ('true','1','yes')
def drain_h1():return os.getenv('BZU_V168_H1_DRAIN','false').lower() in ('true','1','yes')
def slot(sym):return 'v168_'+sym.lower()
def rows(b,suffix):return prev.rows(b,suffix)
def positions(b):
    slots=universe.slots(b,[slot(sym) for sym in universe.ACTIVE_SYMBOLS])
    return [b[k+'_active'] for k in slots if b.get(k+'_active')]
def route(c):
    if c.get('setup') in entries.ROUTES+smc.ROUTES+early.ROUTES+setups.ROUTES+RESEARCH_ROUTES:return c['setup']
    if c.get('setup')=='SUPERTREND_M15_M1_PULLBACK':return ROUTES[0]
    if c.get('research_variant') in ROUTES[1:3] and c.get('family')=='BREAKOUT_RETEST':return c['research_variant']
    if c.get('family')=='LIQUIDITY_SWEEP' and not c.get('research_variant'):return ROUTES[3]
    return None

def starting_balance(book):
    return float(book.get(CAPITAL_KEY,{}).get('starting_balance_usdt',INITIAL_BALANCE))

def account_equity(book):
    # Old default $100, but do not create or erase cash in an already-established session.
    offset=float(book.get(CAPITAL_KEY,{}).get('pre_upgrade_realised_usdt',0.))
    return equity(book,initial=starting_balance(book)-offset)

def budget(book):
    # Portfolio collateral uses funded cash, capped by marked equity. Do not
    # spend unrealised gains; protected OPENs continue to reserve collateral.
    bal,mark=account_equity(book);capital=max(0.,min(bal,mark)) if math.isfinite(bal) and math.isfinite(mark) else 0.
    return dict(deposit_usdt=capital,equity_usdt=mark if math.isfinite(mark) else None,balance_usdt=bal if math.isfinite(bal) else None,risk_pct=100*MAX_RISK/POSITION_MARGIN,risk_usd=min(MAX_RISK,capital),notional_usd=MAX_LEVERAGE*capital,max_leverage=float(MAX_LEVERAGE),min_leverage=MIN_LEVERAGE,max_positions=MAX_POSITIONS,position_margin_usdt=POSITION_MARGIN,max_trade_risk_usdt=MAX_RISK,risk_scale=RISK_SCALE,initial_balance_usdt=starting_balance(book))

def funding_rate_reserve(c):
    f=float(c.get('funding_rate') or 0.)
    if not math.isfinite(f):return math.inf
    # Adverse funding stress: up to 18 hourly events over lifecycle's 18h horizon.
    return max(MIN_FUND,18*max(0.,int(c['side'])*f))

def price_cost(c,exit_price,fund_rate):
    return cost_r(c,exit_price,partial=False)*float(c['risk'])+EXTRA_SLIP*max(float(c['entry']),exit_price)+fund_rate*float(c['entry'])

def locked_profit(a,now):
    """Strictly positive modeled net at effective SL, verified in this scan.
    Entry-bar ambiguity is historical PAPER fill quality, not a new data gap.
    Never use an unobserved, stale, future or merely break-even stop to free risk.
    """
    try:
        if (a.get('phase')!='OPEN' or a.get('v168_checked_ts')!=now or
                a.get('funding_status')!=GOOD_FUND or a.get('data_gap') or
                a.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR') or
                not a.get('be_armed') or a.get('tp1_hit')):return None
        opened=a['opened_ts'];effective=a['stop_effective_ts'];cursor=a['processed_until_ts'];qt=a['v168_checked_quote_ts']
        if not all(type(v) is int for v in (opened,effective,cursor,qt,now)) or not opened<effective<=cursor<=qt<=now or now-qt>60000 or now-cursor>120000:return None
        z=a['sizing'];e=float(a['entry']);stop=float(a['stop']);n=float(z['position_usdt']);quote=float(a['v168_checked_quote']);side=int(a['side']);fund=float(z['v168_funding_reserve_rate']);risk=float(a['risk']);accrued=float(a['funding_r'])
        if side not in (-1,1) or not all(math.isfinite(x) and x>0 for x in (e,stop,n,quote,risk)) or not all(math.isfinite(x) for x in (fund,accrued)) or fund<0 or side*(quote-stop)<=0:return None
        # Same stressed cost convention as admission, including accrued funding debits.
        # Funding credits do not count toward the proof of profit protection.
        net=n/e*(side*(stop-e)-price_cost(a,stop,fund)-max(0.,accrued)*risk)
        return net if math.isfinite(net) and net>1e-8 else None
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):return None


def exposure(a,now):
    """Protected stop releases loss budget only; collateral and notional remain reserved."""
    z=a.get('sizing') or {}; e=float(a['entry']); n=float(z['position_usdt']); lev=float(z['v168_leverage']); qty=n/e
    if not all(math.isfinite(x) and x>0 for x in (e,n,lev,qty)) or lev>5:return math.inf,math.inf,math.inf
    base=float(z['portfolio_reserved_risk_usd']); margin=n/lev+qty*price_cost(a,float(a.get('initial_stop',a['stop'])),float(z['v168_funding_reserve_rate']))
    if a.get('phase')=='PENDING_LIMIT':return base,n,margin
    s=int(a['side']); stop=float(a['stop']); fund=float(z['v168_funding_reserve_rate']); accrued=max(0.,float(a.get('funding_r',0.)))*float(a['risk'])
    loss=max(0.,qty*(s*(e-stop)+price_cost(a,stop,fund)+accrued))
    return (0. if locked_profit(a,now) is not None else max(base,loss)),n,margin


def reservations(book,now):
    e=[exposure(a,now) for a in positions(book)]
    return sum(x[0] for x in e),sum(x[1] for x in e),sum(x[2] for x in e)


def risk_slots(book,now,cap=None):
    cap=cap or budget(book);active=positions(book)
    unprotected=sum(locked_profit(a,now) is None for a in active)
    used,nom,margin=reservations(book,now)
    free=int(unprotected==0 and len(active)<MAX_POSITIONS and used<=1e-8 and cap['risk_usd']>0 and nom<cap['notional_usd'] and margin<cap['deposit_usdt'])
    return dict(protected_count=len(active)-unprotected,unprotected_count=unprotected,free_slots=free)


def mark_risk_check(a,base,now):
    """Fresh side quote after the processed stop, not the generic last price."""
    try:
        qt=base['quote_ts'];q=float(base['bid' if int(a['side'])==1 else 'ask']);cursor=a['processed_until_ts']
        if (base.get('quote_valid') and type(qt) is int and type(cursor) is int and
                0<=now-qt<=60000 and 0<=now-cursor<=120000 and cursor<=qt and
                math.isfinite(q) and q>0):
            a.update(v168_checked_ts=now,v168_checked_quote_ts=qt,v168_checked_quote=q)
    except (KeyError,TypeError,ValueError,OverflowError):pass


def recorded_scale(z):
    # A historical sizing without this marker is NOT retroactively a risk-15 trade.
    k=(z or {}).get('risk_scale',1.)
    return float(k) if isinstance(k,(int,float)) and math.isfinite(k) and 1.-1e-10<=k<=3.+1e-10 else 1.


def reference_sizing(z):
    """Old economics for signal quality and all fixed-dollar research gates."""
    k=recorded_scale(z)
    out={**z,**{f:z[f]/k for f in ('position_usdt','risk_usd','target_profit_usd','portfolio_reserved_risk_usd','contracts','v168_net_tp_usd','v168_margin_usd') if f in z},'risk_scale':1.}
    if 'deposit_usdt' in z:out['deposit_usdt']=min(REFERENCE_BALANCE,float(z['deposit_usdt'])) if z.get('sizing_policy')=='FIXED_100_RISK_CEILING' else z['deposit_usdt']/k
    if 'v171_risk_target' in z:out['v171_risk_target']=dna.RISK_TARGET
    if out.get('deposit_usdt',0)>0:
        out['effective_leverage']=out['position_usdt']/out['deposit_usdt']
        out['risk_pct']=100*out['portfolio_reserved_risk_usd']/out['deposit_usdt']
    for key,ref in (('contracts','reference_contracts'),('portfolio_reserved_risk_usd','reference_planned_loss_usd'),('v168_net_tp_usd','reference_net_tp_usd')):
        if ref in z:out[key]=z[ref]
    if 'v171_risk_status' in out:out['v171_risk_status']='FULL' if out['portfolio_reserved_risk_usd']>=dna.RISK_TARGET-1e-8 else 'MARGIN_OR_CONTRACT_CAPPED'
    return out


def compatible_reservation(a):
    z=a.get('sizing') or {};k=recorded_scale(z)
    return 0<float(z.get('portfolio_reserved_risk_usd',0))<=min(MAX_RISK,REFERENCE_MAX_RISK*k)+1e-8


# --- v17.3 Side Heat Budget -------------------------------------------------
# Correlated alts opened in the SAME direction at the SAME time are one bet, not
# several. The budget is counted over CONCURRENTLY open same-side positions (not
# over a streak of trades in a row): 1st = full size, 2nd = half, 3rd+ = skipped.
# History (29 closed trades): the 2nd+ concurrent same-side entry won 3 of 13
# (avg -0.70R) vs 9 of 16 (avg +0.22R) for the first one. Counting a streak in a
# row instead would also halve the large winners that follow a series of stops.
# BZU_SIDE_HEAT=false disables it; BZU_SIDE_HEAT_STEPS="1,0.5" are multipliers
# for the 1st, 2nd ... same-side position, any further position gets 0.
def _env_on(name,default='true'):return os.getenv(name,default).lower() in ('true','1','yes')
def _heat_steps():
    try:
        v=tuple(float(x) for x in os.getenv('BZU_SIDE_HEAT_STEPS','1,0.5').split(',') if x.strip())
        return v if v and all(math.isfinite(x) and 0.<=x<=1. for x in v) and v[0]>0. else (1.,.5)
    except ValueError:return (1.,.5)
def side_heat(c,book):
    """(open same-side count, size multiplier). Own symbol is never counted."""
    if not _env_on('BZU_SIDE_HEAT'):return 0,1.
    try:s=int(c['side'])
    except (KeyError,TypeError,ValueError):return 0,1.
    n=sum(1 for a in positions(book) if a.get('symbol')!=c.get('symbol') and a.get('phase') in ('OPEN','PENDING_LIMIT') and int(a.get('side',0))==s)
    steps=_heat_steps()
    return n,(steps[n] if n<len(steps) else 0.)


def size(c,book,cap=None,*,research=False):
    """Evaluate the unchanged 100/5 reference economics, THEN size the same levels.
    New quantity is at most 3x reference, 15 USDT stressed loss and actual free
    margin at <=5x. A binding cap reduces quantity, never extends SL/TP.
    """
    def fail(reason):c['alpha_execution_reason']=reason;return None
    if c.get('target_kind')=='SMC_PLACEHOLDER':return fail('SMC_NO_STRUCTURAL_TARGET')
    if not research and c.get('retired_symbol'):return fail('V172_SYMBOL_RETIRED')
    if not research and c.get('v167_route') in RESEARCH_ROUTES:return fail('V1684_RECONSTRUCTED_RESEARCH')
    cap=cap or budget(book); now=int(book.get('_v168_asof',0))
    used,nom,margin=reservations(book,now)
    if any(a['symbol']==c['symbol'] for a in positions(book)):return fail('V168_SYMBOL_BUSY')
    # Exactly one unprotected risk; protected positions still consume margin/notional.
    if len(positions(book))>=MAX_POSITIONS or any(locked_profit(a,now) is None for a in positions(book)) or used>1e-8:return fail('V168_ACTIVE_RISK_BUSY')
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
    spec=c.get('contract_spec') or {}; lev=min(5.,float(spec.get('maxLeverage',5.)))
    if not math.isfinite(lev) or lev<=0:return fail('V168_CONTRACT_LEVERAGE')
    # Separate portfolio collateral from the standalone 100-USDT allocation.
    # Existing positions consume portfolio room, not this trade's own allowance.
    # Margin plus stressed costs must fit both caps; no unrealised profit is spent.
    room=max(0.,cap['deposit_usdt']-margin)
    allocation=min(POSITION_MARGIN,room)
    nb=min(max(0.,cap['notional_usd']-nom),allocation/(1/lev+loss_cost/e))
    scale_target=float(cap.get('risk_scale',RISK_SCALE))
    if not math.isfinite(scale_target) or not 1.<=scale_target<=3.:return fail('INVALID_INPUT_OR_BUDGET')
    # Keep exactly the original dollar gates and quantity rounding on the old
    # 100 USDT / 5 USDT reference. Do not divide available margin by 3.
    ref_cap=min(REFERENCE_BALANCE,allocation)
    ref_nb=min(nb,MAX_LEVERAGE*ref_cap,ref_cap/(1/lev+loss_cost/e))
    ref,reason=contract_size(e,stop,min(REFERENCE_MAX_RISK,cap['risk_usd'],ref_cap),ref_nb,loss_cost/(e+stop),spec,require_contract=True,min_risk_budget=0.)
    if ref is None:return fail(reason)
    ref_planned=ref['reserve_usd'];ref_net_tp=ref['qty']*(s*(tp-e)-gain_cost)
    if ref_planned<=0 or ref_planned>REFERENCE_MAX_RISK+1e-8:return fail('V168_RISK_OVER_5')
    if not research and c.get('v171_runner') and ref_net_tp<dna.minimum_tp(c)-1e-8:return fail('V171_NET_TP_LT_8' if dna.asset_class(c['symbol'])=='ALT' else 'V168_NET_TP_LT_7')
    if not research and c.get('v171_runner') and dna.full_risk_required(c) and ref_planned<dna.RISK_TARGET-1e-8:return fail('V171_FULL_RISK_UNAVAILABLE')
    if not research and ref_net_tp<REFERENCE_MIN_TP-1e-8:return fail('V168_NET_TP_LT_7')
    # Original contract quantity is the admission reference. Use actual remaining
    # room and cap the size increase; never require the 13.5/24 dollar thresholds.
    if scale_target==1.:z=ref
    else:
        z,reason=contract_size(e,stop,min(MAX_RISK,cap['risk_usd']),nb,loss_cost/(e+stop),{**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),ref['contracts']*scale_target)},require_contract=True,min_risk_budget=0.)
        if z is None:return fail(reason)
        if z['contracts']<ref['contracts']:z=ref  # reference was already proven legal
    # v17.3: side heat. Never below the reference quantity (it is the proven-legal
    # economics all fixed-dollar gates above were evaluated on), so only the
    # up-scaled part (reference..3x) is trimmed. Research sizing is never trimmed.
    heat_n,heat_m=(0,1.) if research else side_heat(c,book)
    if heat_m<=0.:return fail('V173_SIDE_HEAT_CAP')
    if heat_m<1.-1e-12 and z['contracts']>ref['contracts']+1e-8:
        step=float(z['contract_step']);want=max(ref['contracts'],math.floor(z['contracts']*heat_m/step+1e-9)*step)
        if want<z['contracts']-1e-8:
            z2,reason=contract_size(e,stop,min(MAX_RISK,cap['risk_usd']),nb,loss_cost/(e+stop),{**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),want)},require_contract=True,min_risk_budget=0.)
            if z2 is None:return fail(reason)
            z=z2 if z2['contracts']>=ref['contracts']-1e-8 else ref
    if z['contracts']+1e-8<ref['contracts'] or z['contracts']>ref['contracts']*scale_target+1e-8:return fail('BUDGET_ROUNDING_ERROR')
    k=z['contracts']/ref['contracts'];planned=z['reserve_usd'];net_tp=z['qty']*(s*(tp-e)-gain_cost)
    target_risk=dna.RISK_TARGET*k
    if planned>min(MAX_RISK,cap['risk_usd'])+1e-8:return fail('V172_RISK_OVER_15')
    trade_margin=z['notional']/lev+z['qty']*loss_cost
    if trade_margin>allocation+1e-8 or z['notional']+nom>cap['notional_usd']+1e-8 or trade_margin+margin>cap['deposit_usdt']+1e-8:return fail('V168_MARGIN')
    if spec.get('maxVol') is not None and z['contracts']>float(spec['maxVol'])+1e-8:return fail('BUDGET_ROUNDING_ERROR')
    activation=rehab.marker(c)
    if not research and activation and not rehab.matching_size({'contracts':z['contracts'],'contract_size':z['contract_size'],'risk_usd':z['risk_usd']},activation):return fail('V180_EXACT_QUANTITY_UNAVAILABLE')
    return dict(**({'v171_risk_target':target_risk,'v171_risk_status':'FULL' if planned>=MAX_RISK*0.9-1e-8 else 'MARGIN_OR_CONTRACT_CAPPED'} if c.get('v171_runner') else {}),deposit_usdt=allocation,risk_pct=100*planned/allocation,max_leverage=float(MAX_LEVERAGE),position_usdt=z['notional'],risk_usd=z['risk_usd'],effective_leverage=z['notional']/allocation,target_profit_usd=z['qty']*s*(tp-e),portfolio_reserved_risk_usd=planned,contracts=z['contracts'],contract_size=z['contract_size'],contract_step=z['contract_step'],portfolio_capped=True,risk_scale=k,sizing_policy='FIXED_100_RISK_CEILING',reference_contracts=ref['contracts'],reference_planned_loss_usd=ref_planned,reference_net_tp_usd=ref_net_tp,v168_net_tp_usd=net_tp,v168_leverage=lev,v168_funding_reserve_rate=f,v168_margin_usd=z['notional']/lev,sl_pct=100*d/e,tp_pct=100*s*(tp-e)/e,side_heat_n=heat_n,side_heat_mult=heat_m)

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
            policy='MEASURED_MOVE' if x.get('target_kind')=='V1688_MEASURED_MOVE' else c.get('setup_timeframe','M15') if c.get('v1684_reconstructed') else 'SMC_'+x['v1686_target_zone'] if x.get('v1686_target_zone') else 'LIMIT' if c.get('v1684_entry_optimizer') and c.get('order_type')=='LIMIT' else 'STRUCTURE'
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
    c=prev.prepare(sc,base,raw,history,[],consumed,now,m1,m5,m15,h1,spec,{},supertrend_route=name in entries.ROUTES+smc.ROUTES+early.ROUTES+setups.ROUTES+RESEARCH_ROUTES,defer_target=True)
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
            misses=book.setdefault('v168_probe_unfilled',[]);misses.append({**{f:a.get(f) for f in ('symbol','side','model_schema','v167_route','signal_event_key','signal_id','placed_ts','order_type','v168_tp_band','v168_barrier_class','v1684_policy')},'source':'SHADOW','quality':res['quality'],'ts':res['closed_ts'],'reason':res['reason'],**{f:a[f] for f in ('v1713_policy','v1715_policy','v175_btc_impulse') if f in a}});from mexc_storage_v1716 import stage;stage(book,'v168_probe_unfilled',misses[:-1200]);del misses[:-1200]
            continue
        fund,status=funding_accrual(a,item,res['closed_ts']);e=a['entry'];d=a['risk'];x=res['exit']
        net=a['side']*(x-e)/d-cost_r(a,x,partial=False)-fund
        out.append({**{f:a.get(f) for f in ('symbol','side','family','regime','model_schema','v167_route','signal_event_key','signal_id','opened_ts','placed_ts','alpha_exit_policy','entry','initial_stop','risk','tp','v168_tp_band','v168_barrier_count','v168_barrier_class','v1684_policy','v1684_predicted_tp','v1684_raw_tp','v1684_reject_reason','setup_timeframe','v1685_features','v1686_zone','v1686_target_zone','v171_runner','v171_asset_class','v171_entry','v178_origin','v178_context','v1713_policy','v1713_migrated','v1715_policy','v1715_migrated','v172_quality','v175_btc_impulse','spread_cost_rate','v1712_adaptive_lock','v172_local_exit','trail_reason')},'source':'SHADOW','route':a['order_type'],'exit':x,'reason':res['reason'],'net_r':net,'close_r':round(net,4),'peak_r':round(float(a.get('peak_r') or 0.),4),'be_trigger_reasons':list(a.get('be_trigger_reasons') or []),'be_target_net_r':a.get('be_target_net_r'),'quality':'AMBIGUOUS_OHLC' if a.get('ambiguous_ohlc') else res['quality'],'cost_status':status,'closed_ts':res['closed_ts']})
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
    fields=('symbol','side','entry','stop','tp','risk','tick','order_type','signal_id','signal_event_key','family','regime','model_schema','alpha_exit_policy','v167_route','fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','geometry_policy','trail_start_r','trail_atr_m5','alpha_limit_strict','funding_rate','v168_tp_band','v168_barrier_count','v168_barrier_class','v1684_policy','v1684_predicted_tp','v1684_raw_tp','v1684_reject_reason','setup_timeframe','v1685_features','v1686_zone','v1686_target_zone','v171_runner','v171_asset_class','v171_entry','v178_origin','v178_context')
    a={f:c[f] for f in fields if f in c};limit=c['order_type']=='LIMIT'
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


def old_evidence(h):
    return not (rehab.marker(h) or manual.is_manual(h) or any(h.get(k) for k in ('v1713_policy','v1715_policy','v1713_migrated','v1715_migrated','v172_quality','v175_btc_impulse')) or any((h.get('v167_expected') or {}).get(k) for k in ('v175_btc_impulse','v174_geometry_trend','v172_quality')))

def cancel_pending(book,a,now,reason,**details):
    key=slot(a['symbol'])
    if book.get(key+'_active') is not a or a.get('phase')!='PENDING_LIMIT' or a.get('opened_ts') is not None:
        raise ValueError('Only the same unfilled LIMIT may be cancelled')
    record=pending_priority.cancel_record(a,now,reason,**details)
    book.setdefault(key+'_unfilled',[]).append(record)
    # Keep original consumed signal/event; never reopen the same expired idea.
    book[key+'_active']=None
    return record


def replacement_book(book,a):
    # Shallow preview: all protected OPENs, collateral, history stay intact.
    # Only the unfilled LIMIT is removed from the hypothetical reservation.
    return {**book,slot(a['symbol'])+'_active':None}


def quality_rank(c):
    """The existing rank in old monetary units, independent of order type."""
    rank=decision.rank(c)
    if c.get('v171_runner') or (c.get('v167_expected') or {}).get('structural_pilot'):
        return rank
    return (rank[0],rank[1]/recorded_scale(c.get('sizing')),rank[2])


def ranked_candidates(pool):
    return sorted(pool,key=lambda c:(tuple(-v for v in quality_rank(c)),c.get('v1684_barrier_strength',0),c.get('v168_barrier_count',0),c['rr'],c['symbol']))


def market_beats_pending(pick,pending):
    if pick.get('order_type')!='MARKET':return False
    # A saved rank is a placement-time estimate, not a fresh recalibration.
    # For older unranked reservations compare only the fresh eligible pool.
    m=pending.get('v167_expected') or {}
    if not any(k in m and m[k] is not None for k in ('v171_rank','expected_usd','structural_pilot')):return True
    return quality_rank(pick)>quality_rank(pending)


def admit_market_replacement(sc,book,a,pick,now,cap):
    """PAPER transaction: stage real scanner admission; commit cancellation
    only if an independently eligible MARKET actually opens. No global risk bypass.
    """
    if book.get(slot(a['symbol'])+'_active') is not a or a.get('phase')!='PENDING_LIMIT' or a.get('opened_ts') is not None or not market_beats_pending(pick,a):return None
    trial=replacement_book(book,a);k=slot(pick['symbol'])
    if not risk_slots(trial,now,cap)['free_slots'] or trial.get(k+'_active'):return None
    trial['consumed_signals']=dict(book.get('consumed_signals',{}))
    # _advance_single_slot may roll the daily record; isolate those writes.
    for suf in ('_daily','_prior_daily'):
        if k+suf in trial:trial[k+suf]=deepcopy(trial[k+suf])
    staged=deepcopy(pick)
    sc._advance_single_slot(k,sc._slot_group(staged['cluster']),{'instruments':[staged]},trial,now_ms=now,budget=cap)
    opened=trial.get(k+'_active')
    if not opened or opened.get('phase')!='OPEN' or opened.get('opened_ts')!=now:return None
    used,nom,margin=reservations(trial,now)
    if risk_slots(trial,now,cap)['unprotected_count']>MAX_UNPROTECTED or used>cap['risk_usd']+1e-6 or nom>cap['notional_usd']+1e-6 or margin>cap['deposit_usdt']+1e-6:return None
    record=pending_priority.cancel_record(a,now,pending_priority.MARKET,replacement_symbol=opened['symbol'],replacement_signal_id=opened.get('signal_id'))
    oldkey=slot(a['symbol'])+'_unfilled'
    trial[oldkey]=list(book.get(oldkey,[]))+[record]
    book.update(trial)
    return record


def update(sc,book,state,inputs,transfers=(),allow_new=True,manual_requests=(),flow=None):
    now=int(state['updated_ts']);book.setdefault('started_ts',now)
    previous_scan=book.get('last_run_ts',-1)
    if book.get('last_run_ts',-1)>=now:raise ValueError('Non-monotonic v16.8 time')
    specs={s['symbol']:s for s in sc.INSTRUMENTS};specs.update({r['symbol']:sc.instrument_spec(r['symbol']) for r in state['instruments'] if r['symbol'] not in specs});book['_v167_slots']=universe.slots(book,[slot(s['symbol']) for s in sc.INSTRUMENTS]);book['_v168_asof']=now
    book['consumed_signals']={k:v for k,v in book.get('consumed_signals',{}).items() if 0<=now-v<DAY}
    book['v168_probe_seen']={k:v for k,v in book.get('v168_probe_seen',{}).items() if 0<=now-v<quota.TTL}
    data={};diag={}
    for row in state['instruments']:
        sym=row['symbol'];raw=deepcopy(inputs.get(sym) or {});base={**deepcopy(row),**{k:v for k,v in raw.items() if k!='_alpha_candidates' and not k.startswith('_v164_')}}
        for k in ('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4','contract_spec','quote_valid','analysis_fresh','trend_tick_valid','quote_ts','bid','ask','price','relative_alpha','v178_relative'):
            if k in row:base[k]=deepcopy(row[k])
        fund=raw.get('_v164_funding_fields')
        if fund is not None:
            for k in ('funding_events','funding_data_status','funding_history_incomplete'):base.pop(k,None)
            base.update(fund)
        data[sym]=(base,raw.get('_alpha_candidates',[]),*[closed_prefix(prev.bars(sc,row.get('_potential_series',{}).get(tf,row.get(k,[]))),step,now) for k,step,tf in (('candles_1m',60000,'Min1'),('candles_5m',300000,'Min5'),('candles_15m',900000,'Min15'),('_trend_h1',3600000,'Min60'),('_trend_h4',14400000,'Hour4'))])
    # Preserve existing OPENs and at most one compatible LIMIT. A pending
    # order already admitted beside a protected OPEN is not cancelled simply
    # because another position exists. Only previously verified locks authorize
    # such a carried reservation. No retroactive cancellation of eligible fills.
    existing=positions(book)
    # v17.6: an already resting LIMIT is only ever shortened to the lifetime cap (chronological fills are kept).
    gate.cap_pending_expiry(existing,now)
    # v17.6: fresh public order-flow snapshots (spread / book / trade imbalance), same freshness rule as the research flow.
    flow_snaps={sym:flow_fresh((flow or {}).get(sym),now) for sym in data}
    gate.observe(book,flow_snaps,now)
    open_existing=[a for a in existing if a.get('phase')!='PENDING_LIMIT']
    keep=None
    if not open_existing or all(locked_profit(a,previous_scan) is not None for a in open_existing):
        compatible=[a for a in existing if a.get('phase')=='PENDING_LIMIT' and old_evidence(a) and not a.get('v1715_thesis') and a.get('symbol') in universe.ACTIVE_SYMBOLS and compatible_reservation(a)]
        if compatible:keep=min(compatible,key=lambda a:(a.get('placed_ts',0),a['symbol']))
    for a in existing:
        if a.get('phase')=='PENDING_LIMIT' and a is not keep:
            k=slot(a['symbol']);book.setdefault('v1712_restore_cancelled',[]).append({'reason':'ADMIN_RESTORE_SINGLE_RISK','quality':'ADMIN_CANCEL','ts':now,'record':deepcopy(a)})
            book[k+'_active']=None
    selected_manual,manual_results=manual.prepare_requests(book,manual_requests,now,positions(book),rows(book,'_history')) if manual_requests else ({},{})
    # Advance OPENs before PENDING_LIMIT, regardless of symbol order.
    for sym in sorted(data,key=lambda sym:bool((book.get(slot(sym)+'_active') or {}).get('phase')=='PENDING_LIMIT')):
        base=data[sym][0];k=slot(sym)
        a=book.get(k+'_active')
        if a and a.get('phase')=='PENDING_LIMIT':
            z=a.get('sizing') or {}
            if (dna.enabled() and not a.get('v171_runner')) or not (compatible_reservation(a) and float(z.get('v168_net_tp_usd',0))>=(dna.minimum_tp(a) if a.get('v171_runner') else REFERENCE_MIN_TP)*recorded_scale(z)-1e-8):
                book.setdefault(k+'_unfilled',[]).append({**{f:a.get(f) for f in ('symbol','signal_id','signal_event_key','placed_ts','entry','stop','tp','sizing','model_schema','v167_route','order_type')},'ts':now,'reason':'LIMIT_V168_POLICY_CHANGE','quality':'ADMIN_CANCEL'})
                book[k+'_active']=None
        if book.get(k+'_active'):
            req_for_sym=selected_manual.get(sym)
            sc._advance_single_slot(k,sc._slot_group(base['cluster']),{'instruments':[deepcopy(base)]},book,now_ms=now,advance_only=True,manual_request=req_for_sym if (req_for_sym and req_for_sym.get('kind')!='CANCEL_PENDING') else None)
            a=book.get(k+'_active')
            if a:mark_risk_check(a,base,now)
    # If a carried LIMIT is still unfilled and protection can no longer be
    # verified, cancel it NOW, after chronological advancement. A fill already
    # modeled in the elapsed interval is never erased. Existing OPENs drain.
    active_now=positions(book)
    if any(a.get('phase')!='PENDING_LIMIT' and locked_profit(a,now) is None for a in active_now):
        for a in active_now:
            if a.get('phase')=='PENDING_LIMIT':
                k=slot(a['symbol']);book.setdefault('v1712_restore_cancelled',[]).append({'reason':'ADMIN_PROFIT_LOCK_UNVERIFIED','quality':'ADMIN_CANCEL','ts':now,'record':deepcopy(a)})
                book[k+'_active']=None
    # Chronological fills and expiry were resolved before these decisions.
    # Administrative cancellation is not a closed trade or a historical fill label.
    limit_cancellations={}
    for a in positions(book):
        if a.get('phase')!='PENDING_LIMIT':continue
        req_for_sym=selected_manual.get(a['symbol'])
        if req_for_sym and req_for_sym.get('kind')=='CANCEL_PENDING' and manual.same_trade(a,req_for_sym):
            limit_cancellations[a['symbol']]=cancel_pending(book,a,now,'LIMIT_MANUAL_CANCEL',manual_request_id=req_for_sym['issue'],manual_requested_ts=req_for_sym['requested_ts'],manual_actor=req_for_sym['actor'])
            continue
        if a['symbol'] not in data:continue
        current_cap=budget(book);used_now,nom_now,margin_now=reservations(book,now)
        if (used_now>current_cap['risk_usd']+1e-8 or nom_now>current_cap['notional_usd']+1e-8 or margin_now>current_cap['deposit_usdt']+1e-8) and pending_priority.safe_pending(a,data[a['symbol']][0],now):
            limit_cancellations[a['symbol']]=cancel_pending(book,a,now,'LIMIT_ALLOCATION_CAP')
            continue
        info=pending_priority.departure(a,data[a['symbol']][0],now)
        if info:
            reason=info.pop('reason')
            limit_cancellations[a['symbol']]=cancel_pending(book,a,now,reason,**info)
    replaceable=None;candidate_book=book
    remaining=[a for a in positions(book) if a.get('phase')=='PENDING_LIMIT']
    if allow_new and len(remaining)==1:
        a=remaining[0]
        if a['symbol'] in data and pending_priority.safe_pending(a,data[a['symbol']][0],now):
            trial=replacement_book(book,a)
            if risk_slots(trial,now,budget(book))['free_slots']:
                replaceable=a;candidate_book=trial
    # Prune retired R24_* routes from live shadow memory so only the 4 promoted R24 routes remain.
    for _pk in ('v168_probe_history','v168_probe_unfilled'):
        if isinstance(book.get(_pk),list):
            book[_pk]=[h for h in book[_pk] if not (str(h.get('v167_route') or h.get('route') or '').startswith('R24_') and (h.get('v167_route') or h.get('route')) not in setups.ROUTES)]
    if isinstance(book.get('v168_probes'),dict):
        for _k in [k for k,v in book['v168_probes'].items() if str(v.get('v167_route') or v.get('route') or '').startswith('R24_') and (v.get('v167_route') or v.get('route')) not in setups.ROUTES]:
            book['v168_probes'].pop(_k,None)
    probe_advance(sc,book,data,now)
    paired.advance(sc,book,data,now)
    rehab.record_failures(book,rows(book,'_history'),now)
    # Rebuild the dedup index from recent real attempts before administrative pruning.
    # This also protects migrated books whose seen index is missing/incomplete.
    for a in list(book.get('v168_probes',{}).values())+book.get('v168_probe_history',[])+book.get('v168_probe_unfilled',[]):
        ev=a.get('signal_event_key') or a.get('signal_id');placed=a.get('placed_ts')
        if ev and isinstance(placed,int) and 0<=now-placed<quota.TTL and a.get('model_schema') and a.get('symbol'):
            key=':'.join((a['symbol'],a['model_schema'],a.get('order_type') or a.get('route') or '',a.get('v168_barrier_class') or '0',str(ev)))
            book['v168_probe_seen'].setdefault(key,placed)
    quota.retire(book,book.setdefault('v168_probes',{}),book.get('v168_probe_history',[]),now,field='v168_quota_cancelled')
    history=[h for h in rows(book,'_history') if old_evidence(h)];unfilled=[h for h in rows(book,'_unfilled') if h.get('quality')!='ADMIN_CANCEL' and 0<float((h.get('sizing') or {}).get('portfolio_reserved_risk_usd',REFERENCE_MAX_RISK))<=REFERENCE_MAX_RISK*recorded_scale(h.get('sizing'))+1e-8];pool=[];watch_pool=[];cap=budget(book)
    # Incompatible newer-policy shadow outcomes remain stored, not exact old-policy labels.
    probe_history=[h for h in book.get('v168_probe_history',[]) if old_evidence(h)]
    probe_unfilled=[h for h in book.get('v168_probe_unfilled',[]) if old_evidence(h)]
    transfers=[(h,source) for h,source in transfers if old_evidence(h)]
    evidence_history=history+probe_history
    dna_cache=dna.EvidenceCache(evidence_history,now) if dna.enabled() else None
    for sym,(base,raw,m1,m5,m15,h1,h4) in data.items():
        series=(m1,m5,m15,h1,h4)
        event_index=None
        d=diag[sym]=dict(disposition='WATCH',candidates=0,rejections=[],target_options=[],entry_routes={},detected=0)
        if base.get('retired_symbol') or sym in universe.RETIRED_SYMBOLS or not allow_new or not (base.get('analysis_fresh') and base.get('quote_valid') and base.get('trend_tick_valid') and base.get('contract_spec') and 0<=now-base.get('quote_ts',0)<=60000):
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
        rebuilt,research_diag=setups.select(sc,base,series,specs[sym],now,book['consumed_signals'])
        d['research24']=research_diag
        candidates=[r for r in raw if route(r) and route(r) not in entries.ROUTES]+[stc]; alternatives=[]
        d['entry_routes']={**dict.fromkeys(ROUTES[1:4],'NO_PATTERN'),ROUTES[0]:d['st_reason'] or 'NO_PATTERN',**route_reasons,**smc_reasons,**early_reasons,**research_diag}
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
        htf_ctx = st.context(m15, h1, now) if confluence.enabled() or dna.enabled() or paired.enabled() else None
        raw_dir_pool = [{'side': r.get('side'), 'v167_route': route(r)} for r in candidates + alternatives + new + smc_new + early_new + rebuilt if route(r) and route(r) not in RESEARCH_ROUTES and r.get('side') in (1, -1) and r.get('status') in ('READY', 'WATCH')]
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
            c["v178_origin"]=paired.origin(c)
            c["v178_context"]=paired.context(htf_ctx,local,base.get("relative_alpha"),base.get("v178_relative"),c["side"],state.get("btc_macro"))
            entry_variants=[c]
            use_dna=dna.enabled() and name not in RESEARCH_ROUTES
            if use_dna and dna.asset_class(sym)=='ALT':
                entry_variants,why=dna.displaced(c,series,smc_zones,now)
                market=dna.market_variant(c,series,now)
                if market is not None:entry_variants.append(market)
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
                c=gate.apply_ttl(c)
                # Each structural variant is sized on its actual target; no stretching SL.
                z=size(c,{'_v168_asof':now,'_v167_slots':[]},cap,research=True)
                option=dict(route=c['v167_route'],rr=c['rr'],tp=c['tp'],entry=c['entry'],stop=c['stop'],side=c['side'],order_type=c['order_type'],band=c.get('v168_tp_band'),barriers=c.get('v168_barrier_count',0),barrier_levels=c.get('v1684_barrier_levels',[])[:20],entry_zone=c.get('v1686_zone'),target_zone=c.get('v1686_target_zone'),target_kind=c.get('target_kind'),projection=c.get('v1688_projection'),stop_pct=100*c['risk']/c['entry'],research_only=name in RESEARCH_ROUTES,eligible=False,money_ok=False)
                d['target_options'].append(option)
                # Learn on economically rejected, but structurally and contract-valid, ideas.
                c['v1685_features']=potential.features(c,series,now)
                if use_dna:
                    if z is None:
                        option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);continue
                    d['candidates']+=1
                    meta=dna.admission(c,z,evidence_history,now,htf_ctx,local,evidence_cache=dna_cache,btc_pressure=(state.get('btc_macro') or {}).get('pressure'),rel_alpha=base.get('relative_alpha'),btc_macro=state.get('btc_macro'));c['v167_expected']=meta
                    option.update(v171_asset_class=c['v171_asset_class'],v171_entry=c.get('v171_entry'),v171_evidence=meta['v171_evidence'],v171_preferred=meta['v171_preferred'],net_tp_usd=z['v168_net_tp_usd'],planned_loss_usd=z['portfolio_reserved_risk_usd'],risk_status=z.get('v171_risk_status'),expected_usd=None)
                    watch_pool.append(c)
                    actual=size(c,candidate_book,cap)
                    option['money_ok']=reference_sizing(z)['v168_net_tp_usd']>=dna.minimum_tp(c)-1e-8 and (reference_sizing(z)['portfolio_reserved_risk_usd']>=dna.RISK_TARGET-1e-8 or not dna.full_risk_required(c))
                    if option['money_ok']:c['_v178_pair_sizing']=z
                    option.update(v1711_regime=meta['v1711_regime'],v1711_local_expansion=meta['v1711_local_expansion'])
                    if actual is not None:option.update(net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd'],risk_status=actual.get('v171_risk_status'))
                    # Old A-policy health may reject this episode. Only a
                    # newly confirmed exact B/C arm with independent OOS evidence
                    # can compete for the primary PAPER slot; all live gates remain.
                    if option['money_ok'] and meta['status'] in rehab.LEGACY_REASONS and risk_slots(book,now,cap)['free_slots']:
                        for challenger,activation in rehab.candidates(book,c,rows(book,'_history'),now):
                            cm=dna.admission(challenger,z,evidence_history,now,htf_ctx,local,evidence_cache=dna_cache,btc_pressure=(state.get('btc_macro') or {}).get('pressure'),rel_alpha=base.get('relative_alpha'),btc_macro=state.get('btc_macro'),validated_challenger=True)
                            if not cm['eligible']:continue
                            cm['v180_activation']=activation
                            challenger['v167_expected']=cm
                            cz=size(challenger,book,cap)
                            if cz is None:continue
                            challenger['sizing']=cz;challenger['rank_score']=cm['v171_rank']
                            cm.update(net_tp_usd=cz['v168_net_tp_usd'],planned_loss_usd=cz['portfolio_reserved_risk_usd'])
                            pool.append(challenger)
                            option['v180_challenger']={'arm':activation['arm'],'status':'ELIGIBLE','holdout_n':activation['holdout_n']}
                            route_diag[name]='V180_CHALLENGER_ELIGIBLE'
                            break
                    if actual is None or not meta['eligible']:
                        reason=c.get('alpha_execution_reason') if actual is None else meta['status'];option['reason']=reason;rejections.append(reason)
                        if route_diag.get(name) not in ('ELIGIBLE','V180_CHALLENGER_ELIGIBLE'):route_diag[name]=reason
                        continue
                    c['sizing']=actual;meta.update(net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd']);c['rank_score']=meta['v171_rank'];option.update(eligible=True,admission=meta['status'],decision_rank=list(quality_rank(c)))
                    pool.append(c);route_diag[name]='ELIGIBLE';d['expected']=meta;continue
                forecast=potential.analogues(c,series,now)
                option['horizons']=forecast
                option['forecast_features']=c['v1685_features']
                f=forecast.get('1080')
                c['v1684_raw_tp']=f['p_tp'] if f and c['v1685_features'] else None
                c['v1684_predicted_tp'],cal_n=potential.calibrate(c,c['v1684_raw_tp'],evidence_history,now)
                option.update(analogue_p_tp=c['v1684_raw_tp'],forecast_p_tp=c['v1684_predicted_tp'],calibration_n=cal_n)
                option['barrier_strength']=c.get('v1684_barrier_strength',0)
                if z is None:
                    option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=option['reason']
                    continue
                d['candidates']+=1;meta=estimate(c,history,probe_history,transfers,unfilled,now,probe_unfilled)
                meta.update(expected_usd=meta['p_fill']*z['risk_usd']*meta['expected_r'],net_tp_usd=z['v168_net_tp_usd'],planned_loss_usd=z['portfolio_reserved_risk_usd']);c['v167_expected']=meta
                option.update(expected_usd=meta['expected_usd'],p_target=meta['p_target'],net_tp_usd=meta['net_tp_usd'],effective_n=meta['effective_n'],planned_loss_usd=z['portfolio_reserved_risk_usd'],eligible=False)
                if name not in RESEARCH_ROUTES and ('expected' not in d or meta['expected_usd']>d['expected']['expected_usd']):d['expected']=meta
                watch_pool.append(c)
                money_reason='V168_NET_TP_LT_7' if reference_sizing(z)['v168_net_tp_usd']<REFERENCE_MIN_TP-1e-8 else None
                option['money_ok']=money_reason is None
                if option['money_ok']:c['_v178_pair_sizing']=z
                if money_reason:
                    c['v1684_reject_reason']=money_reason;option.update(reason=money_reason,eligible=False);rejections.append(money_reason)
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=money_reason
                    continue
                if route_diag.get(name)!='ELIGIBLE':route_diag[name]='SHADOW'
                if name in RESEARCH_ROUTES:
                    option.update(reason='V1684_RECONSTRUCTED_RESEARCH',eligible=False);route_diag[name]='SHADOW';continue
                if confluence.enabled() and not meta['eligible']:
                    ev=confluence.route_evidence(name,int(c['side']),history,probe_history,now)
                    conf=confluence.score_candidate(c,reference_sizing(z),htf_ctx,agree_map.get(int(c['side']),set()),oppose_map.get(int(c['side']),set()),ev)
                    option['confluence']=conf
                    if not conf['eligible']:
                        option['reason']=conf['reason'];rejections.append(conf['reason']);continue
                    meta.update(expected_r=conf['expected_r'],expected_usd=conf['expected_usd'],confluence=conf,status='V170_UNIFIED_CONFLUENCE',eligible=True)
                    option.update(expected_usd=conf['expected_usd'],admission='V170_UNIFIED_CONFLUENCE',confluence_score=conf['score'])
                if not meta['eligible']:
                    pilot=smc.analogue_edge(forecast,reference_sizing(z),meta,c['v1685_features'])
                    if pilot is None:
                        trial=None
                        if decision.enabled():
                            if event_index is None:event_index=decision.event_index(sc,series,now,float(base['tick']))
                            ref_z=reference_sizing(z)
                            conditional=decision.conditioned(c,event_index,ref_z,now)
                            trial=decision.structural_pilot(c,ref_z,meta,conditional)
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
                actual=size(c,candidate_book,cap)
                if actual is None:
                    option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=option['reason']
                    continue
                option['eligible']=True
                c['sizing']=actual;meta.update(expected_usd=meta['p_fill']*actual['risk_usd']*meta['expected_r'],net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd']);c['rank_score']=quality_rank(c)[1];option['decision_rank']=list(quality_rank(c));pool.append(c);route_diag[name]='ELIGIBLE'
            d['target_options']=sorted(d['target_options'],key=lambda o:(bool(o.get('research_only')),not bool(o.get('eligible') and o.get('money_ok')),not bool(o.get('money_ok')),tuple(-v for v in decision.option_rank(o)),o.get('rr') or math.inf))[:64]
        d['rejections']=list(dict.fromkeys(d['rejections']))[:12]
    # At most ONE new reservation per cycle. Order type never precedes quality.
    selected=None
    free=bool(risk_slots(book,now,cap)['free_slots'])
    _,_q_start,_q_end=_quiet_hours_window()
    quiet_hours=is_quiet_hours(now)
    eligible=[c for c in pool if c.get('symbol') in universe.ACTIVE_SYMBOLS and (free or replaceable is not None)] if (allow_new and not quiet_hours) else []
    if allow_new and quiet_hours:
        for _c in pool:
            _sym=_c.get('symbol')
            if _sym in diag:
                _rj=diag[_sym].setdefault('rejections',[])
                if 'QUIET_HOURS_00_07' not in _rj:_rj.append('QUIET_HOURS_00_07')
    # v17.6: signal freshness + order-flow veto, main account only. Shadow probes keep the unfiltered candidates.
    if eligible:
        eligible,gate_report=gate.filter_pool(eligible,flow_snaps,book,now)
        for sym,items in gate_report.items():diag.setdefault(sym,{})['v176_gate']=items
        eligible,p_report=v175.filter_pool(eligible,state.get('btc_macro'),book,now)
        for sym,items in p_report.items():diag.setdefault(sym,{})['v175_pressure']=items
    for pick in ranked_candidates(eligible):
        k=slot(pick['symbol'])
        if replaceable is not None and not free:
            # Compare fresh MARKET and LIMIT candidates on the same hypothetical
            # free slot, and the still-valid resting LIMIT on its saved rank.
            # No LIMIT-to-LIMIT replacement is introduced by this patch.
            if not market_beats_pending(pick,replaceable):break
            record=admit_market_replacement(sc,book,replaceable,pick,now,cap)
            if record is None:continue
            limit_cancellations[replaceable['symbol']]=record
        else:
            sc._advance_single_slot(k,sc._slot_group(pick['cluster']),{'instruments':[pick]},book,now_ms=now,budget=cap)
            if not book.get(k+'_active'):continue
        selected=pick;book['admissions']=book.get('admissions',0)+1;diag[pick['symbol']]['entry_routes'][pick['v167_route']]='SELECTED';gate.record_pick(book,pick,now);break
    for sym,record in limit_cancellations.items():
        diag.setdefault(sym,{})['limit_cancelled']={k:record[k] for k in ('reason','ts','entry','replacement_symbol','distance_r','distance_atr') if k in record}

    # Fair bounded probe allocation: one per policy per symbol and no duplicate episode.
    for c in quota.fair_candidates(watch_pool,RESEARCH_ROUTES):
        if c is not selected:probe_start(book,c,now)
    if allow_new and not quiet_hours and paired.enabled():
        paired.register_candidates(book,selected,quota.fair_candidates(watch_pool,RESEARCH_ROUTES),now)
    book['last_run_ts']=now;book['cycles']=book.get('cycles',0)+1
    cancelled=book.get('v1712_restore_cancelled',[])
    if len(cancelled)>240:
        from mexc_storage_v1716 import stage
        stage(book,'v1712_restore_cancelled',cancelled[:-240]);del cancelled[:-240]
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
    active=positions(book);bal,eq=account_equity(book);book['peak']=max(book.get('peak',starting_balance(book)),eq);book['mdd']=max(book.get('mdd',0),book['peak']-eq);used,nom,margin=reservations(book,now);cap=budget(book);cut=now-7*DAY;covered=book.get('archived_last_closed_ts',0)<cut
    slots=risk_slots(book,now,cap)
    for a in active:
        if a.get('phase')!='PENDING_LIMIT':update_reversal_risk(a,state.get('btc_macro'),now,inst=next((x for x in (state.get('instruments') or []) if x.get('symbol')==a.get('symbol')),None))
        diag.setdefault(a['symbol'],{}).update(disposition='PENDING_LIMIT' if a['phase']=='PENDING_LIMIT' else 'IN_TRADE',route=a.get('v167_route'),expected=a.get('v167_expected'))
    summary=dict(mode='PAPER_SEPARATE_ACCOUNT',started_ts=book['started_ts'],asof_ts=now,cycles=book['cycles'],initial_deposit=starting_balance(book),balance_usdt=bal,equity_usdt=eq,realised_usdt=net,policy_realised_usdt=net-float(book.get(CAPITAL_KEY,{}).get('pre_upgrade_realised_usdt',0.)),capital_migration=dict(book.get(CAPITAL_KEY,{})),trades=n,wins=wins,wr_pct=100*wins/n if n else None,pf=gp/gl if gl else None,scan_mdd_usdt=book['mdd'],reserved_usdt=used,risk_budget_usdt=cap['risk_usd'],risk_policy='V168_SINGLE_RISK',max_positions=MAX_POSITIONS,max_unprotected=MAX_UNPROTECTED,position_margin_usdt=POSITION_MARGIN,max_trade_risk_usdt=MAX_RISK,**slots,free_margin_usdt=max(0.,cap['deposit_usdt']-margin),reserved_notional_usdt=nom,margin_used_usdt=margin,notional_cap_usdt=cap['notional_usd'],over_cap=slots['unprotected_count']>MAX_UNPROTECTED or len(active)>MAX_POSITIONS or used>cap['risk_usd']+1e-6 or nom>cap['notional_usd']+1e-6 or margin>cap['deposit_usdt']+1e-6,open_count=len(active),open_positions=[{**{k:a.get(k) for k in ('symbol','side','entry','stop','tp','phase','pnl_usd','v167_route','v167_expected','v168_tp_band','v168_barrier_count','v171_runner','v171_asset_class','v171_entry','v171_locked','v177_two_step_limit','v177_limit_stage','v177_distal_entry','v177_prox_entry','v177_prox_risk','v177_repriced_ts','v177_reversal_risk','v177_reversal_risk_ts')},'planned_loss_usd':exposure(a,now)[0],'locked_profit_usd':locked_profit(a,now),'net_tp_usd':a['sizing']['v168_net_tp_usd']} for a in active],recent_closed=sorted(hist,key=lambda h:h['closed_ts'],reverse=True)[:3],weekly_closed_usdt=sum(h['net_usd'] for h in hist if h['closed_ts']>=cut) if covered else None,weekly_full=covered and book['started_ts']<=cut,v168=diag,shadow_open=len(book.get('v168_probes',{})),shadow_closed=len(book.get('v168_probe_history',[])),allow_new=allow_new,quiet_hours_active=quiet_hours,quiet_hours_window=f'{_q_start:02d}:00-{_q_end:02d}:00 Europe/Kyiv',admissions=book.get('admissions',0),extra_spread_bps=4)
    summary['v178_paired_entry']=paired.summary(book)
    summary['v179_setup_optimizer']=optimizer.summary(book,ROUTES,now)
    summary['v180_rehabilitation']=rehab.summary(book,ROUTES,rows(book,'_history'),now)
    summary['potential_calibration']=potential.calibration(hist+book.get('v168_probe_history',[]),now)
    summary['potential_policy']='V1711_ASSET_DNA_PAPER' if dna.enabled() else 'V170_UNIFIED_CONFLUENCE_PAPER' if confluence.enabled() else 'V1688_CONDITIONED_STRUCTURE_PAPER'
    summary['structural_pilot_enabled']=decision.enabled()
    summary['structural_pilot_closed']=sum(h.get('v167_expected',{}).get('status')=='PAPER_STRUCTURAL_EXPLORATION' for h in hist)
    summary['shadow_quota']={'per_event':quota.PER_EVENT,'per_symbol':quota.PER_SYMBOL,'admin_cancelled_total':book.get('v168_quota_cancelled_total',0)}
    summary['research24_count']=len(RESEARCH_ROUTES)
    summary['research24_validation']=research_review(book.get('v168_probe_history',[]),now)
    summary['asset_stats']=universe.asset_stats(book,hist)
    summary['close_origin_stats']=manual.origin_stats(book,hist,n,wins,net)
    summary['manual_results']=manual.finalize_requests(book,manual_requests,manual_results,rows(book,'_history'),now,unfilled=rows(book,'_unfilled')) if manual_requests else []
    summary['strategy_version']='V1712_RESTORED_SINGLE_RISK_LOCK'
    summary['v176_gate']=gate.summary(book)
    summary['v175_pressure']=v175.summary(book,state.get('btc_macro'),now)
    summary['money_scale']=RISK_SCALE
    summary['selection_policy']='QUALITY_FIRST_MARKET_LIMIT'
    paper_session.present(book,summary,hist,now)
    book['last_summary']=summary;return summary
