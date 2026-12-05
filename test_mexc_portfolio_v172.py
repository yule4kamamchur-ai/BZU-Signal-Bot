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
    def test_real_admission_five_slots_one_cycle_and_no_sixth(self):
        b=book(); pp=pool(); d=diagnostics()
        duplicate={**pp[0],'signal_id':'duplicate','signal_event_key':'dup','v167_expected':{'expected_usd':9.9}}
        selected=p.admit_ranked(sc,b,[*pp,duplicate],d,T)
        self.assertEqual(len(selected),5)
        active=p.positions(b)
        self.assertEqual([a['symbol'] for a in active],SYMS[:5])
        self.assertEqual(len({a['symbol'] for a in active}),5)
        self.assertEqual(sum(a['phase']=='OPEN' for a in active),3)
        self.assertEqual(sum(a['phase']=='PENDING_LIMIT' for a in active),2)
        self.assertIn('V172_MAX_POSITIONS',d[SYMS[5]]['rejections'])
        self.assertNotIn('duplicate',b['consumed_signals'])
        for a in active:
            z=a['sizing'];self.assertLessEqual(z['v168_margin_usd'],100+1e-8)
            self.assertLessEqual(z['v168_leverage'],5);self.assertLessEqual(z['position_usdt'],500)
            self.assertLessEqual(z['portfolio_reserved_risk_usd'],5+1e-8)
            self.assertGreaterEqual(z['v168_net_tp_usd'],7)
        risk,nom,margin=p.reservations(b,T)
        self.assertLessEqual(risk,25+1e-8);self.assertLessEqual(nom,2500)
        self.assertLessEqual(sum(a['sizing']['v168_margin_usd'] for a in active),500+1e-8)
        self.assertLess(margin,1000)
        # Even five protected trades consume all five position slots.
        for a in active:
            a.update(protected(a,a['sizing']))
        self.assertEqual(p.capacity_reason(b,SYMS[5],p.budget(b),T),'V172_MAX_POSITIONS')
        # A released slot is immediately reusable (but not its consumed signal).
        b[p.slot(SYMS[1])+'_active']=None
        fresh=pool()[5:];selected=p.admit_ranked(sc,b,fresh,diagnostics(),T)
        self.assertEqual(len(selected),1);self.assertEqual(len(p.positions(b)),5)
        self.assertIn(SYMS[5],{a['symbol'] for a in p.positions(b)})

    def test_real_admission_after_json_restart(self):
        b=book();p.admit_ranked(sc,b,pool(3),diagnostics(),T)
        b=json.loads(json.dumps(b));p.migrate_capital(b,T+120000)
        p.admit_ranked(sc,b,pool()[3:],diagnostics(),T)
        self.assertEqual(len(p.positions(b)),5);self.assertEqual(b['admissions'],5)
        self.assertEqual(p.account_equity(b),(1000.,1000.))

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
