"""Regression for native order-block formation time, not vendor formula parity."""
import unittest
from unittest.mock import patch
from zenalgo_delta import Bar
from zenalgo_suite import impulse_blocks, extra_routes, CATALOG
from zenalgo_systems import reaction, triggers
import zenalgo_config as C

FLAG = 'MOON_CAUSAL_BLOCK_REACTION'


def mirror(b, side):
    return b if side > 0 else Bar(b.t, 200-b.o, 200-b.l, 200-b.h, 200-b.c, b.v)


def formation(side):
    bars = [Bar(i*300,100,100.5,99.5,100,1) for i in range(C.VECTOR_LOOKBACK+1)]
    bars += [Bar(bars[-1].t+300,101,101.5,99.5,100,1)]
    bars += [Bar(bars[-1].t+300,100,104,99.6,103,5)]
    return [mirror(b, side) for b in bars]


def near(t, side, hit=True):
    # Near prior OB range (99.5–101.5), body in trade direction.
    b = Bar(t,101.5,101.8,101.4,101.7,10) if hit else Bar(t,102,102.2,102,102.1,10)
    return mirror(b, side)


def ob(side, flag, suffix=()):
    with patch.dict('os.environ', {FLAG: flag}):
        return impulse_blocks(formation(side)+list(suffix))[-1]


class CausalOrderBlock(unittest.TestCase):
    def test_formation_clock_is_stable_and_off_unchanged(self):
        for side in (1,-1):
            with self.subTest(side=side):
                bars=formation(side); end=bars[-1].t+300
                legacy=ob(side,'0'); fresh=ob(side,'1')
                self.assertNotIn('known_at',legacy)
                self.assertEqual(fresh['known_at'],end)
                self.assertEqual({k:v for k,v in fresh.items() if k!='known_at'},legacy)
                later=mirror(Bar(end,103,103.5,102.5,103.1,1),side)
                again=ob(side,'1',[later])
                self.assertEqual(again['known_at'],end)
                self.assertEqual(again['end'],end+300)
                self.assertFalse(reaction(fresh,near(end-120,side),near(end-60,side),side,.1))
                self.assertTrue(reaction(legacy,near(end-120,side),near(end-60,side),side,.1))
                self.assertTrue(reaction(fresh,near(end-60,side),near(end,side),side,.1))
                self.assertTrue(reaction(fresh,near(end,side),near(end+60,side,False),side,.1))
                self.assertFalse(reaction(fresh,near(end-60,side),near(end,side,False),side,.1))

    def test_actual_orderflow_native_route_not_formation_bar(self):
        # Build route features through actual triggers/reaction. Modules are
        # fixed at positive values to isolate the one formation-clock gate.
        for side in (1,-1):
            for flag,after,expected in [('0',False,True),('1',False,False),('1',True,True)]:
                with self.subTest(side=side,flag=flag,after=after):
                    z=ob(side,flag); end=formation(side)[-1].t+300
                    last=end if after else end-60
                    m=[near(last-i*60,side) for i in range(20,-1,-1)]
                    five=formation(side)
                    # Real routes use actual chosen hit, not the scenario's
                    # post-creation confirmation. No arbitrary gate bypass.
                    d=dict(price=m[-1].c,vwap=dict(anchors={'D':101.5 if side>0 else 98.5,'W':101.5 if side>0 else 98.5}))
                    f=dict(m1=m,m5=five,mid=101.5,sd=1,sessions={},profile=dict(POC=100,VAH=100,VAL=100),atr=1)
                    p=dict(flow=side,delta=side,z=None,volume=1,cumulative=side,vector='CLIMAX_UP' if side>0 else 'CLIMAX_DOWN',cross=side,wave=side)
                    trace={}
                    with patch('zenalgo_systems.zones',return_value=[z]):
                        _,_,features=triggers(d,f,p,side,True,.25,0,trace)
                    mods={name:dict(available=True,side=side,metrics={}) for name in CATALOG}
                    mods['Waves']['metrics']={'cross':side,'low':-100,'high':100,'money':side}
                    mods['ADX']['metrics']={'strong':True,'rising':True}
                    route_trace={}
                    found=extra_routes(features,{'modules':mods},side,{'mode':'ALIGNED'},route_trace)
                    self.assertEqual(('Orderflow','PBV',z) in found,expected)
                    self.assertEqual('flow_zone' in route_trace['Orderflow'][0]['missing'],not expected)

    def test_causal_prefix_and_invalidation_preserve_existing_policy(self):
        for side in (1,-1):
            with self.subTest(side=side), patch.dict('os.environ',{FLAG:'1'}):
                bars=formation(side); end=bars[-1].t+300
                self.assertEqual(impulse_blocks(bars[:-1]),[])
                self.assertEqual(impulse_blocks(bars)[0]['known_at'],end)
                # A close beyond original block invalidation removes it as before.
                bad=mirror(Bar(end,103,103.1,99,99.1,1),side)
                self.assertEqual(impulse_blocks(bars+[bad]),[])

if __name__=='__main__':unittest.main()
