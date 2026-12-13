"""Experimental causal PAPER exit overlay. Does not participate in admission.
SHADOW: paired research only. PAPER: explicit opt-in for the main profile.
No H1 veto on a confirmed local break; no profit floor based on an arbitrary R.
"""
from __future__ import annotations
import os
from mexc_geometry import directional_round
from mexc_runner_v1713 import atr, net_per_unit

VARIANT = 'LOCAL_PROTECTION_V172'
POLICY = 'V172_LOCAL_EXIT_PROTECTION'
FALLBACK_REASON = 'V172_1R_REVERSAL_NET_BE'
FALLBACK_MARGIN_R = 0.025
FALLBACK_PEAK_R = 1.0
KEY = 'v172_local_exit'
PROFILE = 'V168_PROFIT_5_7'
M5 = 300000
M15 = 900000


def setting():
    value = os.getenv('BZU_V172_LOCAL_EXIT_MODE', 'OFF').upper()
    return value if value in ('OFF', 'SHADOW', 'PAPER') else 'OFF'


def live_1r_be_enabled():
    return os.getenv('BZU_V172_1R_BE_LIVE', 'false').lower() in ('true', '1', 'yes')


def eligible(a):
    return (a.get('alpha_profile') == PROFILE and a.get('v171_asset_class') == 'ALT'
            and a.get('v171_runner') and a.get('sizing'))


def compute_1r_net_be_stop(a, tick, margin_r=FALLBACK_MARGIN_R):
    """Solve net BE stop iteratively via net_per_unit with +margin_r buffer."""
    s = int(a['side'])
    e = float(a['entry'])
    d = float(a['risk'])
    if d <= 0 or tick <= 0:
        return None, None
    goal = max(0.0, float(margin_r)) * d
    p = e + s * goal
    for _ in range(5):
        p += s * (goal - net_per_unit(a, p))
    candidate = directional_round(p, tick, s)
    if candidate <= 0:
        return None, None
    for _ in range(5):
        if net_per_unit(a, candidate) > 0:
            break
        candidate = directional_round(candidate + s * tick, tick, s)
    net_val = net_per_unit(a, candidate)
    if net_val <= 0:
        return None, None
    return candidate, round(net_val / d, 4)


def _reversal_exhaustion_reasons(base, x5, x15, s, tick, old, broken):
    """Collect independent confirmations of reversal and exhausted continuation."""
    reasons = []
    d5 = base.get('m5_direction')
    d15 = base.get('m15_direction')
    dh = base.get('h1_direction')
    if d5 == -1 or base.get('impulse') in ('REVERSAL_RISK', 'EXHAUSTED'):
        reasons.append('M5_REVERSAL')
    a15 = atr(x15)
    m15_two_adverse = (
        d15 == 0 and dh != 1 and a15 > 0 and len(x15) >= 3
        and all(s * (b.close - b.open) < 0 for b in x15[-2:])
        and s * (x15[-1].close - x15[-3].close) <= -0.35 * a15
    )
    if d15 == -1 or (d15 == 0 and dh == -1) or m15_two_adverse:
        reasons.append('HTF_ADVERSE')
    if (base.get('origin_break') or base.get('anchor_break') or base.get('pivot_break')
            or (old is not None and broken(x5, s, old['price'], tick))):
        reasons.append('STRUCTURE_BREAK')
    analogue = base.get('analogue') or {}
    neg_analogue = (
        analogue.get('status') == 'DESCRIPTIVE_UNVALIDATED'
        and analogue.get('expected_delta_usd') is not None
        and (analogue['expected_delta_usd'] <= 0
             or (analogue.get('lower_delta_usd') is not None and analogue['lower_delta_usd'] < 0))
    )
    if base.get('stalled') or base.get('potential_status') == 'RISK_DOMINATES_GEOMETRY' or neg_analogue:
        reasons.append('NO_FOLLOWTHROUGH_DATA')
    return reasons


def review(a, base, x5, x15, price, stop, peak, ts, now, tick, *, defended, broken, fallback_only=False):
    """Use only completed post-entry observations. Preserve old exits and old
    runner. Never synthesize a quote or move a stop behind current execution.
    The saved local pivot is a single bounded record, not a new history.
    """
    if not eligible(a) or base.get('confirmed_exit') or base.get('reason') in ('DATA_INSUFFICIENT','OBSERVATION_WINDOW'):
        return base
    s = int(a['side']); opened = int(a.get('opened_ts') or now)
    if (a.get('data_gap') or len(x5)<8 or len(x15)<8 or x5[-2].ts<opened
            or x15[-2].ts<opened or x5[-1].ts+M5>ts or x15[-1].ts+M15>ts
            or ts-(x5[-1].ts+M5)>=M5 or ts-(x15[-1].ts+M15)>=M15):
        return base
    a5=atr(x5)
    if a5<=0 or tick<=0: return base
    mem=a.setdefault(KEY,{})
    old=mem.get('pivot')
    # A pivot must have been observed alive. A pivot discovered on the exit
    # scan may provide a stop level, but cannot retrospectively confirm exit.
    p5=defended(x5,s,opened,tick,M5)
    if p5 and p5['known_ts']<=ts and not broken(x5,s,p5['price'],tick):
        if not old or (p5['known_ts']>old['known_ts'] and s*(p5['price']-old['price'])>tick):
            mem['pivot']={**p5,'registered_ts':now}
    thesis=a.get('v1715_thesis') or {}
    d5=base.get('m5_direction');d15=base.get('m15_direction')
    # Do not reinterpret a healthy retracement or confirmed support reaction.
    if base.get('reason') in ('NORMAL_PULLBACK','ZONE_REACTION') or base.get('support_reaction'):
        return base
    if not fallback_only:
        candidates=[]
        if base.get('origin_break'):candidates.append(('ORIGIN',thesis.get('origin_boundary')))
        if base.get('anchor_break'):candidates.append(('ANCHOR',thesis.get('structural_anchor')))
        if base.get('pivot_break'):candidates.append(('M15_PIVOT',(thesis.get('defended_pivot') or {}).get('price')))
        # M5 break additionally needs a closed M15 beyond the same level, AFTER
        # registration. If H1 is still supportive, require two such M15 closes.
        if old and x5[-2].ts>=old.get('registered_ts',now) and broken(x5,s,old['price'],tick):
            count=2 if base.get('h1_direction')==1 else 1
            if all(b.ts>=old.get('registered_ts',now) and s*(b.close-old['price'])<-max(2*tick,.15*atr(x15[:-1])) for b in x15[-count:]):
                candidates.append(('M5_PIVOT',old['price']))
        if d5==-1 and d15==-1:
            for source,level in candidates:
                if level is None or not broken(x5,s,level,tick) or s*(price-level)>=-max(tick,.10*a5):continue
                return {**base,'state':'EXIT','reason':'LOCAL_REVERSAL_CONFIRMED','next_action':'EXIT_CONFIRMED',
                        'structure':'BROKEN','exit_boundary':level,'confirmed_exit':True,'early_stop':None,
                        'local_exit_policy':POLICY,'local_exit_source':source}
    # Weakness is not a market exit. Seek a confirmed profitable pivot only
    # while the slower local trend is no longer favorable. No 0.65R gate:
    # sufficient net profit and ATR/tick room are the actual requirements.
    weak_local=(d5==-1 or (d5==0 and base.get('impulse') in ('WEAKENING','REVERSAL_RISK','EXHAUSTED')))
    if (base.get('state') not in ('REVIEW','PROTECT') or d15 not in (-1,0)
            or peak<=0 or net_per_unit(a,price)<=0):return base
    levels=[]
    if (not fallback_only and weak_local
            and not (base.get('origin_break') or base.get('anchor_break') or base.get('pivot_break'))):
        for p in (p5,thesis.get('defended_pivot')):
            if not p or p.get('known_ts',ts+1)>ts or p.get('bar_ts',0)<opened:continue
            level=p['price']
            if broken(x5,s,level,tick) or broken(x15,s,level,tick):continue
            candidate=directional_round(level-s*max(2*tick,.20*a5),tick,-s)
            if (candidate>0 and s*(candidate-stop)>tick*.5 and s*(price-candidate)>=max(2*tick,.35*a5)
                    and net_per_unit(a,candidate)>0):levels.append(candidate)
        if levels:
            proposal=max(levels) if s==1 else min(levels)
            if base.get('early_stop') is not None and s*(proposal-base['early_stop'])<=0:return base
            return {**base,'state':'PROTECT','reason':'LOCAL_STRUCTURAL_LOCK','next_action':'PROTECT_AND_HOLD',
                    'early_stop':proposal,'local_exit_policy':POLICY}
    # Fallback only when neither EARLY_STRUCTURAL_LOCK nor LOCAL_STRUCTURAL_LOCK found a pivot.
    if base.get('early_stop') is not None or d5 == 1 or peak < FALLBACK_PEAK_R:
        return base
    reasons = _reversal_exhaustion_reasons(base, x5, x15, s, tick, old, broken)
    if len(reasons) < 2:
        return base
    candidate, target_net_r = compute_1r_net_be_stop(a, tick, margin_r=FALLBACK_MARGIN_R)
    if (candidate is not None and candidate > 0
            and s * (candidate - stop) > tick * 0.5
            and s * (price - candidate) >= max(2 * tick, 0.10 * a5)
            and net_per_unit(a, candidate) > 0):
        return {
            **base,
            'state': 'PROTECT',
            'reason': FALLBACK_REASON,
            'next_action': 'PROTECT_AND_HOLD',
            'early_stop': candidate,
            'local_exit_policy': POLICY,
            'be_trigger_reasons': reasons,
            'be_target_net_r': target_net_r,
        }
    return base
