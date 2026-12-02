"""Live Shadow memory retention must not touch trades or truncate research."""
import copy
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import mexc_slot_opportunity_v1622 as sh
from test_mexc_slot_opportunity_v1622 import route,row,log,BUDGET
from test_mexc_execution_v162 import T,M
import mexc_multi_scanner as sc

class RetentionTests(unittest.TestCase):
    def test_counts_and_latest_rows_preserved(self):
        b={'resolved':[{'id':i} for i in range(500)],'decisions':[{'id':i} for i in range(300)],'pending':{'p':{'unfinished':True}},'counts':{'resolved_total':500,'usable_total':420}}
        before=copy.deepcopy(b['pending']);sh.trim_live(b)
        self.assertEqual([r['id'] for r in b['resolved']],list(range(100,500)))
        self.assertEqual([r['id'] for r in b['decisions']],list(range(100,300)))
        self.assertEqual(b['pending'],before)
        self.assertEqual(b['counts'],{'resolved_total':500,'usable_total':420,'retention_dropped_resolved':100,'retention_dropped_decisions':100})
        before=copy.deepcopy(b);sh.trim_live(b);self.assertEqual(b,before)
    def test_bytes_and_utf8_preserve_pending(self):
        b={'resolved':[{'id':i,'text':'а'*10000} for i in range(400)],'decisions':[{'id':i,'text':'б'*1000} for i in range(200)],'pending':{'p':{'text':'ґ'*20000}},'counts':{'resolved_total':400}}
        before=copy.deepcopy(b['pending']);size=sh.trim_live(b)
        self.assertLessEqual(size,sh.MAX_LIVE_BYTES);self.assertEqual(size,sh.live_bytes(b));self.assertEqual(b['pending'],before)
        self.assertEqual(b['counts']['resolved_total'],400)
        self.assertEqual(len(b['resolved'])+b['counts']['retention_dropped_resolved'],400)
        self.assertEqual(b['resolved'][-1]['id'],399)
    def test_legacy_oversize_pending_kept(self):
        b={'pending':{'p':{'text':'x'*(sh.MAX_LIVE_BYTES+1)}},'resolved':[{'usable':False}],'decisions':[{'id':1}]}
        before=copy.deepcopy(b['pending']);sh.trim_live(b)
        self.assertEqual(b['pending'],before);self.assertEqual(b['resolved'],[]);self.assertEqual(b['decisions'],[])
        self.assertTrue(sh.summary(b)['retention']['over_target'])
    def test_research_has_no_live_cap(self):
        b={'pending':{},'resolved':[{'id':i} for i in range(1300)],'decisions':[{'id':i} for i in range(450)],'seen':{'old':T-49*60*M},'counts':{'resolved_total':1300}}
        sh.advance_book(b,[],T,research=True)
        self.assertEqual(len(b['resolved']),1300);self.assertEqual(len(b['decisions']),450);self.assertEqual(b['seen'],{})
        a=route('SOL_USDT','A');c=route('LINK_USDT','B');pre=sh.snapshot([row(a),row(c)],T);pick=copy.deepcopy(a);pick['sizing']=sc._cap_sizing(pick,{},BUDGET)
        sh.record_admission(b,pre,pick,{},BUDGET,'CRYPTO',T,cap_size=sc._cap_sizing,reserved=sc._reserved,slot_group=sc._slot_group,research=True)
        self.assertEqual(len(b['decisions']),451);self.assertEqual(len(b['pending']),1)
    def test_skip_new_pending_when_bytes_exhausted(self):
        a=route('SOL_USDT','A');c=route('LINK_USDT','B');pre=sh.snapshot([row(a),row(c)],T);pick=copy.deepcopy(a);pick['sizing']=sc._cap_sizing(pick,{},BUDGET)
        # Reserve 64 KiB for metadata; leave too little for a new observation.
        b={'pending':{'legacy':{'text':'x'*(sh.MAX_LIVE_BYTES-64000)}}};before=copy.deepcopy(b['pending']);mem={}
        log(b,pre,pick,mem)
        self.assertEqual(b['pending'],before);self.assertEqual(mem,{})
        self.assertEqual(b['counts']['capacity_skipped_bytes'],1);self.assertEqual(b['decisions'][0]['pairs_registered'],0)
    def test_live_advance_trims_without_new_admission(self):
        b={'pending':{},'resolved':[{'id':i} for i in range(410)],'decisions':[{'id':i} for i in range(210)],'seen':{'old':T-49*60*M}}
        sh.advance_book(b,[],T);self.assertEqual(len(b['resolved']),400);self.assertEqual(len(b['decisions']),200);self.assertEqual(b['seen'],{})

    def test_run_cycle_publishes_bounded_shadow_status(self):
        from test_mexc_api_v1511 import mock_good
        b={'resolved':[{'usable':False,'key':str(i)} for i in range(450)],'decisions':[{'id':i} for i in range(250)],'counts':{'resolved_total':450}}
        with tempfile.TemporaryDirectory() as d,patch.dict('os.environ',{'BZU_SLOT_SHADOW_V1622':'true','TELEGRAM_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            state,mem=Path(d)/'state.json',Path(d)/'memory.json';mem.write_text(json.dumps({'slot_opportunity_v1622':b}))
            result=sc.run_cycle(state,mem,fetcher=mock_good)
            r=result['slot_opportunity_v1622'];saved=json.loads(mem.read_text())['slot_opportunity_v1622']
            self.assertEqual(r['mode'],'ADMISSION_SHADOW_ONLY');self.assertNotIn('error',r)
            self.assertEqual(r['retention']['section_bytes'],sh.live_bytes(saved));self.assertFalse(r['retention']['over_target'])
            self.assertEqual(len(saved['resolved']),400);self.assertEqual(saved['counts']['resolved_total'],450)
            self.assertEqual(saved['counts']['retention_dropped_resolved'],50)
            self.assertIn('h1_trend',result)

if __name__=='__main__':unittest.main()
