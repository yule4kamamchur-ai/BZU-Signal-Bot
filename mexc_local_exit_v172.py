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
KEY = 'v172_local_exit'
PROFILE = 'V168_PROFIT_5_7'
M5 = 300000
M15 = 900000


def setting():
    value = os.getenv('BZU_V172_LOCAL_EXIT_MODE', 'OFF').upper()
    return value if value in ('OFF', 'SHADOW', 'PAPER') else 'OFF'


def eligible(a):
    return (a.get('alpha_profile') == PROFILE and a.get('v171_asset_class') == 'ALT'
            and a.get('v171_runner') and a.get('sizing'))


def review(a, base, x5, x15, price, stop, peak, ts, now, tick, *, defended, broken):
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
    if (base.get('state') not in ('REVIEW','PROTECT') or not weak_local or d15 not in (-1,0)
            or peak<=0 or net_per_unit(a,price)<=0):return base
    if base.get('origin_break') or base.get('anchor_break') or base.get('pivot_break'):return base
    levels=[]
    for p in (p5,thesis.get('defended_pivot')):
        if not p or p.get('known_ts',ts+1)>ts or p.get('bar_ts',0)<opened:continue
        level=p['price']
        if broken(x5,s,level,tick) or broken(x15,s,level,tick):continue
        candidate=directional_round(level-s*max(2*tick,.20*a5),tick,-s)
        if (candidate>0 and s*(candidate-stop)>tick*.5 and s*(price-candidate)>=max(2*tick,.35*a5)
                and net_per_unit(a,candidate)>0):levels.append(candidate)
    if not levels:return base
    proposal=max(levels) if s==1 else min(levels)
    if base.get('early_stop') is not None and s*(proposal-base['early_stop'])<=0:return base
    return {**base,'state':'PROTECT','reason':'LOCAL_STRUCTURAL_LOCK','next_action':'PROTECT_AND_HOLD',
            'early_stop':proposal,'local_exit_policy':POLICY}
