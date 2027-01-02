import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zenalgo_audit import research
from test_core9b_funding_chronology import Q


class Revisions(TestCase):
    def test_invalid_then_valid(self):
        for flag in ('1','0'):
            st={}
            for t,reason in [(150,'NO_TAPE'),(151,'NO_TAPE'),(160,None),(161,None)]:
                a=dict(id='x',trigger=60,system='Starter',family='f',side=1,sl=98,tp=108,
                       reason=reason,stage='MARKET_DATA' if reason else 'RISK',session='x',regime='x')
                with patch.dict(os.environ,MOON_RESEARCH_REVISIONS_ENABLED=flag),patch('zenalgo_audit.lifecycle',return_value=[a]):
                    research(st,{'X':dict(quote=Q)},{'X':[]},SimpleNamespace(now=t))
            audit=st['research']
            self.assertEqual(len(audit['open']),int(flag))
            self.assertEqual(len(audit['recent']),1+int(flag))
            if flag=='1':
                self.assertEqual(audit['recent'][-1]['revision'],'REVISED')
                self.assertEqual(audit['open']['X/Starter']['opened'],160)

    def test_rollback_cannot_fetch_for_revision(self):
        from zenalgo_delta import Bar
        st={}
        for t,reason in [(3380,'NO_TAPE'),(3500,None)]:
            a=dict(id='x',trigger=3300,system='Starter',family='f',side=1,sl=98,tp=108,
                   reason=reason,stage='MARKET_DATA' if reason else 'RISK',session='x',regime='x')
            with patch.dict(os.environ,MOON_RESEARCH_REVISIONS_ENABLED='1'),patch('zenalgo_audit.lifecycle',return_value=[a]):
                research(st,{'X':dict(quote=Q)},{'X':[]},SimpleNamespace(now=t))
        with patch.dict(os.environ,MOON_RESEARCH_REVISIONS_ENABLED='0'):
            research(st,{'X':dict(quote=Q)},{'X':[Bar(3540,100,100,100,100,1)]},SimpleNamespace(now=3620))
        self.assertFalse(st['research']['open'])
        self.assertEqual(st['research']['counts']['Starter']['incomplete'],1)

    def test_all_switch_sequences_across_restart(self):
        import json
        from itertools import product
        from zenalgo_delta import Bar
        for bits in product('01',repeat=3):
            st={}
            for flag,t in zip(bits,(3380,3500,3620)):
                failed=t==3380
                ideas=[dict(id='x',trigger=3300,system='Starter',family='f',side=1,sl=98,tp=108,
                          reason='NO_TAPE' if failed else None,stage='MARKET_DATA' if failed else 'RISK',
                          session='x',regime='x')] if t<3620 else []
                with patch.dict(os.environ,MOON_RESEARCH_REVISIONS_ENABLED=flag),patch('zenalgo_audit.lifecycle',return_value=ideas):
                    research(st,{'X':dict(quote=Q)},{'X':[Bar(3540,100,100,100,100,1)]},SimpleNamespace(now=t))
                st=json.loads(json.dumps(st))
            self.assertFalse(st['research']['open'])
            self.assertEqual(st['research']['counts']['Starter']['incomplete'],int(bits[:2]==('1','1')))
