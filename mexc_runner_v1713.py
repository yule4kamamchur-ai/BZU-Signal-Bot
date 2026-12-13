"""Causal PAPER runner. Experimental thresholds; no prediction of a guaranteed exit.
The original entry/SL/TP and risk denominator are immutable. Dynamic targets are
informational, not orders. Exhaustion exits only on a fresh executable quote.
"""
from __future__ import annotations
import math, os
from bisect import bisect_right
from types import SimpleNamespace
from mexc_geometry import directional_round
from mexc_opportunity import cost_r, funding_accrual
from mexc_asset_dna_v171_carry import protect as legacy_protect
from mexc_smc_v1686 import structure_map

POLICY='V1713_ADAPTIVE_RETENTION'
STEPS=(300000,900000,3600000,14400000)
KEYS=('candles_5m','candles_15m','_trend_h1','_trend_h4')
GOOD_FUND='FUNDING_SETTLED_RATE_MARK_PROXY'

def enabled(): return os.getenv('BZU_V1713_RETENTION','false').lower() in ('true','1','yes')

def net_per_unit(a,p):
    e=float(a['entry']);d=float(a['risk']);s=int(a['side'])
    f=float((a.get('sizing') or {}).get('v168_funding_reserve_rate',a.get('v168_funding_reserve_rate',.0006)))
    accrued=max(0.,float(a.get('funding_r',0.)))*d
    return s*(p-e)-cost_r(a,p,partial=False)*d-.0004*max(e,p)-max(0.,f)*e-accrued

def dollars(a,v):
    z=a.get('sizing') or {};qty=float(z.get('position_usdt') or 0)/float(a['entry'])
    return round(qty*v,4) if qty>0 else None

def rows(item,key,step,now):
    out={}
    for x in item.get(key,[]) or []:
        try:
            t=int(x['t'])*1000;o,h,l,c=map(float,(x['o'],x['h'],x['l'],x['c']))
            if t%step or t+step>now or not all(math.isfinite(v) for v in (o,h,l,c)) or not 0<l<=min(o,c)<=max(o,c)<=h:continue
            out[t]=SimpleNamespace(ts=t,open=o,high=h,low=l,close=c,volume=float(x.get('v') or 0))
        except (KeyError,TypeError,ValueError,OverflowError):continue
    return [out[t] for t in sorted(out)]

def atr(xs):
    if len(xs)<2:return 0.
    v=[max(y.high-y.low,abs(y.high-x.close),abs(y.low-x.close)) for x,y in zip(xs,xs[1:])][-14:]
    return sum(v)/len(v)

class Context:
    def __init__(self,item,now):
        self.item=item;self.data={step:rows(item,key,step,now) for key,step in zip(KEYS,STEPS)}
        self.ends={step:[b.ts+step for b in xs] for step,xs in self.data.items()}
        self.cache={}
    def closed(self,step,ts):
        n=bisect_right(self.ends[step],ts);xs=self.data[step][:n]
        if not xs or ts-xs[-1].ts-step>=step:return []
        i=len(xs)-1
        while i>0 and xs[i].ts-xs[i-1].ts==step:i-=1
        return xs[i:]
    def impulse(self,s,ts,peak,cur_r):
        xs=self.closed(300000,ts)
        if len(xs)<8:return 'DATA_INSUFFICIENT',None,None
        x=xs[-8:];a=atr(xs);close=x[-1].close
        path=sum(abs(v.close-u.close) for u,v in zip(x,x[1:]));er=s*(close-x[0].close)/path if path else 0.
        # Two consecutive M5 closes beyond the prior three-bar boundary.
        prior=x[-5:-2];boundary=min(v.low for v in prior) if s==1 else max(v.high for v in prior)
        broken=all(s*(v.close-boundary)<-.10*a for v in x[-2:]) if a else False
        adverse=s*(x[-1].close-x[-3].close)<-.55*a if a else False
        drawdown=peak-cur_r
        if broken and adverse and drawdown>=.75:return 'EXHAUSTED',boundary,er
        if adverse and drawdown>=.50:return 'REVERSAL_RISK',boundary,er
        if er<.10 or drawdown>=.60:return 'WEAKENING',boundary,er
        if er>=.55 and s*(close-x[0].close)>=1.5*a:return 'STRONG',boundary,er
        return 'CONTINUATION',boundary,er
    def targets(self,s,ts,reference,tick):
        # Compute once per closed-timeframe combination, not once per M1 candle.
        key=tuple((bisect_right(self.ends[step],ts),bool(self.closed(step,ts))) for step in STEPS)
        if key not in self.cache:
            series=[self.closed(step,ts)[-180:] for step in STEPS]
            zones=structure_map([[],*series],ts,tick)
            levels={1:[],-1:[]}
            for step,xs in zip(STEPS,series):
                for i in range(2,len(xs)-2):
                    b=xs[i];around=xs[i-2:i+3]
                    for side in (1,-1):
                        v=b.high if side==1 else b.low
                        if all(side*(v-(q.high if side==1 else q.low))>0 for j,q in enumerate(around) if j!=2) and not any(side*((q.high if side==1 else q.low)-v)>=0 for q in xs[i+3:]):
                            levels[side].append((v,v,'SWING_LIQUIDITY',step,b.ts+3*step))
            for z in zones:
                levels[-z['side']].append((z['low'],z['high'],z['kind'],z['step'],z['known']))
            self.cache[key]=(levels,atr(series[0]))
        levels,a=self.cache[key];c=[]
        for lo,hi,kind,step,known in levels[s]:
            edge=lo if s==1 else hi
            if s*(edge-reference)>max(2*tick,.10*a):c.append((s*(edge-reference),lo,hi,kind,step,known))
        if c:
            _,lo,hi,kind,step,known=min(c,key=lambda v:(v[0],-v[4]))
            return dict(low=lo,high=hi,kind=kind,step=step,known_ts=known,projected=False)
        if a>0:
            # A scenario range, not a probability or an invented resistance.
            lo,hi=sorted((reference+s*1.0*a,reference+s*2.0*a))
            if lo>0:return dict(low=lo,high=hi,kind='ATR_SCENARIO',step=300000,known_ts=ts,projected=True)
        return None

POST_TARGET_POLICY='V1712_ADAPTIVE_POST_TARGET'


def protect(a,stop,peak,price,ts,tick,trends,ctx,quality,review=None,*,post_target_only=False):
    # The restored strategy retains its original pre-target lifecycle. Reuse
    # only the historical adaptive retention logic after the original target.
    if post_target_only and (int(a['side'])*(float(a['entry'])+int(a['side'])*peak*float(a['risk'])-float(a['tp'])) < -tick*1e-6 and not (a.get('v1713_runner_state') or {}).get('initial_target_reached')):
        return stop
    if post_target_only:
        a['v1712_post_target_policy']=POST_TARGET_POLICY
    elif not a.get('v1713_policy'):
        a.update(v1713_policy=POLICY,v1713_migrated=True)
    # Funding accrued only through the decision timestamp; missing data never becomes settled.
    if 'funding_events' in ctx.item:funding_accrual(a,ctx.item,ts)
    s=int(a['side']);e=float(a['entry']);d=float(a['risk']);cur_r=s*(price-e)/d
    old=stop
    if not post_target_only:
        stop=legacy_protect(a,stop,peak,price,ts,tick,trends,min_gap=max(2*tick,.35*atr(ctx.closed(300000,ts))) if review is not None else 0.)
    peak_price=e+s*max(0.,peak)*d
    r=a.setdefault('v1713_runner_state',{})
    hit=r.get('initial_target_reached',False) or s*(peak_price-float(a['tp']))>=-tick*1e-6
    if hit and not r.get('initial_target_reached'):
        r.update(initial_target_reached=True,initial_target_known_ts=ts)
    state,boundary,er=ctx.impulse(s,ts,peak,cur_r)
    if state != r.get('impulse'):
        r['impulse_signal_ts']=ts
    retention=0.;shortfall=False
    maximum=max(0.,net_per_unit(a,peak_price))
    if hit and maximum>0:
        retention=.70 if state in ('WEAKENING','REVERSAL_RISK','EXHAUSTED') else .60 if state in ('STRONG','CONTINUATION') else .50
        if review and review.get('reason') in ('NORMAL_PULLBACK','ZONE_REACTION'):retention=.60
        goal=retention*maximum
        # Solve the modeled net floor; round toward the favorable side, then
        # cap behind the current observed close. Never back-fill a crossed stop.
        p=e+s*goal
        for _ in range(5):p+=s*(goal-net_per_unit(a,p))
        desired=directional_round(p,tick,s)
        valid=directional_round(price-s*tick,tick,-s)
        proposed=min(desired,valid) if s==1 else max(desired,valid)
        shortfall=s*(desired-proposed)>tick*.5
        room=max(2*tick,.35*atr(ctx.closed(300000,ts))) if review is not None else tick
        if (review is not None or post_target_only) and (shortfall or s*(price-proposed)<room):
            shortfall=True  # do not chase a retraced price by moving SL one tick away
        elif proposed>0 and net_per_unit(a,proposed)>0 and s*(proposed-stop)>tick*.5:stop=proposed
        # Confirmed M5 swing, buffer by 0.15 ATR, only tighter and profitable.
        xs=ctx.closed(300000,ts);atr5=atr(xs)
        for i in range(len(xs)-3,max(1,len(xs)-12),-1):
            if i<2:break
            b=xs[i];level=b.low if s==1 else b.high
            if all(s*((v.low if s==1 else v.high)-level)>0 for j,v in enumerate(xs[i-2:i+3]) if j!=2):
                candidate=directional_round(level-s*max(tick,.15*atr5),tick,-s)
                if candidate>0 and s*(price-candidate)>=room and s*(candidate-stop)>tick*.5 and net_per_unit(a,candidate)>0 and not (review and review.get('reason') in ('NORMAL_PULLBACK','ZONE_REACTION')):stop=candidate
                break
    if s*(stop-old)>tick*.5:
        a.update(v171_locked=True,be_armed=True,stop_effective_ts=ts,trail_reason=POST_TARGET_POLICY if post_target_only else POLICY)
        a['action_alert']=dict(code=POST_TARGET_POLICY if post_target_only else POLICY,level='success',ts=ts,title_ua=f'Runner: SL {stop}',detail_ua='Новий рівень діє лише після закритої свічки; модельний прибуток не гарантований.')
    protected=max(0.,net_per_unit(a,stop));fraction=protected/maximum if maximum>0 else 0.
    r.update(asof_ts=ts,impulse=state,impulse_boundary=boundary,impulse_er=er,peak_price=peak_price,peak_net_usd=dollars(a,maximum),protected_net_usd=dollars(a,protected),retention_target_pct=round(retention*100),retention_actual_pct=round(min(1.,fraction)*100,1),retention_shortfall=shortfall,exit_pending=bool(state=='EXHAUSTED' and peak>=1.5 and a.get('be_armed')),initial_target_reached=hit)
    if hit and a.get('sizing'):
        prev=r.get('next_target');bucket=ts//300000
        if r.get('target_bucket')!=bucket or not prev or s*(peak_price-(prev['low'] if s==1 else prev['high']))>=0:
            r.update(next_target=ctx.targets(s,ts,peak_price,tick),target_bucket=bucket)
    if not hit:r['next_target']=None
    # Preserve uncertain fill quality; a later fully observed bar may establish
    # current protection independently of the exact original LIMIT fill minute.
    if quality in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL') and not a.get('data_gap') and ts-60000>=int(a.get('opened_ts',ts)):
        r['observed_until_ts']=ts
    return stop

def release_ready(a,now):
    r=a.get('v1713_runner_state') or {};t=r.get('observed_until_ts',0)
    if not enabled() or a.get('v1713_policy')!=POLICY:return False
    return bool(a.get('quality')=='AMBIGUOUS_LIMIT_FILL' and a.get('order_type')=='LIMIT' and not a.get('data_gap') and a.get('be_armed') and 0<=now-t<=120000 and int(a.get('stop_effective_ts',now+1))<=t and net_per_unit(a,float(a['stop']))>0)
