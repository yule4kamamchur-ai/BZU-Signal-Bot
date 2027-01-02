from dataclasses import replace
from random import Random
import unittest

import zenalgo_suite as suite
from zenalgo_channel import channel
from zenalgo_delta import Bar, split
from zenalgo_engine import atr
from zenalgo_math import zscore
from zenalgo_systems import elements, sign
from research.core16 import math16 as ref


def mirror(bars):
    return [Bar(x.t, 200-x.o, 200-x.l, 200-x.h, 200-x.c, x.v) for x in bars]


def flat():
    return [Bar(i*300, 100, 101, 99, 100, 10) for i in range(17)]


def fixture():
    rng = Random(3)
    p = 100
    bars = []
    for i in range(96):
        o = p
        p += rng.choice([-2, -1, 0, 1, 2])
        bars.append(Bar(300*i, o, max(o,p)+1, min(o,p)-1, p, 10+i))
    return bars


def native(bars):
    xs = [b.c for b in bars]
    ema = suite.ema
    rs = suite.rsi(xs, 14)
    avg = ema(rs, 5)
    tp = [(b.h+b.l+b.c)/3 for b in bars]
    err = [x-y for x,y in zip(tp, ema(tp,10))]
    dev = ema(list(map(abs, err)),10)
    wave = ema([suite.div(x,.015*d) for x,d in zip(err,dev)],21)
    delta = sum(a-b for a,b,_ in map(split,bars[-14:]))
    return dict(ema=ema(xs,13)[-1]-ema(xs,56)[-1], rsi=rs[-1]-avg[-1],
                trail=avg[-1]-suite.q_trail(avg)[-1], waves=wave[-1]-ema(wave,4)[-1],
                momentum=avg[-1]-ema(avg,5)[-1], atr=atr(bars),
                proxy=delta/sum(b.v for b in bars[-14:]))


class Bounds(unittest.TestCase):
    def test_divergences(self):
        for name, direction in (("regular",1),("hidden",-1)):
            bars = flat()
            bars[4] = replace(bars[4],h=104)
            bars[5] = replace(bars[5],l=96)
            bars[12] = replace(bars[12],h=104+direction)
            bars[13] = replace(bars[13],l=96-direction)
            values = [0]*17
            for i in (12,13):
                values[i] = direction*(-1 if i==12 else 1)
                for b,v,s in [(bars,values,-1),(mirror(bars),[-x for x in values],1)]:
                    self.assertEqual(suite.divergence(b,v)[name], -1 if i==13 else s)
                    self.assertEqual(ref.divergences(b,v)[name], "CONFLICT" if i==13 else s)
            values[12] = 0
            self.assertEqual(ref.divergences(bars, values)[name], 1)

    def test_channel(self):
        bars = flat()
        self.assertIsNone(ref.slope(bars))
        bars[3] = replace(bars[3],h=102,l=98)
        bars[10] = replace(bars[10],h=105)
        for row in (bars, mirror(bars)):
            self.assertEqual(ref.slope(row), channel(row)["slope"])
        bars[10] = replace(bars[10],l=94)
        self.assertNotEqual(channel(bars)["slope"], -channel(mirror(bars))["slope"])
        for row in (bars, mirror(bars)):
            self.assertEqual(ref.slope(row), "CONFLICT")
            row[-1] = replace(row[-1],h=300)
            self.assertEqual(ref.slope(row), "CONFLICT")

    def test_warmup(self):
        bars = fixture()
        self.assertIsNone(ref.indicators(bars[-41:]))
        self.assertIsNone(ref.indicators(bars[:70]+bars[71:]))
        self.assertIsNone(ref.indicators(bars+[bars[-1]]))
        for n in (42,55,56,95,96):
            row = bars[-n:]
            values = ref.indicators(row)
            for key,value in native(row).items():
                self.assertAlmostEqual(values[key],value,places=9)
        self.assertLess(ref.indicators(bars[-42:])["ema"], 0)
        self.assertGreater(ref.indicators(bars)["ema"], 0)
        self.assertEqual(ref.indicators(bars[-42:])["atr"],ref.indicators(bars)["atr"])
        self.assertEqual(ref.indicators(bars[-42:])["proxy"],ref.indicators(bars)["proxy"])

    def test_units(self):
        bars = fixture()
        a = ref.indicators(bars)
        b = ref.indicators([Bar(x.t,x.o*10,x.h*10,x.l*10,x.c*10,x.v*100) for x in bars])
        c = ref.indicators(mirror(bars))
        for k in a:
            self.assertAlmostEqual(b[k],a[k]*(10 if k in ("atr","ema") else 1))
            self.assertAlmostEqual(c[k],a[k]*(1 if k=="atr" else -1))
        uniform = [Bar(x.t,100,100,100,100,0) for x in bars]
        d = ref.indicators(uniform)
        self.assertIsNone(d.pop("proxy"))
        self.assertEqual(set(d.values()),{0})

    def test_basis(self):
        for n in (23,24,29,30,31):
            prior = list(range(n))
            self.assertEqual(ref.zscore(35,prior) is None, n<24)
            self.assertAlmostEqual(zscore(35,prior),ref.zscore(35,prior))
        for prior in ([1]*30,list(range(23))+[None]*7):
            self.assertIsNone(ref.zscore(2,prior))
            self.assertIsNone(zscore(2,prior))

    def test_false_value_vote(self):
        p = dict(volume=0,delta=0,cumulative=0,basis=None,vector="")
        def points(value):
            return elements(p,dict(tag="UNKNOWN"),None,0,0,value,0,1)["score"]
        for scale in (.001,1,100000):
            px,mid,tick = (.1+.2)*scale,.3*scale,.001*scale
            self.assertEqual(points(sign(px-mid)),10)
            self.assertEqual(points(ref.price_side(px,mid,tick)),0)
            for s in (-1,1):
                self.assertEqual(ref.price_side(px+s*tick,mid,tick),s)
        self.assertIsNone(ref.price_side(1,1,0))
        self.assertIsNone(ref.price_side(1,1,1e-16))


    def test_finite_and_chronological_input_is_unknown(self):
        bars=fixture()
        for bad in (float('nan'),float('inf'),-float('inf'),10**1000,True):
            for field in ("o","h","l","c","v"):
                with self.subTest(bad=str(bad)[:30],field=field):
                    row=[*bars[:50],replace(bars[50],**{field:bad}),*bars[51:]]
                    self.assertIsNone(ref.indicators(row))
                    self.assertEqual(ref.divergences(row,[0.]*len(row)),
                                     {"regular":None,"hidden":None})
                    self.assertIsNone(ref.slope(row))
            self.assertIsNone(ref.price_side(bad,1,.1))
            self.assertIsNone(ref.price_side(1,bad,.1))
            self.assertIsNone(ref.price_side(1,1,bad))
            self.assertIsNone(ref.zscore(bad,list(range(30))))
            prior=list(range(30));prior[12]=bad
            self.assertIsNone(ref.zscore(32,prior))
            values=[0.]*len(bars);values[50]=bad
            self.assertEqual(ref.divergences(bars,values),{"regular":None,"hidden":None})
        for row in (bars[:50]+bars[51:],bars[:50]+[bars[49]]+bars[50:],
                    bars[:50]+[bars[51],bars[50]]+bars[52:]):
            self.assertEqual(ref.divergences(row,[0.]*len(row),seconds=300),
                             {"regular":None,"hidden":None})
            self.assertIsNone(ref.slope(row,seconds=300))
        self.assertIsNone(ref.zscore(1e308,[1e308]*30))
        self.assertIsNone(ref.zscore(2,[-1e308,1e308]*15))
        huge=[Bar(x.t,1e308,1e308,1e308,1e308,1e308) for x in bars]
        self.assertIsNone(ref.indicators(huge))

    def test_explicit_cutoff_and_prefix_length_not_convergence(self):
        bars=fixture()
        cutoff=bars[-1].t+300
        original=ref.indicators(bars,cutoff=cutoff)
        self.assertIsNotNone(original)
        self.assertIsNone(ref.indicators(bars,cutoff=cutoff-1))
        after=bars+[replace(bars[-1],t=bars[-1].t+300)]
        self.assertIsNone(ref.indicators(after,cutoff=cutoff))
        self.assertEqual(ref.indicators([b for b in after if b.t+300<=cutoff],
                                        cutoff=cutoff),original)
        self.assertIsNone(ref.indicators(bars[-41:],cutoff=cutoff))
        self.assertLess(ref.indicators(bars[-42:],cutoff=cutoff)["ema"],0)
        self.assertGreater(original["ema"],0)
        self.assertEqual(ref.divergences(after,[0.]*len(after),seconds=300,cutoff=cutoff),
                         {"regular":None,"hidden":None})
        self.assertIsNone(ref.slope(after,seconds=300,cutoff=cutoff))

    def test_subnormal_product_cannot_erase_an_actual_conflict(self):
        # Both signs present. Multiplying dx and dy at this scale underflows
        # to signed zero, despite individually representable differences.
        for name,direction in (("regular",1),("hidden",-1)):
            bars=flat()
            bars[4]=replace(bars[4],h=104)
            bars[5]=replace(bars[5],l=96)
            bars[12]=replace(bars[12],h=104+direction)
            bars[13]=replace(bars[13],l=96-direction)
            values=[0]*17
            values[12]=-direction;values[13]=direction
            def scale(row):
                return [Bar(b.t,b.o*1e-200,b.h*1e-200,b.l*1e-200,b.c*1e-200,b.v) for b in row]
            for row,v in ((bars,values),(mirror(bars),[-x for x in values])):
                scaled=scale(row);vv=[x*1e-200 for x in v]
                self.assertEqual(suite.divergence(scaled,vv)[name],-1)
                self.assertEqual(ref.divergences(scaled,vv)[name],"CONFLICT")
