import copy, os, unittest
from unittest.mock import patch
import mexc_local_exit_v172 as local
import mexc_position_v1715 as p
import mexc_runner_v1713 as r
import mexc_lifecycle as life
import mexc_multi_scanner as sc
from test_mexc_position_v1715 import position,market,tf,NOW,START
from test_mexc_runner_v1713 import bar


def candidate(side=1):
    a=position(side);a['alpha_profile']=local.PROFILE
    a['_v1715_variant']=local.VARIANT
    return a


class LocalProtection(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BZU_V1713_RETENTION':'true','BZU_V1715_POSITION_INTELLIGENCE':'true','BZU_V172_LOCAL_EXIT_MODE':'SHADOW'})
        env.start();self.addCleanup(env.stop)

    def test_shadow_mode_does_not_switch_paper_or_probe(self):
        a=candidate();a.pop('_v1715_variant');self.assertEqual(p.mode(a),'ADAPTIVE')
        a['opened_ts']=NOW-60000;a['processed_until_ts']=a['opened_ts'];p.seed(a,a['opened_ts'],at_admission=True)
        b={};before=copy.deepcopy(a);p.register(b,a,NOW);p.register(b,a,NOW)
        pair=next(iter(b[p.COMPARE]['active'].values()))
        self.assertEqual(set(pair['tracks']),set(p.MODES)|{local.VARIANT});self.assertEqual(a,before)
        with patch.dict(os.environ,{'BZU_V172_LOCAL_EXIT_MODE':'PAPER'}):
            self.assertEqual(p.mode(a),local.VARIANT)
            a.pop('alpha_profile');self.assertEqual(p.mode(a),'ADAPTIVE')

    def test_normal_pullback_preserves_original_both_sides(self):
        for side in (1,-1):
            a=candidate(side);q=market('pullback',side)
            d=p.assess(a,r.Context(q,NOW),q['price'],a['stop'],a['peak_r'],NOW,NOW,.01)
            self.assertEqual(d['reason'],'NORMAL_PULLBACK');self.assertIsNone(d['early_stop'])
            self.assertIsNone(life.advance(a,q,NOW,round_price=sc.round_price));self.assertEqual(a['stop'],100-side)

    def test_origin_break_without_h1_flip(self):
        for side in (1,-1):
            a=candidate(side);q=market('reversal',side)
            # Prevent an original anchor break, keep H1 flat; M5/M15 still agree.
            a['v171_entry']={};q['_trend_h1']=tf([100]*8,p.H1,side)
            old=copy.deepcopy(a);old['_v1715_variant']='ADAPTIVE'
            d=p.assess(old,r.Context(q,NOW),q['price'],old['stop'],old['peak_r'],NOW,NOW,.01)
            self.assertFalse(d['confirmed_exit'])
            result=life.advance(a,q,NOW,round_price=sc.round_price)
            self.assertEqual(result['reason'],'V172_LOCAL_REVERSAL');self.assertEqual(result['exit'],q['price'])
            self.assertEqual(result['closed_ts'],NOW)

    def test_stale_quote_gap_or_recovery_cannot_exit(self):
        for side in (1,-1):
            for kind in ('stale','gap','recovery'):
                a=candidate(side);a['v171_entry']={};q=market('reversal',side);q['_trend_h1']=tf([100]*8,p.H1,side)
                if kind=='stale':q['quote_valid']=False;q['quote_ts']=NOW-120000
                if kind=='gap':a['data_gap']=True
                if kind=='recovery':q.update(price=100-side*.30,bid=100-side*.30,ask=100-side*.30)
                self.assertIsNone(life.advance(a,q,NOW,round_price=sc.round_price))
                self.assertFalse(a['v1715_decision']['confirmed_exit'])

    def test_profitable_structural_stop_below_old_point65_gate(self):
        for side in (1,-1):
            a=candidate(side);a['peak_r']=.60
            q=market('flat',side);price=100+side*.5;q.update(price=price,bid=price,ask=price)
            q['candles_5m']=tf([100.55,100.58,100.57,100.56,100.54,100.53,100.51,100.50],p.M5,side)
            q['candles_15m']=tf([100.37,100.40,100.45,100.50,100.55,100.52,100.54,100.50],p.M15,side)
            q['candles_1m']=[bar(-1,100.48,100.51,100.45,100.5,side)]
            pivot={'price':100+side*.30,'known_ts':NOW-900000,'bar_ts':NOW-1800000,'step':p.M5}
            with patch.object(p,'direction',side_effect=[-1,0,0]),patch.object(p,'defended',side_effect=[None,pivot]):
                d=p.assess(a,r.Context(q,NOW),price,a['stop'],a['peak_r'],NOW,NOW,.01)
            self.assertEqual(d['reason'],'LOCAL_STRUCTURAL_LOCK');self.assertGreater(r.net_per_unit(a,d['early_stop']),0)
            self.assertGreaterEqual(side*(price-d['early_stop']),.02);self.assertGreater(side*(d['early_stop']-a['stop']),0)

    def test_real_pivot_early_stop_applied_only_after_current_scan(self):
        for side in (1,-1):
            a=candidate(side);a.update(risk=2.4,stop=100-side*2.4,initial_stop=100-side*2.4,tp=100+side*4.8,peak_r=.60,processed_until_ts=NOW-120000)
            q=market('flat',side);cl=[100.40,100.52,100.62,100.48,100.50,100.86,101.14,101.38,101.33,101.24,101.10,100.96,100.84,100.76,100.60]
            q['candles_5m']=tf(cl,p.M5,side)
            q['candles_15m']=tf([100.65,100.58,100.63,100.60,100.67,100.62,100.65,100.60],p.M15,side)
            if side==1:q['candles_5m'][4]['l']=100.30
            else:q['candles_5m'][4]['h']=99.70
            price=100+side*.60;q.update(price=price,bid=price,ask=price)
            q['candles_1m']=[bar(-2,100.5,100.65,100.15,100.63,side),bar(-1,100.63,100.65,100.59,100.60,side)]
            baseline=copy.deepcopy(a);baseline['_v1715_variant']='ADAPTIVE'
            self.assertIsNone(life.advance(baseline,q,NOW,round_price=sc.round_price));self.assertEqual(baseline['stop'],100-side*2.4)
            self.assertIsNone(life.advance(a,q,NOW,round_price=sc.round_price));self.assertEqual(a['v1715_decision']['reason'],'LOCAL_STRUCTURAL_LOCK')
            self.assertGreater(r.net_per_unit(a,a['stop']),0);self.assertEqual(a['stop_effective_ts'],NOW)
            self.assertEqual(a['trail_reason'],local.POLICY);self.assertLess(a['peak_r'],.65)
            self.assertEqual(a['initial_stop'],100-side*2.4);self.assertEqual(a['tp'],100+side*4.8)

    def test_new_pivot_cannot_be_retroactive_exit(self):
        a=candidate();a['v1686_zone']={};a['v171_entry']={};q=market('reversal')
        q['_trend_h1']=tf([100]*8,p.H1);pivot={'price':99.8,'known_ts':NOW-900000,'bar_ts':NOW-1800000,'step':p.M5}
        with patch.object(p,'defended',side_effect=[None,None]):
            d=p.assess(a,r.Context(q,NOW),q['price'],a['stop'],a['peak_r'],NOW,NOW,.01)
        self.assertFalse(d['confirmed_exit'])
        a[local.KEY]={'pivot':{**pivot,'registered_ts':NOW}}
        with patch.object(p,'defended',side_effect=[None,None]):
            d=p.assess(a,r.Context(q,NOW),q['price'],a['stop'],a['peak_r'],NOW,NOW,.01)
        self.assertFalse(d['confirmed_exit'])

    def test_paired_summary_compares_adaptive_not_original(self):
        outcome=lambda usd:{'net_usd':usd,'quality':'OBSERVED_M1','cost_status':'FUNDING_SETTLED_RATE_MARK_PROXY'}
        b={p.COMPARE:{'history':[{'start_kind':'ENTRY','outcomes':{'ORIGINAL_RUNNER':outcome(9),'ADAPTIVE':outcome(4),local.VARIANT:outcome(5)}}]}}
        d=p.compare_summary(b)['variants'][local.VARIANT];self.assertEqual(d['baseline'],'ADAPTIVE');self.assertEqual(d['entry_observed_settled']['sum_delta_usd'],1)

if __name__=='__main__':unittest.main()
