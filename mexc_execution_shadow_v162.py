"""v16.2 phase 1: matched-route and missed-opportunity Shadow logger.
No orders, no capital, no modification of the active learner. Fixed-bracket
counterfactuals, not realised PnL; equal initial price-risk units.
"""
from __future__ import annotations
import math
from collections import defaultdict
from mexc_opportunity import cost_r
from mexc_evidence import SHADOW_FAMILIES

M=60_000; HORIZON=18*60*M; MAX_AGE=20*60*M
FIELDS=('signal_id','signal_event_key','family','side','trigger_tf','order_type','entry','stop','tp','risk','tick','rank_score','regime','signal_known_ts','limit_ttl_min','fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate')

def ready(c):
    if c.get('status')!='READY' or not c.get('valid') or c.get('research_variant') or c.get('family') in SHADOW_FAMILIES or c.get('rejection_codes') or not c.get('signal_id') or not c.get('signal_event_key') or c.get('order_type') not in ('MARKET','LIMIT'): return False
    try:
        e,s,t,r,k=(float(c[x]) for x in ('entry','stop','tp','risk','tick')); side=c['side']
        return side in (-1,1) and all(math.isfinite(x) and x>0 for x in (e,s,t,r,k)) and side*(e-s)>0 and side*(t-e)>0 and math.isclose(r,abs(e-s),rel_tol=1e-7,abs_tol=1e-10)
    except (KeyError,TypeError,ValueError): return False

def rank(c): return float(c.get('rank_score') or 0.)

def route_pairs(candidates):
    """Only coavailable alternatives with the same detector identity, no synthetic price."""
    groups=defaultdict(dict)
    for c in sorted((x for x in candidates if ready(x)),key=rank,reverse=True):
        groups[c['signal_id']].setdefault(c['order_type'],c)
    return [g for g in groups.values() if set(g)=={'MARKET','LIMIT'} and g['MARKET']['signal_event_key']==g['LIMIT']['signal_event_key'] and g['MARKET']['side']==g['LIMIT']['side'] and g['MARKET']['family']==g['LIMIT']['family']]

def arm(c,symbol,now):
    if not ready(c): raise ValueError('Non-ready arm')
    d={k:c[k] for k in FIELDS if k in c}; market=c['order_type']=='MARKET'
    d.update(symbol=symbol,decision_ts=now,cursor=now,expires_ts=now+int(c.get('limit_ttl_min') or 8)*M,filled=market,opened_ts=now if market else None,result=None)
    return d

def finish(a,ts,why,px=None,quality='OBSERVED_M1'):
    gross=cost=net=None
    if quality=='OBSERVED_M1':
        if px is not None:
            gross=a['side']*(px-a['entry'])/a['risk'];cost=cost_r(a,px,partial=False);net=gross-cost
        elif why in ('UNFILLED','UNFILLED_TARGET'): gross=cost=net=0.
    a['result']={'closed_ts':ts,'reason':why,'quality':quality,'filled':a['filled'],'opened_ts':a['opened_ts'],'exit':px,'gross_r':gross,'cost_r':cost,'net_r':net,'funding':'NOT_MODELED'}
    return a['result']

def advance_arm(a,bars,now):
    """Bars are (open timestamp ms, O,H,L,C), sorted. Never use pre-decision wick.
    Uncertain sequence or coverage censors the arm. Pending limit requires a tick
    of penetration, not a touch. A gap through an open stop uses adverse open.
    """
    if a['result'] is not None: return a['result']
    e,s,tp,k=(float(a[x]) for x in ('entry','stop','tp','tick')); side=a['side']
    for ts,o,h,l,c in bars:
        end=ts+M; cursor=a['cursor']
        if end<=cursor or end>now: continue
        if ts>cursor: return finish(a,end,'DATA_GAP',quality='DATA_GAP')
        sh=l<=s if side==1 else h>=s; th=h>=tp if side==1 else l<=tp
        penetration=l<=e-k+1e-12*k if side==1 else h>=e+k-1e-12*k
        if ts<cursor:
            # Intraminute live registration: a full-minute wick could predate the order.
            if (a['filled'] and (sh or th)) or (not a['filled'] and (penetration or th)):
                return finish(a,end,'PARTIAL_START',quality='AMBIGUOUS_PARTIAL')
            a['cursor']=end;continue
        a['cursor']=end
        if not a['filled']:
            if end>a['expires_ts']:
                if ts<a['expires_ts'] and (penetration or th): return finish(a,end,'PARTIAL_EXPIRY',quality='AMBIGUOUS_PARTIAL')
                return finish(a,a['expires_ts'],'UNFILLED')
            if penetration:
                a['filled']=True;a['opened_ts']=end
                if th: return finish(a,end,'FILL_TARGET_SEQUENCE',quality='AMBIGUOUS_OHLC')
                if sh: return finish(a,end,'STOP_ON_FILL',min(o,s) if side==1 else max(o,s))
                continue
            if th: return finish(a,end,'UNFILLED_TARGET')
            continue
        if sh and th: return finish(a,end,'STOP_TARGET_SEQUENCE',quality='AMBIGUOUS_OHLC')
        if sh: return finish(a,end,'STOP',min(o,s) if side==1 else max(o,s))
        if th: return finish(a,end,'TARGET',tp)
        if end>=a['opened_ts']+HORIZON: return finish(a,end,'TIME',c)
    if now-a['decision_ts']>MAX_AGE: return finish(a,now,'UNOBSERVED_EXPIRED',quality='DATA_GAP')
    return None

def pair_result(p):
    arms=p['arms'];results=[a['result'] for a in arms.values()]
    if any(x is None for x in results): return None
    valid=all(x['quality']=='OBSERVED_M1' and x['net_r'] is not None for x in results)
    keys=('MARKET','LIMIT') if p['kind']=='ROUTE' else ('CHOSEN','ALTERNATIVE')
    x,y=[arms[k]['result'] for k in keys]
    return {**p,'resolved_ts':max(r['closed_ts'] for r in results),'usable':valid,'delta_r':y['net_r']-x['net_r'] if valid else None}

def make_pair(kind,key,a,b,symbol_a,symbol_b,now,selected=None):
    keys=('MARKET','LIMIT') if kind=='ROUTE' else ('CHOSEN','ALTERNATIVE')
    return {'kind':kind,'key':key,'decision_ts':now,'selected_route':selected,'arms':{keys[0]:arm(a,symbol_a,now),keys[1]:arm(b,symbol_b,now)}}

def snapshot(items,now=None):
    """Immutable lightweight pre-slot candidates; reject stale live quotes."""
    return [{'symbol':r['symbol'],'cluster':r['cluster'],'candidates':[dict(c) for c in r.get('candidate_diagnostics',[]) if ready(c) and (now is None or 0<=now-c.get('signal_known_ts',now))]} for r in items if r.get('analysis_fresh') and r.get('quote_valid') and r.get('cluster') and (now is None or isinstance(r.get('quote_ts'),int) and 0<=now-r['quote_ts']<=M)]

def observe(book,pre,items,new_orders,now):
    """Bounded live logger. New orders are actual PAPER placements (including pending).
    Slot alternatives are signal-level only; no claim they had enough free margin.
    """
    pending=book.setdefault('pending',{});resolved=book.setdefault('resolved',[]);seen=book.setdefault('seen',{});counts=book.setdefault('counts',{})
    by={r['symbol']:sorted([(int(b['t'])*1000,float(b['o']),float(b['h']),float(b['l']),float(b['c'])) for b in r.get('candles_1m',[])],key=lambda b:b[0]) for r in items}
    for key,p in list(pending.items()):
        for a in p['arms'].values(): advance_arm(a,by.get(a['symbol'],[]),now)
        result=pair_result(p)
        if result is not None:
            resolved.append(result);pending.pop(key);counts['resolved_total']=counts.get('resolved_total',0)+1
    def add(key,p):
        if key in seen or key in pending:return
        if len(pending)>=200:
            counts['capacity_skipped']=counts.get('capacity_skipped',0)+1;return
        pending[key]=p;seen[key]=now;counts['registered_total']=counts.get('registered_total',0)+1
    selected={(a['symbol'],a.get('signal_id'),a['order_type']):a for a in new_orders if a.get('placed_ts')==now}
    all_ready=[(r,c) for r in pre for c in r['candidates']]
    for r in pre:
        groups=route_pairs(r['candidates']);groups.sort(key=lambda g:(any((r['symbol'],c['signal_id'],c['order_type']) in selected for c in g.values()),rank(g['MARKET'])),reverse=True)
        for g in groups:
            a,b=g['MARKET'],g['LIMIT'];key='ROUTE:'+a['signal_event_key'];sr=next((x for x in ('MARKET','LIMIT') if (r['symbol'],a['signal_id'],x) in selected),None)
            add(key,make_pair('ROUTE',key,a,b,r['symbol'],r['symbol'],now,sr))
    for (sym,sig,route),order in selected.items():
        chosen=next(((r,c) for r,c in all_ready if r['symbol']==sym and c['signal_id']==sig and c['order_type']==route and math.isclose(c['entry'],order['entry'],rel_tol=1e-10)),None)
        if not chosen:continue
        r,c=chosen
        alts=[(r2,c2) for r2,c2 in all_ready if r2['cluster']==r['cluster'] and c2['signal_event_key']!=c['signal_event_key']]
        if not alts:continue
        r2,c2=max(alts,key=lambda x:rank(x[1]));key='SLOT:'+c['signal_event_key'];p=make_pair('SLOT_ALTERNATIVE',key,c,c2,sym,r2['symbol'],now,route);p['actual_reserved_risk_usdt']=order.get('sizing',{}).get('portfolio_reserved_risk_usd');add(key,p)
    book['seen']={k:t for k,t in seen.items() if now-t<48*60*M};book['resolved']=resolved[-1200:]
    usable=[r for r in book['resolved'] if r['usable']]
    return {'mode':'SHADOW_ONLY_STATIC_BRACKETS','pending':len(pending),'retained_resolved':len(book['resolved']),'usable_pairs':len(usable),'route_pairs':sum(r['kind']=='ROUTE' for r in usable),'slot_comparisons':sum(r['kind']=='SLOT_ALTERNATIVE' for r in usable),**counts,'funding':'NOT_MODELED','active_learning':False}

class PooledEvidence:
    """All assets, families and directions pooled. Use both arms only after both resolve.
    Unknown funding and OHLC fill proxy discount each event to half weight.
    A zero-R prior shrinks paired advantage; no per-cell fitting.
    """
    def __init__(self,labels):
        self.labels=sorted((p for p in labels if p['usable'] and p['kind']=='ROUTE'),key=lambda p:p['resolved_ts']);self.i=0;self.now=None;self.n=0.;self.fills=0.;self.market=0.;self.limit=0.;self.delta=0.
    def advance(self,now):
        if self.now is not None and now<self.now:raise ValueError('Time reversal')
        self.now=now
        while self.i<len(self.labels) and self.labels[self.i]['resolved_ts']<now:
            p=self.labels[self.i];self.i+=1;x=p['arms']['MARKET']['result'];y=p['arms']['LIMIT']['result'];w=.5
            self.n+=w;self.fills+=w*bool(y['filled']);self.market+=w*x['net_r'];self.limit+=w*y['net_r'];self.delta+=w*p['delta_r']
    def estimate(self):
        p=(4+self.fills)/(8+self.n);conditional=self.limit/(8+self.fills);m=self.market/(8+self.n)
        return {'pairs':self.i,'effective_n':self.n,'p_limit_fill_shrunk':p,'conditional_limit_net_r_shrunk':conditional,'market_net_r_shrunk':m,'limit_attempt_net_r_proxy':p*conditional,'paired_delta_r_shrunk':self.delta/(8+self.n),'preferred':('LIMIT' if self.delta>0 else 'MARKET') if self.n>=12 and abs(self.delta/(8+self.n))>=.05 else None}
