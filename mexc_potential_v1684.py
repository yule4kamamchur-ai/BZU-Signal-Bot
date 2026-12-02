"""Causal multi-horizon price potential. Research estimates, not a fitted edge.
Targets are observed price zones; historical analogues do not grant admission.
"""
from __future__ import annotations
import math
from statistics import median
from mexc_direction import closed_prefix, contiguous, scale
from mexc_geometry import directional_round
from mexc_opportunity import rates, cost_r

STEPS=(60000,300000,900000,3600000,14400000)
HORIZONS=(15,60,240,1080)

def complete(rows,step,now):
    return [b for b in closed_prefix(rows or [],step,now) if all(math.isfinite(x) for x in (b.open,b.high,b.low,b.close)) and 0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high]

def zones(c,series,now,smc_zones=()):
    """Confirmed multi-scale pivots. Use nearest edge, merge redundant levels.
    Prior penetrations weaken a level; the confirmed pivot remains a possible barrier.
    Reject targets passed after the current signal, not all earlier crossings.
    """
    e,s,tick,d=float(c['entry']),int(c['side']),float(c['tick']),float(c['risk'])
    levels=[]
    for step,bars in zip(STEPS[1:],series[1:]):
        r=complete(bars,step,now)[-145:];a=scale(r)
        depth=2 if step==300000 else 1
        for i in range(depth,len(r)-depth):
            b=r[i];around=r[i-depth:i+depth+1]
            if not contiguous(around,step,2*depth+1):continue
            p=b.high if s==1 else b.low
            if s*(p-e)<=tick:continue
            if not all(s*(p-(x.high if s==1 else x.low))>=tick*.5 for j,x in enumerate(around) if j!=depth):continue
            if step==300000 and a and s*(p-(b.low if s==1 else b.high))<.25*a:continue
            # Historical crossings do not erase a price level after price returns behind it.
            crossed=any(s*((x.high if s==1 else x.low)-p)>tick for x in r[i+depth+1:])
            levels.append((s*(p-e),step,not crossed))
    for zone in smc_zones:
        # Target the proximal edge of an opposing live supply/demand zone.
        if zone["side"]!=-s:continue
        p=zone["low"] if s==1 else zone["high"]
        if s*(p-e)>tick:levels.append((s*(p-e),zone["step"],not zone["touches"]))
    tol=max(2*tick,.12*d);out=[]
    for distance,step,untouched in sorted(levels):
        if out and distance-out[-1]['distance']<=tol:
            out[-1]['strength']=max(out[-1]['strength'],step);out[-1]['touches']+=1;out[-1]['untouched']=out[-1]['untouched'] or untouched
        else:out.append(dict(distance=distance,strength=step,touches=1,untouched=untouched))
    return out


def levels(c,series,now,smc_zones=()):
    """Preserve the detector target; add real structural targets without an R cap.
    One closest zone per R band is selected by caller to bound shadow memory.
    """
    s,e,tick,d=int(c['side']),float(c['entry']),float(c['tick']),float(c['risk'])
    z=zones(c,series,now,smc_zones);tol=max(2*tick,.12*d)
    def info(tp):
        dist=s*(tp-e);between=[x for x in z if x['distance']+tol<dist]
        return dict(barriers=len(between),barrier_levels=[e+s*x['distance'] for x in between],barrier_strength=sum((1 if x['strength']<=900000 else 2 if x['strength']<=3600000 else 3)*(1 if x['untouched'] else .5) for x in between))
    # A passive entry must not target a level already beyond its live quote.
    known=int(c.get('signal_known_ts') or 0);quote=float(c.get('ask' if s==1 else 'bid') or e)
    after=[b for b in complete(series[0],60000,now) if known and b.ts>=known]
    def reachable(tp):
        return c.get('order_type')!='LIMIT' or (s*(tp-quote)>tick*.5 and not any(s*((b.high if s==1 else b.low)-tp)>=0 for b in after))
    out=[{**c,**{'v1684_'+k:v for k,v in info(float(c['tp'])).items()}}] if c.get('target_kind')!='SMC_PLACEHOLDER' and reachable(float(c['tp'])) else []
    for x in z:
        tp=directional_round(e+s*x['distance'],tick,-s)
        if tp<=0 or s*(tp-e)<1.8*d-1e-9 or (c.get('target_kind')!='SMC_PLACEHOLDER' and abs(tp-c['tp'])<tick*.5) or not reachable(tp):continue
        kind=next((q['kind'] for q in smc_zones if q['side']==-s and abs((q['low'] if s==1 else q['high'])-tp)<=tick),None)
        out.append({**c,'tp':tp,'target_kind':'V1684_CONFIRMED_ZONE',**({'v1686_target_zone':kind} if kind else {}),**{'v1684_'+k:v for k,v in info(tp).items()}})
    # Measured move from a real, closed pre-break range. Projection, not an
    # observed resistance level. Never increase the projection to meet $7.
    trig=c.get('v1688_trigger')
    if trig and c.get('v167_route') in ('LOCAL_M5_BOS','LOCAL_M5_CONTINUATION','LOCAL_M1_IGNITION'):
        step=60000 if trig.get('tf')=='M1' else 300000
        prior=complete(series[0 if step==60000 else 1],step,int(trig['known']))
        if prior and prior[-1].ts+step==trig['known']:
            b=prior[-1];a=float(trig['atr'])
            for n in (4,8,12,24):
                pre=prior[-n-1:-1]
                if len(pre)!=n or not contiguous(pre+[b],step,n+1):continue
                hi=max(v.high for v in pre);lo=min(v.low for v in pre);width=hi-lo;edge=hi if s==1 else lo
                if not (.8*a<=width<=6*a and s*(b.close-edge)>=.08*a):continue
                tp=directional_round(edge+s*width,tick,-s)
                if tp<=0 or s*(tp-e)<1.8*d-1e-9 or s*(tp-quote)<=tick or not reachable(tp):continue
                if any(abs(tp-v['tp'])<tick*.5 for v in out):continue
                out.append({**c,'tp':tp,'target_kind':'V1688_MEASURED_MOVE','v1688_projection':{'range_low':lo,'range_high':hi,'bars':n,'step':step,'break_level':edge},**{'v1684_'+k:v for k,v in info(tp).items()}})
    return out


def efficiency(rows,n=8):
    """Kaufman-style close efficiency, no directional signal by itself."""
    tail=rows[-(n+1):]
    if len(tail)<n+1:return None
    path=sum(abs(b.close-a.close) for a,b in zip(tail,tail[1:]))
    return abs(tail[-1].close-tail[0].close)/path if path else 0.


def features(c,series,now):
    rows=complete(series[1],300000,now)
    if not contiguous(rows,300000,15):return None
    a=scale(rows)
    if a<=0:return None
    return dict(version='ATR_ER_V1685',stop_atr=float(c['risk'])/a,target_atr=int(c['side'])*(float(c['tp'])-float(c['entry']))/a,
                er=efficiency(rows),barriers=min(2,int(c.get('v168_barrier_count',c.get('v1684_barriers',0)))))


def compatible_features(a,b):
    if not isinstance(a,dict) or not isinstance(b,dict):return False
    try:
        return (a['version']==b['version']=='ATR_ER_V1685' and a['barriers']==b['barriers'] and abs(a['er']-b['er'])<=.25 and
                all(.67<=float(a[k])/float(b[k])<=1.5 for k in ('stop_atr','target_atr')))
    except (KeyError,TypeError,ValueError,ZeroDivisionError):return False


def analogues(c,series,now):
    """Non-overlapping completed windows; ATR-normalised first touch.
    Stop wins same-bar ambiguity. Unobserved/gapped windows are excluded.
    No future observations and no independent-trade claim.
    """
    s,e,d,tp=int(c['side']),float(c['entry']),float(c['risk']),float(c['tp'])
    if d<=0 or s*(tp-e)<=0:return {}
    out={}
    for horizon,index in ((15,0),(60,1),(240,2),(1080,3)):
        step=STEPS[index];rows=complete(series[index],step,now);n=max(1,horizon*60000//step);a=scale(rows)
        if not a or len(rows)<n+16 or not contiguous(rows,step,15):continue
        stop_units=d/a;target_units=s*(tp-e)/a
        barriers=[s*(p-e)/a for p in c.get('v1684_barrier_levels',[])][:20]
        hit=stop=timeout=0;reached=[0]*len(barriers);mfes=[];maes=[]
        # Work backwards, disjoint future windows. Use past volatility/context at each entry.
        current=rows[-1].close-rows[-min(9,len(rows))].close
        current_er=efficiency(rows)
        for i in range(len(rows)-n-1,14,-n):
            prefix=rows[max(0,i-14):i+1];future=rows[i+1:i+n+1]
            if not contiguous(prefix+future,step,len(prefix)+len(future)):continue
            v=scale(prefix);ref=rows[i].close
            if not v or not .4<=v/a<=2.5:continue
            historical_er=efficiency(prefix)
            if current_er is None or historical_er is None or abs(current_er-historical_er)>.25:continue
            trend=rows[i].close-rows[i-8].close
            if abs(current)>.5*a and s*current* s*trend<0:continue
            fav=adv=0.;outcome='TIME'
            for b in future:
                f=s*((b.high if s==1 else b.low)-ref)/v;bad=-s*((b.low if s==1 else b.high)-ref)/v
                adv=max(adv,bad)
                if bad>=stop_units:outcome='STOP';break
                fav=max(fav,f)
                if f>=target_units:outcome='TP';break
            hit+=outcome=='TP';stop+=outcome=='STOP';timeout+=outcome=='TIME';mfes.append(fav);maes.append(adv)
            for k,x in enumerate(barriers):reached[k]+=fav>=x
        count=hit+stop+timeout
        if count:
            # Beta(1,1) shrinkage; empirical conditional analogue, not calibrated forecast.
            out[str(horizon)]={'n':count,'tp':hit,'sl':stop,'timeout':timeout,'p_tp':(hit+1)/(count+2),'p_barriers':[(v+1)/(count+2) for v in reached],'p_next_given_previous':[(v+1)/((reached[k-1] if k else count)+2) for k,v in enumerate(reached)],'mfe_median_pct':100*median(mfes)*a/e,'mae_median_pct':100*median(maes)*a/e,'stop_atr':stop_units,'target_atr':target_units,'er':current_er,'barrier_class':min(2,len(barriers)),'model':'ATR_ER_FIRST_PASSAGE'}
    return out


def passive_alternative(c,base,m1,m5,spec,now):
    """Use only an existing validated retest anchor; never chase into MARKET.
    Keep the original protective stop or move it farther only if the asset floor requires it.
    """
    if c.get('order_type')!='MARKET' or c.get('retest_level') is None:return None
    s=int(c['side']);tick=float(c['tick']);q=float(base['ask' if s==1 else 'bid']);a=scale(m5);a1=scale(m1)
    if not a or not a1 or not contiguous(m1,60000,3) or not 0<=now-m1[-1].ts-60000<60000:return None
    e=directional_round(float(c['retest_level']),tick,-s);old=float(c['entry']);stop=float(c['stop'])
    if not max(2*tick,.08*a)<=s*(q-e)<=.85*a or s*(old-e)<tick or s*(e-stop)<=0:return None
    if s*(m1[-1].close-m1[-1].open)<-.80*a1 or s*(m1[-1].close-e)<=0:return None
    floor=max(float(spec['min_stop_pct'])*e,2*tick)
    stop=directional_round(e-s*max(s*(e-stop),floor),tick,-s);d=s*(e-stop)
    if stop<=0 or d/e>float(spec['max_stop_pct']) or base['ask']-base['bid']>.20*d:return None
    cost=rates(c['symbol'],'LIMIT')
    return {**c,**cost,'entry':e,'stop':stop,'risk':d,'order_type':'LIMIT','fee_rate':(cost['entry_fee_rate']+cost['exit_fee_rate'])/2,'slippage_rate':(cost['entry_slip_rate']+cost['exit_slip_rate'])/2,'spread_cost_rate':.0004+(base['ask']-base['bid'])/(2*e),'signal_id':str(c['signal_id'])+':POTENTIAL_LIMIT','limit_ttl_min':6,'maker_pullback':True,'v1684_entry_optimizer':True}


OUTCOMES=('TAKE_PROFIT','STOP','BE_STOP','TIME_EXIT','STALE_EXIT','THESIS_DECAY')

def calibration_rows(rows,now):
    seen=set()
    for h in sorted(rows,key=lambda x:x.get('source')=='SHADOW'):
        end=h.get('closed_ts');p=h.get('v1684_raw_tp',h.get('v1684_predicted_tp'));key=(h.get('signal_event_key'),h.get('symbol'),h.get('model_schema'),h.get('route'),h.get('side'),bool(h.get('v1685_features')))
        if not key[0] or key in seen or not isinstance(end,int) or not end<now or h.get('quality')!='OBSERVED_M1' or h.get('reason') not in OUTCOMES or not isinstance(p,(int,float)) or not 0<=p<=1:continue
        seen.add(key);yield h,p,float(h['reason']=='TAKE_PROFIT')


def calibrate(c,p,rows,now):
    """Past-only, shrunk local reliability adjustment. Not an admission signal."""
    if p is None:return None,0
    vals=[y for h,raw,y in calibration_rows(rows,now) if h.get('model_schema')==c.get('model_schema') and h.get('route')==c.get('order_type') and h.get('side')==c.get('side') and abs(raw-p)<=.20 and ((not c.get('v1685_features') and not h.get('v1685_features')) or compatible_features(c.get('v1685_features'),h.get('v1685_features')))]
    n=len(vals)
    return ((sum(vals)+12*p)/(n+12) if n>=10 else p),n


def calibration(rows,now):
    """Prequential Brier on probabilities frozen at decision time."""
    groups={}
    for h,p,y in calibration_rows(rows,now):
        adjusted=h.get('v1684_predicted_tp');adjusted=adjusted if isinstance(adjusted,(int,float)) and 0<=adjusted<=1 else p
        key=str(h.get('model_schema'))+':'+str(h.get('route'))+':'+str(h.get('side'))+(':ATR_ER_V1685' if h.get('v1685_features') else ':LEGACY_ANALOGUE')
        groups.setdefault(key,[]).append((p,adjusted,y))
    return {k:dict(n=len(g),brier_raw=sum((p-y)**2 for p,_,y in g)/len(g),brier=sum((a-y)**2 for _,a,y in g)/len(g),mean_pred=sum(a for _,a,_ in g)/len(g),hit_rate=sum(y for _,_,y in g)/len(g)) for k,g in groups.items()}
