import os
import json
from unittest import TestCase
from unittest.mock import patch
from zenalgo_timeline import account


def sample(reason):
    zone=dict(name='OB',lo=1,hi=2)
    a=dict(system='Starter',family='F',side=1,zone=zone)
    b=dict(a,system='Market Regime',side=-1)
    other=dict(b,system='Other')
    sides={'1':dict(choices=[('Starter','F',zone)]),
           '-1':dict(choices=[('Market Regime','F',zone),('Other','F',zone)])}
    d=dict(b,bar=60,engine=dict(sides=sides),suite=dict(candidates=[a,b,other]),
           reason=reason,execution_review=dict(sequence='abc'),
           plan_checks=[dict(b,checked_at=119)],defensive_admission=dict(side=-1,evaluated_at=120,reasons=[reason]))
    if reason not in ('SHORT_BTC_UP','SHORT_LONG_CLOSE','M1_DELTA_UNCONFIRMED'):
        d.pop('defensive_admission')
    return {'positions':{},'defensive_admissions_v1':{'evaluated':1}}, {'APT':d}



@patch.dict(os.environ,MOON_ROUTE_RECEIPTS_ENABLED='1')
class Routes(TestCase):
    def test_selected_only(self):
        for reason in ('SHORT_BTC_UP','M1_DELTA_UNCONFIRMED','RISK_CAP','SLOTS','NET_RR'):
            st,rows=sample(reason)
            account(st,rows,120)
            a,b,c=st['execution_audit']['recent']
            self.assertEqual([r['reason'] for r in (a,b,c)],['RANK',reason,'RANK'])
            self.assertEqual(len({r['candidate_id'] for r in (a,b,c)}),3)
            self.assertIsNone(a['owner_evaluation_id'])
            self.assertEqual(b['setup_id'],'abc')
            self.assertTrue(b['evaluated'])
            self.assertEqual(bool(b['owner_evaluation_id']),reason in ('SHORT_BTC_UP','M1_DELTA_UNCONFIRMED'))
            restart=json.loads(json.dumps(st))
            account(restart,rows,120)
            self.assertEqual(restart,st)

    def test_review_is_local(self):
        st,rows=sample('SHORT_BTC_UP')
        d=rows['APT']
        d['plan_checks'].append(dict(d['suite']['candidates'][2],reason='NET_RR'))
        account(st,rows,120)
        self.assertEqual(st['execution_audit']['recent'][2]['reason'],'NET_RR')
        self.assertEqual(st['defensive_admissions_v1'],{'evaluated':1})

    def test_no_owner(self):
        st,rows=sample('SLOTS')
        for k in ('execution_review','defensive_admission','plan_checks'):
            rows['APT'].pop(k,None)
        account(st,rows,120)
        a,b,c=st['execution_audit']['recent']
        self.assertFalse(any(r['evaluated'] for r in (a,b,c)))
        self.assertEqual(a['reason'],'NOT_EVALUATED')

    @patch.dict(os.environ,MOON_ROUTE_RECEIPTS_ENABLED='0')
    def test_legacy(self):
        st,rows=sample('SHORT_BTC_UP')
        account(st,rows,120)
        self.assertEqual(st['execution_audit']['recent'][0]['reason'],'SHORT_BTC_UP')

    def test_terminal_overrides_preview(self):
        st,rows=sample('SHORT_BTC_UP')
        rows['APT']['suite']['candidates'][1]['reject']='NET_RR'
        account(st,rows,120)
        self.assertEqual(st['execution_audit']['recent'][1]['reason'],'SHORT_BTC_UP')

    def test_revisions_terminal_id_and_alternative_reason(self):
        st,rows=sample('M1_DELTA_UNCONFIRMED')
        d=rows['APT']
        selected=d['suite']['candidates'][1]
        alt=d['suite']['candidates'][2]
        d['plan_checks']=[dict(selected,checked_at=117,reason='NET_RR'),
                          dict(alt,checked_at=118,reason='ZONE_SIDE'),
                          dict(selected,checked_at=119)]
        account(st,rows,120)
        _,b,c=st['execution_audit']['recent']
        self.assertEqual(b['reason'],'M1_DELTA_UNCONFIRMED')
        self.assertEqual([x['reason'] for x in b['plan_checks']],['NET_RR',None])
        self.assertEqual(b['plan_check_id'],b['plan_checks'][-1]['plan_check_id'])
        self.assertNotEqual(b['owner_evaluation_id'],b['plan_check_id'])
        self.assertEqual(b['owner_kind'],'DEFENSIVE')
        self.assertIsNone(c['owner_evaluation_id'])
        self.assertEqual(c['reason'],'ZONE_SIDE')
        self.assertEqual([x['reason'] for x in c['plan_checks']],['ZONE_SIDE'])

    def test_preview_collision_and_plan_only(self):
        st,rows=sample('NET_RR')
        d=rows['APT']
        d.pop('defensive_admission',None)
        d.pop('execution_review')
        d['suite']['candidates'].append(dict(d['suite']['candidates'][2],reject='SIZE'))
        d['plan_checks']=[dict(d['suite']['candidates'][1],reason='NET_RR')]
        account(st,rows,120)
        _,b,c=st['execution_audit']['recent']
        self.assertIsNone(b['owner_evaluation_id'])
        self.assertIsNotNone(b['plan_check_id'])
        self.assertEqual(c['reason'],'AMBIGUOUS_PREVIEW')
        self.assertEqual(c['preview_reasons'],[None,'SIZE'])

    def test_preserve_all_nonterminal_revisions(self):
        st,rows=sample('SHORT_BTC_UP')
        a=rows['APT']['suite']['candidates'][2]
        rows['APT']['plan_checks'] += [dict(a,checked_at=117,reason='SIZE'),
                                     dict(a,checked_at=118,reason='ZONE_SIDE')]
        account(st,rows,120)
        c=st['execution_audit']['recent'][2]
        self.assertEqual(c['reason'],'ZONE_SIDE')
        self.assertEqual([x['reason'] for x in c['plan_checks']],['SIZE','ZONE_SIDE'])
        self.assertIsNone(c['owner_evaluation_id'])

    def test_repeated_trigger_terminal_receipt_not_detection(self):
        st,rows=sample('SHORT_BTC_UP')
        account(st,rows,120)
        first=st['execution_audit']['recent'][1]
        count=json.dumps(st['execution_audit']['counts'],sort_keys=True)
        d=rows['APT']
        d['defensive_admission']['evaluated_at']=121
        account(st,rows,121)
        recent=st['execution_audit']['recent']
        self.assertEqual(len(recent),4)
        last=recent[-1]
        self.assertTrue(last['repeated_trigger'])
        self.assertEqual(last['candidate_id'],first['candidate_id'])
        self.assertNotEqual(last['owner_evaluation_id'],first['owner_evaluation_id'])
        self.assertEqual(json.dumps(st['execution_audit']['counts'],sort_keys=True),count)
        restart=json.loads(json.dumps(st))
        account(restart,rows,121)
        self.assertEqual(restart,st)
        # A stale receipt carried into a new cycle is not a new owner decision.
        account(st,rows,122)
        self.assertEqual(len(st['execution_audit']['recent']),4)

    def test_malformed_or_nonterminal_proof_is_not_owner(self):
        for reason,at in [('RISK_CAP',120),('SHORT_BTC_UP',float('inf')),('SHORT_BTC_UP',119)]:
            st,rows=sample('SHORT_BTC_UP')
            rows['APT']['defensive_admission'].update(reasons=[reason],evaluated_at=at)
            account(st,rows,120)
            self.assertFalse(any(r['owner_evaluation_id'] for r in st['execution_audit']['recent']))
            self.assertEqual(st['execution_audit']['recent'][1]['reason'],'OWNER_RECEIPT_UNCONFIRMED')

    def test_cycle_on_off_economics_and_requests(self):
        from copy import deepcopy
        from zenalgo import cycle,fresh
        from zenalgo_fixture import Fixture
        from zenalgo_defensive import FLAG_NAMES
        def run(flag):
            st=fresh()
            evidence=[]
            with patch.dict(os.environ,dict.fromkeys(FLAG_NAMES,'0')|{'MOON_ROUTE_RECEIPTS_ENABLED':flag}):
                for index in range(2):
                    feed=Fixture(st['updated']+120) if index else Fixture()
                    with patch.object(feed,'request',wraps=feed.request) as calls:
                        st=cycle(st,feed)
                        evidence.append(([(deepcopy(call.args),deepcopy(call.kwargs)) for call in calls.call_args_list],
                                         st['health']['requests'],st['health']['http429']))
            return st,evidence
        off,a=run('0')
        on,b=run('1')
        self.assertEqual(a,b)
        for field in ('closed','positions','used','stats','scenarios','measurements','prior'):
            self.assertEqual(off.get(field),on.get(field),field)
