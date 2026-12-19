import unittest
from unittest.mock import patch
from copy import deepcopy
import mexc_setup_optimizer_v179 as o
import mexc_paired_entry_v178 as p
import mexc_profit_v168 as profit
import mexc_multi_scanner as sc
from test_mexc_paired_entry_v178 import candidate,bar,T

# Use days aligned to UTC, independent of host time.
START=T//o.DAY*o.DAY
def sample(i,route='SMC_FVG',side=1,source='INDEPENDENT',tf='M5',bad=False):
    day=i//8;ts=START+day*o.DAY+(i%8)*o.STEP*2
    # Positive A, but C better, B weaker. Include losses, not infinite PF.
    a=.3 if i%4<2 else -.4
    b=.4 if i%4<2 else -.4
    c=(1.5 if i%4<3 else -.3) if not bad else -1.
    return dict(identity=str(i),symbol='ORDI_USDT',side=side,route=route,
                original_order_type='LIMIT',source=source,placed_ts=ts,end_ts=ts+o.STEP,risk_usd=10.,
                v179_plan={'version':o.VERSION,'tf':tf,'scale_source':'M1_ATR14'},
                context={'htf_state':'TREND','relative':'ALIGNED'},
                arms={k:dict(status='closed',net_r=v) for k,v in zip('ABC',(a,b,c))})

class Plans(unittest.TestCase):
    def test_every_route_has_own_plan(self):
        self.assertEqual(set(profit.ROUTES),set(o.PLANS))
        self.assertEqual(len(o.PLANS),19)
        self.assertEqual(o.PLANS['SMC_FVG'][0:2],('RETEST','MID'))
        self.assertEqual(o.PLANS['R24_MOMENTUM_NO_PULLBACK_CONTINUATION'][0],'IMPULSE')
    def test_scale_only_prior_fresh_completed_bars(self):
        m=[bar(T-(15-i)*o.STEP,100,101,99,100) for i in range(15)]
        self.assertEqual(o.m1_scale(m,T),2)
        self.assertEqual(o.m1_scale(m+[bar(T,100,110,90,100)],T),2)
        self.assertIsNone(o.m1_scale(m[:8]+m[9:],T))
    def test_c_geometry_and_no_fill_confirmation(self):
        book={};c=candidate();c['v167_route']='SMC_FVG'
        c['candles_1m']=[bar(T-(15-i)*o.STEP,100,101,99,100) for i in range(15)]
        self.assertTrue(p.register(book,c,T))
        pair=next(iter(book[p.KEY]['active'].values()));a=pair['arms']['A'];x=pair['arms']['C']
        for k in ('entry','stop','tp','risk','sizing','expires_ts'):self.assertEqual(a[k],x[k])
        self.assertEqual(x['v179_plan']['scale_source'],'M1_ATR14')
        item={'candles_1m':[bar(T,100.8,102,100.5,101.6)],'quote_valid':True,'bid':101.5,'ask':101.6,'quote_ts':T+o.STEP}
        o.advance_wait(x,item,T+o.STEP)
        self.assertEqual(x['phase'],'PENDING_LIMIT');self.assertEqual(x['placed_ts'],T+o.STEP)
        self.assertIsNone(x['opened_ts'])
        sc.advance(x,item,T+o.STEP,round_price=sc.round_price)
        self.assertIsNone(x['opened_ts'])
    def test_impulse_does_not_need_touch(self):
        c=candidate();c['v167_route']='LOCAL_M1_IGNITION'
        b={};p.register(b,c,T);x=next(iter(b[p.KEY]['active'].values()))['arms']['C']
        item={'candles_1m':[bar(T,101.2,101.9,101.1,101.8)],'quote_valid':True,'bid':101.7,'ask':101.8,'quote_ts':T+o.STEP}
        o.advance_wait(x,item,T+o.STEP)
        self.assertEqual(x['phase'],'PENDING_LIMIT')
    def test_two_bar_hold_requires_continuity(self):
        c=candidate();c['v167_route']='ST_M5_STRUCTURE'
        b={};p.register(b,c,T);x=next(iter(b[p.KEY]['active'].values()))['arms']['C']
        item={'candles_1m':[bar(T,101,101.7,100.9,101.5)],'quote_valid':True,'bid':101.4,'ask':101.5,'quote_ts':T+o.STEP}
        o.advance_wait(x,item,T+o.STEP)
        self.assertEqual(x['phase'],'WAIT_ROUTE')
        item.update(candles_1m=[bar(T+o.STEP,101.5,101.8,101.3,101.7)],quote_ts=T+2*o.STEP)
        o.advance_wait(x,item,T+2*o.STEP)
        self.assertEqual(x['phase'],'PENDING_LIMIT')
    def test_short_symmetric(self):
        c=candidate(side=-1);c['v167_route']='SMC_SWEEP_MSS'
        b={};p.register(b,c,T);x=next(iter(b[p.KEY]['active'].values()))['arms']['C']
        item={'candles_1m':[bar(T,99.4,99.7,98.4,98.8)],'quote_valid':True,'bid':98.7,'ask':98.8,'quote_ts':T+o.STEP}
        o.advance_wait(x,item,T+o.STEP)
        self.assertEqual(x['phase'],'PENDING_LIMIT')
    def test_gap_censors_c_not_a_b(self):
        b={};p.register(b,candidate(),T)
        pair=next(iter(b[p.KEY]['active'].values()))
        x=pair['arms']['C'];o.advance_wait(x,{'candles_1m':[]},T+3*o.STEP)
        self.assertEqual(x['status'],'censored')
        pair['arms']['A'].update(status='closed',net_r=1.)
        pair['arms']['B'].update(status='expired',net_r=0.)
        self.assertTrue(p._comparable(pair));self.assertFalse(o.valid(pair))
    def test_existing_ab_unchanged_and_switch(self):
        b={}
        with patch.object(o,'enabled',return_value=False):
            p.register(b,candidate(),T)
        old=deepcopy(b)
        o.summary(b,profit.ROUTES,T)
        self.assertEqual(old,b)
        self.assertEqual(set(next(iter(b[p.KEY]['active'].values()))['arms']),{'A','B'})

class Calibration(unittest.TestCase):
    def test_train_and_untouched_holdout(self):
        rows=[sample(i) for i in range(80)]
        now=START+11*o.DAY
        r=o.recommend(rows,rows[0],now)
        self.assertEqual(r['state'],'RESEARCH_READY');self.assertEqual(r['choice'],'C')
        self.assertGreaterEqual(r['train_n'],30);self.assertGreaterEqual(r['holdout_n'],20)
        self.assertEqual(r['holdout']['metrics']['wr_pct'],75.)
        self.assertGreater(r['holdout']['cluster_lower_r'],0)
    def test_holdout_failure_never_fallback(self):
        rows=[sample(i,bad=i>=48) for i in range(80)]
        r=o.recommend(rows,rows[0],START+11*o.DAY)
        self.assertEqual(r['state'],'HOLDOUT_FAILED');self.assertEqual(r['choice'],'A')
    def test_thin_data_and_distinct_route_contexts(self):
        r=sample(0)
        rows=[sample(i,route='SMC_ACCUMULATION') for i in range(80)]+[sample(i,side=-1) for i in range(80)]+[sample(i,tf='H1') for i in range(80)]+[sample(i,source='SELECTED') for i in range(80)]
        choice=o.recommend(rows,r,START+11*o.DAY)
        self.assertEqual(choice['n'],0);self.assertEqual(choice['choice'],'A')
    def test_future_labels_and_duplicates(self):
        rows=[sample(i) for i in range(80)]
        now=START+4*o.DAY
        r=o.recommend(rows*3,rows[0],now)
        self.assertEqual(r['n'],32);self.assertEqual(r['state'],'COLLECTING')
    def test_overlapping_train_labels_purged(self):
        rows=[sample(i) for i in range(80)]
        train,hold=o._split(rows)
        self.assertTrue(train and hold)
        cut=hold[0]['placed_ts']//o.DAY*o.DAY
        rows[0]['end_ts']=cut+o.DAY
        train2,hold2=o._split(rows)
        self.assertEqual(len(train2),len(train)-1);self.assertEqual(len(hold2),len(hold))
    def test_negative_dollar_expectancy_cannot_pass(self):
        rows=[sample(i) for i in range(80)]
        for row in rows:
            if row['arms']['C']['net_r']<0:row['risk_usd']=500.
        self.assertLess(o.metrics(rows,'C')['net_usd'],0)
        self.assertEqual(o.recommend(rows,rows[0],START+11*o.DAY)['choice'],'A')
    def test_no_fills_not_false_winrate(self):
        rows=[sample(i) for i in range(80)]
        for r in rows:r['arms']['C'].update(status='expired',net_r=0.)
        self.assertIsNone(o.metrics(rows,'C')['wr_pct'])
        self.assertEqual(o.recommend(rows,rows[0],START+11*o.DAY)['choice'],'A')
    def test_summary_19_and_frozen_forward(self):
        rows=[sample(i) for i in range(80)]
        for row in rows:row['v179_recommendation']={'choice':'A'}
        b={'v178_pairs':{'results':rows,'active':{}}}
        st=o.summary(b,profit.ROUTES,START+11*o.DAY)
        self.assertEqual(len(st['routes']),19)
        self.assertEqual(st['routes']['SMC_FVG']['walk_forward']['net_r'],st['routes']['SMC_FVG']['A']['net_r'])
        self.assertFalse(st['automatic_primary_selection'])

if __name__=='__main__':unittest.main()
