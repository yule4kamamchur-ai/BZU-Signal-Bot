from copy import deepcopy
from unittest import TestCase
from test_trading_core import scenario
from zenalgo_core import final_plan
from zenalgo_fast import inspect_plan
from zenalgo_delta import Bar
from zenalgo_data import observed_flow
from zenalgo_systems import elements,reaction
from zenalgo_oi import classify


def quote(q,s,distance):
    x=100+s*distance
    return dict(q,price=x,bid=x-.01,ask=x+.01)


class Recheck(TestCase):
    def test_no_chasing_after_reprice(self):
        for s in (1,-1):
            st,d,a,q=scenario(s)
            st['scenarios'].clear()
            # Both quotes stay inside 1.25 ATR of close. The executable side
            # is now beyond the original zone's 0.55 ATR radius.
            for move in (.65,.72):
                p,why=final_plan(st,'X',deepcopy(d),quote(q,s,move),100,364,100,1)
                self.assertEqual(why,'DISTANCE')
                self.assertIsNone(p)
            self.assertIsNotNone(final_plan(st,'X',d,quote(q,s,.62),100,364,100,1)[0])

    def test_saved_zone_and_active_plan_agree(self):
        for s in (1,-1):
            st,d,a,q=scenario(s)
            st.update(updated=360,rows={'X':d},stats=dict(free=100))
            d.update(quote=q,confirmation_source='DEALS')
            d['engine']['sides'][str(s)]['regime']=dict(risk=2.5)
            a['entry_plan']=dict(sl=d['sl'],tp=d['tp'])
            book=quote(q,s,.31)
            self.assertEqual(inspect_plan(st,'X',a,[364000,364010,book['bid'],book['ask']],364020),'DISTANCE')
            self.assertEqual(final_plan(st,'X',d,book,100,364,100,1)[1],'DISTANCE')
            self.assertFalse(st['positions'])

    def test_alternative_checks_its_own_zone(self):
        for s in (1,-1):
            st,d,a,q=scenario(s)
            st['scenarios'].clear()
            z=dict(name='POC',lo=100+s*.68,hi=100+s*.68)
            d['alternatives']=[dict(d,zone=z,system='Starter',family='PBV')]
            plan,why=final_plan(st,'X',d,quote(q,s,.72),100,364,100,1)
            self.assertIsNone(why)
            self.assertEqual(d['system'],'Starter')
            self.assertEqual((plan['sl'],plan['tp']),(d['sl'],d['tp']))

    def test_fresh_book_cannot_predate_decision(self):
        for s in (-1,1):
            st,d,a,q=scenario(s)
            self.assertEqual(final_plan(st,'X',d,dict(q,asof=362.99),100,364,100,1)[1],'BBO_UNAVAILABLE')

    def test_direction_mirror(self):
        results=[]
        for s in (-1,1):
            oi=classify(100+s,105,dict(price=100,oi=100),dict(delta=s,buy_vol=10+s,sell_vol=10-s))
            f=dict(volume=2,delta=s,cumulative=s*5,basis=.001*s,vector='HIGH_UP' if s>0 else 'HIGH_DOWN')
            results.append(elements(f,oi,1,s,s,s,s,s))
            self.assertTrue(reaction(dict(lo=100,hi=100),Bar(0,100,101,99,100,1),
                                     Bar(60,100,101,99,100+s,1),s,.25))
        self.assertEqual(results[0],results[1])

    def test_fractional_direction_cannot_create_a_trade(self):
        b=Bar(0,1,1,1,1,10)
        for field,v in [('T',1.9),('T',True),('v',True),('t',1.9),('i',True)]:
            rows=[dict(i=i+1,t=i+1,v=1,T=1) for i in range(10)]
            rows[-1][field]=v
            actual=observed_flow(rows,b,1)
            self.assertFalse(actual and actual['valid'],field)

    def test_sui_short_20261230_executable_price_left_swing_vah(self):
        st,d,a,q=scenario(-1)
        st['scenarios'].clear()
        d.update(system='Avenger Flow',family='PBV',zone=dict(name='Swing VAH',lo=.53725625,hi=.53725625),
                 sl=.5417,tp=.510)
        q.update(price=.53625,bid=.5362,ask=.5363,tick=.0001)
        from zenalgo_systems import in_zone_range
        atr=.00175
        self.assertTrue(in_zone_range(d['zone'],.55*atr,.5366))
        self.assertEqual(final_plan(st,'X',d,q,100,364,.5366,atr)[1],'DISTANCE')


class Prefetch(TestCase):
    def test_identical_closed_market_inputs_fewer_synchronous_requests(self):
        import tempfile
        from pathlib import Path
        from zenalgo_warm import prepare,restore
        from zenalgo_fixture import Fixture
        from zenalgo import cycle,fresh
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            t=1798462800+240
            early=Fixture(t-11)
            prepare(root,t-120,early,lambda:t-5)
            self.assertEqual(early.calls,13)
            scan=Fixture(t)
            restore(root,t-120,scan)
            self.assertEqual(len(scan.closed_hours),13)
            control=cycle(fresh(),Fixture(t))
            candidate=cycle(fresh(),scan)
            candidate['health']['requests']+=early.calls
            self.assertEqual(control,candidate)
            self.assertTrue(all('/kline/' in url and 'interval=Min60' in url for url in early.cache))

    def test_wrong_schedule_and_damaged_files_use_regular_path(self):
        import tempfile,json
        from pathlib import Path
        from zenalgo_warm import prepare,restore
        from zenalgo_fixture import Fixture
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            hour=1798462800
            self.assertEqual(hour%3600,0)
            rollover=Fixture(hour-10)
            prepare(root,hour-120,rollover,lambda:hour-5)
            self.assertEqual(rollover.calls,0)
            t=hour+120
            prepare(root,hour,Fixture(t-10),lambda:t-5)
            for at,parent in ((t,hour-120),(t+11,hour),(t-1,hour),(t+3600,hour)):
                f=Fixture(at)
                restore(root,parent,f)
                self.assertFalse(f.closed_hours)
            path=root/'.warm'
            data=json.loads(path.read_text())
            data['rows']['SOL_USDT'][-1][0]+=3600
            for content in (json.dumps(data),'null','{'):
                path.write_text(content)
                f=Fixture(t)
                restore(root,hour,f)
                self.assertEqual(f.closed_hours,{})
                self.assertTrue(f.bars('SOL_USDT'))
                self.assertEqual(f.calls,1)

class IndicatorEvidence(TestCase):
    def test_total_requires_both_matched_sources(self):
        from zenalgo_math import detector_volume
        flow=dict(at=360,valid=True,buy=12,sell=2,delta=10,spot_buy=2,spot_sell=5,spot_delta=-3)
        self.assertEqual(detector_volume(flow,360),dict(perp=[12,2],spot=[2,5],total=[14,7]))
        for change in (dict(at=300),dict(spot_buy=None),dict(delta=-10),dict(disputed=True),
                       dict(spot_delta=2),dict(valid=False)):
            self.assertIsNone(detector_volume(dict(flow,**change),360)['total'])

    def test_heavy_warmup_and_linearity(self):
        from zenalgo_math import heavy_averages
        bars=[Bar(300*i,i,i,i,i,1) for i in range(1,205)]
        rows=heavy_averages(bars)
        self.assertEqual(rows['MA13'][-1],[61500,198])
        self.assertEqual(rows['MA21'][-1],[61500,194])
        self.assertEqual(len(rows['EMA200']),5)
        self.assertEqual(rows['EMA200'][0][0],60300)
        self.assertFalse(heavy_averages(bars[:199])['EMA200'])
        self.assertEqual(heavy_averages(bars[:-1])['EMA50'][-1],rows['EMA50'][-2])

class Attribution(TestCase):
    def test_skipped_native_and_selected_alternative_do_not_share_reason(self):
        from zenalgo_timeline import account
        for s in (-1,1):
            st,d,a,q=scenario(s)
            st['scenarios'].clear()
            z=dict(name='POC',lo=100+s*.68,hi=100+s*.68)
            alt=dict(d,zone=z,system='Starter',family='PBV')
            d.update(bar=0,alternatives=[alt])
            d['engine']['sides'][str(s)]['choices']=[('Five Elements','TV',d['zone']),('Starter','PBV',z)]
            d['engine']['sides'][str(-s)]['choices']=[]
            d['suite']['candidates']=[dict(system=n,family=f,zone=v,side=s) for n,f,v in d['engine']['sides'][str(s)]['choices']]
            plan,why=final_plan(st,'X',d,quote(q,s,.72),100,364,100,1)
            self.assertIsNone(why)
            st['positions']['X']=dict(plan,opened=364,entry_cycle=362,
                signal=dict(system=d['system'],zone=d['zone'],family=d['family']))
            account(st,{'X':d},362)
            first,last=st['execution_audit']['recent']
            self.assertEqual((first['stage'],first['reason']),('LOCATION','DISTANCE'))
            self.assertEqual((last['stage'],last['reason']),('EXECUTED',None))
            self.assertEqual(first['quote_age_ms'],200)
            self.assertAlmostEqual(first['distance_atr'],.63)

class Interest(TestCase):
    def test_contraction_is_not_a_new_position(self):
        from research.core7 import interest
        for s,opening,closing in [(1,'LONG_ENTER','SHORT_CLOSE'),(-1,'SHORT_ENTER','LONG_CLOSE')]:
            plan=dict(side=s,system='Starter',family='PBV')
            def labels(tag,valid=True):
                return interest(plan,dict(oi=dict(tag=tag,valid=valid)),{'tape','support','both'})
            self.assertIn('delta_oi_true',labels(opening))
            self.assertIn('closing',labels(closing))
            self.assertNotIn('delta_oi_true',labels(closing))
            self.assertNotIn('not_exit_pbv',labels(closing))
            self.assertNotIn('opening',labels('NEUTRAL'))
            self.assertFalse(labels(opening,False))
