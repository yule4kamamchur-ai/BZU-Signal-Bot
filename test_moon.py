"""Independent formula checks on closed prefixes, and trading isolation."""
import unittest,json,math
from unittest.mock import patch
from zenalgo import cycle,fresh
from zenalgo_channel import channel
from zenalgo_visual import envelope,projection
from zenalgo_delta import Bar
from zenalgo_fixture import Fixture
from zenalgo_profile import Profile
import zenalgo_config as C
from dataclasses import replace

class Moon(unittest.TestCase):
    def test_parallel_bounds_breakout(self):
        bars=[]
        for i in range(96):
            x=100+math.sin(i*.57)+i*.032
            bars.append(Bar(i*900,x,x+.4,x-.35,x+.1,i+100))
        for shift in (-22,22):
            trial=bars[:-2]+[Bar(i*900,100,130,70,100+shift*j,400) for j,i in [(1,94),(1.1,95)]]
            ch=channel(trial);v=envelope(trial,ch)
            self.assertEqual(envelope(bars,channel(bars)),v)
            self.assertEqual(ch['breakout'],'CONFIRMED')
            a=ch['a'][0];slope=(ch['b'][1]-ch['a'][1])/(ch['b'][0]-a)
            self.assertAlmostEqual(slope,ch['slope'])
            flat=[]
            for i,b in enumerate(trial[a:-2],a):
                off=(95-i)*slope
                flat.append(replace(b,o=b.o+off,c=b.c+off,l=b.l+off,h=b.h+off))
            self.assertAlmostEqual(max(b.h for b in flat),v['upper'])
            self.assertAlmostEqual(min(b.l for b in flat),v['lower'])
            levels=Profile(flat).levels(C.CHANNEL_VA)
            for k in ('VAL','VAH','LOC'):
                self.assertAlmostEqual(ch[k],levels['POC' if k=='LOC' else k])
            self.assertEqual(v['end']-v['fit_end'],1800)
            self.assertEqual(v['asof'],96*900)
            self.assertTrue(ch['VAL']<=ch['LOC']<=ch['VAH'])
    def test_identical_decisions(self):
        with patch('zenalgo_visual.projection',return_value=None):
            old=cycle(fresh(),Fixture())
        new=cycle(fresh(),Fixture())
        for k,d in new['rows'].items():
            before=old['rows'][k]
            for field in ('engine','status','side','sl','tp','reason','flow','oi'):
                self.assertEqual(before.get(field),d.get(field))
            for field in ('candidates','routes','modules','channel'):
                self.assertEqual(before['suite'][field],d['suite'][field])
            s=d['suite'];v=s['visual']
            self.assertEqual(len(s['modules']),35)
            a=v['anchors'][-1]
            for i,name in enumerate('DWM',1):self.assertAlmostEqual(a[i],d['vwap']['anchors'][name])
            self.assertAlmostEqual(a[4],d['trend']['avg'])
            self.assertAlmostEqual(a[5],d['engine']['vein'])
            self.assertAlmostEqual(s['curves']['M1 proxy14'][-1][1],d['engine']['flow']['cumulative'])
            for tf,length in zip(('M1','M5','M15','H4'),(60,300,900,14400)):
                stamps=[x[0] for x in v['tail'][tf]]
                self.assertTrue(stamps[-1]+length<=new['updated'])
                self.assertTrue(all(b-a==length for a,b in zip(stamps,stamps[1:])))
            for seq in v['divergences'].values():
                for a,_,b,_,t,*rest in seq:self.assertTrue(a<b<t<=new['updated'])
            json.dumps(s,allow_nan=False)
        for key in ('positions','closed','stats','system_stats','detectors','research'):
            self.assertEqual(old[key],new[key])
