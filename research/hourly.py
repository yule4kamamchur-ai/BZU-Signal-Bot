"""Restricted OHLCV family experiment, NOT a substitute for M1 system validation."""
import json,sys,hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from research.download import load
from research.replay import Book
from zenalgo_delta import Bar
from zenalgo_data import heikin
from zenalgo_suite import adx,rsi
import zenalgo_config as C

def features(bars,ha):
    real=pd.DataFrame([vars(b) for b in bars])
    view=heikin(bars) if ha else bars
    df=pd.DataFrame([vars(b) for b in view])
    c,h,l,v=df.c,df.h,df.l,df.v
    day=real.t//86400
    vw=((real.h+real.l+real.c)/3*v).groupby(day).cumsum()/v.groupby(day).cumsum()
    atr=(pd.concat([real.h,real.c.shift()],axis=1).max(axis=1)-pd.concat([real.l,real.c.shift()],axis=1).min(axis=1)).rolling(14).mean()
    strength,_,_=adx(view,14)
    rs=pd.Series(rsi(c.tolist(),14))
    ma=c.rolling(100).mean()
    ema=c.ewm(span=13,adjust=False).mean()
    vol=v/v.shift().rolling(20).mean()
    rng=(h-l).replace(0,np.nan)
    flow=((c-df.o)/rng*v).rolling(14).sum()
    out=[]
    for s in (1,-1):
        edge=(h.rolling(24).max() if s>0 else l.rolling(24).min()).shift()
        opposite=l if s>0 else h
        trend=((c-ma)*s>0)&((ema-ma)*s>0)
        breakout=(c-edge)*s>0
        pull=(opposite-vw)*s<=0
        recovered=((c-vw)*s>0)&((c-df.o)*s>0)
        extreme=(rs.shift()<=30 if s>0 else rs.shift()>=70)
        cv=extreme&((rs-rs.shift())*s>0)&recovered&((opposite-opposite.shift())*s<0)
        signals={'TV':trend&breakout&(vol>=1.1)&(flow*s>0),
                 'PBV':trend&pull&recovered&(flow*s>0)&~breakout,
                 'CV':cv&~trend}
        anchor=real.l.rolling(3).min() if s>0 else real.h.rolling(3).max()
        high=real.h.rolling(48).max();low=real.l.rolling(48).min()
        # Fixed, predeclared range extension from closed bars only.
        target=(high if s>0 else low)+s*.618*(high-low)
        for family,mask in signals.items():
            for i in np.flatnonzero(mask):
                if i>=200 and i+1<len(bars):
                    out.append((i+1,s,family,anchor[i],target[i],atr[i],strength[i],vol[i]))
    return out,vw.to_numpy(),atr.to_numpy()

def main(root, forward_only=False):
    meta=json.loads((root/'manifest-60.json').read_text())
    specs=json.loads(Path('docs/modernization/specs.json').read_text())
    data={};events={};fund={};features_cache={}
    for k in C.SYMBOLS:
        raw,q=load(root,k,meta['start'],meta['end'],3600)
        if q['missing'] or q['duplicates'] or q not in meta["assets"]:raise ValueError(k)
        data[k]=bars=[Bar(*r) for r in raw]
        fund[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        times=sorted(fund[k])
        if times[0]>meta['start'] or times[-1]<meta['end']-28800 or max(b-a for a,b in zip(times,times[1:]))>28800:raise ValueError('funding gap '+k)
        for ha in (False,True):
            signals,vw,atr=features(bars,ha)
            features_cache[k]=vw,atr
            for i,*signal in signals: events.setdefault((ha,i),[]).append((k,*signal))
    n=len(bars);train=int(n*.6);test=int(n*.8)
    def run(lo,hi,params,stress=False):
        ha,min_adx,buffer=params;b=Book()
        def quote(k,x):
            q=specs[k]
            half=max(q['tick'],x*.0002)/2*(2 if stress else 1)
            return dict(q,price=x,bid=x-half,ask=x+half,fee=max(q["fee"],C.TAKER_FALLBACK) if stress else q["fee"])
        for i in range(lo+1,hi):
            # Decisions use the previous completed hour, fills use the next real open.
            for k,s,family,anchor,target,a,adx_,vol in sorted(events.get((ha,i),[]),key=lambda e:-e[-1]):
                if family!='CV' and adx_<min_adx:continue
                bar=data[k][i];px=bar.o
                sl=anchor-s*a*buffer
                if s*(px-sl)<=0 or s*(target-px)<=0 or min(target,sl)<=0:continue
                sl=px-s*max(abs(px-sl),px*C.MIN_STOP_PCT)
                b.enter(k,bar.t,dict(side=s,sl=sl,tp=target,system="H1",family=family),quote(k,px))
            for k in list(b.open):
                bar=data[k][i];vw,atr=features_cache[k]
                trail=vw[i]-b.open[k]['side']*C.ATR_BUFFER*atr[i]
                b.advance(k,bar,quote(k,bar.o),fund[k].get(bar.t,0),trail,3600)
            b.mark()
        return b
    def score(b):return b.cash-C.START-b.mdd if len(b.closed)>=30 else -1e9
    configs=[(ha,a,C.ATR_BUFFER) for ha in (False,True) for a in (0,15,20,25)]
    if forward_only:
        # Expansion and refit are confined to the development portion.
        # No final holdout trades or their outcomes are read for selection.
        folds=[];aggregate=[];baseline=[]
        for left,right in zip((int(n*.4),int(n*.5),train,int(n*.7)),(int(n*.5),train,int(n*.7),test)):
            fitted={p:run(200,left,p) for p in configs}
            chosen=max(fitted,key=lambda p:score(fitted[p]))
            if score(fitted[chosen])<=-1e9:raise ValueError("insufficient training events")
            v=run(left,right,chosen)
            ref=run(left,right,(False,C.SUITE_ADX_MIN,C.ATR_BUFFER))
            aggregate.extend(v.closed);baseline.extend(ref.closed)
            folds.append(dict(train=[200,left],validation=[left+1,right],chosen=chosen,
                              training_trades=len(fitted[chosen].closed),model=v.stats(),reference=ref.stats()))
        from zenalgo_audit import summary
        result=dict(scope="H1 only. Expanding development folds. Positions do not cross fold boundaries. Open PnL excluded and reported separately. No holdout retuning.",
                    folds=folds,closed_model=summary(aggregate),closed_reference=summary(baseline))
        Path("docs/modernization/WALK_FORWARD.json").write_text(json.dumps(result,indent=2,allow_nan=False))
        return
    train_runs={p:run(200,train,p) for p in configs}
    ha,a,_=max(train_runs,key=lambda p:score(train_runs[p]))
    for p in [(ha,max(0,a+j),b) for j in (-2,0,2) for b in (.45,.55,.65)]:
        if p not in train_runs:train_runs[p]=run(200,train,p)
    winner=max(train_runs,key=lambda p:score(train_runs[p]))
    base=(False,C.SUITE_ADX_MIN,C.ATR_BUFFER)
    folds=[(train,(train+test)//2),((train+test)//2,test)]
    def outcomes(p):
        f=[run(l,h,p).stats() for l,h in folds]
        held=run(test,n,p);stress=run(test,n,p,True)
        xs=[x["net"] for x in held.closed]
        # Resample contiguous trade blocks. Descriptive only.
        interval=None
        if len(xs)>=30:
            gen=np.random.default_rng(29)
            samples=np.array(xs)[(gen.integers(0,len(xs),(1000,(len(xs)+4)//5,1))+np.arange(5))%len(xs)]
            interval=np.quantile(samples.reshape(1000,-1)[:,:len(xs)].mean(axis=1),[.025,.975]).tolist()
        from zenalgo_audit import summary,dimensions
        return dict(params=p,folds=f,test=held.stats(),stress=stress.stats(),expectancy_ci=interval,
                    families={f:summary([x for x in held.closed if x['signal']['family']==f]) for f in ('TV','PBV','CV')},
                    by_group=dimensions(held.closed))
    result=dict(scope='H1 OHLCV family probes only. 3-bar structural stop, 48h extension. Not the production M1 engine. Fresh 100 USDT per split, unrealized shown separately.',
                costs='Fixed observed fee schedule, model spread max(1 tick,2bp), 2bp slippage each way plus historical funding. Stress doubles spread and charges at least 6bp per side.',
                fields=['HA_signals_only','ADX_floor','ATR_buffer'],ranges=[200,train,test,n],
                train={str(p):[len(b.closed),round(b.cash-C.START,4),round(b.mdd,4)] for p,b in train_runs.items()},
                selection='train net minus MDD, >=30 closes. Frozen forward validation over two time blocks. Final OOS not used for tuning.',
                reference=outcomes(base),selected=outcomes(winner),activation=False)
    Path('docs/modernization/H1.json').write_text(json.dumps(result,indent=2,allow_nan=False))
if __name__=='__main__':main(Path(sys.argv[1]),"--forward-only" in sys.argv)
