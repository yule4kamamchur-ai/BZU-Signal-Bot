import copy
import json
import tempfile
import unittest
from pathlib import Path
from mexc_notification_center_v172 import journal, update, LIMIT, PROFILE


def active(i=0, ts=1000, **kw):
    return dict(symbol=['UKOIL_USDT','SOL_USDT','LINK_USDT','NEAR_USDT','APT_USDT'][i],trade_id=f'trade-{i}', opened_ts=ts, side=1, phase='OPEN', entry=100,stop=98,tp=106,stop_effective_ts=ts,**kw)


def state(ts, rows=(), closes=(), **kw):
    return dict(main_profile=PROFILE,main_status='OK',updated_ts=ts,health={'status':'OK'},oil_slot={'active_positions':list(rows)},closed_history=list(closes),**kw)


def advance(previous, current):
    current['notification_center']=journal(current, previous)
    return current


class NotificationsTest(unittest.TestCase):
    def test_five_positions_all_events_no_duplicates(self):
        p=state(1000);rows=[active(i,ts=1100+i,order_type='LIMIT' if i%2 else 'MARKET') for i in range(5)]
        q=advance(p,state(1200,rows));self.assertEqual([e['code'] for e in q['notification_center']['events']],['OPEN']*5)
        self.assertIn('LIMIT',q['notification_center']['events'][1]['title'])
        moved=[dict(a,stop=99,tp=107,stop_effective_ts=1300,tp1_hit=True,tp1_fill_price=102,tp1_hit_ts=1299) for a in rows]
        r=advance(q,state(1400,moved));codes=[e['code'] for e in r['notification_center']['events']]
        self.assertEqual(codes.count('SL'),5);self.assertEqual(codes.count('TP'),5);self.assertEqual(codes.count('TP1_HIT'),5)
        c=[dict(a,closed_ts=1500,net_usd=(-1 if i%2 else 2),reason='STOP' if i%2 else 'TAKE_PROFIT') for i,a in enumerate(moved)]
        z=advance(r,state(1600,[],c));events=z['notification_center']['events'];self.assertEqual(len(events),25);self.assertEqual(len({e['id'] for e in events}),25)
        self.assertEqual([e['kind'] for e in events[-5:]],['win','loss','win','loss','win'])
        self.assertEqual(advance(z,state(1700,[],c))['notification_center']['events'],events)
        self.assertEqual(journal(z,z),z['notification_center'])
    def test_initial_no_history_replay_and_pending(self):
        p=state(1000,[active(ts=900)]);old=dict(active(1,200),closed_ts=300,net_usd=2)
        self.assertEqual(journal(p)['events'],[])
        pending=dict(active(1,1100),phase='PENDING_LIMIT',opened_ts=None,order_type='LIMIT')
        q=advance(p,state(1200,[active(ts=900),pending],[old]));self.assertEqual(q['notification_center']['events'],[])
        filled=dict(pending,phase='OPEN',opened_ts=1150)
        r=advance(q,state(1300,[active(ts=900),filled],[old]));self.assertEqual(len(r['notification_center']['events']),1)
        self.assertEqual(r['notification_center']['events'][0]['code'],'OPEN')
    def test_failed_snapshot_keeps_checkpoint_and_late_close(self):
        p=advance(state(1000),state(1200,[active(ts=1100)]))
        bad=state(1400);bad['health']['status']='FAILED_DATA';bad=advance(p,bad)
        self.assertEqual(bad['notification_center'],p['notification_center'])
        missing=advance(bad,state(1600));self.assertEqual(len(missing['notification_center']['events']),1)
        close=dict(active(ts=1100),closed_ts=1300,net_usd=-3,reason='STOP')
        done=advance(missing,state(1800,[],[close]));self.assertEqual([e['code'] for e in done['notification_center']['events']],['OPEN','CLOSE'])
        self.assertEqual(done['notification_center']['active'],{})
    def test_intrascan_trade_and_runner_target(self):
        p=state(1000)
        c=dict(active(ts=1100),closed_ts=1190,net_usd=7,reason='TAKE_PROFIT',tp1_hit=True,tp1_fill_price=102,tp1_hit_ts=1150)
        q=advance(p,state(1200,[],[c]));self.assertEqual([e['code'] for e in q['notification_center']['events']],['OPEN','TP1_HIT','CLOSE'])
        a=active(1,1300,v171_runner=True,v1713_runner_state={'initial_target_reached':False})
        r=advance(q,state(1400,[a],[c]))
        b=dict(a,tp=108,v1713_runner_state={'initial_target_reached':True})
        s=advance(r,state(1500,[b],[c]));self.assertEqual([e['code'] for e in s['notification_center']['events'][-2:]],['TP','TARGET']);self.assertIn('Орієнтир',s['notification_center']['events'][-2]['title'])
    def test_bound_no_financial_state_mutation_and_disk_restart(self):
        p=state(1000,[active(ts=900)]);a=active(ts=900)
        for i in range(200):
            a=dict(a,stop=98+i*.001,stop_effective_ts=2000+i)
            current=state(2000+i,[a]);before=copy.deepcopy(current)
            p=advance(p,current);self.assertEqual({k:v for k,v in p.items() if k!='notification_center'},before)
        self.assertEqual(len(p['notification_center']['events']),LIMIT)
        self.assertLess(len(json.dumps(p['notification_center'],ensure_ascii=False,separators=(',',':')).encode()),40000)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'state.json';path.write_text(json.dumps(p));raw=path.read_bytes();q=state(3000,[a]);update(q,path)
            self.assertEqual(q['notification_center']['events'],p['notification_center']['events']);self.assertEqual(raw,path.read_bytes())

if __name__=='__main__':unittest.main()
