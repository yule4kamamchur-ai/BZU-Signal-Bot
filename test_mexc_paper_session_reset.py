import copy
import os
import unittest
from unittest.mock import patch

import mexc_paper_session_reset as r
import mexc_profit_v168 as p
import mexc_profit_main_v1682 as main
import mexc_multi_scanner as sc
import mexc_notification_center_v172 as nc
import mexc_universe_v1718 as universe
import mexc_manual_v17165 as manual
import test_mexc_manual_v17165 as fixture
from test_mexc_profit_v168 import candidate, hist, T, state_fixture

NOW=fixture.T+30000

class PaperSessionReset(unittest.TestCase):
    def setup_book(self):
        a=fixture.ManualClose().pos()
        k=p.slot(a['symbol']);k2=p.slot('LTC_USDT')
        b={'_v167_slots':[k,k2],k+'_active':a,k2+'_active':{'symbol':'LTC_USDT','phase':'PENDING_LIMIT','signal_id':'pending','placed_ts':NOW-20000},k+'_history':[hist(candidate(),0,net_usd=-4.75,closed_ts=NOW-2000)],'v168_probe_history':[{'id':'keep'}],'v168_probe_unfilled':[{'id':'keep2'}],'v168_probes':{'keep':{'x':1}},'consumed_signals':{'used':NOW-1000},'cycles':8,'admissions':4,'peak':1010.,'mdd':9.}
        p.migrate_capital(b,NOW-3000)
        q=fixture.ManualClose().quote();q.update(analysis_fresh=True,cluster='CRYPTO',symbol=a['symbol'])
        return b,{a['symbol']:(q,)}

    def test_reset_and_preserve_learning(self):
        b,d=self.setup_book();before=copy.deepcopy(b)
        x=r.attempt(sc,b,d,NOW)
        self.assertEqual((x['status'],x['closed'],x['cancelled']),('RESET_DONE',1,1))
        self.assertEqual(p.account_equity(b),(1000.,1000.));self.assertFalse(p.positions(b))
        self.assertEqual(b['peak'],1000.);self.assertEqual(b['mdd'],0.)
        for key in ('v168_probe_history','v168_probe_unfilled','v168_probes','consumed_signals'):
            self.assertEqual(b[key],before[key])
        old=p.rows(before,'_history');h=p.rows(b,'_history')
        self.assertTrue(all(x in h for x in old));self.assertEqual(len(h),len(old)+1)
        self.assertTrue(manual.is_manual(h[-1]));self.assertEqual(h[-1]['exit'],d['LINK_USDT'][0]['bid'])
        self.assertNotIn('manual_request_id',h[-1]);self.assertEqual(h[-1]['financial_reset_id'],r.RESET_ID)
        self.assertEqual(r.session_history(b,h),[]);self.assertEqual(b[r.KEY]['cancelled'][0]['record'],before[p.slot('LTC_USDT')+'_active'])
        self.assertNotIn(p.slot('LTC_USDT')+'_unfilled',b)
        snapshot=copy.deepcopy(b);self.assertEqual(r.attempt(sc,b,d,NOW+120000),{'status':'ALREADY_RESET'});self.assertEqual(b,snapshot)

    def test_stale_quote_and_no_partial_mutation(self):
        b,d=self.setup_book();d['LINK_USDT'][0]['quote_ts']=NOW-31000;old=copy.deepcopy(b)
        self.assertEqual(r.attempt(sc,b,d,NOW)['status'],'WAITING_FRESH_QUOTE');self.assertEqual(b,old)
        d['LINK_USDT'][0]['quote_ts']=NOW;d['LINK_USDT'][0]['analysis_fresh']=False
        self.assertEqual(r.attempt(sc,b,d,NOW)['status'],'WAITING_FRESH_QUOTE');self.assertEqual(b,old)

    def summary(self,b,now):
        h=p.rows(b,'_history');t=r._totals(b,h)
        s={'initial_deposit':1000.,'asset_stats':universe.asset_stats(b,h),'close_origin_stats':manual.origin_stats(b,h,t['trades'],t['wins'],t['net_usd'])}
        r.present(b,s,h,now);return s

    def test_session_accounting_and_archived_rows(self):
        b,d=self.setup_book();r.attempt(sc,b,d,NOW)
        z=self.summary(b,NOW);self.assertEqual((z['trades'],z['wins'],z['realised_usdt'],z['weekly_closed_usdt']),(0,0,0.,0.));self.assertIsNone(z['pf'])
        self.assertTrue(all(a['trades']==0 for a in z['asset_stats'].values()))
        k=p.slot('LINK_USDT');h=hist(candidate(),1,net_usd=12.,net_r=2.,closed_ts=NOW+60000)
        b[k+'_history'].append(h);z=self.summary(b,NOW+120000)
        self.assertEqual((z['trades'],z['wins'],z['realised_usdt']),(1,1,12.));self.assertEqual(z['asset_stats']['LINK_USDT']['trades'],1);self.assertEqual(p.account_equity(b),(1012.,1012.))
        rows=b.pop(k+'_history');b['archived']={'trades':len(rows),'wins':sum(x['net_usd']>0 for x in rows),'net':sum(x['net_usd'] for x in rows),'gross_profit':sum(max(0,x['net_usd']) for x in rows),'gross_loss':sum(max(0,-x['net_usd']) for x in rows)};b['v1718_archived_asset_stats']=universe.add_stats({},rows);manual.archive_manual(b,rows);b['archived_last_closed_ts']=max(x['closed_ts'] for x in rows)
        z=self.summary(b,NOW+120000);self.assertEqual((z['trades'],z['wins'],z['realised_usdt']),(1,1,12.));self.assertEqual(z['asset_stats']['LINK_USDT']['net_usd'],12.);self.assertIsNone(z['weekly_closed_usdt']);self.assertEqual(p.account_equity(b),(1012.,1012.))

    def test_publish_and_notifications_new_session(self):
        b,d=self.setup_book();r.attempt(sc,b,d,NOW)
        summary=self.summary(b,NOW);summary.update(mode='PAPER_SEPARATE_ACCOUNT',asof_ts=NOW,reserved_usdt=0,reserved_notional_usdt=0,margin_used_usdt=0,free_margin_usdt=1000.)
        state={'updated_ts':NOW,'health':{'status':'OK'},'instruments':[{'symbol':'LINK_USDT','status':'IN_TRADE'}],'parallel_v164':{'accounts':{p.PROFILE:summary}}}
        main.publish(sc,state,{'parallel_v164':{'books':{p.PROFILE:b}}});self.assertEqual(state['closed_history'],[]);self.assertEqual(state['cm_slot']['daily']['trades'],0);self.assertEqual(state['portfolio']['open_count'],0);self.assertEqual(state['portfolio']['balance_usdt'],1000.)
        prev={'main_profile':p.PROFILE,'main_status':'OK','updated_ts':NOW-1000,'notification_center':{'schema':1,'asof_ts':NOW-1000,'active':{'old':{'symbol':'LINK_USDT'}},'events':[{'id':'old'}]}}
        j=nc.journal(state,prev);self.assertEqual(j['events'],[]);self.assertEqual(j['active'],{})

    def test_explicit_request_and_no_new_entry_in_reset_cycle(self):
        base,*_=fixture.fixture();now=fixture.T+30000
        base={**base,**fixture.ManualClose().quote(),'symbol':base['symbol'],'analysis_fresh':True,'quote_ts':now}
        with patch.dict(os.environ,{'BZU_PAPER_FINANCIAL_RESET':'false','BZU_V171_ASSET_DNA':'false','BZU_V1715_POSITION_INTELLIGENCE':'false'}):
            self.assertFalse(r.requested())
            b={};s=p.update(sc,b,state_fixture(base,now),{},allow_new=False);self.assertNotIn(r.KEY,b)
        with patch.dict(os.environ,{'BZU_PAPER_FINANCIAL_RESET':'true','BZU_V171_ASSET_DNA':'false','BZU_V1715_POSITION_INTELLIGENCE':'false'}):
            with patch.object(p,'admit_ranked',wraps=p.admit_ranked) as admit:
                b={};s=p.update(sc,b,state_fixture(base,now),{},allow_new=True)
                self.assertEqual(s['financial_reset_result']['status'],'RESET_DONE');self.assertEqual(s['balance_usdt'],1000.);self.assertFalse(s['allow_new']);self.assertFalse(admit.call_args.kwargs['allow_new'])

if __name__=='__main__': unittest.main()
