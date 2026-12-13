"""Causal SuperTrend M15 / M1 pullback PAPER routes (reconstructed, not fitted).
No forward candles, per-asset tuning, or automatic promotion to the main book.
"""
from __future__ import annotations
import math
from mexc_direction import closed_prefix, contiguous, signal_event_key
from mexc_geometry import directional_round
from mexc_opportunity import MODEL_SCHEMA, rates, cost_r, objective
from mexc_evidence import active_estimate, SHADOW_FAMILIES
from mexc_equity_v165 import limits

PROFILES=('ST_M15_CONTROL','ST_M15_ADAPTIVE','ST_M15_HYBRID')
PERIOD=10
MULT=3.
WARMUP=60
EXTRA_SPREAD=.0004

def budget(book):
    return limits(book,pct=3.,leverage=5.,flex=True,resize=True)

def valid_bars(rows,step,n):
    return contiguous(rows,step,n) and all(all(math.isfinite(v) for v in (b.open,b.high,b.low,b.close)) and 0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high for b in rows[-n:])

def valid_series(rows,step,n):
    # Older session gaps are real observations, not fabricated candles.
    return len(rows)==n and all(b.ts>a.ts and (b.ts-a.ts)%step==0 for a,b in zip(rows,rows[1:])) and all(valid_bars([b],step,1) for b in rows)

def supertrend(rows, period=PERIOD, mult=MULT):
    """Wilder ATR and final bands, initialized from closed bars only."""
    if len(rows)<period+1:return []
    tr=[max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close)) for a,b in zip(rows,rows[1:])]
    a=sum(tr[:period])/period;out=[];upper=lower=None;side=-1
    for i in range(period,len(rows)):
        b=rows[i];prev=rows[i-1]
        if i>period:a=(a*(period-1)+tr[i-1])/period
        mid=(b.high+b.low)/2.;u=mid+mult*a;l=mid-mult*a
        if upper is None:upper,lower=u,l;side=1 if b.close>=mid else -1
        else:
            upper=u if u<upper or prev.close>upper else upper
            lower=l if l>lower or prev.close<lower else lower
            if side==1 and b.close<lower:side=-1
            elif side==-1 and b.close>upper:side=1
        out.append({'side':side,'line':lower if side==1 else upper,'atr':a,'ts':b.ts})
    return out

def efficiency(rows,n):
    tail=rows[-(n+1):];d=[b.close-a.close for a,b in zip(tail,tail[1:])];path=sum(map(abs,d));net=sum(d)
    return (1 if net>0 else -1 if net<0 else 0,abs(net)/path if path else 0.)

def context(m15,h1,now):
    m=closed_prefix(m15,900000,now)[-WARMUP:];h=closed_prefix(h1,3600000,now)
    if not valid_series(m,900000,WARMUP) or not contiguous(m,900000,2) or not 0<=now-m[-1].ts-900000<900000:return None
    st=supertrend(m);last=st[-1];side=last['side'];a=last['atr']
    if not a>0:return None
    d,er=efficiency(m,12);slope=side*(last['line']-st[-5]['line'])/a
    recent=st[-13:];flips=sum(x['side']!=y['side'] for x,y in zip(recent,recent[1:]))
    hside,he=efficiency(h,8) if valid_bars(h,3600000,9) and 0<=now-h[-1].ts-3600000<3600000 else (0,0.)
    # Multiple weak features, not a blanket H1 veto. One fresh flip is allowed.
    gap=not contiguous(m,900000,13)
    flat=not gap and ((er<.24 and (flips>=2 or slope<.12)) or (flips>=3 and er<.40))
    opposing=hside==-side and he>=.55
    weak=gap or er<.40 or slope<.15 or d!=side or opposing
    state='FLAT' if flat else 'TRANSITION' if weak else 'TREND'
    weight=.55 if opposing else .70 if weak else 1.
    return {**last,'state':state,'er':er,'slope_atr':slope,'flips':flips,'recent_session_gap':gap,'h1_side':hside,'h1_er':he,'weight':weight}

def micro_pullback(rows,side,tick,atr_fn):
    # An existing directional leg, a real counter-move, then a closed M1 recovery.
    if not valid_bars(rows,60000,24):return None
    a=max(tick,atr_fn(rows[:-1]));b=rows[-1];p=rows[-2]
    if not math.isfinite(a) or a<=0:return None
    for n in (3,4,5,6):
        pull=rows[-n-1:-1];leg=rows[-n-6:-n-1]
        if len(leg)!=5:continue
        push=side*(leg[-1].close-leg[0].open)/a
        anchor=min(x.low for x in pull+[b]) if side==1 else max(x.high for x in pull+[b])
        extremum=max(x.high for x in leg) if side==1 else min(x.low for x in leg)
        depth=side*(extremum-anchor)/a
        counter=any(side*(x.close-x.open)<-.10*a for x in pull)
        recover=side*(b.close-b.open)>=.20*a and side*(b.close-p.close)>=.15*a and side*(b.close-(p.high+p.low)/2)>=0
        if push>=.65 and .30<=depth<=3.0 and counter and recover and side*(b.close-extremum)<=.35*a:
            return {'anchor':anchor,'atr':a,'push':push,'depth':depth,'ref':b.close,'known':b.ts+60000}
    return None

def prior(history,symbol,side,now):
    # Shrunk, bounded, unique and strictly past PAPER observations only.
    seen=set();s=w=0.
    for h in sorted(history,key=lambda h:h.get('closed_ts',0),reverse=True):
        end=h.get('closed_ts');key=h.get('signal_event_key') or h.get('trade_id')
        if not key or key in seen or h.get('symbol')!=symbol or h.get('side')!=side or not str(h.get('alpha_profile','')).startswith('ST_M15_') or h.get('quality')!='OBSERVED_M1' or h.get('cost_status') in ('FUNDING_HISTORY_UNAVAILABLE','FUNDING_MARK_PROXY_PARTIAL') or not isinstance(end,int) or not 0<now-end<=21*86400000:continue
        v=h.get('net_r')
        if not isinstance(v,(int,float)) or not math.isfinite(v):continue
        seen.add(key);weight=2**(-(now-end)/(7*86400000));s+=weight*max(-2.,min(3.,v));w+=weight
    return s/(12+w),w

def select(sc,base,history,consumed,now,profile,*,m1,m15,h1,contract,spec):
    """Fresh closed M1 triggers from last 3 minutes; no new M15 close required."""
    row={**base,'status':'WATCH','status_ua':'ST: СПОСТЕРЕЖЕННЯ','side':0,'setup':None,'entry':None,'stop':None,'tp':None,'sizing':None,'score':0,'rank_score':0.,'rr':None,'rejection_codes':[],'research_variant':None}
    def reject(code,ctx=None):
        return {**row,'reason_ua':code,'st166':{'reason':code,**(ctx or {})},'rejection_codes':[code]}
    tick=float(base['tick']);quote_ts=base.get('quote_ts',0)
    if not base.get('quote_valid') or not base.get('analysis_fresh') or not base.get('trend_tick_valid') or not contract or not 0<=now-quote_ts<=60000:return reject('ST_DATA_UNAVAILABLE')
    m=closed_prefix(m1,60000,now);current=context(m15,h1,now)
    if not current or not valid_bars(m,60000,26) or not 0<=now-m[-1].ts-60000<180000:return reject('ST_DATA_UNAVAILABLE')
    if not math.isfinite(tick) or tick<=0:return reject('ST_DATA_UNAVAILABLE')
    bid,ask=float(base['bid']),float(base['ask'])
    if not (math.isfinite(bid) and math.isfinite(ask) and 0<bid<=ask):return reject('ST_DATA_UNAVAILABLE')
    guarded=profile!='ST_M15_CONTROL';side=current['side'];last_exit=max((h.get('closed_ts',0) for h in history if h.get('symbol')==base['symbol']),default=0)
    if guarded and current['state']=='FLAT':return reject('ST_FLAT_REGIME',current)
    best_reason='ST_NO_M1_PULLBACK'
    for offset in (0,1,2):
        prefix=m[:-offset] if offset else m;known=prefix[-1].ts+60000
        if not 0<=now-known<180000 or known<=last_exit:continue
        old=context(m15,h1,known)
        if not old or old['side']!=side:continue
        if guarded and old['state']=='FLAT':best_reason='ST_FLAT_AT_TRIGGER';continue
        trigger=micro_pullback(prefix,side,tick,sc.atr)
        if not trigger:continue
        signal_id=f"{base['symbol']}:{side}:ST_M15_M1:{prefix[-1].ts}"
        event=signal_event_key(base['symbol'],side,known)
        if signal_id in consumed or event in consumed:best_reason='ST_CONSUMED';continue
        a=trigger['atr'];anchor=trigger['anchor'];ref=trigger['ref'];q=ask if side==1 else bid
        post=[x for x in m if x.ts>=known]
        if side*(q-anchor)<=0 or any((x.low<=anchor if side==1 else x.high>=anchor) for x in post) or side*(m[-1].close-m[-1].open)<-.85*a:best_reason='ST_INVALIDATED';continue
        if side*(q-ref)>.65*a or side*(ref-q)>.65*a:best_reason='ST_LATE_OR_REVERSED';continue
        entry=directional_round(q,tick,side)
        # Stop beyond the micro swing plus volatility buffer and instrument minimum.
        # Reject over-wide geometry instead of moving SL inside invalidation.
        floor=max(float(spec['min_stop_pct'])*entry,1.35*a,.35*old['atr'],2*tick)
        dist=max(floor,side*(entry-anchor)+max(.25*a,2*tick))
        stop=directional_round(entry-side*dist,tick,-side);risk=side*(entry-stop)
        if stop<=0 or risk<=tick or risk/entry>float(spec['max_stop_pct']) or ask-bid>.20*risk:best_reason='ST_STOP_OR_SPREAD';continue
        tp=directional_round(entry+side*2.5*risk,tick,-side)
        if tp<=0:best_reason='ST_TARGET_INVALID';continue
        costs=rates(base['symbol'],'MARKET');fee=(costs['entry_fee_rate']+costs['exit_fee_rate'])/2;slip=(costs['entry_slip_rate']+costs['exit_slip_rate'])/2
        c={**row,**costs,'entry':entry,'stop':stop,'tp':tp,'risk':risk,'fee_rate':fee,'slippage_rate':slip,'spread_cost_rate':EXTRA_SPREAD+(ask-bid)/(2*entry)}
        rr=side*(tp-entry)/risk;loss=1+cost_r(c,stop,partial=False);net=rr-cost_r(c,tp,partial=False);ratio=net/loss
        if ratio<1.50:best_reason='ST_NET_RR_TOO_LOW';continue
        ap,n=prior(history,base['symbol'],side,now) if guarded else (0.,0.)
        weight=min(current['weight'],old['weight']) if guarded else 1.
        if guarded:weight*=max(.70,min(1.,1.+ap*.30))
        score=round(max(76,min(94,80+8*current['er']+min(3,trigger['push'])-(4 if current['state']=='TRANSITION' and guarded else 0))))
        meta=active_estimate([h for h in history if str(h.get('alpha_profile','')).startswith('ST_M15_')] if guarded else [],{'symbol':base['symbol'],'side':side,'family':'TREND_PULLBACK','regime':current['state'],'order_type':'MARKET'},now)
        rank=objective(meta,score,net,'MARKET',1.,'PULLBACK',side)+(.08*max(-1.,min(1.,ap)) if guarded else 0.)
        return {**c,'status':'READY','status_ua':'ST: РАННІЙ ВХІД M1','reason_ua':'SuperTrend M15 / підтверджений мікровідкат M1','side':side,'side_ua':'LONG' if side==1 else 'SHORT','setup':'SUPERTREND_M15_M1_PULLBACK','setup_ua':'SuperTrend M15 + M1 Pullback','family':'TREND_PULLBACK','regime':current['state'],'order_type':'MARKET','model_schema':MODEL_SCHEMA,'alpha_profile':profile,'alpha_exit_policy':'V166_STATIC','alpha_execution':True,'alpha_limit_strict':True,'contract_spec':contract,'signal_id':signal_id,'signal_event_key':event,'signal_known_ts':known,'trigger_tf':'M1','trigger_ts':prefix[-1].ts,'trigger_offset':(now-known)//60000,'rr':rr,'net_rr':net,'net_rr_estimate':net,'score':score,'rank_score':rank,'meta':meta,'risk_multiplier':weight,'tp1_enabled':False,'time_stop_enabled':False,'idea_review_enabled':False,'geometry_policy':None,'be_trigger':None,'sizing':sc.compute_sizing(entry,stop,tp,deposit=100.,risk_pct=3.*weight,max_leverage=5.),'st166':{**current,'reason':'READY','net_reward_to_loss':ratio,'asset_prior_r':ap,'asset_prior_weight':n,'risk_weight':weight,'trigger_known_ts':known,'gross_rr':rr}}
    return reject(best_reason,current)

def hybrid(st,legacy):
    """Both routes compete on R-scale ranks, not fabricated win probabilities."""
    valid=legacy.get('status')=='READY' and not legacy.get('research_variant') and legacy.get('family') not in SHADOW_FAMILIES and not legacy.get('rejection_codes')
    if valid and (st.get('status')!='READY' or legacy.get('rank_score',-1)>st.get('rank_score',-1)):
        return {**legacy,'st166':{**st.get('st166',{}),'selected':'LEGACY'}}
    return {**st,'st166':{**st.get('st166',{}),'selected':'SUPERTREND' if st.get('status')=='READY' else 'NONE'}}


def stress_legacy(candidates):
    """Same additional spread assumption for both routes in the hybrid book."""
    out=[]
    for raw in candidates:
        if raw.get('research_variant') or raw.get('family') in SHADOW_FAMILIES:continue
        c=dict(raw);reasons=list(c.get('rejection_codes') or [])
        c['spread_cost_rate']=float(c.get('spread_cost_rate') or 0.)+EXTRA_SPREAD
        if float(c.get('risk') or 0)>0 and float(c.get('entry') or 0)>0 and float(c.get('tp') or 0)>0:
            net=float(c['side'])*(float(c['tp'])-float(c['entry']))/float(c['risk'])-cost_r(c,c['tp'],partial=False)
            c.update(net_rr=net,net_rr_estimate=net)
            if net<1.15:reasons.append('V166_LEGACY_NET_RR_TOO_LOW')
        else:reasons.append('V166_INVALID_GEOMETRY')
        c['rejection_codes']=reasons;out.append(c)
    return out
