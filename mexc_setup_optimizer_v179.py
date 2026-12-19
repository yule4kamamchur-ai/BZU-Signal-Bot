"""Route-specific prospective PAPER challenger. No primary account changes.

A/B are the v178 controls. C uses the route-specific post-signal M1 event
below, then places the *same* resting entry, quantity, stop and target.
Thresholds are hypotheses, not fitted trading rules. Recommendation is a
frozen, prospective shadow decision; it never changes primary selection.
"""
from __future__ import annotations
from copy import deepcopy
from math import isfinite, sqrt
from statistics import mean, stdev
import os

VERSION='V179_ROUTE_CHALLENGER_1'
STEP=60000
DAY=86400000
MIN_TRAIN=30
MIN_VALID=20
MIN_TRAIN_DAYS=5
MIN_VALID_DAYS=4
MIN_FILLS=12
MIN_WR=.60
MIN_PF=1.15
HURDLE=.03

# mode, level within origin zone, body/ATR or wick/ATR, close distance/ATR,
# number of consecutive post-event confirmations. Each is frozen per arm.
# A route lacking a source zone uses its detector's original level.
PLANS={
    'ST_M15_CONTROL':                 ('RETEST', 'PROX', .20, .12, 2),
    'RETEST_12':                      ('REJECTION','PROX', .22, .10, 1),
    'MEMORY_RETEST':                  ('RETEST','PROX', .15, .08, 2),
    'LIQUIDITY_SWEEP':                ('SWEEP','PROX', .22, .08, 1),
    'ST_M1_SHORT_PULLBACK':           ('REJECTION','PROX', .25, .08, 1),
    'ST_M5_STRUCTURE':                ('HOLD','PROX', .20, .12, 2),
    'EARLY_TREND_M1':                 ('IMPULSE','PROX', .45, .10, 1),
    'ST_LIMIT_RETEST':                ('RETEST','PROX', .18, .08, 1),
    'SMC_ORDER_BLOCK':                ('REJECTION','MID', .25, .12, 1),
    'SMC_FVG':                        ('RETEST','MID', .15, .10, 1),
    'SMC_ACCUMULATION':               ('HOLD','PROX', .22, .12, 2),
    'SMC_SWEEP_MSS':                  ('SWEEP','PROX', .30, .12, 1),
    'LOCAL_M5_BOS':                   ('HOLD','PROX', .25, .15, 2),
    'LOCAL_M1_IGNITION':              ('IMPULSE','PROX', .50, .12, 1),
    'LOCAL_M5_CONTINUATION':          ('RETEST','PROX', .20, .10, 1),
    'R24_PULLBACK_CONTINUATION':      ('REJECTION','PROX', .18, .10, 1),
    'R24_FRESH_BASE_CONTINUATION':    ('HOLD','PROX', .18, .10, 2),
    'R24_MOMENTUM_NO_PULLBACK_CONTINUATION':('IMPULSE','PROX', .40, .15, 1),
    'R24_TREND_IGNITION':             ('IMPULSE','PROX', .35, .12, 2),
}

def enabled():
    return os.getenv('BZU_V179_SETUP_OPTIMIZER','true').lower() in ('1','true','yes')

def _number(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x)

def m1_scale(rows,now):
    # Only a contiguous, fresh tail of completed M1 bars, before placement.
    bars={}
    for row in rows or ():
        try:
            t=int(row['t'])*1000
            o,h,l,c=(float(row[k]) for k in ('o','h','l','c'))
        except (KeyError,ValueError,TypeError,OverflowError):continue
        if t+STEP<=now and all(isfinite(v) for v in (o,h,l,c)) and 0<l<=min(o,c)<=max(o,c)<=h:
            bars[t]=(h,l,c)
    end=now//STEP*STEP
    tail=[bars.get(t) for t in range(end-15*STEP,end,STEP)]
    if any(b is None for b in tail):return None
    a=mean(max(h-l,abs(h-prev[2]),abs(l-prev[2])) for prev,(h,l,_) in zip(tail,tail[1:]))
    return a if a>0 else None

def plan(c,now):
    raw=PLANS.get(c.get('v167_route'))
    o=c.get('v178_origin') or {};s=c.get('side');tick=c.get('tick')
    if raw is None or s not in (-1,1) or not _number(tick) or tick<=0:return None
    mode,where,body,close,hold=raw
    level=o.get('level');z=o.get('zone') or {}
    if where=='MID' and _number(z.get('low')) and _number(z.get('high')) and 0<z['low']<=z['high']:
        level=(z['low']+z['high'])/2
    risk=c.get('risk')
    if not all(_number(v) and v>0 for v in (level,risk)):return None
    atr=m1_scale(c.get('candles_1m'),now)
    # Deterministic fallback is explicitly labelled, separate from measured ATR.
    scale=max(tick,atr if atr is not None else .10*risk)
    return dict(version=VERSION,mode=mode,level=level,level_kind=where,scale=scale,scale_source='M1_ATR14' if atr is not None else 'RISK_PROXY',body_atr=body,close_atr=close,hold_bars=hold,tf=o.get('tf') or 'UNKNOWN')

def make_arm(a,p,now):
    x=deepcopy(a)
    x.update(phase='WAIT_ROUTE',opened_ts=None,processed_until_ts=now,placed_ts=now,
             order_type='LIMIT',alpha_limit_strict=True,quality='OBSERVED_M1',
             v179_plan=deepcopy(p),v179_wait_cursor=(now+STEP-1)//STEP*STEP,
             v179_hold=0)
    return x

def _done(a,status,ts,reason,net=None):
    a.update(status=status,end_ts=ts,reason=reason,net_r=net)

def advance_wait(a,item,now):
    """Completed M1s strictly after registration. Confirmation cannot fill C.
    Keep the A expiry, no chasing, no geometry or size change.
    """
    p=a['v179_plan'];s=a['side'];tick=a['tick'];level=p['level'];atr=p['scale']
    last=a['v179_wait_cursor'];deadline=a['expires_ts'];bound=min(now,deadline)
    bars={}
    for c in item.get('candles_1m',[]) or []:
        try:bars[int(c['t'])*1000]=c
        except (KeyError,ValueError,TypeError,OverflowError):continue
    while last+STEP<=bound:
        c=bars.get(last)
        if c is None:
            if now-last>2*STEP:_done(a,'censored',now,'ROUTE_DATA_GAP')
            return
        try:o,h,l,cl=(float(c[k]) for k in ('o','h','l','c'))
        except (KeyError,ValueError,TypeError,OverflowError):
            _done(a,'censored',now,'ROUTE_INVALID_BAR');return
        if not all(isfinite(v) for v in (o,h,l,cl)) or not 0<l<=min(o,cl)<=max(o,cl)<=h:
            _done(a,'censored',now,'ROUTE_INVALID_BAR');return
        last+=STEP;a['v179_wait_cursor']=last;a['processed_until_ts']=last
        extreme=l if s==1 else h;favorable=h if s==1 else l
        if s*(extreme-a['initial_stop'])<=0 or s*(favorable-a['tp'])>=0:
            _done(a,'expired',last,'ROUTE_THESIS_TRAVERSED',0.);return
        close=s*(cl-level);body=s*(cl-o);wick=(min(o,cl)-l) if s==1 else (h-max(o,cl))
        touch=s*(extreme-level)<=tick*.5
        strong_close=close>=max(tick,p['close_atr']*atr)-1e-12
        if close<0:
            a['v179_hold']=0;a.pop('v179_trigger_ts',None);a.pop('v179_confirmed_ts',None)
        if p['mode']=='RETEST':
            event=touch and strong_close and body>=p['body_atr']*atr
        elif p['mode']=='REJECTION':
            event=touch and strong_close and wick>=p['body_atr']*atr and body>=0
        elif p['mode']=='SWEEP':
            event=s*(level-extreme)>=max(tick,p['body_atr']*atr) and strong_close and body>=0
        elif p['mode']=='HOLD':
            event=strong_close and body>=p['body_atr']*atr
        else: # IMPULSE: continuation need not revisit the detector zone.
            event=strong_close and body>=p['body_atr']*atr and s*(cl-(h+l)/2)>=.15*atr
        if a.get('v179_trigger_ts') is not None:
            if strong_close:a['v179_hold']+=1
            else:
                a['v179_hold']=0;a.pop('v179_trigger_ts',None);a.pop('v179_confirmed_ts',None)
        if event and a.get('v179_trigger_ts') is None:
            a['v179_trigger_ts']=last;a['v179_hold']=1
        if a['v179_hold']>=p['hold_bars'] and strong_close:
            a['v179_confirmed_ts']=last
    if now>=deadline:
        _done(a,'expired',deadline,'NO_ROUTE_ORDER',0.);return
    confirm=a.get('v179_confirmed_ts')
    if confirm is None:return
    ts=item.get('quote_ts');bid=item.get('bid');ask=item.get('ask')
    if not (item.get('quote_valid') and isinstance(ts,int) and confirm<=ts<=now and now-ts<=STEP and ts-confirm<=2*STEP and _number(bid) and _number(ask) and 0<bid<=ask):return
    q=bid if s==1 else ask
    # A resting order is submitted prospectively. Never fill from the
    # confirming minute, and never substitute a worse market price.
    if s*(q-a['entry'])<tick*.5 or ask-bid>.20*a['risk'] or s*(q-level)<0:return
    a.update(phase='PENDING_LIMIT',placed_ts=now,processed_until_ts=now,stop_effective_ts=now)

def valid(p):
    """Complete A/B/C results on the *same* episode. Invalid costs/gaps excluded."""
    arms=p.get('arms') or {}
    return all(arms.get(k,{}).get('status') in ('closed','expired') and _number(arms[k].get('net_r')) for k in 'ABC')

def _key(p,depth):
    ctx=p.get('context') or {};opt=p.get('v179_plan') or {}
    # Never transfer across direction, original order type, detector TF,
    # selected vs independent opportunities, or plan version/ATR provenance.
    base=(p.get('route'),p.get('side'),p.get('original_order_type'),p.get('source'),
          opt.get('version'),opt.get('tf'),opt.get('scale_source'))
    if depth==2:return base+(ctx.get('htf_state'),ctx.get('relative'),p.get('symbol'))
    if depth==1:return base+(ctx.get('htf_state'),ctx.get('relative'))
    return base

def _rows(rows,p,depth,now):
    matches={}
    for r in rows:
        identity=r.get('identity')
        if not identity or not valid(r) or not isinstance(r.get('end_ts'),int) or not isinstance(r.get('placed_ts'),int) or not r['placed_ts']<=r['end_ts']<now or now-r['end_ts']>90*DAY:continue
        if _key(r,depth)!=_key(p,depth):continue
        # one matched opportunity, never multiple TP variants
        if identity not in matches:matches[identity]=r
    return sorted(matches.values(),key=lambda r:(r['placed_ts'],r['identity']))

def metrics(rows,arm):
    legs=[p['arms'][arm] for p in rows]
    filled=[a['net_r'] for a in legs if a['status']=='closed']
    values=[a['net_r'] for a in legs]
    wins=sum(v>0 for v in filled);loss=-sum(v for v in values if v<0);gain=sum(v for v in values if v>0)
    dollar=[x*p['risk_usd'] for x,p in zip(values,rows)] if rows and all(_number(p.get('risk_usd')) and p['risk_usd']>0 for p in rows) else None
    dollar_loss=-sum(v for v in dollar if v<0) if dollar is not None else 0
    dollar_gain=sum(v for v in dollar if v>0) if dollar is not None else 0
    n=len(filled);wr=wins/n if n else None
    # Wilson lower bound is descriptive; not evidence of a guaranteed WR.
    low=None
    if n:
        z=1.96;den=1+z*z/n
        low=(wr+z*z/(2*n)-z*sqrt(wr*(1-wr)/n+z*z/(4*n*n)))/den
    return dict(opportunities=len(values),fills=n,wins=wins,wr_pct=wr*100 if wr is not None else None,
                wr_wilson_lower_pct=low*100 if low is not None else None,net_r=sum(values),
                mean_r=sum(values)/len(values) if values else None,pf=gain/loss if loss else None,
                net_usd=sum(dollar) if dollar is not None else None,
                mean_usd=mean(dollar) if dollar is not None else None,pf_usd=dollar_gain/dollar_loss if dollar_loss else None)

def _split(rows):
    # Holdout on whole placement days, with no training label closing at or
    # after the first holdout placement. No random split or future leakage.
    days=sorted({p['placed_ts']//DAY for p in rows})
    if len(days)<MIN_TRAIN_DAYS+MIN_VALID_DAYS:return [],[]
    cut=days[-max(MIN_VALID_DAYS,len(days)//3)]*DAY
    return [p for p in rows if p['placed_ts']<cut and p['end_ts']<cut],[p for p in rows if p['placed_ts']>=cut]

def _gain(rows,arm):
    delta=[p['arms'][arm]['net_r']-p['arms']['A']['net_r'] for p in rows]
    groups={}
    for p,d in zip(rows,delta):groups.setdefault(p['placed_ts']//DAY,[]).append(d)
    daily=[mean(v) for v in groups.values()]
    # Conservative approximate clustered bound; not a formal market guarantee.
    lower=mean(daily)-1.96*stdev(daily)/sqrt(len(daily)) if len(daily)>1 else None
    return dict(shrunk_delta_r=sum(delta)/(20+len(delta)),cluster_lower_r=lower,days=len(daily))

def _passes(rows,arm,minimum,min_days):
    a=metrics(rows,'A');m=metrics(rows,arm);gain=_gain(rows,arm)
    # Opportunity-R prices the cost of missed trades. The fill requirement
    # prevents a handful of cherry-picked wins masquerading as 60% WR.
    enough=len(rows)>=minimum and gain['days']>=min_days and m['fills']>=MIN_FILLS and m['fills']>=.5*a['fills']
    dollars_ok=m['mean_usd'] is not None and m['mean_usd']>0 and (m['pf_usd'] is None or m['pf_usd']>=MIN_PF)
    passed=bool(enough and dollars_ok and m['wr_pct']>=100*MIN_WR and m['mean_r']>0 and
                ((m['pf'] is not None and m['pf']>=MIN_PF) or (m['pf'] is None and m['wins']==m['fills'])) and
                gain['shrunk_delta_r']>HURDLE and gain['cluster_lower_r'] is not None and gain['cluster_lower_r']>0)
    return passed,dict(metrics=m,baseline=a,**gain)

def recommend(rows,p,now):
    """Freeze a research-only recommendation from a chronological holdout.
    Route/side/order/source/TF always exact. Fall back only in context depth
    for insufficient data; never search looser contexts for a positive result.
    """
    best=None
    for depth in (2,1,0):
        matched=_rows(rows,p,depth,now);train,holdout=_split(matched)
        best=dict(choice='A',state='COLLECTING',depth=depth,n=len(matched),train_n=len(train),holdout_n=len(holdout))
        if len(train)>=MIN_TRAIN and len(holdout)>=MIN_VALID and len({x['placed_ts']//DAY for x in train})>=MIN_TRAIN_DAYS and len({x['placed_ts']//DAY for x in holdout})>=MIN_VALID_DAYS:break
    else:return best
    scores={}
    # Select the winning challenger on training only; holdout gets one test.
    for arm in ('B','C'):
        passed,diag=_passes(train,arm,MIN_TRAIN,MIN_TRAIN_DAYS)
        scores[arm]=dict(passed=passed,**diag)
    finalists=[k for k,v in scores.items() if v['passed']]
    best.update(state='NO_TRAIN_EDGE',train=scores)
    if not finalists:return best
    picked=max(finalists,key=lambda k:(scores[k]['shrunk_delta_r'],k=='B'))
    passed,diag=_passes(holdout,picked,MIN_VALID,MIN_VALID_DAYS)
    best.update(candidate=picked,holdout=diag,state='RESEARCH_READY' if passed else 'HOLDOUT_FAILED',choice=picked if passed else 'A')
    return best

def summary(book,routes,now):
    b=book.get('v178_pairs',{});allrows=b.get('results',[]);active=list(b.get('active',{}).values());out={}
    for name in routes:
        rows=[p for p in allrows if p.get('route')==name and 'C' in p.get('arms',{})]
        good=[p for p in rows if valid(p) and isinstance(p.get('end_ts'),int) and 0<=p['end_ts']<=now]
        running=[p for p in active if p.get('route')==name and 'C' in p.get('arms',{})]
        chosen=[{'risk_usd':p.get('risk_usd'),'arms':{'chosen':p['arms'][(p.get('v179_recommendation') or {}).get('choice','A')]}} for p in good]
        latest={}
        # Expose the latest frozen recommendation per exact base context
        # rather than folding unrelated sides and execution types together.
        for p in sorted(good+running,key=lambda r:r['placed_ts']):
            key='|'.join(map(str,_key(p,1)))
            if p.get('v179_recommendation'):latest[key]=p['v179_recommendation']
        out[name]=dict(plan=dict(zip(('mode','level_kind','body_atr','close_atr','hold_bars'),PLANS.get(name,()))),
                       active=len(running),complete=len(good),censored=sum(not valid(p) for p in rows),
                       A=metrics(good,'A'),B=metrics(good,'B'),C=metrics(good,'C'),
                       walk_forward=metrics(chosen,'chosen'),frozen_contexts=dict(list(latest.items())[-12:]))
    return dict(version=VERSION,enabled=enabled(),research_only=True,automatic_primary_selection=False,
                minimum_train=MIN_TRAIN,minimum_holdout=MIN_VALID,minimum_train_days=MIN_TRAIN_DAYS,
                minimum_holdout_days=MIN_VALID_DAYS,routes=out)
