import json
import unittest
from copy import deepcopy
from zenalgo_evidence import window,causes,record
from zenalgo_v3 import setup,intermediate,advance_setup
from zenalgo_delta import Bar
from zenalgo import fresh,cycle
from zenalgo_fixture import Fixture
from zenalgo_adapter import export


def minute(t, buy=4, sell=2, count=6, total=6):
    return dict(at=t,buy=buy,sell=sell,trades=count,valid=count>=10,delta=buy-sell if count>=10 else None,
                ohlcv=[100,101,99,100,total])


class Windows(unittest.TestCase):
    def test_isolation_and_future(self):
        history=[minute(60),minute(120),minute(180,0,100,100,100)]
        saved=deepcopy(history)
        self.assertEqual(window(history,120,1)['reason'],'LOW_COUNT')
        self.assertEqual(window(history,120,2)['delta'],4)
        self.assertEqual(window(history,120,2)['thin'],2)
        self.assertEqual(saved,history)
        self.assertEqual(window(history,120,3)['reason'],'GAP')
        self.assertEqual(window(history+history,120,2)['reason'],'DUPLICATE')
        self.assertEqual(window([minute(120,1,5,10)],120,1)['direction'],-1)

    def test_coverage_not_pooled(self):
        a=minute(60);b=minute(120)
        a['buy']-=1;b['buy']+=1
        self.assertEqual(window([a,b],120,2)['reason'],'COVERAGE')
        self.assertEqual(window([minute(60),minute(120,2,4)],120,2)['reason'],'AMBIGUOUS')
        self.assertEqual(window([minute(60),minute(120,2.1,3.8,6,6.2)],120,2)['reason'],'AMBIGUOUS')
        self.assertEqual(window([dict(minute(60),reason='CONFLICT_ID')],60,1)['reason'],'CONFLICT_ID')

    def test_intervening_reaction_without_future_oi(self):
        d=dict(market_state='RANGE',data_quality={'quality':'OK'})
        a=setup('X','Starter','PBV',1,dict(lo=100,hi=101),90,d,2)
        b=Bar(120,100,102,99.9,101.5,6)
        original=deepcopy(a)
        intermediate(a,b,180,235,minute(180,count=10))
        self.assertEqual(a,original)
        intermediate(a,b,180,260,minute(240,count=10))
        self.assertEqual(a['confirmation_timestamps'],{'touch':180,'reaction':180})
        self.assertFalse(a['sequence_confirmed'])
        advance_setup(a,260,180,102,False,False,True,True,[],True,True)
        self.assertTrue(a['sequence_confirmed'])
        self.assertEqual(a['confirmation_timestamps']['oi'],260)
        self.assertEqual(a['current_state'],'STRONG')
        intermediate(original,Bar(120,100,100,97,97,6),180,260,None)
        self.assertEqual(original['current_state'],'INVALIDATED')

    def test_reporting_separate_from_eligibility(self):
        a=dict(confirmation_timestamps=dict(touch=100,reaction=120),review_blocks=['TAPE','OI','ROUTE'])
        v=dict(valid=False,reason='LOW_COUNT')
        self.assertEqual(causes(a,1,v,{}),['LOW_COUNT','OI_MISSING'])
        row=dict(system='Starter',side=1,family='PBV',symbol='X',at=130,reason='SLOTS')
        state=dict(execution_audit=dict(recent=[row]))
        sides={'1':dict(veto=None,score=57,regime={'allowed':True}),'-1':dict(score=20)}
        plan=dict(system='Starter',side=1,family='PBV',risk_usdt=2.5,confirmation=dict(ready=False,reasons=['LOW_COUNT','OI_MISSING']))
        rows={'X':dict(trigger_bar=60,engine=dict(sides=sides),suite=dict(windows={'1':dict(reason='LOW_COUNT')},candidates=[plan]))}
        record(state,rows,130);record(state,rows,131)
        result=state['flow_audit']['systems']['Starter']
        self.assertEqual((result['plans'],result['common'],result['ready']),(1,1,0))
        self.assertEqual(result['execution'],{'SLOTS':1})
        self.assertEqual(result['conditions'],{'LOW_COUNT':1,'OI_MISSING':1})

    def test_dashboard_and_safe_serialization(self):
        s=cycle(fresh(),Fixture());s['mode']='FIXTURE'
        dashboard,_=export(s)
        self.assertEqual(dashboard['zen']['flow_audit'],s['flow_audit'])
        for k,d in s['rows'].items():
            self.assertEqual(set(d['suite']['windows']),{'1','2','3','5','14'})
        json.dumps(s,allow_nan=False)

    def test_intermediate_does_not_move_active_entry_or_exit(self):
        from unittest.mock import patch
        with patch('zenalgo_v3.intermediate',return_value=None):
            baseline=cycle(fresh(),Fixture())
        s=cycle(fresh(),Fixture())
        for field in ('positions','closed','stats','used'):
            self.assertEqual(s[field],baseline[field])
        for symbol,d in s['rows'].items():
            for field in ('system','family','status','sl','tp','reason','side'):
                self.assertEqual(d.get(field),baseline['rows'][symbol].get(field))

    def test_missing_stream_does_not_vote_against_position(self):
        from zenalgo_v3 import manage_thesis
        d=next(iter(cycle(fresh(),Fixture())['rows'].values()))
        d['engine']['flow']['delta']=-5000
        d['suite']['tape'].update(valid=False,delta=None)
        p=dict(side=1,entry=d['price'],initial_sl=d['price']*.9,sl=d['price']*.9,tp=d['price']*1.2,
               signal=dict(engine=d['engine']))
        manage_thesis(p,d,1000)
        self.assertEqual(p['health'],'UNKNOWN')
        self.assertNotIn('DELTA',p['health_reasons'])
        self.assertIsNone(p['review']['delta'])

class Exact14(unittest.TestCase):
    def rows(self):
        return [dict(minute(t),via='REST',reason='LOW_COUNT') for t in range(60,841,60)]
    def test_thin_is_diagnostic_only(self):
        from research.volume14 import audit
        rows=self.rows()
        for r in rows:r['ohlcv'][3]=99
        saved=deepcopy(rows)
        w=window(rows,840,14)
        self.assertEqual((w['trades'],w['thin'],w['delta']),(84,14,28))
        self.assertEqual(audit(rows),dict(windows=1,exact=1,thin=1,opposite=1))
        self.assertEqual(rows,saved)
        self.assertTrue(all(not r['valid'] and r['delta'] is None for r in rows))
        self.assertEqual(window(rows+[dict(rows[0],at=900,reason='AMBIGUOUS')],840,14),w)
    def test_gap_disagreement_and_partial(self):
        rows=self.rows()
        self.assertEqual(window(rows[:-1],840,14)['reason'],'GAP')
        self.assertEqual(window(rows+rows[:1],840,14)['reason'],'DUPLICATE')
        for bad in [dict(buy=3.99),dict(disputed=True),dict(reason='CONFLICT_ID'),dict(via=None),
                    dict(reason='SOURCE_DISAGREEMENT'),dict(trades=0),dict(buy=float('nan'))]:
            self.assertIsNone(window([dict(rows[0],**bad)]+rows[1:],840,14)['delta'])
    def test_exact_opposed_sources(self):
        from zenalgo_data import reconcile
        rest=dict(at=60,buy=4,sell=2,trades=6,valid=False,coverage=1,delta=None)
        r=reconcile(rest,dict(buy=2,sell=4,n=6),Bar(0,1,1,1,1,6),1)
        self.assertTrue(r['disputed'])
        self.assertEqual(r['reason'],'LOW_COUNT')
        self.assertFalse(r['valid'])
