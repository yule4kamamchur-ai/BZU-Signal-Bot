"""Causal, local MEXC extensions. Never overwrite the production vote."""
from statistics import mean, pstdev
from math import sqrt, isclose, isfinite
from itertools import accumulate
from datetime import datetime
from zoneinfo import ZoneInfo
import zenalgo_config as C
from zenalgo_suite import ema,rsi,divergence,sign,div,crossing
from zenalgo_delta import split

def zscore(x,history):
    vals=[v for v in history[-C.BASIS_WINDOW:] if v is not None]
    if x is None or len(vals)<C.MIN_BASIS_SAMPLES:return None
    sd=pstdev(vals)
    return (x-mean(vals))/sd if sd else None

def ratio(buy,sell):
    return (buy-sell)/(buy+sell) if buy+sell else None

def efficiency(xs):
    vals=xs[-C.EFFICIENCY_PERIOD-1:]
    return div(abs(vals[-1]-vals[0]),sum(abs(x-y) for x,y in zip(vals,vals[1:])))

def adaptive(xs):
    fast,slow=[2/(p+1) for p in C.SUITE_AVENGER]
    out=[xs[0]]
    for i,x in enumerate(xs[1:],1):
        er=efficiency(xs[max(0,i-C.EFFICIENCY_PERIOD):i+1])
        out.append(out[-1]+(slow+er*(fast-slow))**2*(x-out[-1]))
    return out

def oscillators(bars):
    closes=[b.c for b in bars]
    avg=ema(rsi(closes,C.SUITE_RSI_LENGTH),C.SUITE_RSI_SMOOTH)
    signal=ema(avg,C.SUITE_RSI_SMOOTH)
    tp=[(b.h+b.l+b.c)/3 for b in bars]
    mid=ema(tp,C.SUITE_WAVE_FAST)
    dev=ema([abs(v-u) for v,u in zip(tp,mid)],C.SUITE_WAVE_FAST)
    wave=ema([div(v-u,C.WAVE_SCALE*w) for v,u,w in zip(tp,mid,dev)],C.SUITE_WAVE_SLOW)
    sig=ema(wave,C.SUITE_WAVE_SIGNAL)
    return (dict(wave=wave[-1],signal=sig[-1],cross=crossing(wave,sig),spread=wave[-1]-sig[-1]),
            dict(ma=avg[-1],signal=signal[-1],histogram=avg[-1]-signal[-1],cross=crossing(avg,signal),slope=avg[-1]-avg[-2],
                 alignment=sign(avg[-1]-signal[-1]) if (avg[-1]-signal[-1])*(avg[-1]-avg[-2])>0 else 0))

def seasonality(h,now):
    zone=ZoneInfo('Europe/Kyiv');local=datetime.fromtimestamp(now,zone)
    same=[b.c/b.o-1 for b in h if b.o and b.t+3600<=now and
          datetime.fromtimestamp(b.t,zone).hour==local.hour and
          datetime.fromtimestamp(b.t,zone).weekday()==local.weekday()]
    n=len(same);p=div(sum(x>0 for x in same),n)
    if n<C.SUITE_SEASON_SAMPLES:return dict(n=n,interval=None)
    z=C.SEASON_Z;den=1+z*z/n
    center=(p+z*z/(2*n))/den
    radius=z*sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return dict(n=n,positive=p,interval=[max(0,center-radius),min(1,center+radius)],
                mean=mean(same),dispersion=pstdev(same))

def signed_volume(b):
    a,z,_=split(b)
    return a-z

def verified_chain(history,bars,end):
    # Only closed, volume-matched M1 data can support cumulative votes.
    rows={}
    for r in history:
        t=r['at']
        if t<=end:rows[t]=r if t not in rows else None
    chain=[]
    for b in reversed(bars):
        if b.t+60>end:continue
        if b.t+60!=end-60*len(chain):break
        r=rows.get(b.t+60)
        if not r or not r.get('valid') or r.get('disputed') or r.get('trades',0)<C.TAPE_MIN_TRADES:break
        if 'ohlcv' in r and r['ohlcv']!=[b.o,b.h,b.l,b.c,b.v]:break
        buy,sell=r['buy'],r['sell']
        if not (b.v>0 and min(buy,sell)>=0 and C.TAPE_COVERAGE<=(buy+sell)/b.v<=1/C.TAPE_COVERAGE
                and isclose(buy-sell,r['delta'],abs_tol=1e-9)
                and abs(r['delta'])>abs(b.v-buy-sell)+1e-10*b.v):break
        chain.append(r)
    return chain[::-1]


def detector_volume(flow,close):
    # MEXC contract amounts have already been converted to base units.
    def pair(prefix,delta):
        a,b=[flow.get(prefix+name) for name in ('buy','sell')]
        if not all(type(v) in (float,int) and isfinite(v) and v>=0 for v in (a,b)):return
        if a+b<=0 or delta is None or not isclose(a-b,delta,abs_tol=1e-9):return
        return [a,b]
    if flow.get('at')!=close:return dict(perp=None,spot=None,total=None)
    p=pair('',flow.get('delta')) if flow.get('valid') and not flow.get('disputed') else None
    s=pair('spot_',flow.get('spot_delta'))
    return dict(perp=p,spot=s,total=[x+y for x,y in zip(p,s)] if p and s else None)


def heavy_averages(bars):
    # Re-warm even the recursive EMAs after the last missing or duplicate bar.
    for i in range(len(bars)-1,0,-1):
        if bars[i].t-bars[i-1].t!=300:
            bars=bars[i:]
            break
    xs=[b.c for b in bars]
    curves={}
    for n in (13,21,50,200):
        smooth=ema(xs,n) if n>=50 else None
        rows=[]
        for i in range(max(n-1,len(xs)-C.SUITE_SERIES_LENGTH),len(xs)):
            if bars[i].t-bars[i-n+1].t!=(n-1)*300:continue
            value=smooth[i] if smooth is not None else mean(xs[i-n+1:i+1])
            rows.append([bars[i].t+300,value])
        curves[('EMA' if n>=50 else 'MA')+str(n)]=rows
    return curves


def rsi_signals(rs,avg):
    cross=crossing(rs,avg)
    extreme=(1 if cross>0 and rs[-1]<=C.SUITE_MOMENTUM_DOWN else
             -1 if cross<0 and rs[-1]>=C.SUITE_MOMENTUM_UP else 0)
    long_ma=ema(rs,100) if len(rs)>100 else []
    return dict(cross=cross,histogram=rs[-1]-avg[-1],extreme_cross=extreme,
                transition=cross if cross*(rs[-1]-50)<0 else 0,
                ema100=long_ma[-1] if long_ma else None,
                ema100_cross=crossing(rs,long_ma) if long_ma else None)


def oi_intervals(prior):
    # M1 backfills have no OI quote. Keep actual scan observations only.
    samples=[r for r in prior if r.get('oi') and r['oi']>0]
    return [b['oi']/a['oi']-1 for a,b in zip(samples,samples[1:])
            if b['at']-a['at']==C.CYCLE_SECONDS]


def session_pct(bars,now):
    """UTC open through the latest fully closed H1 in this session."""
    midnight=int(now)//86400*86400
    today=[b for b in bars if b.t>=midnight]
    if not today or today[0].o<=0:return None
    if [b.t for b in today]!=list(range(midnight,int(now)//3600*3600,3600)):return None
    return 100*(today[-1].c/today[0].o-1)


def extended(d,f,history,flow):
    suite=d['suite'];mods=suite['modules'];e=d['engine'];m=f['m1'];bars=f['m5']
    def metric(name):return mods[name]['metrics']
    def side(name):return mods[name]['side']
    xs=[b.c for b in bars];last=bars[-1];px=d['price']
    out={}
    prior=[r for r in history if r['at']<flow['at']]
    chain=verified_chain(history,m,flow['at'])
    actual=[r['delta'] for r in chain]
    signed=ratio(flow['buy'],flow['sell']) if flow['valid'] else None
    delta14=sum(actual[-C.DELTA_LENGTH:]) if len(actual)>=C.DELTA_LENGTH else None
    cvd=list(accumulate(actual))
    cvd_div=divergence(m[-len(chain):],cvd) if len(chain)>=2*C.PIVOT+2 else None
    uncertainty=sum(abs(b.v-x['buy']-x['sell']) for b,x in zip(m[-C.DELTA_LENGTH:],chain[-C.DELTA_LENGTH:])) if delta14 is not None else None
    actual_ma=ema(actual,C.FLOW_EMA) if len(actual)>=C.FLOW_EMA else []
    out['Delta']=dict(aggressor_ratio=signed,actual14=delta14,contiguous=len(chain),
        volume14=sum(b.v for b in m[-C.DELTA_LENGTH:]) if delta14 is not None else None,
        cvd_divergence=cvd_div,unmatched14=uncertainty,
        actual_ma=actual_ma[-1] if actual_ma else None,
        cross=crossing(actual,actual_ma) if len(actual_ma)>C.FLOW_EMA else None)
    zs=metric('Five Elements')['z']
    comparable=[zs[key] for key in ('volume','delta','oi','basis','stable')]
    out['Five Elements']=dict(coverage=sum(x is not None for x in comparable),
        joint_rms=sqrt(mean(v*v for v in comparable)) if None not in comparable else None,
        directional_flow=sign(signed)*max(0,zs['volume']) if signed is not None and zs['volume'] is not None else None)
    # Count independent matched vector families separately from the score.
    out['Engine']={s:dict(families=sorted(set(c[1] for c in x['choices'])),
        agreement=sum(x['votes'].values()),gap=x['score']-e['sides'][str(-int(s))]['score'],
        vector_confirmed=x['votes']['vector'] and x['votes']['delta']) for s,x in e['sides'].items()}
    ribbon=[ema(xs,n)[-1] for n in C.INDICATOR_RIBBON];kama=adaptive(xs)
    out['Avenger']=dict(ribbon=ribbon,width_atr=(max(ribbon)-min(ribbon))/f['atr'],
        efficiency=efficiency(xs),adaptive=kama[-1],divergence=divergence(bars,kama))
    leg=bars[-C.COMPRESSION-1:-1]
    high=max(b.h for b in leg);low=min(b.l for b in leg)
    width=(high-low)/f['atr'];roc=(last.c-leg[-1].c)/f['atr']
    out['Squeeze']=dict(width_atr=width,roc_atr=roc,compressed=width<=C.COMPRESSION_WIDTH,
        expansion=sign(roc) if width<=C.COMPRESSION_WIDTH and abs(roc)>=C.RELEASE_ROC and
        (last.c>high or last.c<low) and e['flow']['volume']>=C.EXPANSION_VOLUME else 0)
    spot=flow.get('spot_ratio_actual')
    paired=spot is not None and signed is not None
    out['Bender']=dict(spot=spot,perp=signed,proxy=e['flow']['flow'],
        divergence=spot-signed if paired else None,
        agreement=sign(spot)*sign(signed) if paired else None)
    prev=prior[-1] if prior and prior[-1]['at']==flow['at']-60 else {}
    before=prev.get('spot_ratio_actual')
    old=ratio(prev['buy'],prev['sell']) if prev.get('valid') else None
    out['Detector']=dict(volume=detector_volume(flow,m[-1].t+60),total_delta=flow['delta']+flow['spot_delta'] if paired else None,
        spot_turn=sign(spot) if paired and before is not None and spot*before<0 else None,
        perp_turn=sign(signed) if old is not None and signed is not None and signed*old<0 else None,
        state=('DIVERGENT' if spot*signed<0 else 'ALIGNED' if spot*signed>0 else 'FLAT') if paired else 'NO_PAIR')
    rs=rsi(xs,C.SUITE_RSI_LENGTH);avg=ema(rs,C.SUITE_RSI_SMOOTH)
    timing=rsi_signals(rs,avg)
    if timing['ema100'] is not None:
        size=C.SUITE_SERIES_LENGTH
        # The crossing uses raw RSI and its EMA. Never plot an EMA before warm-up.
        line=ema(rs,100)
        suite['curves']['Q EMA100']=[[bars[i].t+300,line[i]] for i in range(max(99,len(rs)-size),len(rs))]
        suite['curves']['Q crosses']=[[bars[i].t+300,crossing(rs[i-1:i+1],line[i-1:i+1])]
            for i in range(max(100,len(rs)-size),len(rs)) if crossing(rs[i-1:i+1],line[i-1:i+1])]
    averages=heavy_averages(bars)
    suite['curves'].update({'Heavy '+key:points for key,points in averages.items()})
    out['Q']=dict(transition=timing['transition'],ema100=timing['ema100'],ema100_cross=timing['ema100_cross'],histogram=avg[-1]-50,distance=avg[-1]-metric('Q')['trail'],
                  divergence=divergence(bars,avg),slope=avg[-1]-avg[-2])
    out['Advanced RSI']=dict(histogram=timing['histogram'],extreme_cross=timing['extreme_cross'],cross=timing['cross'],acceleration=rs[-1]-2*rs[-2]+rs[-3],
        upper_exit=rs[-2]>=C.SUITE_MOMENTUM_UP>rs[-1],lower_exit=rs[-2]<=C.SUITE_MOMENTUM_DOWN<rs[-1],
        centered=rs[-1]-50,hidden=divergence(bars,rs)['hidden'])
    basket=f['market_breadth']['returns'];symbol=f['symbol']
    peers=[basket[k] for k in C.SYMBOLS if k!=symbol and k in basket]
    ret=basket.get(symbol)
    out['Coin X']=dict(vs_eth=ret-basket['ETH_USDT'] if ret is not None and 'ETH_USDT' in basket else None,
        vs_alts=ret-mean(peers) if peers and ret is not None else None)
    out['Dominator']=dict(percentile=mean((v<ret)+.5*(v==ret) for v in peers) if peers and ret is not None else None,
        dispersion=pstdev(peers) if peers else None,peer_count=len(peers),
        session_pct=session_pct(f['h1'],f['now']),session_clock='UTC_H1',
        rolling24_relative=metric('Dominator')['relative_pct'],dominance_observed=None)
    # A gap AFTER a closed M5 must not erase the already measured M5.
    def real(window):
        if not window:return None
        rows=verified_chain(history,window,window[-1].t+60)
        if len(rows)!=len(window):return None
        dx=sum(x['delta'] for x in rows)
        error=sum(abs(b.v-x['buy']-x['sell']) for b,x in zip(window,rows))
        return dx if not error or abs(dx)>error+1e-10*sum(b.v for b in window) else None
    group=[b for b in m if last.t<=b.t<last.t+300]
    delta5=real(group) if len(group)==5 and group[0].t==last.t else None
    out['Heavy Delta']=dict(actual_m5=delta5,imbalance=delta5/last.v if delta5 is not None and last.v else None,
        absorption=-sign(delta5) if delta5 is not None and (last.c-last.o)*delta5<0 else None)
    interval=d['oi'].get('bars',0)
    aligned=real(m[-interval:]) if d['oi']['valid'] and interval and len(chain)>=interval else None
    tag=None
    if aligned is not None and d['oi'].get('price_pct') is not None:
        oi=d['oi'];move=oi['price_pct'];change=oi['oi_pct']
        if change is not None and abs(move)>C.PRICE_FLAT and abs(change)>C.OI_FLAT:
            tag=('LONG_CLOSE' if move<0 else 'SHORT_CLOSE') if change<0 else (
                ('LONG_ENTER' if move>0 else 'SHORT_ENTER') if move*aligned>0 else 'NEUTRAL')
        else:tag='NEUTRAL'
    from zenalgo_receipts import oi_state
    quadrant=oi_state(d['oi'].get('price_pct'),d['oi'].get('oi_pct')) if d['oi']['valid'] else 'UNKNOWN'
    out['Advanced Open Interest']=dict(closed_bar_delta=aligned,tag_by_tape=tag,oi_z=zs['oi'],bars=interval,
        price_oi_state=quadrant,flow_agrees=(aligned*d['oi']['price_pct']>0
        if aligned is not None and quadrant not in ('UNKNOWN','NEUTRAL') else None))
    waves={};mars={};ultimate={}
    for tf,seq,step in [('M1',m,60),('M5',bars,300),('M15',f['m15'],900),('H1',f['h1'],3600),('H4',f['h4'],14400)]:
        # Discard the prefix before the most recent missing candle.
        for i in range(len(seq)-1,0,-1):
            if seq[i].t-seq[i-1].t!=step:
                seq=seq[i:]
                break
        if len(seq)<max(C.SUITE_WAVE_SLOW,C.SUITE_RSI_LENGTH)+C.SUITE_WAVE_SIGNAL:continue
        if seq[-1].t+step>f['now']:continue
        waves[tf],mars[tf]=oscillators(seq)
        tail=seq[-C.DELTA_LENGTH:]
        vol=sum(b.v for b in tail)
        end=seq[-1].t+step
        samples=step*C.DELTA_LENGTH//60
        tape_sum=None
        if samples<=C.OBSERVATIONS and end-tail[0].t==samples*60:
            tape_window=[b for b in m if tail[0].t<=b.t<end]
            if len(tape_window)==samples:tape_sum=real(tape_window)
        ultimate[tf]=dict(close=seq[-1].t+step,proxy_ratio=sum(map(signed_volume,tail))/vol if vol else None,
            required_m1=samples,insufficient_retention=samples>C.OBSERVATIONS,
            actual_ratio=tape_sum/vol if tape_sum is not None and vol else None)
    out['Ultimate']=ultimate
    out['Waves']=dict(frames=waves,consensus=mean(sign(x['spread']) for x in waves.values()) if waves else None)
    out['Mars']=dict(frames=mars,consensus=mean(x['alignment'] for x in mars.values()) if mars else None)
    groups=(('Avenger','Haze','ADX'),('Waves','Mars','Q','Advanced RSI'),('Delta','Heavy Delta','Ultimate'),
            ('Golden Vein','Control','Ranger'))
    votes=[[side(k) for k in g if mods[k]['available']] for g in groups]
    out['Platinum']=dict(ma_state={k:sign(last.c-points[-1][1]) if points else None
        for k,points in averages.items()},groups=[mean(v) if v else None for v in votes],score=mean(mean(v) for v in votes if v))
    out['Seasonality Match']=seasonality(f['h1'],f['now'])
    before5=[b for b in m if last.t-300<=b.t<last.t]
    previous5=real(before5) if len(before5)==5 else None
    turn=sign(delta5) if previous5 is not None and delta5 is not None and previous5*delta5<0 else (
        0 if previous5 is not None and delta5 is not None else None)
    out['Doji']=dict(tape_turn=turn,confirmed=bool(metric('Doji')['active'] and turn) if turn is not None else None,body=div(abs(last.c-last.o),last.h-last.l),upper=last.h-max(last.o,last.c),
        lower=min(last.o,last.c)-last.l,flow_side=sign(delta5) if metric('Doji')['active'] and delta5 is not None else None)
    oi_changes=oi_intervals(prior)
    out['MoniThor']=dict(volume_z=zs['volume'],oi_z=zs['oi'],
        change_z=zscore(d['oi']['oi_pct']/100,oi_changes) if d['oi'].get('oi_pct') is not None and interval*60==C.CYCLE_SECONDS else None,
        joint=zs['oi']*zs['volume'] if zs['oi'] is not None and zs['volume'] is not None else None)
    gravity=mean(e['anchors'].values());spread=pstdev(e['anchors'].values())
    out['Zen']=dict(gravity=gravity,orbit_sd=spread,displacement=(px-gravity)/spread if spread else None,
        orbit=[gravity-spread,gravity+spread],distance_atr=(px-gravity)/f['atr'])
    metric('Boxer')['distance_atr']={k:[(px-level)/f['atr'] for level in metric('Boxer')[k]] for k in ('W','M')}
    metric('Control')['location']={name:dict(poc_atr=(px-level['POC'])/f['atr'],
        area=1 if px>level['VAH'] else -1 if px<level['VAL'] else 0)
        for name,level in f['controls'].items() if level and all(level.get(k) is not None for k in ('POC','VAH','VAL'))}
    metric('Crypto Trend')['breadth_net']=d['macro']['breadth']-d['macro']['down_breadth']
    out['Delta']['against_proxy']=flow['delta']*flow['proxy']<0 if flow['valid'] else None
    for key,x in e['sides'].items():
        s=int(key)
        certain=delta14 is not None and abs(delta14)>uncertainty
        tape_vote=delta14*s>0 and flow['delta']*s>0 if certain else None
        tag_vote=tag in (('LONG_ENTER','SHORT_CLOSE') if s>0 else ('SHORT_ENTER','LONG_CLOSE')) if tag is not None else None
        verified_score=None
        if tape_vote is not None and tag_vote is not None:
            verified_score=x['score']+C.WEIGHTS['delta']*(tape_vote-x['votes']['delta'])+C.WEIGHTS['oi']*(tag_vote-x['votes']['oi'])
        out['Engine'][key].update(tape_delta_vote=tape_vote,tape_oi_vote=tag_vote,tape_score=verified_score)
    # Separate mathematical diagnostics from the established routing votes.
    for name,value in out.items():metric(name)['research_v2']=value
    from zenalgo_indicator_diagnostics import attach
    attach(d, f)
    return out
