"""Union of 21 requested names and 21 partial catalog entries. Local identities only."""
import json
from pathlib import Path
from statistics import mean
from unittest import TestCase
from zenalgo import fresh,cycle
from zenalgo_fixture import Fixture
from zenalgo_suite import ROUTE_MODULES
import zenalgo_config as C

REQUESTED=set('Five Elements|Engine|Boxer|Delta|Squeeze|Bender|Q|Control|Coin X|Advanced RSI|Heavy Delta|Crypto Trend|Ultimate|Waves|Detector|Mars|Platinum|Seasonality Match|Doji|MoniThor|Zen'.split('|'))

class Matrix(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s=cycle(fresh(),Fixture())

    def test_all_names_and_support_links(self):
        partial={x['name'] for x in json.loads(Path('docs/modernization/FIDELITY_MATRIX.json').read_text())['indicators'] if x['status']=='PARTIAL'}
        self.assertEqual(partial-REQUESTED,{'Avenger','Dominator','Advanced Open Interest'})
        self.assertEqual(REQUESTED-partial,{'Boxer','Control','Crypto Trend'})
        self.assertEqual(len(REQUESTED|partial),24)
        for d in self.s['rows'].values():
            mods=d['suite']['modules']
            for name in REQUESTED|partial:
                m=mods[name]
                self.assertLessEqual(m['asof'],self.s['updated'])
                self.assertIn(m['side'],(-1,0,1),name)
                self.assertTrue(m['metrics'])
                json.dumps(m['metrics'],allow_nan=False)
            for key,x in d['engine']['sides'].items():
                for route,names in ROUTE_MODULES.items():
                    votes=[mods[name]['side']*int(key) for name in names if mods[name]['available'] and name not in ('Engine','Grid','ABC')]
                    self.assertAlmostEqual(x['supports'][route]['score'],mean(votes) if votes else 0)

    def test_closed_price_and_missing_data(self):
        for d in self.s['rows'].values():
            metrics={k:x['metrics'] for k,x in d['suite']['modules'].items()}
            v={k:x.get('research_v2',x) for k,x in metrics.items()}
            for period in ('W','M'):
                lo,mid,hi=v['Boxer'][period]
                self.assertAlmostEqual(lo+hi,2*mid)
            for period,loc in v['Control']['location'].items():
                z=v['Control']['levels'][period]
                self.assertEqual(loc['area'],int(d['price']>z['VAH'])-int(d['price']<z['VAL']))
            self.assertEqual(v['Crypto Trend']['breadth_net'],d['macro']['breadth']-d['macro']['down_breadth'])
            self.assertAlmostEqual(v['Zen']['gravity'],mean(d['engine']['anchors'].values()))
            self.assertAlmostEqual(v['Platinum']['score'],mean(x for x in v['Platinum']['groups'] if x is not None))
            self.assertAlmostEqual(v['Q']['histogram'],metrics['Q']['rsi']-50)
            self.assertAlmostEqual(v['Advanced RSI']['centered'],metrics['Advanced RSI']['rsi']-50)
            self.assertEqual(v['Squeeze']['compressed'],v['Squeeze']['width_atr']<=C.COMPRESSION_WIDTH)
            for k in ('Waves','Mars'):
                self.assertEqual(v[k]['frames']['M5']['cross'],metrics[k]['cross'])
            for x in v['Ultimate'].values():
                self.assertLessEqual(x['close'],self.s['updated'])
                self.assertIsNone(x['actual_ratio'])
            for name,field in [('Delta','actual14'),('Bender','divergence'),('Heavy Delta','absorption'),
                ('Detector','total_delta'),('Five Elements','joint_rms'),('MoniThor','joint'),
                ('Doji','flow_side'),('Advanced Open Interest','tag_by_tape')]:
                self.assertIsNone(v[name][field],name)
            self.assertIsNone(v['Engine']['1']['tape_score'])
            self.assertAlmostEqual(v['Coin X']['vs_alts'],0)
            self.assertEqual(v['Dominator']['percentile'],.5)
            self.assertGreaterEqual(v['Avenger']['efficiency'],0)
            self.assertLessEqual(v['Avenger']['efficiency'],1)
            x=v['Seasonality Match']
            if x['interval']:self.assertTrue(x['interval'][0]<=x['positive']<=x['interval'][1])
