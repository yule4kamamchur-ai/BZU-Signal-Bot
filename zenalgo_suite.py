"""Independent public-method adaptations of the documented ZenAlgo indicator catalog.

Every value is computed from completed MEXC observations. Native proprietary formulas,
multi-exchange dominance, and unavailable historical positioning are not inferred.
"""
import os
from math import isfinite
from statistics import mean, pstdev
from datetime import datetime
from zoneinfo import ZoneInfo
import zenalgo_config as C
from zenalgo_delta import split, vector
from zenalgo_channel import channel, swings
from zenalgo_profile import Profile, periods
from zenalgo_vwap import weighted

SYSTEMS=("Five Elements","Avenger Flow","Sniper Entry","Breakout Expansion","Market Regime",
         "Starter","Trend Rider","Momentum Scalp","Swing Map","Orderflow")
CATALOG=("Five Elements","Engine","Avenger","Boxer","Delta","Channel","Grid","ABC","Squeeze",
         "Bender","Multiverse","Ranger","Golden Vein","Q","Control","Coin X","Dominator",
         "Advanced RSI","Heavy Delta","Crypto Trend","Sessions","Advanced Open Interest","Haze",
         "Ultimate","Waves","Detector","Mars","Levels","ADX","Platinum","Seasonality Match",
         "Doji","MoniThor","Swing Volume Profile","Zen")
def sign(x): return int(x>0)-int(x<0)
def div(a,b): return a/b if b else 0.
def ema(xs,n):
    out=[]
    for x in xs: out.append(x if not out else out[-1]+2*(x-out[-1])/(n+1))
    return out
def wild(xs,n):
    out=[]
    for x in xs: out.append(x if not out else out[-1]+(x-out[-1])/n)
    return out
def rsi(xs,n):
    changes=[0.]+[b-a for a,b in zip(xs,xs[1:])]
    gain=wild([max(0,x) for x in changes],n)
    loss=wild([max(0,-x) for x in changes],n)
    return [100*g/(g+l) if g+l else 50 for g,l in zip(gain,loss)]
def crossing(a,b): return sign(a[-1]-b[-1]) if (a[-2]-b[-2])*(a[-1]-b[-1])<=0 else 0
def midrange(bars,n): return (max(b.h for b in bars[-n:])+min(b.l for b in bars[-n:]))/2
def adx(bars,n):
    tr,plus,minus=[0.],[0.],[0.]
    for a,b in zip(bars,bars[1:]):
        u,v=b.h-a.h,a.l-b.l
        tr.append(max(b.h,a.c)-min(b.l,a.c))
        plus.append(u if u>max(v,0) else 0)
        minus.append(v if v>max(u,0) else 0)
    t=wild(tr,n); pl=[100*div(x,y) for x,y in zip(wild(plus,n),t)]; mi=[100*div(x,y) for x,y in zip(wild(minus,n),t)]
    dx=[100*div(abs(x-y),x+y) for x,y in zip(pl,mi)]
    return wild(dx,n),pl,mi
def divergence(bars,vals):
    found={"regular":0,"hidden":0}
    for typ,s in (("L",1),("H",-1)):
        pts=[(i,x) for i,x,k in swings(bars) if k.endswith(typ)][-2:]
        if len(pts)!=2 or pts[-1][0]<len(bars)-C.PIVOT*3: continue
        (a,x),(b,y)=pts
        if s*(y-x)<0 and s*(vals[b]-vals[a])>0: found["regular"]=s
        if s*(y-x)>0 and s*(vals[b]-vals[a])<0: found["hidden"]=s
    return found
def impulse_blocks(bars):
    active=[]
    for i in range(max(C.VECTOR_LOOKBACK, len(bars)-C.SUITE_BLOCK_LOOKBACK),len(bars)):
        a,b=bars[i-1:i+1]
        s=sign(b.c-b.o)
        if s and (a.c-a.o)*s<0 and b.v>=C.SUITE_BLOCK_VOLUME*mean(x.v for x in bars[i-C.VECTOR_LOOKBACK:i]) and (b.c-(a.h if s>0 else a.l))*s>0:
            if all((x.c-a.l if s>0 else a.h-x.c)>0 for x in bars[i+1:]):
                block=dict(name="Order Block",lo=a.l,hi=a.h,side=s,start=a.t,end=bars[-1].t+300,fresh=True)
                if os.environ.get('MOON_CAUSAL_BLOCK_REACTION')=='1':
                    # The M5 impulse close first establishes this block. The
                    # display endpoint moves with the scan; reaction() must
                    # use immutable formation time, not its chart endpoint.
                    block['known_at']=b.t+300
                active.append(block)
    return active[-6:]
def season(h1,now):
    local=datetime.fromtimestamp(now,ZoneInfo("Europe/Kyiv"))
    same=[]; hourly=[]; weekly=[]
    for b in h1:
        if b.t+3600>now or b.o<=0: continue
        t=datetime.fromtimestamp(b.t,ZoneInfo("Europe/Kyiv"))
        ret=b.c/b.o-1
        if t.hour==local.hour: hourly.append(ret)
        if t.weekday()==local.weekday(): weekly.append(ret)
        if t.hour==local.hour and t.weekday()==local.weekday(): same.append(ret)
    # The current hour has not completed: use only earlier fully closed pairs.
    xs=same if len(same)>=C.SUITE_SEASON_SAMPLES else hourly
    return dict(bias=sign(mean(xs)) if len(xs)>=C.SUITE_SEASON_SAMPLES else 0,
                samples=len(xs),mean_pct=100*mean(xs) if xs else None,
                week_pct=100*mean(weekly) if weekly else None,
                method="hour+weekday" if xs is same else "hour")
def periods_value(bars):
    return dict(zip(("mid","variance"),weighted(bars)))
def q_trail(rma):
    qwidth=wild(wild([0]+[abs(b-a) for a,b in zip(rma,rma[1:])],C.SUITE_QQE_LENGTH),C.SUITE_QQE_LENGTH)
    qtrail=[rma[0]]
    for x,w in zip(rma[1:],qwidth[1:]):
        old=qtrail[-1]; band=w*C.SUITE_QQE_FACTOR
        qtrail.append(max(old,x-band) if x>=old else min(old,x+band))
    return qtrail

def compute(d,f,p,anchors,vein,relative,local):
    bars=f["m5"]; xs=[b.c for b in bars]; h1=f["h1"]; h4=f["h4"]; px=d["price"]
    n=C.SUITE_SERIES_LENGTH
    raw=[split(b) for b in bars]; ds=[a-b for a,b,_ in raw]
    vol=[b.v for b in bars]
    def ratio(seq): return div(sum(seq),sum(vol[-len(seq):]))
    def direction(a,b): return sign(a-b)
    avgfast,avslow=[ema(xs,i) for i in C.SUITE_AVENGER]
    rs=rsi(xs,C.SUITE_RSI_LENGTH); rma=ema(rs,C.SUITE_RSI_SMOOTH); rm=ema(rma,C.SUITE_RSI_SMOOTH)
    qtrail=q_trail(rma)
    typical=[(b.h+b.l+b.c)/3 for b in bars]
    center=ema(typical,C.SUITE_WAVE_FAST)
    dev=ema([abs(x-y) for x,y in zip(typical,center)],C.SUITE_WAVE_FAST)
    wave=ema([div(x-y,C.WAVE_SCALE*z) for x,y,z in zip(typical,center,dev)],C.SUITE_WAVE_SLOW)
    sig=ema(wave,C.SUITE_WAVE_SIGNAL)
    money=[div(sum(ds[max(0,i-C.DELTA_LENGTH+1):i+1]),sum(vol[max(0,i-C.DELTA_LENGTH+1):i+1]))*100 for i in range(len(bars))]
    strength,plus,minus=adx(bars,C.SUITE_ADX_LENGTH)
    di=direction(plus[-1],minus[-1]); rsbias=direction(rs[-1],rma[-1]); wb=direction(wave[-1],sig[-1])
    mars=direction(rma[-1],rm[-1]); delta_div=divergence(bars,money); wave_div=divergence(bars,wave)
    a,b,c,shift=C.SUITE_HAZE
    conv,base=midrange(bars,a),midrange(bars,b)
    # Cloud displayed now was computed shift bars ago. Future projections
    # are chart annotations, never used as if they were observed prices.
    historical=bars[:-shift]
    cloud_lo,cloud_hi=sorted(((midrange(historical,a)+midrange(historical,b))/2,midrange(historical,c)))
    haze=direction(conv,base)
    if (px-cloud_hi)*haze<0 and (px-cloud_lo)*haze<0: haze=0
    # Previous completed session range, daily/weekly and calendar anchors.
    r=f["sd"]; week=periods(h1,"W")[-1]; wm,wv=weighted(week); wr=wv**.5
    mm,mv=weighted(periods(h1,"M")[-1]); mr=mv**.5
    blocks=impulse_blocks(bars)
    ob=next((x for x in reversed(blocks) if x["lo"]-f["atr"]*C.NEAR_ATR<=px<=x["hi"]+f["atr"]*C.NEAR_ATR),None)
    recent=bars[-1]; prior=bars[-C.VECTOR_LOOKBACK-1:-1]
    doji=(div(abs(recent.c-recent.o),recent.h-recent.l)<=C.SUITE_DOJI_BODY and recent.v>=C.SUITE_DOJI_VOLUME*mean(x.v for x in prior))
    dflow=sign(p["flow"]); dtrend=sign(px-d["trend"]["avg"]); relative_side=sign(relative)
    piv=swings(bars); prof=Profile(bars[piv[-2][0]:] if len(piv)>1 else bars[-C.COMPRESSION:])
    levels=prof.levels(); vp=[[prof.low+(i+.5)*prof.step,v,prof.delta[i]] for i,v in enumerate(prof.vol)]
    stack=sum(sign(px-x) for x in anchors.values())
    breadth=f.get("market_breadth",{})
    mon=breadth.get("moni",{}); monitor=mon.get(f.get("symbol"),{})
    hist=season(h1,f["now"])
    oi=d["oi"]; obi={"LONG_ENTER":1,"SHORT_CLOSE":1,"SHORT_ENTER":-1,"LONG_CLOSE":-1}.get(oi["tag"],0)
    mods={}
    def add(name,side,role,metrics,available=True,partial=False,**extra):
        mods[name]=dict(side=side if available else 0,role=role,metrics=metrics,available=available,partial=partial,**extra)
    # Independent evidence for entry routing, geometry, and context.
    add("Five Elements",sign(dflow+obi+sign(p["z"] or 0)), "готовність",dict(delta=p["flow"],vol=p["volume"],oi=oi["oi_pct"],basis=p["basis"],stable=f["stable"]),partial=True)
    add("Engine",0,"вибір сетапу",{},partial=True)
    add("Avenger",direction(avgfast[-1],avslow[-1]),"тренд і відкат",dict(fast=avgfast[-1],slow=avslow[-1]))
    add("Boxer",sign(px-wm),"межі вартості",dict(W=[wm-wr,wm,wm+wr],M=[mm-mr,mm,mm+mr],Q=anchors.get("Q")),partial=True)
    add("Delta",dflow,"підтвердження потоку",dict(delta=p["delta"],cumulative=p["cumulative"]),partial=True)
    add("Channel",sign(local["slope"]) if local else 0,"локація / тренд",local or {},bool(local))
    add("Grid",0,"геометрія",dict(pivots=len(piv)))
    add("ABC",0,"ціль / стоп",dict(pivots=len(piv)))
    add("Squeeze",sign(p["z"] or 0) if d["trend"]["squeeze"]!="RELEASE" else 0,"пробій",dict(state=d["trend"]["squeeze"],basis_z=p["z"],samples=p["basis_samples"],required=C.MIN_BASIS_SAMPLES),p["z"] is not None,True)
    add("Bender",sign(ema(money,C.DELTA_MA)[-1]),"імпульс",dict(pressure=money[-1],vector=p["vector"],divergence=delta_div),partial=True)
    add("Multiverse",sign(stack),"узгодженість VWAP",dict(anchors=anchors,stack=stack),len(anchors)>=3,len(anchors)<6)
    add("Ranger",sign(px-f["mid"]),"межі дня / тижня",dict(D=[f["mid"]-r,f["mid"],f["mid"]+r],W=[wm-wr,wm,wm+wr]))
    spread=pstdev(list(anchors.values())) if len(anchors)>1 else 0
    add("Golden Vein",sign(px-vein),"режим",dict(value=vein,bands=[vein+sign*k*spread for k in C.VEIN_BANDS for sign in (-1,1)],dispersion=spread),len(anchors)>=3,len(anchors)<6)
    add("Q",direction(rma[-1],qtrail[-1]),"моментум",dict(rsi=rma[-1],trail=qtrail[-1]),partial=True)
    add("Control",sign(px-f["profile"]["POC"]),"рівні",dict(levels=f["controls"]),partial=True)
    add("Coin X",relative_side,"сила відносно BTC",dict(relative_pct=relative*100,stable=f["stable"],breadth=d["macro"]["breadth"]),partial=True)
    add("Dominator",relative_side,"відносна сила",dict(returns=breadth.get("returns",{}),relative_pct=relative*100))
    add("Advanced RSI",rsbias,"моментум",dict(rsi=rs[-1],ma=rma[-1],hist=rs[-1]-rma[-1],divergence=divergence(bars,rs)),partial=True)
    add("Heavy Delta",sign(dflow+(ob["side"] if ob else 0)),"зона / поглинання",dict(block=ob,divergence=delta_div,delta=money[-1]),partial=True)
    add("Crypto Trend",sign(d["macro"]["btc"]+d["macro"]["eth"]+d["macro"]["sol"]+d["macro"]["ethbtc"]),"режим",d["macro"],partial=True)
    add("Sessions",sign(px-mean([v[2] for v in f["sessions"].values()])) if f["sessions"] else 0,"сесійна реакція",f["sessions"],bool(f["sessions"]))
    add("Advanced Open Interest",obi,"позиціонування",oi,oi["valid"])
    add("Haze",haze,"напрямок",dict(con=conv,mean=base,cloud=[cloud_lo,cloud_hi],shift=shift),len(bars)>=c+shift)
    mtf={label:sum(split(t)[0]-split(t)[1] for t in seq[-C.DELTA_LENGTH:]) for label,seq in zip(("M1","M5","M15","H1","H4"),(f["m1"],bars,f["m15"],h1,h4))}
    add("Ultimate",sign(sum(sign(x) for x in mtf.values())),"MTF потік",dict(delta=money[-1],divergence=delta_div,mtf=mtf),partial=True)
    add("Waves",wb,"розворот / імпульс",dict(wave=wave[-1],signal=sig[-1],cross=crossing(wave,sig),money=money[-1],extreme=min(wave[-C.SUITE_CONFIRMATION-1:])<=-C.SUITE_WAVE_EXTREME or max(wave[-C.SUITE_CONFIRMATION-1:])>=C.SUITE_WAVE_EXTREME,low=min(wave[-C.SUITE_CONFIRMATION-1:]),high=max(wave[-C.SUITE_CONFIRMATION-1:]),divergence=wave_div),partial=True)
    add("Detector",sign(p["cumulative"]),"потік Spot/Perp",dict(spot=p["spot"],volume=p["volume"],spike=p["spike"]),partial=True)
    add("Mars",mars,"поворот моментуму",dict(ma=rma[-1],signal=rm[-1],cross=crossing(rma,rm),divergence=divergence(bars,rma)),partial=True)
    add("Levels",sign(px-anchors["D"]),"свіжі рівні",dict(fresh=sum(x["touch_count"]==0 for x in d["vwap"]["history"])))
    add("ADX",di,"сила тренду",dict(adx=strength[-1],plus=plus[-1],minus=minus[-1],rising=strength[-1]>strength[-2],strong=strength[-1]>=C.SUITE_ADX_MIN))
    add("Platinum",sign(sum((dflow,dtrend,wb,mars,rsbias,haze,sign(px-anchors["D"])))),"конфлюенція",dict(votes=[dflow,dtrend,wb,mars,rsbias,haze,sign(px-anchors["D"])]),partial=True)
    add("Seasonality Match",hist["bias"],"ранжування часу",hist,hist["samples"]>=C.SUITE_SEASON_SAMPLES,True)
    add("Doji",delta_div["regular"] or sign(money[-1]-money[-2]) if doji else 0,"реакція",dict(active=doji),True,True)
    add("MoniThor",monitor.get("side",0),"порівняння OI / обсягу",dict(markets=mon),bool(monitor.get("valid")),True)
    add("Swing Volume Profile",sign(px-levels["POC"]),"структурна зона",levels)
    add("Zen",sign(dtrend+dflow+haze),"дозвіл напрямку",dict(trend=dtrend,flow=dflow,haze=haze),partial=True)
    assert set(mods)==set(CATALOG)
    def series(values):
        # Store availability timestamp at close, not at open.
        return [[b.t+300,v] for b,v in zip(bars[-n:],values[-n:])]
    haze_con=[midrange(bars[:i+1],a) for i in range(len(bars))]
    haze_mean=[midrange(bars[:i+1],b) for i in range(len(bars))]
    haze_cloud1=[(u+v)/2 for u,v in zip(haze_con,haze_mean)]
    haze_cloud2=[midrange(bars[:i+1],c) for i in range(len(bars))]
    curves={"Haze Con":series(haze_con),"Haze Mean":series(haze_mean),
            "Haze Cloud A":series(haze_cloud1),"Haze Cloud B":series(haze_cloud2),
            "Avenger швидка":series(avgfast),"Avenger повільна":series(avslow),"Delta":series(money),
            "Advanced RSI":series(rs),"RSI MA":series(rma),"Q":series(qtrail),"Q RSI":series(rma),
            "Waves":series(wave),"Wave signal":series(sig),"Mars":series(rma),"Mars signal":series(rm),
            "ADX":series(strength),"+DI":series(plus),"-DI":series(minus),
            "Bender":series(ema(money,C.DELTA_MA)),"Ultimate":series(money)}
    from zenalgo_fvg import active_gaps
    fvg=[dict(lo=lo,hi=hi,side=s,start=t,end=f["now"]) for source in (f["m15"],h1)
         for lo,hi,s,t in active_gaps(source)]
    return dict(modules=mods,curves=curves,blocks=blocks,fvg=fvg,volume_profile=vp,
                swing=levels,channel=local,channel_start=f["m15"][local["a"][0]].t if local and 0<=local["a"][0]<len(f["m15"]) else None,
                channel_end=f["m15"][-1].t if local else None,channel_step=900,session_bounds=f.get("session_bounds",{}),
                chart_asof=bars[-1].t+300)

# Each strategy has independent location + trigger. The common safety/economics
# checks still apply. A single executed fill belongs to only one winning route.
ROUTE_MODULES={
 "Five Elements":("Five Elements","Engine","Delta","Advanced Open Interest","Zen"),
 "Avenger Flow":("Avenger","Multiverse","Delta","Bender","Golden Vein"),
 "Sniper Entry":("Sessions","Detector","Bender","Doji","Levels"),
 "Breakout Expansion":("Squeeze","Control","Platinum","Boxer","Channel"),
 "Market Regime":("Coin X","Dominator","Crypto Trend","Golden Vein","MoniThor","Seasonality Match"),
 "Starter":("Levels","ADX","Channel","Grid","ABC"),
 "Trend Rider":("Haze","ADX","Ranger","Avenger","Channel"),
 "Momentum Scalp":("Waves","Mars","Advanced RSI","Q","Doji"),
 "Swing Map":("Boxer","Control","ADX","Swing Volume Profile","Grid","ABC"),
 "Orderflow":("Heavy Delta","Ultimate","Advanced Open Interest","Delta","Detector","Crypto Trend")
}
# A sensitivity check only. Never use family_mean as a routing score.
SOURCE_FAMILY={"Coin X":"relative","Dominator":"relative",
               "Q":"rsi","Mars":"rsi","Advanced RSI":"rsi"}


def route_support(suite,name,s):
    modules=suite["modules"]
    names=ROUTE_MODULES[name]
    strict_waves=os.environ.get('MOON_ROUTE_WAVES_AVAILABILITY')=='1'
    def available(k):
        if strict_waves and k=='Waves':
            m=modules.get(k)
            return (isinstance(m,dict) and m.get('available') is True and
                    type(m.get('side')) is int and m['side'] in (-1,0,1))
        return modules[k]['available']
    evidence={k:modules[k]["side"]*s for k in names if available(k) and k not in ("Grid","ABC","Engine")}
    # Missing data and neutral indicators are disclosed; never manufacture a vote.
    families={}
    for key,vote in evidence.items():
        families.setdefault(SOURCE_FAMILY.get(key,key),[]).append(vote)
    grouped=[sum(v)/len(v) for v in families.values()]
    return dict(score=div(sum(evidence.values()),len(evidence)),evidence=evidence,
                family_mean=sum(grouped)/len(grouped) if grouped else None,
                family_count=len(grouped))


def momentum_waves(module, side):
    """Missing or malformed Waves evidence must affect Momentum alone."""
    metrics=module.get('metrics') if isinstance(module,dict) and module.get('available') is True else None
    if not isinstance(metrics,dict):metrics={}
    cross=metrics.get('cross')
    extreme=metrics.get('low' if side>0 else 'high')
    money=metrics.get('money')
    def numeric(x):
        if type(x) not in (int,float):return False
        try:return isfinite(x)
        except (OverflowError,TypeError):return False
    return (numeric(cross) and cross==side,
            numeric(extreme) and extreme*side<=-C.SUITE_WAVE_EXTREME,
            numeric(money) and money*side>0)


def extra_routes(x,suite,side,regime,trace=None):
    from zenalgo_checks import check
    m=suite["modules"]
    def aligned(name): return m[name]["available"] and m[name]["side"]==side
    def metric(name,key): return m[name]["metrics"].get(key)
    adx=aligned("ADX") and metric("ADX","strong") and metric("ADX","rising")
    strict_waves=os.environ.get('MOON_ROUTE_WAVES_AVAILABILITY')=='1'
    if strict_waves:
        cross,extreme,wave_money=momentum_waves(m.get('Waves'),side)
    else:
        cross=metric("Waves","cross")==side
        extreme=(metric("Waves","low")<=-C.SUITE_WAVE_EXTREME if side>0 else metric("Waves","high")>=C.SUITE_WAVE_EXTREME)
    value=x["value"]; level=x.get("level"); rev=x["reversal"]; pull=x["pullback"]
    trend=x["trend"]; pressure=x["pressure"]; quiet=not x["steep_against"]
    out=[]
    check(out,trace,"Starter","PBV",level,pressure=pressure,adx=adx,level=level,
          shift=x["shift"],channel=trend or aligned("Channel"))
    check(out,trace,"Trend Rider","PBV",value,pressure=pressure,trend=trend,pull=pull,
          value=value,haze=aligned("Haze"),adx=adx,avenger=aligned("Avenger"))
    check(out,trace,"Momentum Scalp","CV",rev,pressure=pressure,slope=quiet,reverse=rev,
          cross=cross,extreme=extreme,mars=aligned("Mars"),rsi=aligned("Advanced RSI"),
          qqe=aligned("Q"),money=wave_money if strict_waves else metric("Waves","money")*side>0)
    check(out,trace,"Swing Map","PBV",x.get("swing"),pressure=pressure,trend=trend,
          pull=pull,swing=x.get("swing"),adx=adx,boxer=aligned("Boxer"),control=aligned("Control"))
    check(out,trace,"Orderflow","PBV" if trend else "CV",x.get("orderflow"),pressure=pressure,
          slope=quiet,flow_zone=x.get("orderflow"),shift=x["shift"],ultimate=aligned("Ultimate"),
          oi=aligned("Advanced Open Interest"),heavy=aligned("Heavy Delta"))
    check(out,trace,"Market Regime","PBV",value,pressure=pressure,regime=regime["mode"]=="ALIGNED",
          trend=trend,pull=pull,value=value,coin=aligned("Coin X"),crypto=aligned("Crypto Trend"),
          vein=aligned("Golden Vein"))
    check(out,trace,"Swing Map","CV",x.get("swing"),pressure=pressure,slope=quiet,reverse=rev,
          swing=x.get("swing"),div=x["divergence"],di=aligned("ADX"),counter=not trend)
    return out
