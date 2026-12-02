"""Independent research reconstructions of the 24 documented setup names.
Not the unavailable original v12 detector implementation. Closed bars only.
No real/PAPER admission until independent validation; no transfer of old priors.
"""
from __future__ import annotations
import math
from statistics import median
from mexc_direction import closed_prefix, contiguous, scale, signal_event_key
from mexc_geometry import directional_round
from mexc_opportunity import rates, cost_r

NAMES=tuple('SWEEP_RECLAIM CAPITULATION_RECOVERY RANGE_EDGE_REVERSAL FAILED_AUCTION_REJECTION LIQUIDITY_SWEEP_REVERSAL_SHORT BUYER_EXHAUSTION_SHORT PULLBACK_CONTINUATION FRESH_BASE_CONTINUATION ACCEPTANCE_RETEST_CONTINUATION MOMENTUM_NO_PULLBACK_CONTINUATION ACCELERATION_PULLBACK_REENTRY DIRECTION_FLIP_15M TREND_IGNITION BREAKOUT_RETEST RANGE_COMPRESSION_BREAKOUT OPENING_RANGE_BREAKOUT LIQUIDITY_LADDER FAILED_OPENING_RANGE_BREAKOUT FAILED_BREAKOUT_SHORT MSS_REVERSAL_SHORT OR_FAILURE_2_SHORT SESSION_MEAN_RECLAIM DAILY_WEEKLY_OPEN_RECLAIM TIME_OF_DAY_ADAPTIVE'.split())
ROUTES=tuple('R24_'+x for x in NAMES)
HOUR=3600000;DAY=24*HOUR


def _range(rows,start,end,step):
    r=[b for b in rows if start<=b.ts and b.ts+step<=end]
    return r if r and r[0].ts==start and r[-1].ts+step==end and contiguous(r,step,(end-start)//step) else []


def patterns(rows,step,now,session_rows,trend,hour_rows=()):
    """Evaluate distinct documented conditions; return side, entry level, invalidation.
    Sessions use observed UTC calendar windows, not invented exchange sessions.
    """
    r=closed_prefix(rows,step,now)
    if not contiguous(r,step,25):return {},'DATA_UNAVAILABLE'
    a=scale(r[:-1]);b=r[-1];p=r[-2];tick=1e-10
    if not math.isfinite(a) or a<=0:return {},'DATA_UNAVAILABLE'
    pre=r[-13:-1];hi=max(x.high for x in pre);lo=min(x.low for x in pre)
    short=r[-7:-1];sh=max(x.high for x in short);sl=min(x.low for x in short)
    body=b.close-b.open;mid=(b.high+b.low)/2;out={}
    def put(n,s,level,anchor,ok):
        if ok and min(level,anchor)>0 and s*(level-anchor)>tick:out.setdefault(n,[]).append((s,level,anchor))
    def close_ok(s):return s*(b.close-mid)>=.15*a and s*body>=.25*a
    def ext(s,x):return x.high if s==1 else x.low
    def opp(s,x):return x.low if s==1 else x.high
    def edge(s,xs):return max(x.high for x in xs) if s==1 else min(x.low for x in xs)
    def anchor(s,xs):return min(x.low for x in xs) if s==1 else max(x.high for x in xs)
    volume=median([x.volume for x in r[-25:-1]])
    # Session features: complete UTC opening hour and previous calendar day only.
    # This is a research convention for continuous crypto, not an oil/metal exchange session.
    sr=closed_prefix(session_rows,900000,now);day=b.ts//DAY*DAY
    opening=_range(sr,day,day+HOUR,900000) if b.ts>=day+HOUR else []
    asia=_range(sr,day,day+8*HOUR,900000) if b.ts>=day+8*HOUR else []
    prevday=_range(sr,day-DAY,day,900000) or _range(hour_rows,day-DAY,day,HOUR)
    week=(day+3*DAY)//(7*DAY)*(7*DAY)-3*DAY
    weekly_open=next((x.open for x in hour_rows if x.ts==week),None)
    todays=[x for x in sr if day<=x.ts and x.ts+900000<=b.ts+step]
    today_complete=bool(todays and todays[0].ts==day and contiguous(todays,900000,len(todays)))
    vwap=sum((x.high+x.low+x.close)/3*x.volume for x in todays)/sum(x.volume for x in todays) if today_complete and sum(x.volume for x in todays)>0 else None
    daily_open=todays[0].open if today_complete else None
    for s in (1,-1):
        level=edge(s,pre);reverse=edge(-s,pre);wick=s*(b.close-opp(s,b))
        swept=s*(opp(s,b)-reverse)<-.05*a and s*(b.close-reverse)>.08*a and close_ok(s)
        put('SWEEP_RECLAIM' if s==1 else 'LIQUIDITY_SWEEP_REVERSAL_SHORT',s,reverse,opp(s,b),swept)
        widths=hi-lo;move=abs(r[-2].close-r[-13].close);path=sum(abs(y.close-x.close) for x,y in zip(r[-13:-1],r[-12:]))
        put('RANGE_EDGE_REVERSAL',s,reverse,opp(s,b),widths>=2.5*a and path>0 and move/path<.42 and s*(opp(s,b)-reverse)<.25*a and s*(b.close-reverse)>.08*a and close_ok(s))
        base=r[-7:-1];base_width=max(x.high for x in base)-min(x.low for x in base);base_edge=edge(s,base)
        break_ok=.05*a<=s*(b.close-base_edge)<=.85*a and close_ok(s) and b.high-b.low<2.4*a
        put('FRESH_BASE_CONTINUATION',s,base_edge,anchor(s,base),trend==s and base_width<3.4*a and break_ok)
        put('TREND_IGNITION',s,base_edge,anchor(s,base),base_width<2.5*a and s*body>.55*a and break_ok and s*(r[-7].close-r[-13].close)<.7*a)
        put('RANGE_COMPRESSION_BREAKOUT',s,base_edge,anchor(s,base),base_width<1.7*a and break_ok and s*body>.45*a)
        mean=sum(x.close for x in r[-12:-1])/11
        put('PULLBACK_CONTINUATION',s,mean,anchor(s,r[-4:]),trend==s and s*(p.close-mean)<.20*a and s*(b.close-mean)>.10*a and close_ok(s))
        prev_level=edge(s,r[-13:-3]);accepted=s*(r[-3].close-prev_level)>.10*a and s*(p.close-prev_level)>=-.12*a
        put('ACCEPTANCE_RETEST_CONTINUATION',s,prev_level,anchor(s,r[-3:]),accepted and s*(opp(s,b)-prev_level)<.30*a and s*(b.close-prev_level)>.10*a and close_ok(s))
        leg=s*(p.close-r[-6].open);noback=all(s*(y.close-x.close)>=-.15*a for x,y in zip(r[-6:-1],r[-5:]))
        put('MOMENTUM_NO_PULLBACK_CONTINUATION',s,b.open,anchor(s,r[-3:]),trend==s and leg>=1.8*a and noback and .45*a<s*body<1.45*a and s*(b.close-level)>.08*a and s*(b.close-level)<.9*a)
        leg1=s*(r[-8].close-r[-12].open);leg2=s*(r[-3].close-r[-7].open);depth=s*(r[-3].close-p.close)
        put('ACCELERATION_PULLBACK_REENTRY',s,p.close,anchor(s,r[-3:]),trend==s and leg1>a and leg2>leg1 and .25*a<depth<1.2*a and s*(b.close-p.close)>.3*a and close_ok(s))
        earlier=s*(r[-7].close-r[-13].close);flip_level=edge(s,r[-6:-1]);flip=earlier<-.9*a and s*(b.close-flip_level)>.08*a and close_ok(s)
        put('DIRECTION_FLIP_15M',s,flip_level,anchor(s,r[-6:]),flip)
        if s==-1:put('MSS_REVERSAL_SHORT',s,flip_level,anchor(s,r[-6:]),flip and earlier<-1.4*a and s*body>.5*a)
        touches=sum(abs(ext(s,x)-base_edge)<=.16*a for x in base)
        put('LIQUIDITY_LADDER',s,base_edge,anchor(s,r[-5:]),touches>=3 and break_ok and s*(b.close-base_edge)>.1*a)
        if prevday:
            dl=edge(s,prevday)
            put('BREAKOUT_RETEST',s,dl,anchor(s,r[-4:]),s*(p.close-dl)>.12*a and s*(opp(s,b)-dl)<.25*a and s*(b.close-dl)>.1*a and close_ok(s))
        if opening:
            ol=edge(s,opening);olrev=edge(-s,opening)
            put('OPENING_RANGE_BREAKOUT',s,ol,anchor(s,r[-4:]),max(x.high for x in opening)-min(x.low for x in opening)>=1.2*a and s*(p.close-ol)<=0 and s*(b.close-ol)>.10*a and close_ok(s))
            put('FAILED_OPENING_RANGE_BREAKOUT',s,olrev,opp(s,b),s*(opp(s,b)-olrev)<-.10*a and s*(b.close-olrev)>.08*a and s*(p.close-olrev)>=0 and close_ok(s))
            if s==-1:
                failed=sum(x.high>olrev+.10*a and x.close<olrev for x in r[-9:])
                put('OR_FAILURE_2_SHORT',s,olrev,max(x.high for x in r[-9:]),failed>=2 and b.high>olrev and b.close<olrev-.08*a and close_ok(s))
        if asia:
            al=edge(-s,asia)
            put('TIME_OF_DAY_ADAPTIVE',s,al,opp(s,b),day+8*HOUR<=b.ts<day+16*HOUR and s*(opp(s,b)-al)<.15*a and s*(b.close-al)>.1*a and close_ok(s))
        for lv in ([edge(-s,prevday)] if prevday else [])+([vwap] if vwap else []):
            put('FAILED_AUCTION_REJECTION',s,lv,opp(s,b),s*(opp(s,b)-lv)<-.12*a and s*(b.close-lv)>.10*a and wick>.65*a and close_ok(s))
        if vwap:put('SESSION_MEAN_RECLAIM',s,vwap,anchor(s,r[-5:]),s*(p.close-vwap)<-.25*a and s*(b.close-vwap)>.10*a and close_ok(s))
        for op in (daily_open,weekly_open):
            if op:put('DAILY_WEEKLY_OPEN_RECLAIM',s,op,anchor(s,r[-5:]),s*(p.close-op)<-.20*a and s*(b.close-op)>.10*a and close_ok(s))
        if s==-1:put('FAILED_BREAKOUT_SHORT',s,hi,b.high,b.high>hi+.12*a and b.close<hi-.10*a and b.high-max(b.open,b.close)>.4*a and close_ok(s))
    if volume>0:
        shocks=[x for x in r[-7:-1] if x.volume>=1.8*volume and x.high-x.low>=1.6*a and x.close<x.open]
        if len(shocks)>=2:
            low=min(x.low for x in shocks);put('CAPITULATION_RECOVERY',1,low+.15*a,low,b.close>low+.6*a and body>.45*a and close_ok(1))
    asc=r[-6].close-r[-13].close;recent=r[-4:-1];bodies=[abs(x.close-x.open) for x in recent];upper=[x.high-max(x.open,x.close) for x in recent]
    put('BUYER_EXHAUSTION_SHORT',-1,min(x.low for x in recent),max(x.high for x in r[-5:]),asc>1.4*a and median(bodies)<.40*a and median(upper)>.25*a and b.close<min(x.low for x in recent)-.08*a and close_ok(-1))
    unavailable=set()
    if not opening:unavailable.update(('OPENING_RANGE_BREAKOUT','FAILED_OPENING_RANGE_BREAKOUT','OR_FAILURE_2_SHORT'))
    if not asia:unavailable.add('TIME_OF_DAY_ADAPTIVE')
    if not prevday:unavailable.add('BREAKOUT_RETEST')
    if not vwap:unavailable.add('SESSION_MEAN_RECLAIM')
    if not daily_open and not weekly_open:unavailable.add('DAILY_WEEKLY_OPEN_RECLAIM')
    if not prevday and not vwap:unavailable.add('FAILED_AUCTION_REJECTION')
    return out,unavailable


def select(sc,base,series,spec,now,consumed):
    m1,m5,m15,h1,h4=series;tick=float(base['tick']);out=[];diag={r:'NO_PATTERN' for r in ROUTES}
    # UTC session hypotheses limited to continuous crypto assets.
    session=m15 if base.get('cluster')=='CRYPTO' else []
    trend=1 if len(h1)>8 and h1[-1].close>h1[-9].close else -1 if len(h1)>8 and h1[-1].close<h1[-9].close else 0
    if not contiguous(m1,60000,3) or not 0<=now-m1[-1].ts-60000<60000:return [],dict.fromkeys(ROUTES,'DATA_UNAVAILABLE')
    a5=scale(m5);a1=scale(m1)
    if not a5 or not a1:return [],dict.fromkeys(ROUTES,'DATA_UNAVAILABLE')
    for tf,step,rows in (('M15',900000,m15),('H1',HOUR,h1),('H4',4*HOUR,h4)):
        if not rows or not 0<=now-(rows[-1].ts+step)<600000:continue
        hits,missing=patterns(rows,step,now,session,trend,h1 if session else [])
        if missing=='DATA_UNAVAILABLE':
            for route in ROUTES:
                if diag[route]=='NO_PATTERN':diag[route]='DATA_UNAVAILABLE'
            continue
        if isinstance(missing,set):
            for n in missing:
                if diag['R24_'+n]=='NO_PATTERN':diag['R24_'+n]='DATA_UNAVAILABLE'
        for name,choices in hits.items():
            route='R24_'+name
            for s,level,anchor in choices:
                if any(c['setup']==route for c in out):break
                known=rows[-1].ts+step;event=signal_event_key(base['symbol'],s,known);q=float(base['ask' if s==1 else 'bid']);e=directional_round(level,tick,-s)
                later=[x for x in m1 if x.ts>=known]
                if event in consumed or [x.ts for x in later]!=list(range(known,now-now%60000,60000)):continue
                if not max(2*tick,.08*a5)<=s*(q-e)<=1.1*a5 or s*(e-anchor)<=0 or any(s*((x.low if s==1 else x.high)-anchor)<=0 for x in later) or s*(m1[-1].close-m1[-1].open)<-.8*a1:continue
                dist=max(float(spec['min_stop_pct'])*e,1.35*a5,s*(e-anchor)+max(2*tick,.25*a5));stop=directional_round(e-s*dist,tick,-s);d=s*(e-stop)
                if stop<=0 or d/e>float(spec['max_stop_pct']) or base['ask']-base['bid']>.20*d:continue
                tp=directional_round(e+s*2.5*d,tick,-s)
                if tp<=0:continue
                fees=rates(base['symbol'],'LIMIT');rr=s*(tp-e)/d
                c={**base,**fees,'side':s,'entry':e,'stop':stop,'risk':d,'tp':tp,'tick':tick,'order_type':'LIMIT','fee_rate':(fees['entry_fee_rate']+fees['exit_fee_rate'])/2,'slippage_rate':(fees['entry_slip_rate']+fees['exit_slip_rate'])/2,'spread_cost_rate':.0004+(base['ask']-base['bid'])/(2*e),'status':'READY','setup':route,'setup_ua':name,'family':'BREAKOUT_RETEST','regime':'TREND' if trend==s else 'TRANSITION','signal_id':f"{base['symbol']}:{s}:{route}:{tf}:{known}",'signal_event_key':event,'signal_known_ts':known,'trigger_tf':'M5','setup_timeframe':tf,'trigger_ts':rows[-1].ts,'rr':rr,'net_rr_estimate':rr,'net_rr':rr,'score':80,'valid':True,'rejection_codes':[],'structural_stop':anchor,'reference':q,'retest_level':e,'alpha_limit_strict':True,'limit_ttl_min':6,'maker_pullback':True,'trail_atr_m5':a5,'v1684_reconstructed':True,'risk_multiplier':1.}
                c['net_rr']=c['net_rr_estimate']=rr-cost_r(c,tp,partial=False);out.append(c);diag[route]='DETECTED_RESEARCH';break
    return out,diag
