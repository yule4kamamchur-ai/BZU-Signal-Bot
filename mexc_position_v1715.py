"""Causal open-position review, PAPER only. Thresholds are research hypotheses.
No change to entry, initial risk, or the original hard stop/target. Missing
history is not evidence of reversal. A local impulse label is not an exit.
"""
from __future__ import annotations
import math, os, logging
from copy import deepcopy
from statistics import mean, stdev
from mexc_geometry import directional_round
from mexc_runner_v1713 import atr, net_per_unit, dollars
import mexc_local_exit_v172 as local_exit

POLICY='V1715_POSITION_INTELLIGENCE'
MODES=('ORIGINAL_RUNNER','STRUCTURE_HOLD','EARLY_PROTECTION','ADAPTIVE','EXPECTED_VALUE_HOLD')
M5=300000; M15=900000; H1=3600000; MAX_HOLD=18*H1

def enabled():return all(os.getenv(key,'false').lower() in ('true','1','yes') for key in ('BZU_V1713_RETENTION','BZU_V1715_POSITION_INTELLIGENCE'))
def mode(a):
    if not ((enabled() or a.get('v1715_policy')) and a.get('v171_runner') and a.get('sizing')):return 'ORIGINAL_RUNNER'
    if a.get('_v1715_variant'):return a['_v1715_variant']
    return local_exit.VARIANT if local_exit.setting()=='PAPER' and local_exit.eligible(a) else 'ADAPTIVE'


def finite(x):
    try:return math.isfinite(float(x)) and float(x)>0
    except (TypeError,ValueError):return False

def seed(a,now,*,at_admission=False):
    """Persist actual evidence at placement. Never reconstruct an invented entry thesis."""
    if a.get('v1715_thesis'):return a['v1715_thesis']
    e=float(a['entry']);s=int(a['side']);stop=float(a.get('initial_stop',a['stop']))
    z=a.get('v1686_zone') or {};dna=a.get('v171_entry') or {}
    origin=z.get('low' if s==1 else 'high')
    if not finite(origin) or s*(e-float(origin))<=0 or s*(float(origin)-stop)<0 or z.get('side')!=s or not isinstance(z.get('known'),int) or z['known']>int(a.get('placed_ts') or a.get('opened_ts') or now):origin=None
    h1=dna.get('h1_anchor')
    if not finite(h1) or not isinstance(dna.get('h1_known'),int) or dna['h1_known']>int(a.get('placed_ts') or a.get('opened_ts') or now):h1=a.get('structural_anchor')
    if not finite(h1) or s*(e-float(h1))<=0 or s*(float(h1)-stop)<0:h1=None
    t=dict(policy=POLICY,recorded_ts=now,provenance='AT_ADMISSION' if at_admission else 'MIGRATED_SAVED_FIELDS',route=a.get('v167_route') or a.get('setup'),asset_class=a.get('v171_asset_class') or ('OIL' if a.get('symbol')=='UKOIL_USDT' else 'METAL' if a.get('symbol')=='XPT_USDT' else 'ALT'),side=s,entry=e,initial_stop=stop,initial_target=float(a['tp']),origin_boundary=float(origin) if origin is not None else None,structural_anchor=float(h1) if h1 is not None else None,origin_zone=deepcopy(z) if origin is not None else None,entry_zone=deepcopy(dna) if dna else None,entry_regime=a.get('regime'),defended_pivot=None)
    a['v1715_thesis']=t
    a['v1715_policy']=POLICY
    a['v1715_migrated']=not at_admission
    return t

def signed_er(xs,s,n=8):
    x=xs[-n:];path=sum(abs(v.close-u.close) for u,v in zip(x,x[1:]))
    return s*(x[-1].close-x[0].close)/path if len(x)>1 and path>0 else 0.

def direction(xs,s,n=8):
    if len(xs)<n:return None
    a=atr(xs);d=s*(xs[-1].close-xs[-n].close);er=signed_er(xs,s,n)
    if a<=0:return None
    return 1 if er>=.35 and d>=.65*a else -1 if er<=-.35 and d<=-.65*a else 0

def defended(xs,s,opened,tick,step=M15):
    """A confirmed pullback pivot followed by a favorable displacement. The
    last two bars are reserved for invalidation, never used to define a pivot.
    """
    if len(xs)<10:return None
    for i in range(len(xs)-5,max(2,len(xs)-32),-1):
        b=xs[i];level=b.low if s==1 else b.high
        if b.ts<opened:continue
        if not all(s*((v.low if s==1 else v.high)-level)>0 for j,v in enumerate(xs[i-2:i+3]) if j!=2):continue
        a=atr(xs[max(0,i-15):i+1]);future=xs[i+1:i+3]
        if a<=0 or max(s*(v.close-level) for v in future)<max(.8*a,3*tick):continue
        # A defended low/high must lead to a new local favorable extreme.
        ref=max(v.high for v in xs[i-3:i]) if s==1 else min(v.low for v in xs[i-3:i])
        if max(s*(v.close-ref) for v in future)<.05*a:continue
        # Do not resurrect a pivot already invalidated before the two test bars.
        if any(s*(v.close-level)<-.15*a for v in xs[i+3:-2]):continue
        return dict(price=level,known_ts=xs[i+2].ts+step,bar_ts=b.ts,step=step)
    return None

def broken(xs,s,level,tick):
    if level is None or len(xs)<8:return False
    buf=max(2*tick,.15*atr(xs[:-2]))
    return all(s*(v.close-level)<-buf for v in xs[-2:])

def support_reaction(t,x5,x15,xh,s,ts,price,tick):
    """Observed reaction to the original or a fresh confirmed same-side zone.
    A wick alone or a zone created after the reacting bar is insufficient."""
    if len(x5)<8:return None
    from mexc_smc_v1686 import structure_map
    z0=t.get('origin_zone')
    zones=([z0] if z0 else [])+structure_map([[],x5[-100:],x15[-100:],xh[-100:],[]],ts,tick)
    b=x5[-1];a=atr(x5)
    for z in zones:
        if z.get('side')!=s or not all(finite(z.get(k)) for k in ('low','high')) or z.get('known',ts+1)>b.ts:continue
        lo,hi=float(z['low']),float(z['high']);distal=lo if s==1 else hi
        # Reject saved zones previously violated in the observable interval.
        if any(v.ts>=z['known'] and s*((v.low if s==1 else v.high)-distal)<-tick for v in x5[:-1]):continue
        if b.low<=hi+tick and b.high>=lo-tick and s*((b.low if s==1 else b.high)-distal)>=-tick and s*(b.close-(lo+hi)/2)>=0 and s*(b.close-b.open)>=.20*a and s*(price-distal)>tick:
            return {k:z.get(k) for k in ('kind','low','high','known','step')}
    return None

def analogue(a,xs,price,target,stop,tick,horizon=12):
    """Past-only, non-overlapping M5 conditional paths. Fixed one-hour mark
    if neither barrier hits; stop-first ambiguity. Descriptive, not calibrated.
    The incremental value is relative to closing now, not the original entry.
    """
    result={'n':0,'horizon_min':horizon*5,'expected_delta_usd':None,'lower_delta_usd':None,'status':'INSUFFICIENT'}
    if target is None or len(xs)<40:return result
    s=int(a['side']);at=atr(xs);up=s*(target-price);dn=s*(price-stop)
    if min(at,up,dn)<=0:return result
    live_er=signed_er(xs,s);vals=[];hits=0
    # Match signed path efficiency and compare distances in units of local ATR.
    # Outcome paths do not overlap; overlapping ATR history is not independent evidence.
    for i in range(len(xs)-horizon-1,16,-(horizon+8)):
        prefix=xs[i-15:i+1];aa=atr(prefix)
        if aa<=0 or abs(signed_er(prefix,s)-live_er)>.40:continue
        p=xs[i].close;fwd=xs[i+1:i+1+horizon];lo=p-s*dn/at*aa;hi=p+s*up/at*aa
        end=fwd[-1].close;hit=False
        for b in fwd:
            if (b.low<=lo if s==1 else b.high>=lo):end=min(b.open,lo) if s==1 else max(b.open,lo);break
            if (b.high>=hi if s==1 else b.low<=hi):end=hi;hit=True;break
        virtual=price+(end-p)*at/aa
        if virtual<=0:continue
        value=dollars(a,net_per_unit(a,virtual)-net_per_unit(a,price))
        if value is not None:vals.append(value);hits+=int(hit)
    result['n']=len(vals)
    if len(vals)>=12:
        avg=mean(vals);lower=avg-2*stdev(vals)/math.sqrt(len(vals))
        result.update(status='DESCRIPTIVE_UNVALIDATED',expected_delta_usd=round(avg,4),lower_delta_usd=round(lower,4),target_first_fraction=round(hits/len(vals),4))
    return result

def assess(a,ctx,price,stop,peak,ts,now,tick):
    t=seed(a,now);s=int(a['side']);e=float(a['entry']);d=float(a['risk']);opened=int(a.get('opened_ts') or now)
    x5=ctx.closed(M5,ts);x15=ctx.closed(M15,ts);xh=ctx.closed(H1,ts)
    cls=t['asset_class'];d5=direction(x5,s);d15=direction(x15,s);dh=direction(xh,s)
    r=a.get('v1713_runner_state') or {};cur=s*(price-e)/d
    impulse=ctx.impulse(s,ts,peak,cur)[0]
    state='HOLD';reason='STRUCTURE_INTACT';next_action='HOLD_STRUCTURE'
    new=defended(x15,s,opened,tick)
    pivot=t.get('defended_pivot')
    if new and (not pivot or new['known_ts']>pivot['known_ts'] and s*(new['price']-pivot['price'])>tick):
        # Only establish a new defended pivot while it is still valid. A newly
        # discovered historical pivot must not itself cause an immediate exit.
        if not broken(x15,s,new['price'],tick):
            pivot={**new,'registered_ts':now};t['defended_pivot']=pivot
    boundary=pivot['price'] if pivot else None
    origin=t.get('origin_boundary');anchor=t.get('structural_anchor')
    # Confirmations must be after entry and, for a newly learned pivot, after
    # its registration. No repeated polling of one candle counts as evidence.
    recent15=len(x15)>=8 and x15[-2].ts>=opened
    recent5=len(x5)>=8 and x5[-2].ts>=opened
    origin_break=bool(recent15 and broken(x15,s,origin,tick))
    anchor_break=bool(recent15 and broken(x15,s,anchor,tick))
    pivot_break=bool(recent15 and pivot and x15[-2].ts>=pivot.get('registered_ts',now) and broken(x15,s,boundary,tick))
    opposite=bool(recent5 and d5==-1 and d15==-1 and broken(x5,s,origin if origin_break else anchor if anchor_break else boundary,tick))
    # H1 is decisive context for crypto, M15 for oil and platinum. A hard
    # saved origin/anchor break still requires independent M5 confirmation.
    htf_conflict=(dh==-1 if cls=='ALT' else d15==-1)
    confirmed=bool(opposite and (anchor_break or (origin_break and (pivot_break or htf_conflict)) or (pivot_break and htf_conflict)))
    exit_boundary=anchor if anchor_break else origin if origin_break else boundary if pivot_break else None
    quote_beyond=exit_boundary is not None and s*(price-exit_boundary)<-max(tick,.10*atr(x5))
    if len(x5)<8 or len(x15)<8:
        state,reason,next_action='REVIEW','DATA_INSUFFICIENT','WAIT_DATA'
    elif not recent5 or not recent15:
        state,reason,next_action='HOLD','OBSERVATION_WINDOW','HOLD_STRUCTURE'
    elif confirmed and quote_beyond:
        state,reason,next_action='EXIT','THESIS_INVALIDATED','EXIT_CONFIRMED'
    elif origin_break or anchor_break or pivot_break or d5==-1 and d15==-1:
        state,reason,next_action='REVIEW','STRUCTURE_AT_RISK','WAIT_CONFIRMATION'
    elif d5==-1 and (d15==1 or dh==1):
        state,reason,next_action='HOLD','NORMAL_PULLBACK','HOLD_STRUCTURE'
    elif d5==-1 or impulse in ('WEAKENING','REVERSAL_RISK','EXHAUSTED'):
        state,reason,next_action='REVIEW','MOMENTUM_WEAK','WAIT_CONFIRMATION'
    elif d5==0 and d15==0:
        state,reason,next_action='HOLD','CONSOLIDATION','HOLD_STRUCTURE'
    support=None
    if state in ('HOLD','REVIEW') and recent5 and recent15 and not (origin_break or anchor_break or pivot_break) and d15!= -1 and (d5==-1 or impulse in ('WEAKENING','REVERSAL_RISK','EXHAUSTED')):
        support=support_reaction(t,x5,x15,xh,s,ts,price,tick)
        if support:state,reason,next_action='HOLD','ZONE_REACTION','HOLD_STRUCTURE'
    # Targets are not orders. No projected ATR level is called structural.
    hit=bool(r.get('initial_target_reached') or s*(e+s*peak*d-float(a['tp']))>=-tick*1e-6)
    target=float(a['tp']) if s*(float(a['tp'])-price)>tick and not hit else None
    z=ctx.targets(s,ts,e+s*peak*d,tick) if hit else None
    if target is None and z and not z.get('projected'):
        v=float(z['low'] if s==1 else z['high'])
        if s*(v-price)>tick:target=v
    remaining=dollars(a,net_per_unit(a,target)-net_per_unit(a,price)) if target is not None else None
    risk_ahead=dollars(a,net_per_unit(a,price)-net_per_unit(a,stop))
    # Compute the historical comparator once per M5 bucket or material geometry change.
    prev=a.get('v1715_decision') or {};key=[ts//M5,round(price/tick),round(stop/tick),round(target/tick) if target else None]
    ev=prev.get('analogue') if prev.get('analogue_key')==key else analogue(a,x5,price,target,stop,tick)
    progress=prev.get('last_progress_ts',now if a.get('v1715_migrated') else opened)
    progress_r=float(prev.get('last_progress_r',0))
    if peak>progress_r+.05:progress=now;progress_r=peak
    # Time is a diagnostic, never a close signal. A healthy directional
    # structure or normal pullback overrides elapsed time.
    stall_limit={'OIL':90,'METAL':120,'ALT':180}.get(cls,180)
    stalled=now-progress>=stall_limit*60000
    if stalled and state=='HOLD' and reason=='CONSOLIDATION' and d15==0 and dh!=1:
        state,reason,next_action='REVIEW','TIME_WITHOUT_PROGRESS','WAIT_CONFIRMATION'
    potential_status=('NO_CURRENT_TARGET' if target is None else 'RISK_DOMINATES_GEOMETRY' if remaining is not None and risk_ahead is not None and remaining<risk_ahead else 'TARGET_AHEAD_UNVALIDATED')
    # Early protection only on adverse, independently confirmed local change.
    # Use a real M5 pivot with ATR room, not a % of peak or a one-tick stop.
    proposal=None
    if state=='REVIEW' and recent5 and recent15 and d5==-1 and d15 in (-1,0) and peak>=.65 and net_per_unit(a,price)>0:
        p5=defended(x5,s,opened,tick,M5)
        if p5:
            candidate=directional_round(p5['price']-s*max(2*tick,.20*atr(x5)),tick,-s)
            if candidate>0 and s*(candidate-stop)>tick*.5 and s*(price-candidate)>=max(2*tick,.35*atr(x5)) and net_per_unit(a,candidate)>0:
                proposal=candidate;state,reason,next_action='PROTECT','EARLY_STRUCTURAL_LOCK','PROTECT_AND_HOLD'
    result=dict(policy=POLICY,asof_ts=now,evidence_bar_end_ts=ts,state=state,reason=reason,next_action=next_action,structure='UNKNOWN' if reason=='DATA_INSUFFICIENT' else 'BROKEN' if confirmed and quote_beyond else 'AT_RISK' if state in ('REVIEW','PROTECT') else 'INTACT',m5_direction=d5,m15_direction=d15,h1_direction=dh,origin_break=origin_break,anchor_break=anchor_break,pivot_break=pivot_break,exit_boundary=exit_boundary,confirmed_exit=bool(state=='EXIT'),remaining_target=target,remaining_net_usd=remaining,risk_ahead_usd=risk_ahead,analogue=ev,analogue_key=key,held_minutes=round((now-opened)/60000,1),last_progress_ts=progress,last_progress_r=progress_r,observed_peak_r=peak,early_stop=proposal,entry_evidence=t['provenance'],impulse=impulse,support_reaction=support,stalled=stalled,potential_status=potential_status,deadline_ts=opened+MAX_HOLD)
    if mode(a)==local_exit.VARIANT:
        result=local_exit.review(a,result,x5,x15,price,stop,peak,ts,now,tick,defended=defended,broken=broken)
    elif mode(a)=='ADAPTIVE' and local_exit.live_1r_be_enabled():
        result=local_exit.review(a,result,x5,x15,price,stop,peak,ts,now,tick,defended=defended,broken=broken,fallback_only=True)
    return result

def stale(a,now):
    prev=a.get('v1715_decision') or {}
    a['v1715_decision']={**prev,'asof_ts':now,'state':'REVIEW','reason':'DATA_INSUFFICIENT','next_action':'WAIT_DATA','confirmed_exit':False,'early_stop':None,'structure':'UNKNOWN'}

# One paired experiment per actual entry. No capital, order, admission or
# entry-model labels are created by these alternate exit policies.
COMPARE='v1715_exit_comparison'; MAX_PAIRS=12; KEEP=120

def compare_positions(book):
    return [a for pair in (book.get(COMPARE) or {}).get('active',{}).values() for a in pair['tracks'].values()]

def register(book,a,now):
    if not enabled() or not a.get('v171_runner') or a.get('phase')!='OPEN' or not a.get('sizing') or a.get('opened_ts') is None:return
    root=book.setdefault(COMPARE,{'active':{},'history':[],'seen':{},'skipped_capacity':0})
    seen=root['seen'];event=f"{a.get('symbol')}:{a.get('trade_id') or a.get('signal_id') or a['opened_ts']}:{a['opened_ts']}"
    if event in seen:return
    seen[event]=now
    if len(root['active'])>=MAX_PAIRS:root['skipped_capacity']+=1;return
    seed(a,now)
    phase='ENTRY' if not a.get('v1715_migrated') and int(a.get('processed_until_ts') or now)==a['opened_ts'] and a.get('stop')==a.get('initial_stop',a['stop']) else 'MID_TRADE'
    tracks={}
    variants=MODES+(local_exit.VARIANT,) if local_exit.setting() in ('SHADOW','PAPER') and local_exit.eligible(a) else MODES
    for variant in variants:
        c=deepcopy(a);c['_v1715_variant']=variant;tracks[variant]=c
    root['active'][event]=dict(symbol=a['symbol'],side=a['side'],asset_class=a['v1715_thesis']['asset_class'],route=a.get('v167_route'),start_ts=now,opened_ts=a['opened_ts'],start_kind=phase,entry=a['entry'],tracks=tracks,outcomes={})

def compare_advance(sc,book,data,now):
    if not enabled():return
    root=book.get(COMPARE)
    if not root:return
    from mexc_lifecycle import advance
    from mexc_opportunity import funding_accrual,cost_r
    for event,pair in list(root['active'].items()):
        if pair['symbol'] in data:
            item=data[pair['symbol']][0]
            for name,a in list(pair['tracks'].items()):
                # Research cannot interrupt the production portfolio. Work on
                # a copy and commit only a successful chronological step.
                try:
                    a=deepcopy(a)
                    res=advance(a,item,now,round_price=sc.round_price)
                    if res is None:
                        funding_accrual(a,item,now)
                        pair['tracks'][name]=a
                        continue
                except Exception:
                    logging.exception('V1715 comparison failed: %s %s',event,name)
                    root['comparison_errors']=root.get('comparison_errors',0)+1
                    continue
                try:
                    x=res['exit'];fund,status=funding_accrual(a,item,res['closed_ts'])
                    r=a['side']*(x-a['entry'])/a['risk']-cost_r(a,x,partial=False)-fund
                    qty=float(a['sizing']['position_usdt'])/a['entry']
                    if not math.isfinite(r*qty):raise ValueError('nonfinite comparator')
                    pair['outcomes'][name]=dict(reason=res['reason'],net_r=round(r,4),close_r=round(r,4),peak_r=round(float(a.get('peak_r') or 0.),4),be_trigger_reasons=list(a.get('be_trigger_reasons') or []),be_target_net_r=a.get('be_target_net_r'),net_usd=round(r*a['risk']*qty,4),exit=x,closed_ts=res['closed_ts'],quality=res['quality'],cost_status=status)
                except Exception:
                    logging.exception('V1715 comparison settlement failed: %s %s',event,name)
                    root['comparison_errors']=root.get('comparison_errors',0)+1
                    pair['outcomes'][name]={'reason':'CENSORED_SETTLEMENT_ERROR','net_usd':None}
                del pair['tracks'][name]
        if now>pair['opened_ts']+MAX_HOLD+2*H1:
            for name in list(pair['tracks']):pair['outcomes'][name]={'reason':'CENSORED_MISSING_DATA','net_usd':None};del pair['tracks'][name]
        if not pair['tracks']:
            root['history'].append({k:v for k,v in pair.items() if k!='tracks'});del root['active'][event]
    from mexc_storage_v1716 import stage
    stage(book,'v1715_exit_comparison',root['history'][:-KEEP]);root['history']=root['history'][-KEEP:]
    root['seen']={k:v for k,v in root['seen'].items() if now-v<3*86400000 or k in root['active']}

def compare_summary(book):
    root=book.get(COMPARE) or {};hist=root.get('history',[]);out={}
    variants=MODES[1:]+(local_exit.VARIANT,) if local_exit.setting() in ('SHADOW','PAPER') or any(local_exit.VARIANT in p.get('outcomes',{}) for p in hist) else MODES[1:]
    for mode_name in variants:
        def matched(kind,strict):
            vals=[]
            for p in hist:
                if p['start_kind']!=kind:continue
                a=p['outcomes'].get('ADAPTIVE' if mode_name==local_exit.VARIANT else 'ORIGINAL_RUNNER',{});b=p['outcomes'].get(mode_name,{})
                if a.get('net_usd') is None or b.get('net_usd') is None:continue
                if strict and any(x.get('quality')!='OBSERVED_M1' or x.get('cost_status')!='FUNDING_SETTLED_RATE_MARK_PROXY' for x in (a,b)):continue
                vals.append(b['net_usd']-a['net_usd'])
            return dict(n=len(vals),mean_delta_usd=round(mean(vals),4) if vals else None,sum_delta_usd=round(sum(vals),4) if vals else None)
        out[mode_name]={'baseline':'ADAPTIVE' if mode_name==local_exit.VARIANT else 'ORIGINAL_RUNNER','entry_observed_settled':matched('ENTRY',True),'entry_model_all':matched('ENTRY',False),'mid_trade_model_all':matched('MID_TRADE',False)}
    return dict(policy=POLICY,active_pairs=len(root.get('active',{})),closed_pairs=len(hist),capacity_skipped=root.get('skipped_capacity',0),comparison_errors=root.get('comparison_errors',0),variants=out,automatic_policy_switch=False)
