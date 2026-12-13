"""Synthetic causal regressions; no claim of fitted profitability."""
import copy, unittest
import mexc_entry_v1683 as e
import mexc_profit_v168 as p
import mexc_supertrend_v166 as st
import mexc_multi_scanner as sc
from test_mexc_supertrend_v166 import T,SPEC,fixture,pack
from test_mexc_profit_v168 import hist
from test_mexc_regime_v164 import state_fixture


def bars(prices,step=60000,end=T,w=.025):
    return [sc.Bar(end-(len(prices)-i)*step,prices[i-1] if i else prices[0]-.01,max(prices[i-1] if i else prices[0]-.01,q)+w,min(prices[i-1] if i else prices[0]-.01,q)-w,q,100) for i,q in enumerate(prices)]

def mirror(rows):
    return [sc.Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close,b.volume) for b in rows]

def setup(kind,side=1):
    b,m,m15,h=fixture();end=T-T%300000
    five=[sc.Bar(end-(20-i)*300000,99.7,100.,99.5,99.8,100) for i in range(20)]
    five[-1]=sc.Bar(end-300000,99.8,100.22,99.75,100.15,100)
    if kind=='short1':m=bars([99.4+i*.01 for i in range(48)]+[99.88,99.94,100.,100.06,100.12,100.18,100.08,100.16])
    elif kind=='short2':m=bars([99.4+i*.01 for i in range(48)]+[99.88,99.94,100.,100.06,100.12,100.18,100.13,100.06,100.14])
    elif kind=='m5':m=bars([100.02]*48+[100.05,100.06,100.08,100.10,100.11,100.12,100.13,100.14])
    elif kind=='ignition':m=bars([100.,100.005,99.995]*18+[100.,100.05],w=.02);m15=mirror(m15);h=mirror(h)
    if side==-1:m,five,m15,h=map(mirror,(m,five,m15,h))
    q=m[-1].close;b.update(bid=q-.01,ask=q+.01,price=q,candles_1m=pack(m),candles_5m=pack(five),candles_15m=pack(m15),_trend_h1=pack(h),funding_rate=0.,funding_events=[])
    return b,m,five,m15,h

def selected(b,m,five,m15,h,consumed=None,now=T):
    out,d=e.select(sc,b,consumed or {},now,m1=m,m5=five,m15=m15,h1=h,spec=SPEC)
    return {c['setup']:c for c in out},d

class Entry1683(unittest.TestCase):
    def test_short_pullback_one_and_two_bars(self):
        for kind in ('short1','short2'):
            for side in (1,-1):
                with self.subTest(kind=kind,side=side):
                    b,m,five,m15,h=setup(kind,side);out,d=selected(b,m,five,m15,h)
                    if kind=='short1':self.assertIsNone(st.micro_pullback(m,side,b['tick'],sc.atr))
                    self.assertEqual(e.short_pullback(m,side,b['tick'],sc.atr)['pullback_bars'],int(kind[-1]));self.assertIn(e.SHORT,out);self.assertEqual(out[e.SHORT]['side'],side);self.assertEqual(out[e.SHORT]['signal_known_ts'],T)
    def test_m5_structure_without_m1_pullback(self):
        for side in (1,-1):
            b,m,five,m15,h=setup('m5',side);out,d=selected(b,m,five,m15,h)
            self.assertIsNone(st.micro_pullback(m,side,b['tick'],sc.atr));self.assertIn(e.STRUCTURE,out);self.assertEqual(out[e.STRUCTURE]['trigger_tf'],'M5');self.assertEqual(out[e.STRUCTURE]['side'],side)
            self.assertGreater(side*(out[e.STRUCTURE]['entry']-out[e.STRUCTURE]['stop']),0)
    def test_ignition_before_m15_flip(self):
        for side in (1,-1):
            b,m,five,m15,h=setup('ignition',side);out,d=selected(b,m,five,m15,h)
            self.assertEqual(st.context(m15,h,T)['side'],-side);self.assertEqual(out[e.IGNITION]['side'],side)
    def test_passive_retest_never_crosses_quote(self):
        for side in (1,-1):
            b,m,five,m15,h=setup('short1',side);out,d=selected(b,m,five,m15,h);c=out[e.RETEST]
            self.assertEqual(c['order_type'],'LIMIT');self.assertGreater(side*((b['ask'] if side==1 else b['bid'])-c['entry']),0);self.assertEqual(c['signal_event_key'],out[e.SHORT]['signal_event_key'])
    def test_future_bars_do_not_change_decision(self):
        b,m,five,m15,h=setup('m5');x=selected(b,m,five,m15,h)
        future=sc.Bar(T,100,500,1,400,100);self.assertEqual(x,selected(b,m+[future],five+[future],m15+[future],h+[future]))
    def test_chase_stale_and_gap(self):
        b,m,five,m15,h=setup('short1');out,d=selected(b,m,five,m15,h)
        self.assertIn(e.SHORT,out);self.assertNotIn(e.SHORT,selected({**b,'ask':102.,'bid':101.99},m,five,m15,h)[0]);self.assertFalse(selected({**b,'quote_ts':T-61000},m,five,m15,h)[0]);self.assertFalse(selected(b,m[:-2]+m[-1:],five,m15,h)[0]);self.assertNotIn(e.SHORT,selected(b,m,five,m15,h,{out[e.SHORT]['signal_event_key']:T})[0])
    def test_new_route_evidence_isolated(self):
        b,m,five,m15,h=setup('m5');c=selected(b,m,five,m15,h)[0][e.STRUCTURE];c=p.prepare(sc,b,c,[],[],{},T,m,five,m15,h,SPEC);self.assertIsNotNone(c);self.assertEqual(c['v167_route'],e.STRUCTURE)
        c=p.structural_tp(c,m15,h,T)[0];old=p.tag_target({**c,'v167_route':p.ROUTES[0]});self.assertEqual(p.estimate(c,[hist(old,i) for i in range(6)],[],[],[],T)['n'],0)
        self.assertFalse(p.estimate(c,[],[],[],[],T)['eligible']);self.assertTrue(p.estimate(c,[],[hist(c,i,source='SHADOW') for i in range(6)],[],[],T)['eligible'])
    def test_m5_actual_admission_after_evidence_and_money_gate(self):
        b,m,five,m15,h=setup('m5');c=selected(b,m,five,m15,h)[0][e.STRUCTURE];c=p.prepare(sc,b,c,[],[],{},T,m,five,m15,h,SPEC);c=p.structural_tp(c,m15,h,T)[0];z=p.size(c,{})
        self.assertIsNotNone(z,c.get('alpha_execution_reason'));self.assertGreaterEqual(z['portfolio_reserved_risk_usd'],4.4);self.assertLessEqual(z['portfolio_reserved_risk_usd'],15.);self.assertGreaterEqual(z['v168_net_tp_usd'],7.);self.assertLessEqual(z['effective_leverage'],5.)
        state=state_fixture(b,T);cold={};r=p.update(sc,cold,copy.deepcopy(state),{b['symbol']:b});self.assertEqual(r['open_count'],0);self.assertTrue(any(v['v167_route']==e.STRUCTURE for v in cold['v168_probes'].values()));self.assertEqual(r['v168'][b['symbol']]['entry_routes'][e.STRUCTURE],'SHADOW')
        book={p.slot(b['symbol'])+'_history':[hist(c,i,closed_ts=T-300000-i*60000) for i in range(3)]};r=p.update(sc,book,copy.deepcopy(state),{b['symbol']:b});self.assertEqual(r['open_count'],1);a=p.positions(book)[0];self.assertEqual(a['v167_route'],e.STRUCTURE);self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],7.);self.assertEqual(r['v168'][b['symbol']]['entry_routes'][e.STRUCTURE],'SELECTED')
    def test_below_money_minimum_remains_rejected(self):
        b,m,five,m15,h=setup('short1');c=selected(b,m,five,m15,h)[0][e.SHORT];c=p.prepare(sc,b,c,[],[],{},T,m,five,m15,h,SPEC);self.assertIsNone(p.size(c,{}));self.assertIn(c['alpha_execution_reason'],('V168_RISK_LT_4_40','V168_NET_TP_LT_7'))

if __name__=='__main__':unittest.main()
