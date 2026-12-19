"""Prospective, paired PAPER-only entry research. No account reservations or orders.
Frozen geometry and quantity, causal M1 reclaim, same lifecycle, settled costs.
A miss is zero per opportunity; incomplete or censored pairs are not labels.
"""
from __future__ import annotations
import math
import os
from copy import deepcopy
from statistics import fmean, median
from mexc_opportunity import cost_r, funding_accrual
import mexc_setup_optimizer_v179 as opt

KEY='v178_pairs'
STEP=60000
MAX_ACTIVE=48
MAX_NEW=6
MAX_RESULTS=800
MAX_AGE=72*60*STEP
MIN_PAIRS=30
DAY=86400000
VERSION='V178_RECLAIM_PAIRED_1'

def enabled():
    return os.getenv('BZU_V178_PAIRED_ENTRY','true').lower() in ('true','1','yes')

def residual_state(alt,btc,now):
    """BTC-beta adjusted residual, beta estimated before evaluation window.
    All prices strictly aligned to 80 contiguous closed M15 returns.
    """
    step=900000;end=now//step*step
    stamps=range(end-80*step,end+1,step)
    def returns(rows):
        by={b.ts+step:b.close for b in rows if b.ts+step<=now}
        values=[by.get(t) for t in stamps]
        if not all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in values):return None
        return [y/x-1 for x,y in zip(values,values[1:])]
    a,b=returns(alt),returns(btc)
    if a is None or b is None:return None
    x,y=b[:-16],a[:-16];mx,my=fmean(x),fmean(y)
    den=sum((v-mx)**2 for v in x)
    if den<1e-12:return None
    cov=sum((v-mx)*(w-my) for v,w in zip(x,y));vary=sum((v-my)**2 for v in y)
    corr=max(-1.,min(1.,cov/math.sqrt(den*vary))) if vary>1e-12 else None
    raw=cov/den
    beta=(64*raw+16)/80
    r=[v-beta*w for v,w in zip(a,b)]
    m=median(r[:-16]);scale=1.4826*median(abs(v-m) for v in r[:-16])
    if scale<1e-8:return None
    def z(k):return sum(r[-k:])/(scale*math.sqrt(k))
    return dict(asof=end,beta=beta,corr_btc=corr,z30=z(2),z60=z(4),z240=z(16),turn=(sum(r[-2:])-sum(r[-4:-2]))/(2*scale))

def origin(c):
    z=c.get('v1686_zone') or {}
    level=c.get('retest_level') or c.get('reference') or c['entry']
    if not isinstance(level,(int,float)) or not math.isfinite(level) or level<=0:level=c['entry']
    if z and all(isinstance(z.get(k),(int,float)) for k in ('low','high')):
        level=z['high'] if c['side']==1 else z['low']
    return dict(level=level,entry=c['entry'],stop=c['stop'],anchor=c.get('structural_stop'),zone=deepcopy(z),known=c.get('signal_known_ts'),tf=c.get('setup_timeframe') or c.get('trigger_tf'))

def context(htf,local,relative,residual,side,macro):
    htf=htf or {};local=local or {};relative=relative or {};residual=residual or {};macro=macro or {}
    strength='UNKNOWN'
    if isinstance(residual.get('z60'),(float,int)):
        z=side*residual['z60'];turn=side*residual['turn']
        strength='ALIGNED' if z>=.75 and turn>=0 else 'OPPOSED' if z<=-.75 else 'MIXED'
    elif relative.get('available'):
        label=relative.get('label')
        strength='ALIGNED' if (side,label) in ((1,'LEADER'),(-1,'LAGGARD')) else 'OPPOSED' if (side,label) in ((1,'LAGGARD'),(-1,'LEADER')) else 'MIXED'
    return dict(htf_state=htf.get('state','UNKNOWN'),local_side=local.get('side'),local_er=local.get('er'),local_move_atr=local.get('move_atr'),relative=strength,relative_label=relative.get('label'),residual=deepcopy(residual),btc_pressure=(macro.get('pressure') or {}).get('level'),btc_side=(macro.get('pressure') or {}).get('pressure_side'))

def group(c):
    ctx=c.get('v178_context') or {}
    return '|'.join(map(str,(c['v167_route'],c['side'],c['order_type'],ctx.get('htf_state','UNKNOWN'),ctx.get('relative','UNKNOWN'))))

def _book(book):
    return book.setdefault(KEY,{'active':{},'results':[],'seen':{},'counts':{}})

def _count(b,key):
    b['counts'][key]=b['counts'].get(key,0)+1

def positions(book):
    return [a for p in book.get(KEY,{}).get('active',{}).values() for a in p['arms'].values()
            if a.get('status') not in ('closed','expired','censored')]

def _comparable(p):
    # Preserve A/B evidence even when a new C challenger is censored.
    return all(p['arms'].get(k,{}).get('status') in ('closed','expired') for k in ('A','B'))

def learn(rows,key,now):
    matched=[p for p in rows if p['group']==key and p['end_ts']<now and _comparable(p)]
    delta=[p['arms']['B']['net_r']-p['arms']['A']['net_r'] for p in matched]
    estimate=sum(delta)/(20+len(delta))
    # Exploratory recommendation only. No automatic changes to trading.
    return dict(choice='B' if len(delta)>=MIN_PAIRS and estimate>.03 else 'A',n=len(delta),shrunk_delta_r=estimate)

FIELDS=('symbol','side','entry','stop','tp','risk','tick','order_type','signal_id','signal_event_key','family','regime','model_schema','alpha_exit_policy','v167_route','fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','geometry_policy','trail_start_r','trail_atr_m5','alpha_limit_strict','v171_runner','v171_asset_class','v171_entry','v168_tp_band','v168_barrier_count','v168_barrier_class','v178_origin','v178_context','funding_rate')

def register(book,c,now,source='INDEPENDENT',active=None):
    b=_book(book);z=c.get('sizing') if source=='SELECTED' else c.get('_v178_pair_sizing')
    if not z or not c.get('v178_origin'):return False
    ev=c.get('signal_event_key') or c.get('signal_id')
    if not ev:return False
    identity='|'.join(map(str,(c['symbol'],c['side'],c['v167_route'],ev)))
    if identity in b['seen'] or len(b['active'])>=MAX_ACTIVE:return False
    if any(p['symbol']==c['symbol'] and p['route']==c['v167_route'] and p['side']==c['side'] for p in b['active'].values()):return False
    qty=z.get('contracts',0)*z.get('contract_size',0)
    if not math.isfinite(qty) or qty<=0:return False
    a={f:deepcopy(c[f]) for f in FIELDS if f in c}
    limit=c['order_type']=='LIMIT'
    a.update(sizing=deepcopy(z),phase='PENDING_LIMIT' if limit else 'OPEN',opened_ts=None if limit else now,placed_ts=now,processed_until_ts=now,stop_effective_ts=now,expires_ts=now+int(c.get('limit_ttl_min') or 8)*STEP,initial_stop=c['stop'],quality='OBSERVED_M1',peak_r=0.,be_armed=False,tp1_enabled=False,idea_review_enabled=False,time_stop_enabled=False)
    if active is not None:
        a=deepcopy(active)
    a.update(v178_pair=True)
    alt=deepcopy(a)
    # Same exact price, stop, target, contracts and cost assumptions. A MARKET
    # baseline has taker costs, retained conservatively for B's passive limit.
    alt.update(phase='WAIT_RECLAIM',opened_ts=None,processed_until_ts=now,placed_ts=now,order_type='LIMIT',alpha_limit_strict=True,quality='OBSERVED_M1',v178_wait_cursor=(now+STEP-1)//STEP*STEP)
    key=group(c)
    pair=dict(symbol=c['symbol'],side=c['side'],route=c['v167_route'],group=key,source=source,placed_ts=now,qty=qty,risk_usd=qty*c['risk'],arms={'A':a,'B':alt},context=deepcopy(c['v178_context']),recommendation=learn(b['results'],key,now))
    if opt.enabled():
        plan=opt.plan(c,now)
        if plan is not None:
            pair.update(v179_plan=plan,original_order_type=c['order_type'])
            pair['arms']['C']=opt.make_arm(a,plan,now)
            pair['v179_recommendation']=opt.recommend(b['results'],pair,now)
            _count(b,'v179_registered')
    b['active'][identity]=pair
    b['seen'][identity]=now;_count(b,'registered')
    return True

def register_candidates(book,selected,candidates,now):
    b=_book(book)
    b['seen']={k:v for k,v in b['seen'].items() if now-v<7*DAY or k in b['active']}
    n=int(bool(selected and register(book,selected,now,'SELECTED',book.get('v168_'+selected['symbol'].lower()+'_active'))))
    if not opt.enabled():
        for c in candidates:
            if n>=MAX_NEW or len(b['active'])>=MAX_ACTIVE:break
            if c is not selected and register(book,c,now):n+=1
        return
    # Balance research capacity by route, preserving the existing within-route
    # ranking. This affects only shadow registration, never the primary pool.
    from collections import Counter,deque
    counts=Counter(p['route'] for p in list(b['active'].values())+b['results'])
    buckets={}
    for c in candidates:
        if c is not selected and c.get('_v178_pair_sizing') and c.get('v178_origin'):
            buckets.setdefault(c['v167_route'],deque()).append(c)
    while buckets and n<MAX_NEW and len(b['active'])<MAX_ACTIVE:
        route=min(buckets,key=lambda r:(counts[r],r))
        c=buckets[route].popleft()
        if not buckets[route]:del buckets[route]
        if register(book,c,now):
            n+=1;counts[route]+=1

def _done(a,status,ts,reason,net=None):
    a.update(status=status,end_ts=ts,reason=reason,net_r=net)

def _wait(a,item,now):
    """Only a complete post-registration M1 can confirm. Stop/target first.
    No order can fill on the confirming bar or an old historical quote.
    """
    last=a['v178_wait_cursor'];deadline=a['expires_ts'];s=a['side'];tick=a['tick']
    level=a['v178_origin']['level']
    bars={int(c['t'])*1000:c for c in item.get('candles_1m',[]) or []}
    bound=min(now,deadline)
    while last+STEP<=bound:
        c=bars.get(last)
        if c is None:
            if now-last>2*STEP:_done(a,'censored',now,'WAIT_DATA_GAP')
            return
        try:o,h,l,cl=map(float,(c['o'],c['h'],c['l'],c['c']))
        except (KeyError,TypeError,ValueError):_done(a,'censored',now,'WAIT_INVALID_BAR');return
        if not all(math.isfinite(v) for v in (o,h,l,cl)) or not 0<l<=min(o,cl)<=max(o,cl)<=h:
            _done(a,'censored',now,'WAIT_INVALID_BAR');return
        last+=STEP;a['v178_wait_cursor']=last;a['processed_until_ts']=last
        if (l<=a['initial_stop'] if s==1 else h>=a['initial_stop']) or (h>=a['tp'] if s==1 else l<=a['tp']):
            _done(a,'expired',last,'THESIS_ALREADY_TRAVERSED',0.);return
        if s*(cl-level)<0:a.pop('v178_confirmed_ts',None)
        if (l<=level if s==1 else h>=level) and s*(cl-level)>=tick-1e-12:
            a['v178_confirmed_ts']=last
    if now>=deadline:
        _done(a,'expired',deadline,'NO_RECLAIM_ORDER',0.);return
    confirm=a.get('v178_confirmed_ts')
    if confirm is None:return
    # Only a fresh current quote, not the historical confirming bar.
    qts=item.get('quote_ts',0);bid=item.get('bid');ask=item.get('ask')
    if not (item.get('quote_valid') and isinstance(qts,int) and confirm<=qts<=now and now-qts<=STEP and qts-confirm<=2*STEP and isinstance(bid,(int,float)) and isinstance(ask,(int,float)) and 0<bid<=ask):return
    # Submit only if passive; never chase or widen stop. A marketable quote
    # does not create an invented historical entry or a resized position.
    q=bid if s==1 else ask
    if s*(q-a['entry'])<tick*.5 or ask-bid>.20*a['risk']:return
    a.update(phase='PENDING_LIMIT',placed_ts=now,processed_until_ts=now,stop_effective_ts=now)

def advance(sc,book,data,now):
    if KEY not in book:return
    b=_book(book)
    for identity,p in list(b['active'].items()):
        item=data.get(p['symbol'],(None,))[0]
        for a in p['arms'].values():
            if a.get('status'):continue
            if now-p['placed_ts']>MAX_AGE:
                _done(a,'censored',now,'OBSERVATION_HORIZON');continue
            if item is None:continue
            if a['phase']=='WAIT_RECLAIM':
                _wait(a,item,now);continue
            if a['phase']=='WAIT_ROUTE':
                opt.advance_wait(a,item,now);continue
            res=sc.advance(a,item,now,round_price=sc.round_price,legacy_cursor=p['placed_ts'])
            if not res:
                if a.get('opened_ts') is not None:funding_accrual(a,item,now)
                continue
            ts=res['closed_ts'];quality=res.get('quality')
            if a.get('data_gap') or a.get('ambiguous_ohlc') or quality not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR','QUOTE_EXIT_UNOBSERVED_INTRABAR'):
                _done(a,'censored',ts,'EXECUTION_'+str(quality));continue
            if res['reason'].startswith('LIMIT_') and a.get('opened_ts') is None:
                # Partial bar at expiry has no proven intrabar path. Same
                # conservative fill convention as baseline PAPER.
                _done(a,'expired',ts,res['reason'],0.);continue
            fund,status=funding_accrual(a,item,ts)
            if status!='FUNDING_SETTLED_RATE_MARK_PROXY':
                _done(a,'censored',ts,status);continue
            x=res['exit'];net=a['side']*(x-a['entry'])/a['risk']-cost_r(a,x,partial=False)-fund
            if not math.isfinite(net):_done(a,'censored',ts,'INVALID_NET');continue
            _done(a,'closed',ts,res['reason'],net)
        if all(a.get('status') for a in p['arms'].values()):
            result={k:v for k,v in p.items() if k!='arms'}
            result.update(identity=identity,end_ts=max(a['end_ts'] for a in p['arms'].values()),arms={name:{k:a.get(k) for k in ('status','net_r','reason','quality','opened_ts','end_ts','v178_confirmed_ts','v179_confirmed_ts','placed_ts','entry','initial_stop','tp','peak_r')} for name,a in p['arms'].items()})
            b['results'].append(result);del b['active'][identity]
            _count(b,'comparable' if _comparable(result) else 'censored')
    if len(b['results'])>MAX_RESULTS:
        from mexc_storage_v1716 import stage
        stage(book,'v178_pair_results',b['results'][:-MAX_RESULTS])
        del b['results'][:-MAX_RESULTS]

def summary(book):
    b=book.get(KEY,{});rows=b.get('results',[]);valid=[p for p in rows if _comparable(p)]
    def metrics(arm,subset):
        a=[p['arms'][arm] for p in subset];closed=[x['net_r'] for x in a if x['status']=='closed'];v=[x['net_r'] for x in a]
        gp=sum(x for x in v if x>0);gl=-sum(x for x in v if x<0)
        return dict(fills=len(closed),wins=sum(x>0 for x in closed),win_rate_pct=100*sum(x>0 for x in closed)/len(closed) if closed else None,mean_opportunity_r=sum(v)/len(v) if v else None,net_r=sum(v),pf=gp/gl if gl else None)
    groups={}
    for p in valid:groups.setdefault(p['route'],[]).append(p)
    chosen=[p['arms'][p['recommendation']['choice']]['net_r'] for p in valid]
    wf=dict(net_r=sum(chosen),mean_opportunity_r=sum(chosen)/len(chosen) if chosen else None,b_choices=sum(p['recommendation']['choice']=='B' for p in valid),pairs=len(chosen))
    return dict(version=VERSION,enabled=enabled(),automatic_selection=False,walk_forward=wf,active=len(b.get('active',{})),counts=b.get('counts',{}),window_pairs=len(valid),A=metrics('A',valid),B=metrics('B',valid),routes={k:{'pairs':len(v),'A':metrics('A',v),'B':metrics('B',v)} for k,v in groups.items()})
