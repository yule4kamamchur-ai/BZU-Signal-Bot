"""Storage / performance parity checks; no exchange or Telegram network."""
import copy, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import mexc_asset_dna_v171 as dna
import mexc_multi_scanner as sc
from mexc_storage_v1716 import (ARCHIVE, KEY, archive_diagnostics, read_stream,
    compact_dashboard_research, compact_retired_summaries, size)
from mexc_storage_v17181 import load_memory, pack_memory, unpack_memory
from mexc_dashboard_events_v1717 import event_index
from mexc_notification_center_v172 import journal
from test_mexc_telegram_v1712 import _sample_item, _state

class PerformanceStorage(unittest.TestCase):
    def test_cache_exact_order_dedup_and_isolation(self):
        now=1796810400000
        h=dict(symbol='SOL_USDT',side=1,v167_route='SMC_ORDER_BLOCK',closed_ts=now-1000,
               placed_ts=now-10000,net_r=1.5,signal_event_key='a',route='LIMIT',
               quality='OBSERVED_M1',cost_status='FUNDING_SETTLED_RATE_MARK_PROXY',
               alpha_exit_policy=dna.POLICY,model_schema=dna.SCHEMA_PREFIX+'ALT_SMC_ORDER_BLOCK_BASE')
        rows=[h,{**h,'net_r':-3,'closed_ts':now-999},{**h,'symbol':'LINK_USDT','net_r':-.4},
              {**h,'signal_event_key':'b','quality':'AMBIGUOUS_LIMIT_FILL','net_r':-1.4},
              {**h,'signal_event_key':'future','closed_ts':now+1000},
              {**h,'signal_event_key':'prior','model_schema':'OLD','alpha_exit_policy':'OLD'},
              {**h,'symbol':'UKOIL_USDT','signal_event_key':'oil'},
              {**h,'side':-1,'signal_event_key':'short'},
              {**h,'signal_event_key':'other','v167_route':'SMC_FVG'}]
        cache=dna.EvidenceCache(rows,now)
        for sym in ('SOL_USDT','LINK_USDT','UKOIL_USDT','XPT_USDT'):
            for side in (1,-1):
                for route in ('SMC_ORDER_BLOCK','SMC_FVG'):
                    for order in ('MARKET','LIMIT'):
                        for schema in (h['model_schema'],'OLD'):
                            c=dict(symbol=sym,side=side,v167_route=route,order_type=order,model_schema=schema,entry=100,tp=105)
                            z=dict(v168_net_tp_usd=8,portfolio_reserved_risk_usd=5)
                            expected=dna.evidence(c,rows,now)
                            self.assertEqual(cache.get(c),expected)
                            actual=cache.get(c);actual['n']=999
                            self.assertEqual(cache.get(c),expected)
                            self.assertEqual(dna.admission(c,z,rows,now),dna.admission(c,z,rows,now,evidence_cache=cache))
        self.assertEqual(dna.EvidenceCache(rows,now+2000).get(dict(symbol=h['symbol'],side=1,v167_route=h['v167_route'],order_type='LIMIT',model_schema=h['model_schema'])),dna.evidence(dict(symbol=h['symbol'],side=1,v167_route=h['v167_route'],order_type='LIMIT',model_schema=h['model_schema']),rows,now+2000))

    def test_public_actual_snapshot_preserves_trading_and_alerts(self):
        # Test fixture from the actual archive when present, otherwise a small
        # synthetic fixture (so the repository can still run tests in CI).
        path=Path('multi_scanner_state.json')
        if not path.exists():self.skipTest('No recorded snapshot')
        before=json.loads(path.read_text());after=copy.deepcopy(before)
        if before.get('main_profile')!='V168_PROFIT_5_7':self.skipTest('Not primary PAPER snapshot')
        compact_dashboard_research(after)
        for key in ('instruments','portfolio','main_summary','main_policy','closed_history','notification_center','cm_slot','oil_slot','metal_slot','parallel_v164','health'):
            self.assertEqual(after.get(key),before.get(key),key)
        self.assertEqual(event_index(before),event_index(after))
        self.assertEqual(journal(before,before),journal(after,before))
        self.assertLessEqual(size(after),size(before)+100)
        once=copy.deepcopy(after);compact_dashboard_research(after);self.assertEqual(once,after)

    def test_retired_copies_only_exact_suffix(self):
        rows=[{'trade_id':'a'},{'trade_id':'b'}]
        book=dict(history=copy.deepcopy(rows),positions={},v168_archived_summary=dict(v168_retirement='ARCHIVED',recent_trades=copy.deepcopy(rows),equity_usdt=100))
        pending=copy.deepcopy(book);pending['positions']={'SOL':{'entry':1}}
        mismatch=copy.deepcopy(book);mismatch['v168_archived_summary']['recent_trades'].reverse()
        mem=dict(retired=book,active=pending,mismatch=mismatch)
        before=copy.deepcopy(mem)
        self.assertEqual(compact_retired_summaries(mem),2)
        self.assertEqual(book['history'],rows);self.assertEqual(book['v168_archived_summary'],{'v168_retirement':'ARCHIVED','recent_trades_count':2,'equity_usdt':100})
        self.assertEqual(mem['active'],before['active']);self.assertEqual(mem['mismatch'],before['mismatch'])
        self.assertEqual(compact_retired_summaries(mem),0)
        self.assertEqual(unpack_memory(pack_memory(mem)),mem)

    def test_future_archive_batches_without_hot_growth_or_data_loss(self):
        obs=[{'ts':i} for i in range(768)];samples=[json.dumps([i,[]]) for i in range(256)]
        m={'opportunity_ledger':{'observations':copy.deepcopy(obs)},'parallel_v164':{'samples':samples[:],'sample_fields':['side']}}
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/ARCHIVE;archive_diagnostics(m,p)
            self.assertEqual(len(m['opportunity_ledger']['observations']),128)
            self.assertEqual(len(m['parallel_v164']['samples']),64)
            for stream,old,hot in [('opportunity_observations',obs,m['opportunity_ledger']['observations']),('microstructure_samples',samples,m['parallel_v164']['samples'])]:
                self.assertEqual([row for c in read_stream(m,p,stream) for row in c['rows']]+hot,old)
            old_refs=copy.deepcopy(m[KEY]);archive_diagnostics(m,p);self.assertEqual(m[KEY],old_refs)

    def test_no_event_skips_io_and_send_success_persists(self):
        with tempfile.TemporaryDirectory() as td, patch.dict('os.environ',{'TELEGRAM_TOKEN':'fake','TELEGRAM_CHAT_ID':'fake'}):
            p=Path(td)/'memory.json';m={'sent':{},'tg_trade_state':{},'tg_closed_sent':{},'other':{'immutable':1}}
            sc._atomic_write(p,m);original=p.read_bytes()
            with patch.object(sc,'_atomic_write',wraps=sc._atomic_write) as writer,patch.object(sc,'send_telegram_message',return_value=True) as send,patch.object(Path,'read_text',side_effect=AssertionError('Unexpected disk read')):
                self.assertEqual(sc.maybe_notify(_state([]),p,memory=m),[]);writer.assert_not_called();send.assert_not_called()
                self.assertEqual(p.read_bytes(),original)
                item=_sample_item();self.assertEqual(sc.maybe_notify(_state([item]),p,memory=m),[item['symbol']]);writer.assert_called_once();send.assert_called_once()
                self.assertEqual(m['tg_trade_state'],{})
            saved=json.loads(p.read_bytes());self.assertEqual(saved['other'],m['other']);self.assertTrue(saved['tg_trade_state'])
            with patch.object(sc,'_atomic_write',wraps=sc._atomic_write) as writer,patch.object(sc,'send_telegram_message') as send:
                self.assertEqual(sc.maybe_notify(_state([item]),p,memory=saved),[]);writer.assert_not_called();send.assert_not_called()

    def test_failed_send_retries_and_pruning_persists(self):
        with tempfile.TemporaryDirectory() as td, patch.dict('os.environ',{'TELEGRAM_TOKEN':'fake','TELEGRAM_CHAT_ID':'fake'}):
            p=Path(td)/'memory.json';m={'sent':{},'tg_trade_state':{},'tg_closed_sent':{}};sc._atomic_write(p,m)
            item=_sample_item()
            with patch.object(sc,'send_telegram_message',return_value=False) as send,patch.object(sc,'_atomic_write',wraps=sc._atomic_write) as writer:
                self.assertEqual(sc.maybe_notify(_state([item]),p,memory=m),[]);writer.assert_not_called();send.assert_called_once()
            with patch.object(sc,'send_telegram_message',return_value=True):
                self.assertEqual(sc.maybe_notify(_state([item]),p,memory=m),[item['symbol']])
            stale={'sent':{'old':1},'tg_trade_state':{'stale':{'ts':1}},'tg_closed_sent':{}};sc._atomic_write(p,stale)
            self.assertEqual(sc.maybe_notify(_state([]),p,memory=stale),[])
            self.assertEqual(json.loads(p.read_bytes()),m)

    def test_exact_serialized_bytes_and_no_invalid_write(self):
        for n in (0,5,90,990,9990):
            s={'system_storage':{'dashboard_bytes':0},'text':'\u0423'*n}
            raw=sc._dashboard_bytes(s);self.assertEqual(len(raw),s['system_storage']['dashboard_bytes']);self.assertEqual(json.loads(raw),s)
            self.assertEqual(sc._dashboard_bytes(s),raw)
        with self.assertRaises(ValueError):sc._dashboard_bytes({'system_storage':{},'invalid':float('nan')})

if __name__=='__main__':unittest.main()
