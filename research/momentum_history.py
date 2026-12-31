"""M5 timing study only. No OI, tape, entry or PnL inferred from candles."""
from collections import Counter, defaultdict
from pathlib import Path
import sys,json
from research.download import load
from zenalgo_channel import swings
from zenalgo_delta import Bar,split
from zenalgo_events import money_flow,momentum
from zenalgo_frames import roll
from zenalgo_suite import q_trail,ema,rsi,crossing,sign,div
import zenalgo_config as C

def study(bars,end,days=(30,90,180,365)):
    m15=roll(bars,900,300)
    rs=rsi([b.c for b in bars],C.SUITE_RSI_LENGTH)
    avg=ema(rs,C.SUITE_RSI_SMOOTH)
    mars=ema(avg,C.SUITE_RSI_SMOOTH)
    tp=[(b.h+b.l+b.c)/3 for b in bars]
    mid=ema(tp,C.SUITE_WAVE_FAST)
    dev=ema([abs(v-u) for v,u in zip(tp,mid)],C.SUITE_WAVE_FAST)
    wave=ema([div(v-u,C.WAVE_SCALE*w) for v,u,w in zip(tp,mid,dev)],C.SUITE_WAVE_SLOW)
    sig=ema(wave,C.SUITE_WAVE_SIGNAL)
    mf=dict(money_flow(bars))
    trail=q_trail(avg)
    signed=[buy-sell for buy,sell,_ in map(split,bars)]
    windows={d:Counter() for d in days}
    seq=defaultdict(dict)
    slope=None
    for i in range(287,len(bars)):
        stamp=bars[i].t+300
        if stamp%900==0:
            j=(stamp-m15[0].t)//900
            fit=m15[max(0,j-96):j-2]
            pts=swings(fit)
            pairs=[[x for x in pts if x[2].endswith(label)][-2:] for label in 'HL']
            pair=max((p for p in pairs if len(p)==2),key=lambda p:p[-1][0],default=None)
            slope=(pair[1][1]-pair[0][1])/(pair[1][0]-pair[0][0]) if pair else None
        tr=sum(max(b.h,a.c)-min(b.l,a.c) for a,b in zip(bars[i-C.ATR_LENGTH:i],bars[i-C.ATR_LENGTH+1:i+1]))
        tilt=slope*C.ATR_LENGTH/tr if tr and slope is not None else None
        wc=crossing(wave[i-1:i+1],sig[i-1:i+1])
        mc=crossing(avg[i-1:i+1],mars[i-1:i+1])
        daily=Counter(m5=1)
        if abs(wave[i])>=C.SUITE_WAVE_EXTREME:
            daily['extreme']+=1
            if tilt is not None and abs(tilt)<=C.CHANNEL_TILT:daily['flat_extreme']+=1
        for side in (-1,1):
            for window in (1,2,3,5):
                a=seq[side,window]
                momentum(a,stamp,side,tilt,wave[i],wc,mc,sign(rs[i]-avg[i]),mf[stamp],mf[stamp-300],window)
                if any(path.get('timing')==stamp for path in a.get('paths',())):
                    key=str(window)
                    daily['timing'+key]+=1
                    q=side*(avg[i]-trail[i])>0
                    money=side*sum(signed[i+1-C.DELTA_LENGTH:i+1])>0
                    daily['q'+key]+=q
                    daily['money'+key]+=money
                    daily['both'+key]+=q and money
        for d,c in windows.items():
            if end-86400*d<stamp<=end:c.update(daily)
    return windows

if __name__=='__main__':
    root=Path('history');root.mkdir(exist_ok=True)
    end=int(sys.argv[1])//86400*86400
    total=defaultdict(Counter);report={}
    for k in C.SYMBOLS:
        raw,info=load(root,k,end-366*86400,end,300)
        first=end
        for b in reversed(raw):
            if b[0]+300!=first:break
            first=b[0]
        days=[d for d in (30,90,180,365) if end-first>=(d+1)*86400]
        print('WINDOWS6',k,info['missing'],info['duplicates'],first,days,flush=True)
        if info['duplicates'] or not days:continue
        out=study([Bar(*b) for b in raw if b[0]>=end-(max(days)+1)*86400],end,days)
        for d,counts in out.items():total[d].update(counts)
        report[k]=dict(source=info,windows=out)
        print('SERIES',k,out[max(days)],flush=True)
    print('TIMING',end,json.dumps(total))
    (root/'timing.json').write_text(json.dumps(dict(end=end,assets=report,total=total),indent=2))
