"""Causal, independent PAPER candidate ranking. No execution/geometry changes.

Historical outcome is net R per initial price risk, conditional on a fill.
Recency- and context-weighted positive/negative evidence is shrunk to a
neutral expectancy. Market context is a bounded ranking prior, NOT a
calibrated probability. Missing historic context is never fabricated.
"""
from __future__ import annotations
import math, os
from mexc_direction import contiguous, scale
from mexc_opportunity import rates, cost_r
from mexc_universe_v1718 import ACTIVE_SYMBOLS

VERSION = 'V173_DIRECTIONAL_EVIDENCE'
DEFAULT_ENABLED = False

def enabled():
    return os.getenv('BZU_V173_QUALITY', 'true' if DEFAULT_ENABLED else 'false').lower() in ('true', '1', 'yes')

DAY = 86400000
MAX_EPISODES = 512
HALF_LIFE = 2 * DAY
PRIOR_MASS = 8.
NUMERIC = {'stop_atr': .55, 'target_atr': .65, 'er': .30,
           'barriers': .9, 'net_rr': .65, 'stop_pct': .6,
           'entry_age': 1.5, 'anchor_age': 1.8,
           'd5': .65, 'd1': .8, 'transition': .8,
           'spread': .8, 'volatility': .8}
CATEGORICAL = {'symbol': .5, 'route': .8, 'regime': .8,
               'order': .35, 'entry_kind': .35, 'target_kind': .35}


def number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError, OverflowError):
        return None


def clip(v, lo, hi):
    return max(lo, min(hi, v))


def _log(v):
    v = number(v)
    return math.log1p(v) if v is not None and v >= 0 else None


def _closed_tail(rows, step, now):
    # The caller already has closed prefixes. Recheck to support offline replay.
    rows = [b for b in rows if b.ts + step <= now][-18:]
    if not contiguous(rows, step, 15) or not 0 <= now - rows[-1].ts - step < step:
        return []
    return rows


def _strength(rows, n=4):
    if len(rows) < n+1:
        return None
    changes = [b.close-a.close for a,b in zip(rows[-n-1:], rows[-n:])]
    if not all(math.isfinite(v) for v in changes):
        return None
    path = sum(abs(v) for v in changes)
    vol = scale(rows[:-1]) or scale(rows)
    if not vol or not math.isfinite(vol) or vol <= 0:
        return None
    net = sum(changes)
    # Signed close efficiency multiplied by saturated displacement in ATR.
    return (net/path if path else 0.) * min(1., abs(net)/vol)


def market_context(m1, m5, now):
    one = _closed_tail(m1, 60000, now)
    five = _closed_tail(m5, 300000, now)
    a = _strength(one); b = _strength(five); old = _strength(five[:-4])
    return {'m1': a, 'm5': b,
            'transition': clip((b-old)/2, -1., 1.) if b is not None and old is not None else None}


def features(c, z=None, context=None):
    """All features refer to placement; old rows lack direction by design."""
    stored = c.get('v172_quality') or (c.get('v167_expected') or {}).get('v172_quality') or {}
    if z is None and context is None and stored.get('version') == VERSION and isinstance(stored.get('features'), dict):
        saved=stored['features']
        if saved.get('side')==c.get('side') and saved.get('symbol')==c.get('symbol'):
            return {k:v for k,v in saved.items() if (k in NUMERIC and number(v) is not None and isinstance(v,(int,float))) or (k in CATEGORICAL and isinstance(v,str)) or k=='side'}
    f = c.get('v1685_features') or {}; entry = c.get('v171_entry') or {}
    profile = entry.get('adaptive_profile') or {}; ctx = context or {}
    e = number(c.get('entry')); d = number(c.get('risk')); tp = number(c.get('tp')); s = c.get('side')
    if not e or not d or not tp or min(e,d,tp)<=0 or s not in (1,-1):
        return None
    placed = c.get('placed_ts') or c.get('_quality_asof')
    def age(key):
        t = entry.get(key)
        return _log((placed-t)/60000) if isinstance(placed,int) and isinstance(t,int) and 0<=t<=placed else None
    rr = None
    if z:
        loss = number(z.get('portfolio_reserved_risk_usd')); gain = number(z.get('v168_net_tp_usd'))
        if loss and gain is not None and loss>0: rr = gain/loss
    if z is None:
        meta=c.get('v167_expected') or {}
        loss=number(meta.get('planned_loss_usd'));gain=number(meta.get('net_tp_usd'))
        if loss and gain is not None and loss>0:rr=gain/loss
    if rr is None:
        # Reconstruction for legacy observations only. Never use realized exit costs as a feature.
        order = c.get('route') or c.get('order_type') or 'LIMIT'
        stop = number(c.get('initial_stop')) or e-s*d
        spread = number(c.get('spread_cost_rate'))
        if spread is None: spread = .0004
        proxy = {'entry':e,'risk':d,'spread_cost_rate':max(0.,spread),**rates(c['symbol'],order)}
        reserve=.0006*e/d
        rr=(s*(tp-e)/d-cost_r(proxy,tp,partial=False)-reserve)/(1+cost_r(proxy,stop,partial=False)+reserve)
    def signed(k):
        v=number(ctx.get(k))
        return clip(s*v,-1.,1.) if v is not None else None
    spread = number(profile.get('spread_bps'))
    if spread is None and number(c.get('bid')) is not None and number(c.get('ask')) is not None:
        bid=float(c['bid']); ask=float(c['ask'])
        if 0<bid<=ask:spread=10000*(ask-bid)/((ask+bid)/2)
    out={'symbol':c.get('symbol'),'route':c.get('v167_route'),'regime':c.get('regime'),
         'order':c.get('order_type') or c.get('route'),'side':s,'entry_kind':entry.get('kind'),
         'target_kind':c.get('v1686_target_zone') or c.get('target_kind'),
         'stop_atr':_log(f.get('stop_atr')),'target_atr':_log(f.get('target_atr')),
         'er':number(f.get('er')),'barriers':_log(c.get('v168_barrier_count')),
         'net_rr':rr,'stop_pct':_log(100*d/e),'entry_age':age('known'),'anchor_age':age('h1_known'),
         'd5':signed('m5'),'d1':signed('m1'),'transition':signed('transition'),
         'spread':_log(spread),'volatility':_log(profile.get('atr_m5_pct'))}
    return {k:round(v,5) if isinstance(v,float) else v for k,v in out.items() if v is not None}


def _valid(h, now):
    if h.get('symbol') not in ACTIVE_SYMBOLS or not str(h.get('model_schema') or '').startswith('MEXC_V1711_ALT_'):
        return False
    if h.get('alpha_exit_policy') != 'V171_PROFIT_LOCK_RUNNER' or h.get('v1713_migrated') or h.get('v1715_migrated'):
        return False
    if h.get('close_origin') == 'MANUAL' or h.get('manual_request_id') or h.get('cost_status') != 'FUNDING_SETTLED_RATE_MARK_PROXY':return False
    t=h.get('placed_ts');o=h.get('opened_ts');end=h.get('closed_ts');y=number(h.get('net_r'))
    if not all(isinstance(v,int) for v in (t,o,end)) or not t<=o<end<now or now-end>21*DAY or y is None:return False
    if not h.get('signal_event_key') or h.get('side') not in (-1,1):return False
    q=h.get('quality')
    if q not in ('OBSERVED_M1','PARTIAL_ENTRY_BAR','AMBIGUOUS_LIMIT_FILL'):return False
    # Partial entry bars never get full weight; reject same/next-minute exits.
    if q!='OBSERVED_M1' and end < (o//60000+2)*60000:return False
    return isinstance(h.get('v1685_features'),dict) or bool(h.get('v172_quality') or (h.get('v167_expected') or {}).get('v172_quality'))


class QualityModel:
    def __init__(self, history, now):
        self.now=now; by_event={}
        # One resolved episode per symbol. Prefer actual PAPER; otherwise first placement.
        for h in history:
            if not _valid(h,now):continue
            key=(h['symbol'],h['signal_event_key']);shadow=h.get('source')=='SHADOW'
            order=(shadow,h['placed_ts'],h.get('v168_tp_band')!='BASE',str(h.get('signal_id') or h.get('trade_id') or ''),str(h.get('model_schema')),str(h.get('tp')))
            if key not in by_event or order<by_event[key][0]:by_event[key]=(order,h)
        chosen=sorted((h for _,h in by_event.values()),key=lambda h:h['closed_ts'],reverse=True)[:MAX_EPISODES]
        self.rows=[]
        for h in chosen:
            try: f=features(h)
            except (TypeError,ValueError,KeyError,ZeroDivisionError,OverflowError):continue
            if not f:continue
            shadow=h.get('source')=='SHADOW';q=h.get('quality')
            w=(.65 if shadow else 1.) * (1. if q=='OBSERVED_M1' else .35 if q=='PARTIAL_ENTRY_BAR' else .25)
            w*=2**(-(now-h['closed_ts'])/HALF_LIFE)
            self.rows.append((f,clip(float(h['net_r']),-4.,6.),w,h.get('v1713_policy'),h.get('v1715_policy')))
        self.cache={}

    def score(self,c,z,context=None):
        f=features({**c,'_quality_asof':self.now},z,context)
        if not f:return None
        # Cache repeated geometry/context within a scan; bounded by candidate pool.
        key=(tuple(sorted(f.items())),c.get('v1713_policy'),c.get('v1715_policy'))
        if key in self.cache:return self.cache[key]
        wins=losses=pos=neg=mass=mass2=0.;n=0;direction_mass=0.
        for old,y,base,policy,exit_policy in self.rows:
            if old.get('side')!=f['side'] or policy!=c.get('v1713_policy'):continue
            # Missing exit-policy identity in historical Shadow is weak transfer only.
            w=base*(1. if exit_policy==c.get('v1715_policy') else .5)
            dist=0.;count=0;present=0
            for k,scale_ in NUMERIC.items():
                if k in f and k in old:
                    dist+=min(9.,((f[k]-old[k])/scale_)**2);count+=1
                if k in f:present+=1
            if not count:continue
            distance=dist/count+sum(p for k,p in CATEGORICAL.items() if k in f and k in old and f[k]!=old[k])
            # Incomplete historical context cannot be treated as an exact match.
            coverage=count/max(1,present);w*=math.exp(-.5*distance)*coverage
            if w<1e-6:continue
            mass+=w;mass2+=w*w;n+=1
            if 'd5' in f and 'd5' in old:direction_mass+=w
            if y>0:wins+=w;pos+=w*y
            else:losses+=w;neg-=w*y
        # Neutral prior: no invented profitable edge when data are scarce.
        rr=clip(f.get('net_rr',1.8),.25,6.)
        loss0=1.;gain0=rr; p0=loss0/(loss0+gain0)
        win_mass=wins+PRIOR_MASS*p0;loss_mass=losses+PRIOR_MASS*(1-p0)
        p=win_mass/(mass+PRIOR_MASS)
        gain=(pos+PRIOR_MASS*p0*gain0)/win_mass
        loss=(neg+PRIOR_MASS*(1-p0)*loss0)/loss_mass
        expectancy=p*gain-(1-p)*loss
        conf=mass/(mass+PRIOR_MASS)
        # A bounded current-market ranking prior, not a fitted probability.
        # Counter-trend sweep setups retain their structural logic.
        factor=.5 if f.get('route') in ('LIQUIDITY_SWEEP','SMC_SWEEP_MSS') else 1.
        adjustment=factor*(.10*f.get('d5',0.)+.04*f.get('d1',0.)+.06*f.get('transition',0.))
        score=expectancy+adjustment*(1-conf*.5)
        out={'version':VERSION,'features':f,'score':round(score,6),'expected_net_r':round(expectancy,6),
             'p_win_estimate':round(p,6),'mean_win_r':round(gain,6),'mean_loss_r':round(loss,6),
             'positive_weight':round(wins,5),'negative_weight':round(losses,5),'confidence':round(conf,5),
             'effective_n':round(mass*mass/mass2,3) if mass2 else 0.,'evidence_mass':round(mass,5),
             'direction_evidence_mass':round(direction_mass,5),'n':n,'market_adjustment':round(adjustment*(1-conf*.5),6),
             'validated':False,'conditional_on_fill':True}
        self.cache[key]=out
        return out
