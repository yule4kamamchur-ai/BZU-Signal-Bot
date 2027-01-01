"""Offline, direct numerical checks for local indicators. No network or flags."""
import json
from pathlib import Path
from unittest import TestCase
from datetime import datetime, timezone
import zenalgo_math as math
from zenalgo_delta import Bar
from zenalgo_oi import classify
from zenalgo_profile import Profile
from zenalgo_suite import q_trail, rsi, route_support
from zenalgo_vwap import weighted
from research.core15.votes import oi_vote, engine, doji
from test_core_matrix import REQUESTED


class Checks(TestCase):
    def test_rsi_flat_and_qqe_recursion(self):
        self.assertEqual(rsi([5]*114,14),[50]*114)
        self.assertEqual(rsi([3,2,1],14),[50,0,0])
        self.assertEqual(rsi([1,2,3],14),[50,100,100])
        # Smoothed |Δ| uses two recursive Wilder-27 stages, both seeded at 0.
        self.assertAlmostEqual(q_trail([50,80])[-1],80-4.236*30/729)
        self.assertAlmostEqual(q_trail([50,20])[-1],20+4.236*30/729)
        self.assertEqual(q_trail([50,50,50]),[50,50,50])

    def test_mars_waves_and_adaptive_edges(self):
        series=[Bar(i*300,5,5,5,5,1) for i in range(40)]
        w,m=math.oscillators(series)
        self.assertEqual((w['spread'],m['histogram'],m['alignment']),(0,0,0))
        self.assertEqual(math.efficiency([1]*12),0)
        self.assertEqual(math.efficiency([100]+list(range(11))),1)
        self.assertAlmostEqual(math.adaptive([10,59])[-1],11)
        self.assertAlmostEqual(math.adaptive([10,59,10])[-1],11-4/57**2)

    def test_boxer_weighted_variance_and_control_tie(self):
        data=[Bar(0,4,4,4,4,3),Bar(300,8,8,8,8,1)]
        self.assertEqual(weighted(data),(5,3))
        with self.assertRaises(ValueError):
            weighted([Bar(0,1,1,1,1,0)])
        p=Profile([Bar(0,1,49,1,49,48)])
        self.assertEqual(sum(p.vol),48)
        self.assertEqual(p.levels()['POC'],1.5)
        self.assertEqual(p.levels()['VAH'],34)

    def test_seasonality_wilson_excludes_current_hour(self):
        end=int(datetime(2026,7,1,9,tzinfo=timezone.utc).timestamp())
        rows=[Bar(end-i*604800,1,2,1,2,1) for i in range(8,-1,-1)]
        self.assertIsNone(math.seasonality(rows[1:],end)['interval'])
        x=math.seasonality(rows,end)
        self.assertEqual((x['n'],x['positive']),(8,1))
        self.assertAlmostEqual(x['interval'][0],8/(8+1.96**2))

    def test_direction_and_veto_edges(self):
        def entry(*keys):
            return dict(votes=dict.fromkeys(keys,True),veto=None,regime={'allowed':True})
        a=entry('volume','delta','value','structure')
        b=entry('volume','delta','oi')
        for row in (a,b):
            for k in ('volume','delta','oi','basis','stable','trend','structure','value','relative','vector'):
                row['votes'].setdefault(k,False)
        sides={'1':a,'-1':b}
        self.assertEqual(engine(sides),1)
        a['veto']='test'
        self.assertEqual(engine(sides),0)
        a['veto']=None
        b['votes']['stable']=True
        self.assertEqual(engine(sides),0)

    def test_price_oi_split_and_missing(self):
        for p in (-1,0,1):
            for q in (-1,0,1):
                for delta in (-1,0,1):
                    x=classify(10+p,10+q,dict(price=10,oi=10),dict(delta=delta,buy_vol=2,sell_vol=2-delta))
                    vote={'LONG_ENTER':1,'SHORT_CLOSE':1,'SHORT_ENTER':-1,'LONG_CLOSE':-1,'NEUTRAL':0}
                    self.assertEqual(oi_vote(dict(x,valid=True)),vote[x['tag']])
        self.assertEqual(oi_vote({'valid':False}),0)

    def test_duplicate_market_source_is_not_an_independent_vote(self):
        mods={name:dict(available=True,side=v) for name,v in zip(
            ('Coin X','Dominator','Crypto Trend','Golden Vein','MoniThor','Seasonality Match'),
            (1,1,-1,0,0,0))}
        report=route_support(dict(modules=mods),'Market Regime',1)
        self.assertEqual(report['score'],1/6)
        self.assertEqual(report['family_mean'],0)
        self.assertEqual(report['family_count'],5)

    def test_doji_threshold_and_chart_alignment(self):
        volumes=[[i*300,10] for i in range(10)]+[[3000,13]]
        self.assertTrue(doji([[2700,1,26,1,4]],volumes))
        self.assertFalse(doji([[2700,1,26,1,4.001]],volumes))
        with self.assertRaises(ValueError):
            doji([[3000,1,26,1,4]],volumes)

    def test_saved_coverage(self):
        report=json.loads(Path('research/core15/votes.json').read_text())
        data=report['results']
        self.assertEqual(set(data)-{'_diagnostics'},REQUESTED|{'Avenger','Dominator','Advanced Open Interest'})
        self.assertEqual(report['scans'],137)
        for name in set(data)-{'_diagnostics'}:
            self.assertEqual(data[name]['rows'],959)
            self.assertEqual(data[name]['future_scan'],0)
            self.assertEqual(data[name]['mismatch'],0)
        for k in ('pressure_mismatch','doji_mismatch','width_mismatch'):
            self.assertEqual(data['_diagnostics'][k],0)
