"""Independent component references for the requested 21 + 3 catalog differences.
No vendor parity claim. Capture exactly the synthetic frame consumed by the suite.
"""
from datetime import datetime, timezone
from math import fsum, sqrt
from statistics import fmean
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

import zenalgo_math
from zenalgo import cycle, fresh
from zenalgo_fixture import Fixture
from test_core_matrix import REQUESTED
from research.core13.audit import zscore


def smooth(xs, alpha):
    result=[xs[0]]
    for value in xs[1:]:
        result.append((1-alpha)*result[-1]+alpha*value)
    return result


def body(b):
    return (b.c-b.o)/(b.h-b.l) if b.h>b.l else 0


def side(x):
    return (x>0)-(x<0)


class ComponentReferences(TestCase):
    @classmethod
    def setUpClass(cls):
        with patch('zenalgo_math.extended', wraps=zenalgo_math.extended) as fn:
            cycle(fresh(),Fixture())
        cls.receipts=[call.args for call in fn.call_args_list]

    def test_closed_frame_reference(self):
        self.assertEqual(len(self.receipts),7)
        for d,f,h,t in self.receipts:
            tested=set()
            mods=d['suite']['modules']
            def metric(name):
                tested.add(name)
                self.assertLessEqual(mods[name]['asof'],f['now'])
                return mods[name]['metrics']
            def ext(name):
                return metric(name)['research_v2']
            eq=self.assertAlmostEqual
            bars=f['m5']
            self.assertLessEqual(bars[-1].t+300,f['now'])
            cs=[b.c for b in bars]
            diff=[0]+[b-a for a,b in zip(cs,cs[1:])]
            pos=smooth([max(x,0) for x in diff],1/14)
            amplitude=smooth(list(map(abs,diff)),1/14)
            rs=[100*x/a if a else 50 for x,a in zip(pos,amplitude)]
            avg=smooth(rs,1/3)
            eq(metric('Advanced RSI')['rsi'],rs[-1])
            eq(ext('Advanced RSI')['acceleration'],rs[-1]+rs[-3]-2*rs[-2])
            eq(metric('Q')['rsi'],avg[-1])
            eq(ext('Q')['ema100'],smooth(rs,2/101)[-1])
            eq(metric('Mars')['signal'],smooth(avg,1/3)[-1])
            eq(metric('Avenger')['slow'],smooth(cs,2/57)[-1])
            typical=[(b.h+b.l+b.c)/3 for b in bars]
            residual=[x-y for x,y in zip(typical,smooth(typical,2/11))]
            scale=smooth(list(map(abs,residual)),2/11)
            wave=smooth([x/(.015*y) if y else 0 for x,y in zip(residual,scale)],1/11)
            eq(metric('Waves')['wave'],wave[-1])
            eq(metric('Waves')['signal'],smooth(wave,.4)[-1])
            base=bars[-13:-1]
            width=(max(b.h for b in base)-min(b.l for b in base))/f['atr']
            eq(ext('Squeeze')['width_atr'],width)
            self.assertEqual(ext('Squeeze')['compressed'],width<=4.5)
            last=bars[-1]
            eq(ext('Doji')['body'],abs(body(last)))
            self.assertEqual(metric('Doji')['active'],abs(body(last))<=.12 and
                             last.v>=1.3*fmean(b.v for b in bars[-11:-1]))
            for name in ('Ultimate','Heavy Delta','Bender'):
                seq=bars[-14:]
                proxy=fsum(body(b)*b.v for b in seq)/fsum(b.v for b in seq)
                eq(metric(name)['pressure' if name=='Bender' else 'delta'],proxy*100)
            eq(ext('Ultimate')['M5']['proxy_ratio'],proxy)
            self.assertIsNone(ext('Ultimate')['M15']['actual_ratio'])
            for name,field in [('Heavy Delta','actual_m5'),('Bender','divergence'),
                               ('Detector','total_delta'),('Delta','actual14'),
                               ('MoniThor','joint'),('Five Elements','joint_rms')]:
                self.assertIsNone(ext(name)[field])
            self.assertEqual(ext('Advanced Open Interest')['price_oi_state'],'UNKNOWN')
            for key,x in d['engine']['sides'].items():
                eq(ext('Engine')[key]['gap'],x['score']-d['engine']['sides'][str(-int(key))]['score'])
            for key,levels in f['controls'].items():
                if levels and key in metric('Control')['location']:
                    eq(metric('Control')['location'][key]['poc_atr'],(d['price']-levels['POC'])/f['atr'])
            dates=[datetime.fromtimestamp(b.t,timezone.utc) for b in f['h1']]
            for mode,keyfn in [('W',lambda x:x.strftime('%G%V')),('M',lambda x:x.strftime('%Y%m'))]:
                group=[b for b,date in zip(f['h1'],dates) if keyfn(date)==keyfn(dates[-1])]
                eq(metric('Boxer')[mode][1],fsum((b.h+b.l+b.c)*b.v for b in group)/(3*fsum(b.v for b in group)))
            zone=ZoneInfo('Europe/Kyiv')
            hour=lambda t:datetime.fromtimestamp(t,zone).strftime('%w%H')
            group=[b for b in f['h1'] if hour(b.t)==hour(f['now']) and b.t+3600<=f['now']]
            season=ext('Seasonality Match')
            self.assertEqual(season['n'],len(group))
            self.assertGreaterEqual(len(group),8)
            eq(season['positive'],sum(b.c>b.o for b in group)/len(group))
            returns=f['market_breadth']['returns']
            eq(ext('Coin X')['vs_eth'],returns[f['symbol']]-returns['ETH_USDT'])
            eq(ext('Dominator')['percentile'],.5)  # tied peers
            macro=d['macro']
            metric('Crypto Trend')
            self.assertEqual(mods['Crypto Trend']['side'],side(sum(macro[k] for k in ('btc','eth','sol','ethbtc'))))
            self.assertEqual(mods['Platinum']['side'],side(sum(metric('Platinum')['votes'])))
            eq(ext('Zen')['distance_atr'],(d['price']-fmean(d['engine']['anchors'].values()))/f['atr'])
            self.assertEqual(tested,REQUESTED|{'Avenger','Dominator','Advanced Open Interest'})

    def test_measured_and_missing_are_distinct(self):
        import copy
        d,f,_,_=copy.deepcopy(self.receipts[0])
        h=[]
        for b in f['m1'][-30:]:
            h.append(dict(at=b.t+60,trades=20,valid=True,buy=.75*b.v,sell=.25*b.v,
                          delta=.5*b.v,ohlcv=[b.o,b.h,b.l,b.c,b.v],proxy=0,coverage=1))
        flow=h[-1]
        flow.update(spot_buy=2,spot_sell=6,spot_ratio_actual=-.5,spot_delta=-4)
        mods=d['suite']['modules']
        zs=mods['Five Elements']['metrics']['z']
        zs.update(volume=2,delta=1,oi=-3,basis=4,stable=0)
        d['oi'].update(valid=True,price_pct=-.5,oi_pct=-.2,bars=2)
        def v(name):
            return mods[name]['metrics']['research_v2']
        zenalgo_math.extended(d,f,h,flow)
        self.assertAlmostEqual(v('Delta')['actual14'],.5*fsum(b.v for b in f['m1'][-14:]))
        self.assertAlmostEqual(v('Five Elements')['joint_rms'],sqrt(6))
        self.assertAlmostEqual(v('Detector')['total_delta'],flow['delta']-4)
        self.assertAlmostEqual(v('Bender')['divergence'],-1)
        self.assertEqual(v('Advanced Open Interest')['price_oi_state'],'LONG_CLOSE')
        self.assertEqual(v('MoniThor')['joint'],-6)
        self.assertAlmostEqual(v('Ultimate')['M1']['actual_ratio'],.5)
        self.assertAlmostEqual(v('Heavy Delta')['imbalance'],.5)
        h[-3]['disputed']=True
        zenalgo_math.extended(d,f,h,flow)
        self.assertIsNone(v('Delta')['actual14'])
        self.assertIsNone(v('Ultimate')['M1']['actual_ratio'])

    def test_z_window_edges(self):
        self.assertIsNone(zscore(10, list(range(23))))
        self.assertIsNone(zscore(None, list(range(24))))
        self.assertIsNone(zscore(10,[0]*30))
        self.assertEqual(zscore(2,[0,2]*12),1)
        self.assertEqual(zscore(2,[200,None]+[0,2]*15),1)
