import json
import os
from unittest import TestCase
from unittest.mock import patch, mock_open
import zenalgo_config_receipt as c
from test_defensive_owner import case,do_admit,ON,CYCLE
from zenalgo_defensive import DELTA_FLAG

F=dict.fromkeys(ON,True)


@patch.dict(os.environ,{c.FLAG:'1','GITHUB_RUN_ID':'19','GITHUB_RUN_ATTEMPT':'1','SECRET':'private'})
class Truth(TestCase):
    def test_queued_flip_restart_handoff(self):
        old=dict(F,**{DELTA_FLAG:False})
        s={'positions':{'APT':{'opened':1}}}
        with patch.object(c,'desired',return_value=(F,8,9)):
            c.begin(s,old,10,False)
            self.assertEqual(s[c.KEY]['status'][DELTA_FLAG],'CONFIG_MISMATCH')
            s=json.loads(json.dumps(s))
            c.begin(s,old,12,True)
            self.assertEqual(s[c.KEY]['status'][DELTA_FLAG],'PENDING_HANDOFF')
            self.assertEqual(s[c.KEY]['effective_since'],10)
            with patch.dict(os.environ,GITHUB_RUN_ID='20'):
                c.begin(s,F,13,False)
                self.assertEqual(s[c.KEY]['effective_since'],13)
                self.assertEqual(s[c.KEY]['status'][DELTA_FLAG],'ACTIVE')
            self.assertEqual(s['positions'],{'APT':{'opened':1}})
            self.assertNotIn('private',json.dumps(s))
        with patch.object(c,'desired',return_value=(old,8,14)):
            c.begin(s,F,14,False)
            self.assertIsNone(s[c.KEY]['desired_flags'])

    def test_source_validation(self):
        for stamp,flags,ok in [(200,F,True),(201,F,False),(1,F,False),(200,ON,False),(200,{},False)]:
            raw=json.dumps(dict(flags=flags,updated_at=1,observed_at=stamp))
            with patch('builtins.open',mock_open(read_data=raw)):
                self.assertEqual(c.desired(200)[0] is not None,ok)

    def test_real_reject_and_idempotent_history(self):
        st,d,a,q=case(delta_confirmed=False)
        c.begin(st,F,CYCLE,False)
        do_admit(st,q,ON)
        proof=d['defensive_admission']
        self.assertEqual(proof['delta_detail'],'CLOCK')
        c.record(st,d,proof,'X',CYCLE)
        self.assertEqual(len(st['moon_owner_history_v1']),1)
        self.assertEqual(proof[c.KEY]['effective_flags'],proof['flags'])

    def test_off_and_unavailable(self):
        st={}
        with patch('builtins.open',side_effect=OSError):
            c.begin(st,F,1,False)
            self.assertIsNone(st[c.KEY]['config_mismatch'])
        with patch.dict(os.environ,{c.FLAG:'0'}):
            c.begin(st,F,2,False)
            self.assertFalse(st)

    def test_rollback_cannot_reenter_through_unknown(self):
        s={}
        for ts,ok in ((100,True),(90,False),(90,False),(101,True)):
            with patch.object(c,'desired',return_value=(F,ts,110)):
                c.begin(s,F,111,False)
                self.assertEqual(s[c.KEY]['desired_flags'] is not None,ok)
                s=json.loads(json.dumps(s))

    def test_separate_producer_and_failed_refresh(self):
        import tempfile
        from pathlib import Path
        from research.core16 import read_desired as observer
        def response(args,**kwargs):
            name=args[2].split('/')[-1]
            return json.dumps(dict(name=name,value='1',updated_at='2027-01-01T00:00:00Z',junk='private'))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'moon-desired.json'
            with patch.object(observer,'Path',side_effect=lambda x:Path(tmp)/x),patch.object(observer.subprocess,'check_output',side_effect=response):
                self.assertTrue(observer.observe())
                self.assertNotIn('private',path.read_text())
                self.assertEqual(json.loads(path.read_text())['flags'],F)
                with patch.object(observer.subprocess,'check_output',side_effect=OSError):
                    self.assertFalse(observer.observe())
                    self.assertFalse(path.exists())
