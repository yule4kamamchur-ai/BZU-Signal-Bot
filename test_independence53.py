import unittest
from research.independence53 import Study,gates,select,MODES,SYSTEMS
from zenalgo_systems import routes
from zenalgo_suite import CATALOG,extra_routes


class Independence(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(gates(50,42),set(MODES[:4]))
        self.assertEqual(gates(50,43),{'score_only','independent'})
        self.assertEqual(gates(49,41),{'gap_only','independent'})
        self.assertEqual(gates(49,55),{'independent'})

    def test_one_exception_per_book(self):
        plans=[(dict(system=n),gates(49,48)) for n in SYSTEMS]
        rows=[dict(plans=plans)]
        self.assertFalse(next(select(rows))['plans'])
        for n in SYSTEMS:
            result=next(select(rows,n))['plans']
            self.assertEqual(result,[({'system':n},{'common'})])
        self.assertTrue(all(f=={'independent'} for _,f in plans))

    def test_votes_can_disagree(self):
        for side in (1,-1):
            key=str(side)
            d=dict(engine=dict(sides={key:dict(score=49),str(-side):dict(score=40)}),
                   core=dict(passed={key:True}))
            f={'independent'}
            Study().classify({},'X',d,dict(side=side),f)
            self.assertIn('flow_only',f)
            self.assertNotIn('dual',f)
            d['engine']['sides'][key]['score']=50
            d['core']['passed'][key]=False
            f={'common'}
            Study().classify({},'X',d,dict(side=side),f)
            self.assertNotIn('flow_only',f)
            self.assertNotIn('dual',f)

    def test_native_signals_do_not_require_engine_vote(self):
        z=dict(name='fixture',lo=1,hi=2)
        x=dict(level=z,swing=z,orderflow=z,value=z,reversal=z,trend=True,pullback=True,
               pressure=True,shift=True,steep_against=False,divergence=True,vector=True,
               sniper=z,detector=True,release=z,wave=True)
        x['break']=z
        for side in (1,-1):
            m={k:dict(side=side,available=True,metrics={}) for k in CATALOG}
            m['ADX']['metrics']=dict(strong=True,rising=True)
            m['Waves']['metrics']=dict(cross=side,low=-70,high=70,money=side)
            m['Engine'].update(side=-side,available=False)
            def signals(features):
                return {n for n,_,_ in routes(features)+extra_routes(features,dict(modules=m),side,dict(mode='ALIGNED'))}
            self.assertEqual(signals(x),set(SYSTEMS))
            self.assertFalse(signals(dict(x,pressure=False)))
