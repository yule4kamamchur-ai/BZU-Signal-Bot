"""Mathematical route witness from coherent deterministic OHLCV, not market evidence."""
import random
import unittest
from zenalgo_suite import compute,extra_routes
from zenalgo_systems import pressure,triggers,sessions
from zenalgo_engine import atr
from zenalgo_frames import roll
from zenalgo_delta import Bar
from zenalgo_profile import Profile
from zenalgo_vwap import weighted
import zenalgo_config as C


def witnesses():
    # Fixed finite, deterministic construction. Indices found only on
    # synthetic paths and never fit to observed market performance.
    r=random.Random(111)
    for i in range(2227):
        p=100; bars=[]; shift=r.randrange(2,7);drop=r.uniform(.05,.9);rebound=r.uniform(.05,3)
        for j in range(160):
            o=p
            change=r.uniform(-.4,.4) if j<120 else (-drop+r.uniform(-.25,.25) if j<160-shift else rebound+r.uniform(-.1,.1))
            p=max(1,p+change)
            bars.append(Bar(j*300+1798752000,o,max(o,p)+.1,min(o,p)-.1,p,1 if j<160-shift else 30))
        if i in (260,2226):yield i,bars


def detect(bs,side,trend):
    # Exact mirror; coherent M1 subdivisions recover original 5m OHLCV.
    bs=bs if side==1 else [Bar(b.t,200-b.o,200-b.l,200-b.h,200-b.c,b.v) for b in bs]
    m=[]
    for b in bs:
        for j in range(5):
            o=b.o+(b.c-b.o)*j/5;c=b.o+(b.c-b.o)*(j+1)/5
            m.append(Bar(b.t+j*60,o,b.h if j==4 else max(o,c),b.l if j==4 else min(o,c),c,b.v/5))
    h=roll(bs,3600,300);h4=roll(h,14400,3600);m15=roll(bs,900,300)
    mid,var=weighted([b for b in m if b.t//86400==m[-1].t//86400])
    levels=Profile(m15).levels()
    f=dict(m1=m,m5=bs,m15=m15,h1=h,h4=h4,now=bs[-1].t+300,spot={},mid=mid,sd=var**.5,atr=atr(bs),sessions=sessions(m),controls={},profile=levels,stable=1)
    px=bs[-1].c
    d=dict(price=px,trend=dict(avg=px,squeeze='NONE'),oi=dict(tag='NEUTRAL',valid=False,oi_pct=0),macro=dict(breadth=0,btc=0,sol=0,eth=0,ethbtc=0),
      vwap=dict(anchors={'D':mid,'W':weighted(m)[0]},history=[],daily_open=m[0].o,monday=[]),profile=dict(D=dict(developing=levels),naked=[]),channel=None,fvg=[])
    p=pressure(f)
    suite=compute(d,f,p,dict(d['vwap']['anchors'],M=weighted(h)[0]),mid,0,None)
    f['suite']=suite
    trace={}
    out,_,e=triggers(d,f,p,side,trend,C.NEAR_ATR*f['atr'],0,trace)
    out+=extra_routes(e,suite,side,dict(mode='DEFENSIVE'),trace)
    return out,trace,suite['modules'],f['sessions']


class RouteFeasibility(unittest.TestCase):
    def test_actual_mathematical_witness_on_each_side(self):
        examples=dict(witnesses())
        for side in (1,-1):
            for index,name,family,trend in ((260,'Sniper Entry','PBV',True),(2226,'Momentum Scalp','CV',False)):
                with self.subTest(side=side,route=name):
                    out,trace,mods,sessions_=detect(examples[index],side,trend)
                    self.assertIn(dict(family=family,missing=[]),trace[name])
                    self.assertTrue(any(x[0]==name and x[1]==family for x in out))
                    if name=='Sniper Entry':
                        self.assertTrue('EU' in sessions_ or 'US' in sessions_)
                    else:
                        self.assertEqual(mods['Waves']['metrics']['cross'],side)
                        self.assertGreater(mods['Waves']['metrics']['money']*side,0)
                        self.assertTrue(all(mods[k]['side']==side for k in ('Mars','Advanced RSI','Q')))


if __name__=='__main__':unittest.main()
