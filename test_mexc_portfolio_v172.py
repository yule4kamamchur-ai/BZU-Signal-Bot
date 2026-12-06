"""V17.2 main-account admission, migration and cash-reservation regressions."""
import copy
import json
import math
import time
import unittest
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
from test_mexc_profit_v168 import candidate, hist, protected, T, CONTRACT

SYMS=[s['symbol'] for s in sc.INSTRUMENTS]

def book():
    b={'_v167_slots':[p.slot(s) for s in SYMS], '_v168_asof':T}
    p.migrate_capital(b,T)
    return b

def pool(n=7):
    result=[]
    for i,s in enumerate(SYMS[:n]):
        spec=sc.instrument_spec(s)
        c=candidate(side=1 if i%2==0 else -1, symbol=s,dist=1.5,rr=3.)
        c.update({k:spec[k] for k in ('short','label','cluster','cluster_ua','fee_tag','mexc_url')})
        c.update(v168=True,alpha_profile=p.PROFILE,status='READY',rr=3.,price=100.,score=90,
                 setup=p.ROUTES[0],setup_ua='test',side_ua='LONG' if c['side']==1 else 'SHORT',
                 quote_ts=T,signal_id=f'signal-{i}',signal_event_key=f'event-{i}',
                 order_type='MARKET' if i%2==0 else 'LIMIT',v167_expected={'expected_usd':10-i})
        result.append(c)
    return result

def diagnostics():
    return {s:{'entry_routes':{p.ROUTES[0]:'ELIGIBLE'},'rejections':[],
               'target_options':[{'eligible':True}]} for s in SYMS}

class MultiPosition172(unittest.TestCase):
    def test_best_only_then_five_equal_or_better_and_no_sixth(self):
        b=book(); pp=pool(); d=diagnostics()
        duplicate={**pp[0],'signal_id':'duplicate','signal_event_key':'dup','v167_expected':{'expected_usd':9.9}}
        selected=p.admit_ranked(sc,b,[*reversed(pp),duplicate],d,T)
        self.assertEqual(selected,{id(pp[0])})
        self.assertEqual(len(p.positions(b)),1)
        self.assertEqual(set(b['consumed_signals']),{'signal-0','event-0'})
        # Repeated scans do not promote the old weaker candidates just because
        # they are now the best remaining free symbols.
        for j in range(1,4):
            now=T+j*120000
            for c in pp[1:]:c['quote_ts']=now
            d=diagnostics()
            self.assertFalse(p.admit_ranked(sc,b,pp[1:],d,now))
            self.assertIn('V168_NOT_SELECTED',d[SYMS[1]]['rejections'])
        # Five equal/stronger independently ranked opportunities can coexist.
        for j,c in enumerate(pp[1:5],4):
            now=T+j*120000;b['_v168_asof']=now
            c.update(quote_ts=now,v167_expected={'expected_usd':10+(j-4)*.1})
            self.assertEqual(p.admit_ranked(sc,b,[c],diagnostics(),now),{id(c)})
        active=p.positions(b)
        self.assertEqual([a['symbol'] for a in active],SYMS[:5])
        self.assertEqual(len({a['symbol'] for a in active}),5)
        self.assertEqual(sum(a['phase']=='OPEN' for a in active),3)
        self.assertEqual(sum(a['phase']=='PENDING_LIMIT' for a in active),2)
        now=T+8*120000;b['_v168_asof']=now;d=diagnostics()
        pp[5].update(quote_ts=now,v167_expected={'expected_usd':20})
        self.assertFalse(p.admit_ranked(sc,b,[pp[5]],d,now))
        self.assertIn('V172_MAX_POSITIONS',d[SYMS[5]]['rejections'])
        self.assertNotIn('duplicate',b['consumed_signals'])
        for a in active:
            z=a['sizing'];self.assertLessEqual(z['v168_margin_usd'],100+1e-8)
            self.assertLessEqual(z['v168_leverage'],5);self.assertLessEqual(z['position_usdt'],500)
            self.assertLessEqual(z['portfolio_reserved_risk_usd'],15.+1e-8)
            self.assertGreaterEqual(z['v168_net_tp_usd'],7)
        risk,nom,margin=p.reservations(b,now)
        self.assertLessEqual(risk,75+1e-8);self.assertLessEqual(nom,2500)
        self.assertLessEqual(sum(a['sizing']['v168_margin_usd'] for a in active),500+1e-8)
        self.assertLess(margin,1000)
        for a in active:a.update(protected(a,a['sizing']))
        self.assertEqual(p.capacity_reason(b,SYMS[5],p.budget(b),now),'V172_MAX_POSITIONS')
        b[p.slot(SYMS[1])+'_active']=None
        self.assertEqual(p.admit_ranked(sc,b,[pp[5]],diagnostics(),now),{id(pp[5])})
        self.assertEqual(len(p.positions(b)),5)

    def test_rank_floor_survives_restart_and_allows_equal(self):
        b=book();pp=pool(3);p.admit_ranked(sc,b,pp,diagnostics(),T)
        b=json.loads(json.dumps(b));now=T+120000;p.migrate_capital(b,now);b['_v168_asof']=now
        pp[1]['quote_ts']=now;pp[2]['quote_ts']=now
        self.assertFalse(p.admit_ranked(sc,b,pp[1:],diagnostics(),now))
        pp[1]['v167_expected']['expected_usd']=10
        self.assertEqual(p.admit_ranked(sc,b,pp[1:],diagnostics(),now),{id(pp[1])})
        self.assertEqual(len(p.positions(b)),2);self.assertEqual(b['admissions'],2)
        self.assertEqual(p.account_equity(b),(1000.,1000.))

    def test_dna_negative_scores_and_strongest_active_reference(self):
        b=book();pp=pool(4)
        for c,r in zip(pp,[-2.,-3.,-1.,-1.5]):
            c.update(v171_runner=True,v167_expected={'v171_rank':r,'expected_usd':0.})
        # Exercise only selection here; the actual sizing path is covered above.
        from unittest.mock import patch
        def admit(k,group,state,book,**kw):
            c=state['instruments'][0];book[k+'_active']={**c,'phase':'OPEN','sizing':{}}
        with patch.object(sc,'_advance_single_slot',side_effect=admit),patch.object(p.position,'register'),patch.object(p,'capacity_reason',return_value=None):
            self.assertEqual(p.admit_ranked(sc,b,pp[:2],diagnostics(),T),{id(pp[0])})
            self.assertFalse(p.admit_ranked(sc,b,[pp[1]],diagnostics(),T+120000))
            self.assertEqual(p.admit_ranked(sc,b,[pp[2]],diagnostics(),T+240000),{id(pp[2])})
            self.assertFalse(p.admit_ranked(sc,b,[pp[3]],diagnostics(),T+360000))
        self.assertEqual(p.admission_quality({'rr':2,'v171_runner':True,'v167_expected':{}}),None)

    def test_fallback_when_best_is_stale_or_consumed_and_no_new_when_disabled(self):
        b=book();pp=pool(3);pp[0]['quote_ts']=T-120000
        b['consumed_signals']={pp[1]['signal_id']:T-1000}
        self.assertFalse(p.admit_ranked(sc,b,pp,diagnostics(),T,allow_new=False))
        self.assertEqual(p.admit_ranked(sc,b,pp,diagnostics(),T),{id(pp[2])})
        self.assertEqual(len(p.positions(b)),1)
        self.assertNotIn(pp[0]['signal_id'],b['consumed_signals'])

    def test_migration_preserves_positions_history_and_new_pnl(self):
        b=book();del b[p.CAPITAL_KEY];c=pool(1)[0];k=p.slot(c['symbol'])
        b[k+'_history']=[hist(c,1,net_usd=49.61)];b[k+'_active']={**c,'phase':'OPEN','pnl_usd':.77}
        b['peak']=151.;b['mdd']=4.;old=copy.deepcopy(b)
        p.migrate_capital(b,T)
        self.assertEqual(b[k+'_history'],old[k+'_history']);self.assertEqual(b[k+'_active'],old[k+'_active'])
        self.assertAlmostEqual(b[p.CAPITAL_KEY]['cash_adjustment_usdt'],850.39)
        self.assertAlmostEqual(p.account_equity(b)[0],1000.)
        self.assertAlmostEqual(p.account_equity(b)[1],1000.77)
        self.assertEqual(b[p.CAPITAL_KEY]['prior_mdd_usdt'],4.)
        b[k+'_active']=None;b[k+'_history'].append(hist(c,2,net_usd=5.))
        migration=copy.deepcopy(b[p.CAPITAL_KEY]);p.migrate_capital(b,T+120000)
        self.assertEqual(b[p.CAPITAL_KEY],migration);self.assertAlmostEqual(p.account_equity(b)[0],1005.)

    def test_low_cash_and_exchange_leverage(self):
        b=book();c=pool(1)[0];k=p.slot(c['symbol'])
        b[k+'_history']=[hist(c,1,net_usd=-990.)]
        self.assertIsNone(p.size(c,b));self.assertEqual(p.budget(b)['deposit_usdt'],10.)
        b=book();c=pool(2)[1];c['contract_spec']={**CONTRACT,'maxLeverage':2};c.update(stop=102.5,risk=2.5,tp=90.,rr=4.)
        z=p.size(c,b);self.assertIsNotNone(z);self.assertLessEqual(z['v168_leverage'],2);self.assertLessEqual(z['position_usdt'],200)

if __name__=='__main__':unittest.main()
