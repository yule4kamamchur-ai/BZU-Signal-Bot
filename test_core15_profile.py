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
            for field,value in dict(h=3,l=1.5,o=2.5,c=2.5,v=12).items():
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


    @patch.dict(os.environ,{FLAG:'1'})
    def test_raw_chronology_and_finite_boundary_preserves_derived_cache(self):
        valid=[*DATA,Bar(10800,9,9,9,9,12)]
        damaged=(
            [],
            [*DATA,DATA[-1]],
            [DATA[0],DATA[-1]],
            list(reversed(DATA)),
            [DATA[0],replace(DATA[1],t=3540),DATA[2]],
            [replace(DATA[0],t=True),*DATA[1:]],
            [DATA[0],replace(DATA[1],v=float('nan')),DATA[2]],
            [DATA[0],replace(DATA[1],v=float('inf')),DATA[2]],
            [DATA[0],replace(DATA[1],v=-1),DATA[2]],
            [DATA[0],replace(DATA[1],h=1),DATA[2]],
            [DATA[0],replace(DATA[1],o=float('inf')),DATA[2]],
            [DATA[0],replace(DATA[1],v=10**1000),DATA[2]],
        )
        for view in (Profile,controls):
            cache={}
            view(DATA,cache)
            baseline=json.dumps(cache,sort_keys=True)
            for index,raw in enumerate(damaged):
                with self.subTest(view=view.__name__,index=index):
                    with self.assertRaisesRegex(ValueError,'cached H1'):
                        view(raw,cache)
                    self.assertEqual(json.dumps(cache,sort_keys=True),baseline)
            result=view(valid,cache)
            self.assertEqual(result.levels() if view is Profile else result,
                             Profile(valid).levels() if view is Profile else controls(valid,{}))

    @patch.dict(os.environ,{FLAG:'1'})
    def test_aggregate_overflow_is_not_a_partial_dwm_rebuild(self):
        stable={}
        controls(DATA,stable)
        before=json.dumps(stable,sort_keys=True)
        # D is a valid one-bar projection; W and M aggregate to overflow.
        # No completed period is published to the old cache on failure.
        huge=[Bar(82800,10,10,10,10,1e308),Bar(86400,10,10,10,10,1e308)]
        with self.assertRaisesRegex(ValueError,'nonfinite cached H1 histogram'):
            controls(huge,stable)
        self.assertEqual(json.dumps(stable,sort_keys=True),before)

    @patch.dict(os.environ,{FLAG:'1'})
    def test_top_level_map_warm_cold_and_off_with_nonempty_fixture_ledger(self):
        import zenalgo
        from zenalgo_fixture import Fixture
        from zenalgo_adapter import export
        import zenalgo_config as C

        def normalize(value):
            return json.loads(json.dumps(value,sort_keys=True))

        # Genuine simulated PAPER lifecycle fixture, not a production order.
        # The fixture explicitly yields two entries and one manual closure.
        with patch.dict(os.environ,{FLAG:'1','BLOCK_SHORT_BTC_UP':'0',
                                    'BLOCK_SHORT_LONG_CLOSE':'0','REQUIRE_CONFIRMED_M1_DELTA':'0'},clear=True):
            first=Fixture()
            with patch("zenalgo_engine.decision",return_value=dict(status="READY",side=1,sl=98,tp=108)):
                state=zenalgo.cycle(zenalgo.fresh(),first)
                self.assertEqual(len(state['positions']),2)
                state=zenalgo.cycle(state,Fixture(first.now+1),C.SYMBOLS[0])
            self.assertGreaterEqual(len(state['closed']),1)
        seed=normalize(state)
        old_closed=normalize(seed['closed'])
        self.assertGreaterEqual(len(seed['positions']),1)
        self.assertEqual(seed['ledger'],C.LEDGER)

        def replay(bad,enabled):
            state=normalize(seed)
            if bad=='MISSING':
                state.pop('profiles')
            elif bad!='WARM':
                state['profiles']=bad
            feed=Fixture(first.now+2)
            with patch.dict(os.environ,{FLAG:enabled,'BLOCK_SHORT_BTC_UP':'1',
                                        'BLOCK_SHORT_LONG_CLOSE':'0','REQUIRE_CONFIRMED_M1_DELTA':'1'},clear=True), patch.object(feed,'request',wraps=feed.request) as calls:
                result=zenalgo.cycle(state,feed)
                result["mode"]="FIXTURE"
                public=export(result)
                self.assertEqual(result['ledger'],seed['ledger'])
                self.assertEqual(normalize(result['closed'][:len(old_closed)]),old_closed)
                self.assertEqual(len(result['profiles']),len(C.SYMBOLS))
                for periods in result['profiles'].values():
                    for item in periods.values():
                        self.assertEqual('prefix_v1' in item,enabled=='1')
                        item.pop('prefix_v1',None)
                return normalize(result),normalize(public),calls.call_args_list

        warm=replay('WARM','1')
        for variant in ('MISSING',None,[],False,{},3):
            with self.subTest(map=repr(variant)):
                self.assertEqual(replay(variant,'1'),warm)
        self.assertEqual(replay('WARM','0'),warm)


    @patch.dict(os.environ,{FLAG:'1'})
    def test_historical_aggregate_overflow_preserves_all_current_dwm(self):
        stable={}
        controls(DATA,stable)
        before=json.dumps(stable,sort_keys=True)
        # Sunday 2023-12-31 is a full historical D; Monday 2024-01-01
        # starts D, ISO W and M together, so all current histograms are finite.
        # The old day's overflow must not be silently used for naked levels.
        start=1703980800
        raw=[Bar(start+i*3600,10,10,10,10,1e308 if i<2 else 1)
             for i in range(25)]
        with self.assertRaisesRegex(ValueError,'nonfinite cached H1 histogram'):
            controls(raw,stable)
        self.assertEqual(json.dumps(stable,sort_keys=True),before)

    @patch.dict(os.environ,{FLAG:'1'})
    def test_finite_raw_price_but_overflowed_projection_is_not_published(self):
        raw=[Bar(0,1e308,1e308,1e308,1e308,1)]
        for view in (Profile,controls):
            stable={}
            view(DATA,stable)
            before=json.dumps(stable,sort_keys=True)
            with self.subTest(view=view.__name__):
                with self.assertRaisesRegex(ValueError,'nonfinite cached H1 projection'):
                    view(raw,stable)
                self.assertEqual(json.dumps(stable,sort_keys=True),before)
