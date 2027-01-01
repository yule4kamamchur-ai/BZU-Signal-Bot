"""Causal gap-retouch tests, independent of vendor formula claims."""
from unittest import TestCase
from unittest.mock import patch
from zenalgo_delta import Bar
from zenalgo_fvg import gaps
from zenalgo_systems import zones, reaction, triggers


class FvgReaction(TestCase):
    @staticmethod
    def bars(period, side):
        xs = [Bar(i*period,99.5,100,99,99.8,1) for i in range(12)]
        xs += [Bar(12*period,99.8,103,99.8,102,5),
               Bar(13*period,102,103,101,102.5,1)]
        if side<0:
            xs = [Bar(b.t,200-b.o,200-b.l,200-b.h,200-b.c,b.v) for b in xs]
        return xs

    def zone(self, period, side, switched):
        bars = self.bars(period, side)
        d = dict(fvg=gaps(bars) if period==3600 else [],
                 vwap=dict(anchors={},history=[],daily_open=100,monday=[]),
                 profile=dict(D=dict(developing=dict(POC=100,VAH=100,VAL=100)),naked=[]),
                 channel=None)
        f = dict(m15=bars if period==900 else [], h1=bars if period==3600 else [],
                 profile=dict(POC=100,VAH=100,VAL=100),controls={})
        with patch.dict('os.environ',{'MOON_CAUSAL_FVG_REACTION':'1' if switched else '0'}):
            result = [z for z in zones(d,f,side) if z['name']==('M15 FVG' if period==900 else 'H1 FVG')]
        self.assertEqual(len(result),1)
        return result[0], bars[-1].t+period

    @staticmethod
    def minute(t,side,hit):
        b = Bar(t,101,101.2,101,101.1,1) if hit else Bar(t,101.5,101.7,101.5,101.6,1)
        return b if side>0 else Bar(b.t,200-b.o,200-b.l,200-b.h,200-b.c,b.v)

    def test_fvg_formation_is_not_retest_and_new_touch_is_valid(self):
        for period in (900,3600):
            for side in (1,-1):
                with self.subTest(period=period,side=side):
                    old,close = self.zone(period,side,False)
                    z,_ = self.zone(period,side,True)
                    self.assertNotIn('known_at',old)
                    self.assertEqual(z.get('known_at'),close)
                    self.assertEqual({k:v for k,v in z.items() if k!='known_at'},old)
                    a,b = self.minute(close-120,side,True),self.minute(close-60,side,True)
                    self.assertTrue(reaction(old,a,b,side,.1))
                    self.assertFalse(reaction(z,a,b,side,.1))
                    # A later bar with a favorable body cannot reuse a pre-creation touch.
                    after = self.minute(close,side,False)
                    self.assertTrue(reaction(old,b,after,side,.1))
                    self.assertFalse(reaction(z,b,after,side,.1))
                    # The first M1 opened at the instant the zone was known is eligible.
                    hit = self.minute(close,side,True)
                    self.assertTrue(reaction(z,b,hit,side,.1))
                    # A genuine later touch can be confirmed by the next favorable M1.
                    self.assertTrue(reaction(z,hit,self.minute(close+60,side,False),side,.1))

    def test_unchanged_non_fvg_reaction(self):
        for side in (1,-1):
            z=dict(name='VWAP',lo=101 if side>0 else 99,hi=101 if side>0 else 99,fresh=False)
            a,b=self.minute(0,side,True),self.minute(60,side,False)
            self.assertTrue(reaction(z,a,b,side,.1))

    def test_actual_avenger_route_cannot_use_preformation_touch(self):
        for side in (1,-1):
            old,close=self.zone(900,side,False)
            new,_=self.zone(900,side,True)
            def choose(z, after):
                end=close if after else close-60
                m=[self.minute(end-i*60,side,True) for i in range(20,-1,-1)]
                # Supply an independent completed M5 sequence with a pullback.
                five=[Bar(300*i,102,103,101,102,10) for i in range(12)]
                five.append(Bar(3600,102,103,101,101.1,10))
                if side<0: five=[Bar(b.t,200-b.o,200-b.l,200-b.h,200-b.c,b.v) for b in five]
                d=dict(price=m[-1].c,vwap=dict(anchors=dict(D=101 if side>0 else 99,W=101 if side>0 else 99)))
                f=dict(m1=m,m5=five,mid=101,sd=1,sessions={},profile=dict(POC=100,VAH=100,VAL=100),atr=1)
                p=dict(flow=side,delta=side,z=None,volume=1,cumulative=side,vector='CLIMAX_UP' if side>0 else 'CLIMAX_DOWN',cross=side,wave=side)
                trace={}
                with patch('zenalgo_systems.zones',return_value=[z]):
                    routes,_,_=triggers(d,f,p,side,True,.1,0,trace)
                return ('Avenger Flow','PBV',z) in routes,trace['Avenger Flow'][0]['missing']
            self.assertEqual(choose(old,False),(True,[]))
            ok,missing=choose(new,False)
            self.assertFalse(ok);self.assertIn('value',missing)
            self.assertEqual(choose(new,True),(True,[]))
