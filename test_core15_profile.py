import json
import os
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch
from zenalgo_delta import Bar
from zenalgo_profile import Profile, controls


FLAG='MOON_PROFILE_PREFIX_CHECK_ENABLED'
DATA=[Bar(0,1,49,1,1,48), Bar(3600,2,2,2,2,20), Bar(7200,40,40,40,40,10)]
NEW=[DATA[0],replace(DATA[1],v=2),DATA[2]]


class Cache(TestCase):
    def test_volume_revision_in_same_range(self):
        cache={}
        with patch.dict(os.environ,{FLAG:'1'}):
            self.assertEqual(Profile(DATA,cache).levels()['POC'],2.5)
            updated=Profile(NEW,json.loads(json.dumps(cache)))
            self.assertEqual(updated.levels()['POC'],40.5)
            self.assertFalse(updated.incremental)
            self.assertEqual(updated.levels(),Profile(NEW).levels())

    def test_corrected_prefix_and_new_suffix(self):
        with patch.dict(os.environ,{FLAG:'1'}):
            for field,value in dict(t=3540,h=3,l=1.5,o=2.5,c=2.5,v=12).items():
                with self.subTest(field=field):
                    cache={}
                    Profile(DATA,cache)
                    middle=replace(DATA[1],h=3,l=1.5,**{field:value}) if field in ('o','c') else replace(DATA[1],**{field:value})
                    updated=[DATA[0],middle,DATA[2],Bar(10800,9,9,9,9,12)]
                    result=Profile(updated,cache)
                    self.assertFalse(result.incremental)
                    self.assertEqual(result.vol,Profile(updated).vol)
                    self.assertEqual(result.delta,Profile(updated).delta)

    def test_integrity_and_stable_append(self):
        with patch.dict(os.environ,{FLAG:'1'}):
            cache={}
            Profile(DATA[:2],cache)
            cache=json.loads(json.dumps(cache))
            self.assertTrue(Profile(DATA,cache).incremental)
            cache['delta'][1]+=1
            self.assertFalse(Profile(DATA,cache).incremental)
            self.assertEqual(cache['delta'],Profile(DATA).delta)
            self.assertTrue(Profile(DATA,cache).incremental)

    def test_daily_weekly_monthly_cache_restart(self):
        with patch.dict(os.environ,{FLAG:'1'}):
            cache={}
            controls(DATA,cache)
            restored=json.loads(json.dumps(cache))
            actual=controls(NEW,restored)
            self.assertEqual(actual,controls(NEW,{}))
            for unit in 'DWM':
                self.assertEqual(actual[unit]['developing']['POC'],40.5)

    def test_default_off_migration_and_rollback(self):
        cache={}
        with patch.dict(os.environ,{},clear=True):
            Profile(DATA,cache)
            self.assertEqual(set(cache),{'key','n','end','vol','delta'})
            self.assertEqual(Profile(NEW,cache).levels()['POC'],2.5)
        with patch.dict(os.environ,{FLAG:'1'}):
            self.assertFalse(Profile(NEW,cache).incremental)
            self.assertEqual(Profile(NEW,cache).levels()['POC'],40.5)
        with patch.dict(os.environ,{FLAG:'0'}):
            Profile(NEW,cache)
            self.assertNotIn('prefix_v1',cache)
            legacy={}
            Profile(NEW,legacy)
            self.assertEqual(cache,legacy)

    def test_unchanged_fixture_same_calls_and_public_output(self):
        import zenalgo
        from zenalgo_fixture import Fixture
        from zenalgo_adapter import export
        def sample(value):
            feed=Fixture()
            with patch.dict(os.environ,{FLAG:value},clear=True), patch.object(feed,'request',wraps=feed.request) as calls:
                s=zenalgo.cycle(zenalgo.fresh(),feed)
                s["mode"]="FIXTURE"
                projection=export(s)
                for by_period in s['profiles'].values():
                    for cache in by_period.values():
                        self.assertEqual('prefix_v1' in cache,value=='1')
                        cache.pop('prefix_v1',None)
                return s,projection,calls.call_args_list
        self.assertEqual(sample('0'),sample('1'))

    @patch.dict(os.environ,{FLAG:'1'})
    def test_damaged_restart(self):
        original={}
        expected=Profile(DATA,original).levels()
        for k in original:
            for bad in (None,True,-1,10**1000,{},[],float('nan'),float('inf')):
                with self.subTest(k=k,bad=bad):
                    c=json.loads(json.dumps(original))
                    if bad is None:
                        del c[k]
                    elif k in ('vol','delta'):
                        c[k][0]=bad
                    else:
                        c[k]=bad
                    rebuilt=Profile(DATA,c)
                    self.assertFalse(rebuilt.incremental)
                    self.assertEqual(rebuilt.levels(),expected)
                    self.assertEqual(c,original)
                    self.assertTrue(Profile(DATA,c).incremental)

    @patch.dict(os.environ,{FLAG:'1'})
    def test_wrong_container(self):
        c={'D':False,'W':None,'M':'bad'}
        self.assertEqual(controls(DATA,c),controls(DATA,{}))
        self.assertTrue(all(isinstance(v,dict) for v in c.values()))

    @patch.dict(os.environ,{FLAG:'1'})
    def test_wrong_symbol_container(self):
        for broken in (None,[],3):
            self.assertEqual(controls(DATA,broken),controls(DATA,{}))
