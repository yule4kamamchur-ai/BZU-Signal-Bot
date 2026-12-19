import unittest
from copy import deepcopy
import mexc_rehabilitation_v180 as r
import mexc_setup_optimizer_v179 as o
import mexc_paired_entry_v178 as paired
import mexc_profit_v168 as profit
import mexc_asset_dna_v171 as dna
from test_mexc_paired_entry_v178 import candidate,bar
from test_mexc_setup_optimizer_v179 import sample,START

NOW=START+11*o.DAY
def fixture():
    c=candidate()
    c['v178_origin']['tf']='M5'
    c.update(v178_context={'htf_state':'TREND','relative':'ALIGNED'},bid=101.5,ask=101.6,quote_ts=NOW,quote_valid=True)
    c['candles_1m']=[bar(NOW-(15-i)*o.STEP,100,101,99,100) for i in range(15)]
    b={paired.KEY:{'active':{},'results':[{**sample(i),'group':paired.group(c)} for i in range(80)],'seen':{},'counts':{}}}
    paired.register(b,c,NOW)
    p=next(iter(b[paired.KEY]['active'].values()))
    assert p['v179_recommendation']['choice']=='C'
    # C is actually confirmed and placed in subsequent scan, not retro-filled.
    ts=NOW+o.STEP
    item=dict(candles_1m=[bar(NOW,100.8,102,100.5,101.6)],quote_valid=True,bid=101.5,ask=101.6,quote_ts=ts)
    o.advance_wait(p['arms']['C'],item,ts)
    assert p['arms']['C']['phase']=='PENDING_LIMIT'
    c.update(quote_ts=ts,candles_1m=c['candles_1m']+item['candles_1m'])
    return c,b,p,ts

class Integration(unittest.TestCase):
    def test_prospective_exact_arm_only(self):
        c,b,p,ts=fixture();out=list(r.candidates(b,c,[],ts))
        self.assertEqual(len(out),1)
        x,a=out[0];self.assertEqual(a['arm'],'C')
        self.assertEqual(a['contracts'],5)
        self.assertEqual(a['risk_usd'],10)
        self.assertEqual(x['order_type'],'LIMIT')
        self.assertEqual(x['limit_ttl_min'],7)
        for k in ('entry','stop','tp','risk'):self.assertEqual(c[k],x[k])
        self.assertEqual(list(r.candidates(b,c,[],ts+o.STEP)),[])
    def test_no_unvalidated_or_wrong_event_or_context(self):
        c,b,p,ts=fixture()
        self.assertEqual(list(r.candidates(b,{**c,'entry':100.1},[],ts)),[])
        self.assertEqual(list(r.candidates(b,{**c,'signal_event_key':'other'},[],ts)),[])
        self.assertEqual(list(r.candidates(b,{**c,'v178_context':{'htf_state':'FLAT','relative':'ALIGNED'}},[],ts)),[])
        p['v179_recommendation']['state']='COLLECTING'
        self.assertEqual(list(r.candidates(b,c,[],ts)),[])
    def test_no_already_filled_or_unconfirmed(self):
        c,b,p,ts=fixture();p['arms']['C'].update(phase='OPEN',opened_ts=ts)
        self.assertEqual(list(r.candidates(b,c,[],ts)),[])
    def test_no_future_or_failed_holdout(self):
        c,b,p,ts=fixture();b[paired.KEY]['results'].clear()
        self.assertEqual(list(r.candidates(b,c,[],ts)),[])
    def test_exact_quantity_and_loss_revalidation(self):
        c,b,p,ts=fixture();_,a=next(r.candidates(b,c,[],ts))
        z=dict(contracts=5,contract_size=1.,risk_usd=10.)
        self.assertTrue(r.matching_size(z,a));self.assertFalse(r.matching_size({**z,'contracts':4},a))
        hs=[dict(v167_expected={'v180_activation':a},net_r=-1,closed_ts=NOW-i*o.DAY) for i in (2,1)]
        self.assertEqual(list(r.candidates(b,c,hs,ts)),[])
        self.assertFalse(profit.old_evidence(hs[0]))
        r.record_failures(b,hs,ts)
        self.assertEqual(list(r.candidates(b,c,[],ts)),[])
    def test_context_pooling_not_enough_for_activation(self):
        c,b,p,ts=fixture();p['v179_recommendation']['depth']=0
        self.assertEqual(list(r.candidates(b,c,[],ts)),[])
    def test_live_guards_survive_rehabilitation(self):
        c,_,_,_=fixture()
        c.update(v1685_features={'target_atr':2},model_schema='MEXC_V1711_TEST',v1684_barrier_strength=0)
        z={'v168_net_tp_usd':10.,'portfolio_reserved_risk_usd':10.}
        hs=[dict(symbol=c['symbol'],side=1,v167_route=c['v167_route'],signal_id=str(i),signal_event_key=str(i),placed_ts=NOW-100000-i*10000,closed_ts=NOW-90000-i*10000,net_r=-1,quality='OBSERVED_M1',cost_status='FUNDING_SETTLED_RATE_MARK_PROXY',alpha_exit_policy=dna.POLICY,model_schema=c['model_schema'],route='LIMIT') for i in range(3)]
        local={'side':1,'er':.8,'move_atr':1.5};htf={'side':1,'state':'TREND'}
        a=dna.admission(c,z,hs,NOW,htf,local)
        self.assertFalse(a['eligible']);self.assertIn(a['status'],r.LEGACY_REASONS)
        b=dna.admission(c,z,hs,NOW,htf,local,validated_challenger=True)
        self.assertTrue(b['eligible']);self.assertEqual(b['status'],'V180_OPTIMIZED_PROBATION')
        d=dna.admission(c,z,hs,NOW,htf,local,validated_challenger=True,btc_macro={'state':'BEARISH'},rel_alpha={'available':True,'label':'LAGGARD'})
        self.assertEqual(d['status'],'V176_BTC_BEARISH_LONG_LAGGARD')

if __name__=='__main__':unittest.main()
