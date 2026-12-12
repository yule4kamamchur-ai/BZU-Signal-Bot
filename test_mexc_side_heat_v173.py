"""v17.3 Side Heat Budget: 1st same-side position full, 2nd half, 3rd+ skipped.
Counted over CONCURRENTLY open same-side positions only (never over a streak)."""
import os,unittest
from unittest.mock import patch
import mexc_profit_v168 as p
import mexc_universe_v1718 as universe
from test_mexc_profit_v168 import candidate,protected,T

SYMS=list(universe.ACTIVE_SYMBOLS)
CAP={**p.budget({}),'deposit_usdt':1000.,'notional_usd':5000.,'risk_usd':15.}


def book(*positions,phase='OPEN'):
    """positions: (symbol, side) pairs, each already in locked profit (so the gate admits a new one)."""
    b={'_v168_asof':T};slots=[]
    for sym,side in positions:
        q=candidate(side=side,symbol=sym,dist=2.5,rr=3.);z=p.size(q,{},CAP);k=p.slot(sym);slots.append(k)
        a=protected(q,z)
        if phase!='OPEN':a={**q,'sizing':z,'phase':phase,'pnl_usd':0.}
        b[k+'_active']=a
    b['_v167_slots']=slots;return b


def new(side=1,symbol=None):return candidate(side=side,symbol=symbol or SYMS[0],dist=2.5,rr=3.)


class SideHeat(unittest.TestCase):
    def setUp(self):
        for k in ('BZU_SIDE_HEAT','BZU_SIDE_HEAT_STEPS'):os.environ.pop(k,None)
    def test_first_same_side_position_is_unchanged(self):
        c=new();z=p.size(c,book(),CAP);base=p.size(new(),{},CAP)
        self.assertEqual((z['side_heat_n'],z['side_heat_mult']),(0,1.));self.assertEqual(z['contracts'],base['contracts']);self.assertEqual(z['portfolio_reserved_risk_usd'],base['portfolio_reserved_risk_usd'])
    def test_second_same_side_is_halved_but_never_below_reference(self):
        full=p.size(new(),book(),CAP);c=new();z=p.size(c,book((SYMS[1],1)),CAP)
        self.assertIsNotNone(z);self.assertEqual((z['side_heat_n'],z['side_heat_mult']),(1,.5))
        self.assertLess(z['contracts'],full['contracts']);self.assertGreaterEqual(z['contracts'],z['reference_contracts'])
        self.assertAlmostEqual(z['contracts']/full['contracts'],.5,delta=.01)
        self.assertLessEqual(z['portfolio_reserved_risk_usd'],full['portfolio_reserved_risk_usd']*.5+.05)
        # levels are never touched, only quantity
        ref=new();self.assertEqual((c['entry'],c['stop'],c['tp']),(ref['entry'],ref['stop'],ref['tp']))
        self.assertEqual(z['risk_scale'],z['contracts']/z['reference_contracts']);self.assertGreaterEqual(p.recorded_scale(z),1.)
    def test_third_same_side_is_skipped(self):
        c=new();self.assertIsNone(p.size(c,book((SYMS[1],1),(SYMS[2],1)),CAP));self.assertEqual(c['alpha_execution_reason'],'V173_SIDE_HEAT_CAP')
    def test_opposite_side_is_not_counted(self):
        full=p.size(new(),book(),CAP);z=p.size(new(),book((SYMS[1],-1),(SYMS[2],-1)),CAP)
        self.assertEqual((z['side_heat_n'],z['side_heat_mult']),(0,1.));self.assertEqual(z['contracts'],full['contracts'])
        z=p.size(new(),book((SYMS[1],-1),(SYMS[2],1)),CAP);self.assertEqual(z['side_heat_n'],1)
    def test_short_side_symmetric(self):
        self.assertEqual(p.size(new(-1),book((SYMS[1],-1)),CAP)['side_heat_mult'],.5)
        c=new(-1);self.assertIsNone(p.size(c,book((SYMS[1],-1),(SYMS[2],-1)),CAP));self.assertEqual(c['alpha_execution_reason'],'V173_SIDE_HEAT_CAP')
    def test_pending_same_side_counts(self):
        z=p.size(new(),book((SYMS[1],1),phase='PENDING_LIMIT'),CAP)
        # a pending order still reserves risk, so the existing risk gate may refuse first; if sized, it must be halved
        if z is not None:self.assertEqual(z['side_heat_mult'],.5)
    def test_research_sizing_never_trimmed(self):
        full=p.size(new(),{},CAP,research=True);z=p.size(new(),book((SYMS[1],1),(SYMS[2],1)),CAP,research=True)
        self.assertIsNotNone(z);self.assertEqual(z['contracts'],full['contracts']);self.assertEqual(z['side_heat_mult'],1.)
    def test_reference_sized_trade_not_cut_below_reference(self):
        cap={**CAP,'risk_scale':1.};z=p.size(new(),book((SYMS[1],1)),cap)
        self.assertIsNotNone(z);self.assertEqual(z['contracts'],z['reference_contracts']);self.assertEqual(z['risk_scale'],1.)
    def test_env_disable_and_steps(self):
        with patch.dict(os.environ,{'BZU_SIDE_HEAT':'false'}):
            z=p.size(new(),book((SYMS[1],1),(SYMS[2],1)),CAP);self.assertIsNotNone(z);self.assertEqual(z['side_heat_mult'],1.)
        with patch.dict(os.environ,{'BZU_SIDE_HEAT_STEPS':'1,0.5,0.25'}):
            z=p.size(new(),book((SYMS[1],1),(SYMS[2],1)),CAP);self.assertEqual((z['side_heat_n'],z['side_heat_mult']),(2,.25));self.assertGreaterEqual(z['contracts'],z['reference_contracts'])
        with patch.dict(os.environ,{'BZU_SIDE_HEAT_STEPS':'garbage'}):self.assertEqual(p._heat_steps(),(1.,.5))
        with patch.dict(os.environ,{'BZU_SIDE_HEAT_STEPS':'1,1.5'}):self.assertEqual(p._heat_steps(),(1.,.5))
    def test_sizing_is_json_safe_and_deterministic(self):
        import json;b=book((SYMS[1],1));z1=p.size(new(),b,CAP);z2=p.size(new(),b,CAP);self.assertEqual(z1,z2);json.dumps(z1,allow_nan=False)


if __name__=='__main__':unittest.main()
