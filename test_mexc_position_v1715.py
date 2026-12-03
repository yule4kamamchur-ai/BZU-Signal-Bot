"""State-machine, chronology, normal-pullback and paired exit tests; no live orders."""
import copy, os, unittest
from unittest.mock import patch
import mexc_position_v1715 as p
import mexc_runner_v1713 as r
import mexc_lifecycle as life
import mexc_multi_scanner as sc
from test_mexc_runner_v1713 import a,NOW,bar
from test_mexc_hybrid_v15 import packed,item

START=NOW-8*p.H1

def tf(closes,step,side=1,now=NOW):
    end=now//step*step;out=[]
    for i,c in enumerate(closes):
        o=closes[i-1] if i else c
        h=max(o,c)+.035;l=min(o,c)-.035
        if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
        out.append(packed(end-(len(closes)-i)*step,o,h,l,c))
    return out

def position(side=1):
    x=a(side);x.update(phase='OPEN',symbol='ORDI_USDT',v171_asset_class='ALT',opened_ts=START,placed_ts=START,processed_until_ts=NOW-60000,stop_effective_ts=START,initial_stop=100-side,peak_r=.9,trade_id='abc',v167_route='SMC_ACCUMULATION',v1686_zone={'side':side,'low':99.5 if side==1 else 100.1,'high':99.9 if side==1 else 100.5,'known':START-60000},v171_entry={'h1_anchor':100-side*.95,'h1_known':START-60000},funding_status='FUNDING_SETTLED_RATE_MARK_PROXY',sizing={'position_usdt':200.,'risk_usd':2.,'v168_funding_reserve_rate':.0006})
    return x

def market(kind,side=1,now=NOW,valid=True):
    if kind=='reversal':
        x5=[100.5,100.4,100.2,100.1,99.9,99.7,99.35,99.25]
        x15=[101.1,101.,100.7,100.6,100.2,99.9,99.34,99.25]
        h1=[102,101.8,101.5,101.1,100.8,100.6,100.1,99.6]
    elif kind=='pullback':
        x5=[101.4,101.3,101.2,101.1,101.,100.9,100.8,100.7]
        x15=[99.9,100.1,100.3,100.5,100.8,101.0,101.3,101.1]
        h1=[98.5,99.,99.3,99.7,100.1,100.5,100.8,101.]
    else:
        x5=[100.2,100.3,100.1,100.2,100.1,100.2,100.1,100.2]
        x15=[100.2,100.3,100.1,100.2,100.1,100.2,100.1,100.2]
        h1=x15
    price=100+side*(x5[-1]-100)
    b=packed(now//60000*60000-60000,price,price+.02,price-.02,price)
    q=item([b],quote=price,ts=now,valid=valid)
    q.update(candles_5m=tf(x5,p.M5,side,now),candles_15m=tf(x15,p.M15,side,now),_trend_h1=tf(h1,p.H1,side,now),funding_events=[])
    return q

class Intelligence(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BZU_V1713_RETENTION':'true','BZU_V1715_POSITION_INTELLIGENCE':'true'})
        env.start();self.addCleanup(env.stop)
    def assess(self,x,q,now=NOW):return p.assess(x,r.Context(q,now),q['price'],x['stop'],x['peak_r'],now,now,.01)
    def test_normal_pullback_long_short_after_eight_hours(self):
        for side in (1,-1):
            x=position(side);q=market('pullback',side);d=self.assess(x,q)
            self.assertEqual(d['state'],'HOLD');self.assertEqual(d['reason'],'NORMAL_PULLBACK');self.assertEqual(d['held_minutes'],480);self.assertIsNone(d['early_stop'])
            self.assertIsNone(life.advance(x,q,NOW,round_price=sc.round_price));self.assertEqual(x['stop'],100-side)
    def test_confirmed_exit_before_profit_lock_long_short(self):
        for side in (1,-1):
            x=position(side);q=market('reversal',side);d=self.assess(x,q);self.assertEqual(d['state'],'EXIT');self.assertTrue(d['origin_break']);self.assertLess(x['peak_r'],1.5)
            res=life.advance(x,q,NOW,round_price=sc.round_price);self.assertEqual(res['reason'],'V1715_THESIS_INVALIDATED');self.assertEqual(res['closed_ts'],NOW);self.assertEqual(res['exit'],q['price']);self.assertEqual(x['v1714_exit_evidence']['source'],'THESIS_QUOTE')
    def test_quote_recovery_before_exit(self):
        x=position();q=market('reversal');q.update(price=99.75,bid=99.75,ask=99.75)
        d=self.assess(x,q);self.assertNotEqual(d['state'],'EXIT');self.assertIsNone(life.advance(x,q,NOW,round_price=sc.round_price))
    def test_no_exit_on_stale_quote_or_missing_data(self):
        x=position();q=market('reversal',valid=False);self.assertIsNone(life.advance(x,q,NOW,round_price=sc.round_price));self.assertNotEqual(x['v1715_decision']['state'],'EXIT');self.assertFalse(x['v1715_decision']['confirmed_exit'])
        q2=market('reversal',now=NOW+60000);q2['candles_15m']=[]
        self.assertIsNone(life.advance(x,q2,NOW+60000,round_price=sc.round_price));self.assertEqual(x['v1715_decision']['reason'],'DATA_INSUFFICIENT')
    def test_wick_not_closed_structure_break(self):
        x=position();q=market('flat');q['candles_15m'][-1]['l']=99.1
        d=self.assess(x,q);self.assertFalse(d['origin_break']);self.assertNotEqual(d['state'],'EXIT')
    def test_future_bar_cannot_confirm(self):
        x=position();q=market('flat');d=self.assess(x,q);q['candles_15m'].append(packed(NOW,100.2,100.3,98,98.5));d2=self.assess(x,q);self.assertEqual(d['state'],d2['state']);self.assertEqual(d['origin_break'],d2['origin_break'])
    def test_no_micro_stop_for_healthy_pullback_after_target(self):
        x=position();x.update(peak_r=4,stop=100.2,be_armed=True,v171_locked=True)
        q=market('pullback');d=self.assess(x,q);stop=r.protect(x,100.2,4,q['price'],NOW,.01,{},r.Context(q,NOW),'OBSERVED_M1',review=d)
        self.assertLess(stop,q['price']-.01);self.assertGreaterEqual(stop,100.2);self.assertTrue(x['v1713_runner_state']['retention_shortfall'])
    def test_hard_stop_and_hard_time_limit_still_active(self):
        x=position();q=market('pullback');q['candles_1m']=[packed(NOW-60000,100,100.1,98.9,100)];res=life.advance(x,q,NOW,round_price=sc.round_price);self.assertEqual(res['reason'],'STOP')
        x=position();x['opened_ts']=NOW-18*p.H1;res=life.advance(x,market('pullback'),NOW,round_price=sc.round_price);self.assertEqual(res['reason'],'TIME_EXIT')
    def test_migration_keeps_saved_structure_and_original_risk(self):
        x=position();d=p.seed(x,NOW);self.assertEqual(d['provenance'],'MIGRATED_SAVED_FIELDS');self.assertEqual(d['origin_boundary'],99.5);self.assertEqual(d['structural_anchor'],99.05);self.assertEqual(x['risk'],1);self.assertEqual(x['stop'],99);self.assertEqual(x['tp'],102)
        self.assertIs(p.seed(x,NOW+60000),d)
    def test_new_entry_seed_and_pairs_no_duplicate(self):
        x=position();x['opened_ts']=NOW-60000;x['placed_ts']=NOW-60000;p.seed(x,NOW-60000,at_admission=True);b={};p.register(b,x,NOW);p.register(b,x,NOW)
        self.assertEqual(len(b[p.COMPARE]['active']),1);pair=next(iter(b[p.COMPARE]['active'].values()));self.assertEqual(pair['start_kind'],'ENTRY');self.assertEqual(set(pair['tracks']),set(p.MODES));self.assertEqual(len(p.compare_positions(b)),5);self.assertIsNone(x.get('_v1715_variant'));self.assertEqual(pair['tracks']['ORIGINAL_RUNNER']['stop'],x['stop'])
    def test_paired_exit_uses_same_market_and_keeps_unclosed_counterfactual(self):
        x=position();b={};p.register(b,x,NOW);q=market('reversal');p.compare_advance(sc,b,{'ORDI_USDT':(q,)},NOW);pair=next(iter(b[p.COMPARE]['active'].values()));self.assertEqual(pair['outcomes']['ADAPTIVE']['reason'],'V1715_THESIS_INVALIDATED');self.assertIn('ORIGINAL_RUNNER',pair['tracks']);self.assertEqual(x['stop'],99)
        q=market('reversal',now=NOW+60000);q['candles_1m']=[packed(NOW,99.3,99.4,98.8,99.1)];p.compare_advance(sc,b,{'ORDI_USDT':(q,)},NOW+60000);self.assertEqual(p.compare_summary(b)['closed_pairs'],1);self.assertEqual(p.compare_summary(b)['variants']['ADAPTIVE']['mid_trade_model_all']['n'],1)
    def test_early_protection_only_uses_valid_structural_pivot(self):
        x=position();q=market('flat');q['price']=q['ask']=q['bid']=100.5
        with patch.object(p,'direction',side_effect=[-1,0,0]),patch.object(p,'defended',side_effect=[None,{'price':100.28,'known_ts':NOW-900000,'bar_ts':NOW-1800000,'step':p.M5}]):
            d=self.assess(x,q);self.assertEqual(d['state'],'PROTECT');self.assertGreater(d['early_stop'],100);self.assertLess(d['early_stop'],100.49)
        self.assertEqual(x['stop'],99)
    def test_real_early_lock_with_confirmed_pivot_no_retroactive_stop(self):
        for side in (1,-1):
            x=position(side);x.update(peak_r=1.40,processed_until_ts=NOW-120000)
            q=market('flat',side);cl=[100.40,100.52,100.62,100.48,100.50,100.86,101.14,101.38,101.33,101.24,101.10,100.96,100.84,100.76,100.60]
            q['candles_5m']=tf(cl,p.M5,side)
            if side==1:q['candles_5m'][4]['l']=100.30
            else:q['candles_5m'][4]['h']=99.70
            price=100+side*.60;q.update(price=price,bid=price,ask=price)
            q['candles_1m']=[bar(-2,100.5,100.65,100.15,100.63,side),bar(-1,100.63,100.65,100.59,100.60,side)]
            self.assertIsNone(life.advance(x,q,NOW,round_price=sc.round_price))
            self.assertEqual(x['v1715_decision']['state'],'PROTECT');self.assertGreater(side*(x['stop']-100),0);self.assertEqual(x['stop_effective_ts'],NOW);self.assertGreater(x['v1713_runner_state']['protected_net_usd'],0);self.assertLess(x['peak_r'],1.5)
            self.assertEqual(x['v1714_stop_change']['previous_stop'],100-side)
    def test_time_without_progress_is_not_exit(self):
        x=position();p.seed(x,START,at_admission=True);x['v1715_decision']={'last_progress_ts':START,'last_progress_r':.9,'observed_peak_r':.9}
        q=market('flat');d=self.assess(x,q);self.assertNotEqual(d['state'],'EXIT');self.assertTrue(d['stalled']);self.assertIsNone(life.advance(x,q,NOW,round_price=sc.round_price))
    def test_missing_analogue_not_a_fabricated_probability(self):
        x=position();q=market('pullback');d=self.assess(x,q);self.assertEqual(d['analogue']['status'],'INSUFFICIENT');self.assertIsNone(d['analogue']['expected_delta_usd']);self.assertGreater(d['remaining_net_usd'],0)

if __name__=='__main__':unittest.main()
