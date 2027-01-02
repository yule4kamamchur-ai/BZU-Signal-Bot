"""Offline only. python -m research.core13.audit <immutable zenalgo-state commit>."""
import hashlib
import json
import math
import subprocess
import sys
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from statistics import median

from zenalgo_suite import SYSTEMS, ROUTE_MODULES

FIRST = 'c69419b4bd7ec618fe03c2f3179cc3358dd436a7'
REV = '3ba3992c30a78f50f454b471df32c8edd60d5a69'
KEY = 'moon_passive_data_proof_v1'
START = 1798796455
FLAGS = {'BLOCK_SHORT_BTC_UP': True, 'BLOCK_SHORT_LONG_CLOSE': False,
         'REQUIRE_CONFIRMED_M1_DELTA': False}


def git(*args):
    return subprocess.check_output(['git', *args])


def state(sha):
    return json.loads(git('show', sha+':zenalgo_state.json'))


def encoded(x):
    return json.dumps(x, separators=(',', ':'), sort_keys=True, allow_nan=False).encode()


def check(ok, label):
    if not ok:
        raise ValueError(label)


def same(a,b):
    return a is b if a is None or b is None else math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-8)


def zscore(current, prior):
    vals = [x for x in prior if x is not None][-30:]
    if current is None or len(vals)<24 or len(set(vals))==1:
        return None
    # Center before summing to reduce cancellation for small stablecoin moves.
    offset = math.fsum(x-vals[0] for x in vals)/len(vals)
    sd = math.sqrt(math.fsum(((x-vals[0])-offset)**2 for x in vals)/len(vals))
    return (current-vals[0]-offset)/sd


def signed(q):
    return math.fsum(x[3] if x[2]==1 else -x[3] for x in q)


def validate_digest(x):
    body={k:v for k,v in x.items() if k!='sha256'}
    check(hashlib.sha256(encoded(body)).hexdigest()==x['sha256'],'local digest')


def verify_prints(k, minutes, cut, native, contract):
    seen=set()
    groups={}
    for key, m in minutes.items():
        if m.get('status') in ('CONFLICT','CAP'):
            continue
        validate_digest(m)
        t=int(key)
        src=native[t+60]
        check(t%60==0 and k==m['symbol'] and m['minute']==t and
              m['contract']==contract>0 and m['ohlcv']==src['ohlcv'],'source')
        for f in ('m1_received_ms','deals_received_ms','native_known_ms'):
            check((t+60)*1000<=m[f]<=m['observed_ms']<=cut,'future receipt')
        trades=m['prints']
        check(len(trades)==src['trades']>0 and not src.get('disputed'),'count')
        for ident,ts,side,qty,price in trades:
            check(ident and ident not in seen,'duplicate ID')
            seen.add(ident)
            check(t*1000<=ts<(t+60)*1000 and side in (1,2) and qty>0
                  and m['ohlcv'][2]<=price<=m['ohlcv'][1],'print')
        check(same(math.fsum(x[3] for x in trades),m['ohlcv'][4]) and
              same(signed(trades),src['buy']-src['sell']),'volume/split')
        groups[t]=trades
    return groups


def interval(k, quotes, groups, proof, cut):
    a,b=(q['proof'] for q in quotes[-3:-1])
    check(a==proof['start'] and b==proof['end'],'quote binding')
    for q in (a,b):
        validate_digest(q)
        check(q['symbol']==k and q['exchange_ms']<=q['received_ms']<=cut
              and q['oi']>0 and q['price']>0,'ticker clock')
    lo,hi=a['exchange_ms'],b['exchange_ms']
    check(0<hi-lo<=900000 and proof['source_known_ms']<=proof['known_ms']<=cut,'interval')
    prints=[p for t in range(lo//60000*60,hi//60000*60+60,60) for p in groups[t]]
    check(all(x[1] not in (lo,hi) for x in prints),'boundary tie')
    selected=[x for x in prints if lo<x[1]<hi]
    check(len(selected)==proof['trades'] and same(signed(selected),proof['delta']),'quote delta')
    for f in ('oi','price'):
        check(same((b[f]-a[f])*100/a[f],proof[f+'_pct']),f+' percent')
    return hi-lo


def strict(row,cut):
    at=row['at']*1000
    if not (row.get('valid') is True and not row.get('disputed') and not row.get('reason')
            and row.get('via') in ('REST','WS') and row.get('trades',0)>=10):
        return False
    known=row.get('known_ms') or 0
    received=row.get('flow_received_ms') or 0
    for key in ('first_observed_ms','first_verified_ms','revised_ms'):
        if key in row and not (type(row[key]) is int and 0<row[key]<=known):
            return False
    if not (at<=known<=cut and at-60000<=received<=known and
            (row['via']=='WS' or at<=received)):
        return False
    b,s,v=row['buy'],row['sell'],row['ohlcv'][4]
    return (v>0 and min(b,s)>=0 and .95<=(b+s)/v<=1/.95 and same(row['coverage'],(b+s)/v)
            and same(b-s,row['delta']) and abs(b-s)>abs(v-b-s)+v*1e-10)


def archive_window(cache,k,entry,h,d):
    """Past-to-present offline recovery only. Never join partial trade pages."""
    cut=int(d['data_quality']['decision_timestamp']*1000)
    end=h[-1]['at']
    native={x['at']:x for x in h}
    wanted=[str(t) for t in range(end-840,end,60)]
    for key in list(cache):
        if key not in wanted:
            del cache[key]
    for key in wanted:
        m=entry.get('oi',{}).get('minutes',{}).get(key,{})
        if m.get('status')=='CAP':
            continue
        if not m or m.get('status')=='CONFLICT':
            cache[key]=None
        elif key not in cache:
            cache[key]=m
        elif cache[key] and cache[key]['prints']!=m['prints']:
            cache[key]=None
    if not all(cache.get(key) for key in wanted):
        return 'incomplete'
    try:
        groups=verify_prints(k,cache,cut,native,d['quote']['contract'])
        for t in groups:
            src=native[t+60]
            if not (src['known_ms']<=cut and src.get('reason') in (None,'LOW_COUNT','AMBIGUOUS')):
                return 'unresolved'
    except (KeyError,ValueError,TypeError):
        return 'unresolved'
    return ('strict' if all(strict(native[t+60],cut) and cache[str(t)]['native_strict']
                            for t in groups) else 'observed')


def classify_regime(d):
    if d['data_quality']['quality']!='OK':
        return 'UNKNOWN'
    mods=d['suite']['modules']
    x=mods['Squeeze']['metrics']['research_v2']
    if x['expansion']:
        return 'EXPANSION'
    if x['width_atr']<=4.5:
        return 'SQUEEZE'
    w=mods['Waves']['metrics']
    if (w['low']<=-53 or w['high']>=53) and d['engine']['flow']['vector'].startswith('CLIMAX'):
        return 'EXHAUSTION'
    tilt=d['engine']['tilt']
    if tilt>0 and 'BULL' in d['trend']['regime']:
        return 'TREND_UP'
    if tilt<0 and 'BEAR' in d['trend']['regime']:
        return 'TREND_DOWN'
    return 'TRANSITION' if abs(tilt)>.055 else 'RANGE'


def net_rr(plan,q):
    """Independently re-price the projected plan using the saved scan quote."""
    sign=plan['side']
    half=(q['ask']-q['bid'])/2
    step=Decimal(str(q['tick']))
    def grid(px,direction):
        return float((Decimal(str(px))/step).to_integral_value(
            rounding=ROUND_CEILING if direction>0 else ROUND_FLOOR)*step)
    # Use the same float-to-grid boundary as the size owner.
    entry=grid(((q['bid']+q['ask'])/2+sign*half)*(1+sign*.0002),sign)
    def value(px):
        price=grid((grid(px,-sign)-sign*half)*(1-sign*.0002),-sign)
        return sign*(price-entry)-q['fee']*(entry+price)
    return value(plan['tp'])/-value(plan['sl'])


def review(k,d,h,entry,counts,spans):
    check(all(a['at']<b['at'] for a,b in zip(h,h[1:])),'measurement order')
    native={x['at']:x for x in h}
    cut=int(d['data_quality']['decision_timestamp']*1000)
    end=d['trigger_bar']+60
    t=d['suite']['tape']
    check(end==t['at']==h[-1]['at'] and end*1000<=cut,'closed M1')
    counts['rows']+=1
    q=d['quote']
    counts['fresh_quote']+=0<q['asof']<=q['received']<=d['data_quality']['decision_timestamp']<=q['asof']+90
    counts['exact_native_m1']+=bool(t.get('trades') and not t.get('disputed') and
        same(t['buy']+t['sell'],t['ohlcv'][4]) and end*1000<=t['known_ms']<=cut)
    counts['fresh_trigger']+=cut-end*1000<=1800000
    if d.get('reason')=='NO_STRUCTURE':
        check(not any(p['side']==d['side'] for p in d['suite']['candidates']),'missing plan mismatch')
    for plan in d['suite']['candidates']:
        if plan.get('net_rr') is not None:
            rr=net_rr(plan,q)
            check(same(rr,plan['net_rr']) and (rr<1.2)==(plan.get('reject')=='NET_RR'),'economics')
            counts['sized_plans']+=1
            counts['rr_below_minimum']+=rr<1.2
    for receipt in d.get('plan_checks',[]):
        if receipt.get('reason')!='NET_RR':
            continue
        matches=[p for p in d['suite']['candidates'] if all(
            p[key]==receipt[key] for key in ('side','zone','system','family'))]
        check(len(matches)==1 and receipt['exchange']<=receipt['received']<=receipt['checked_at'],
              'repricing clock or route')
        updated=dict(q,bid=receipt['bid'],ask=receipt['ask'])
        check(net_rr(matches[0],updated)<1.2,'reprice mismatch')
        counts['final_rr_rejections']+=1
    for fail in d['suite']['geometry_rejections']:
        zone=fail['zone']
        good=d['price']>=zone['lo'] if fail['side']==1 else d['price']<=zone['hi']
        check(good==(fail['reason']!='ZONE_SIDE'),'zone classification')
        counts['cause_'+fail['cause']]+=1
    if d.get('reason')=='READINESS':
        scores=sorted([a['score'] for a in d['engine']['sides'].values()])
        check(scores[-1]<50 or scores[-1]-scores[0]<8,'readiness mismatch')
    counts['strict1']+=strict(t,cut) and cut-end*1000<=1800000
    counts['strict14']+=all(i in native and strict(native[i],cut) for i in range(end-780,end+1,60))
    counts['entry_proxy']+=d['entry_flow']['source']=='OHLCV_PROXY'
    counts['btc_missing']+=d.get('defensive_btc',{}).get('status')!='VERIFIED'
    counts['btc_up']+=d.get('defensive_btc',{}).get('direction')==1
    counts['oi_receipt_on']+='defensive_oi' in d
    counts['native_14_oi']+=d['core']['basis']=='DEALS_14_OI'
    latest=entry['latest']
    if 'five' not in latest:
        counts['missing_passive']+=1
        return
    five=latest['five']
    check(five['decision_ms']==cut and five['nominal_close']==end,'cutoff')
    groups=verify_prints(k,entry['oi']['minutes'],cut,native,d['quote']['contract'])
    counts['retained_prints_with_repeats']+=sum(map(len,groups.values()))
    counts['raw_m1']+=end-60 in groups
    oi=latest['oi']
    delta=oi['observed_delta14']
    if delta['status']=='EXACT_OBSERVED_DELTA14':
        trade=[x for i in range(end-840,end,60) for x in groups[i]]
        check(delta['end']==end and delta['start']==end-840 and delta['known_ms']<=cut
              and len(trade)==delta['trades'] and same(signed(trade),delta['delta']),'Delta14')
        counts['raw14']+=1
        counts['raw14_strict']+=delta['native_strict_minutes']==14
    if oi['status']=='EXACT_OBSERVED_INTERVAL':
        spans.append(interval(k,entry['oi']['quotes'],groups,oi,cut))
        counts['ticker_interval']+=1
    zs=d['suite']['modules']['Five Elements']['metrics']['z']
    counts['numeric_five']+=all(v is not None for v in zs.values())
    for f,v in zs.items():
        z=zscore(h[-1].get(f),[x.get(f) for x in h[:-1]])
        check(same(z,v),'native z '+f)
        bound=five['z_provenance'][f]
        if bound['matches_reported']:
            check(z is not None and same(z,bound['verified_native_z']), 'binding '+f)
            counts['bound_z_'+f]+=1
        counts['numeric_z_'+f]+=v is not None
    check(all(five[f]=='UNKNOWN' for f in ('independent_exact_oi_flow',
          'independent_five_sequence','raw_historical_source_authentication')),'independence')
    for side,x in d['engine']['sides'].items():
        for route,names in ROUTE_MODULES.items():
            ms=d['suite']['modules']
            evidence={name:int(side)*ms[name]['side'] for name in names
                      if ms[name]['available'] and name not in {'ABC','Grid','Engine'}}
            support=x['supports'][route]
            check(support['evidence']==evidence and
                  same(support['score'],sum(evidence.values())/max(1,len(evidence))),'route votes')
            counts['route_checks']+=1


def metrics(items):
    ns=[p['net'] for p in sorted(items,key=lambda x:x['closed'])]
    peak=dd=net=0
    for n in ns:
        net+=n
        peak=max(peak,net)
        dd=max(dd,peak-net)
    loss=-sum(n for n in ns if n<0)
    win=sum(n for n in ns if n>0)
    return dict(n=len(ns),net=net if ns else None,wr=sum(n>0 for n in ns)/len(ns) if ns else None,
                pf=win/loss if loss else ('inf' if win else None),ev=net/len(ns) if ns else None,
                closed_dd=dd if ns else None,without_best=net-max(ns) if len(ns)>1 and win else None)


def cohort(p):
    if p['opened']<START:
        return 'prior'
    proof=p['signal'].get('defensive_admission',{})
    return 'btc_only' if proof.get('flags')==FLAGS and proof.get('reasons')==[] else 'unverified'


def portfolio(s):
    closed=s['closed']
    active=list(s['positions'].values())
    check(len({(p['symbol'],p['opened']) for p in closed+active})==len(closed+active),'duplicate entry')
    for p in closed+active:
        events=p['funding_events']
        check(len({x['at'] for x in events})==len(events)
              and same(sum(x['cost'] for x in events),p['funding']),'funding')
    for p in closed:
        check(same(p['side']*(p['exit']-p['entry'])*p['qty']-p['entry_fee']-p['exit_fee']-p['funding'],
                   p['net']),'closed net')
    principal=s['start']+s['paper_credit_20270101']['amount']
    realized=sum(p['net'] for p in closed)
    unrealized=sum(p['unrealized'] for p in active)
    check(same(principal+realized+unrealized,s['stats']['equity']) and
          same(principal+realized-sum(p['entry_fee']+p['funding'] for p in active),
               s['stats']['balance']),'wallet')
    out=dict(total=metrics(closed),unrealized=unrealized,review=len(closed)>=50 or realized<=-45,
             stats=s['stats'],gates=s.get('defensive_admissions_v1'),open=[p['symbol'] for p in active])
    for phase in ('prior','btc_only','unverified'):
        rows=[p for p in closed if cohort(p)==phase]
        out[phase]=dict(all=metrics(rows),long=metrics([p for p in rows if p['side']==1]),
                        short=metrics([p for p in rows if p['side']==-1]),
                        open=[p['symbol'] for p in active if cohort(p)==phase],
                        systems={k:metrics([p for p in rows if p['signal'].get('system')==k])
                                 for k in sorted(set(SYSTEMS)|{p['signal'].get('system') for p in rows})},
                        regimes={k:metrics([p for p in rows if p['signal'].get('market_state','UNKNOWN')==k])
                                 for k in sorted({p['signal'].get('market_state','UNKNOWN') for p in rows})})
    return out


def model_exit(p,q,at):
    # Executable side already includes spread. Same adverse 2bp and tick as PAPER.
    if not (at<q['asof']<=q['received']<p['closed'] and q['received']-q['asof']<=90
            and q['bid']>0 and q['ask']>=q['bid'] and q['tick']>0 and q['fee']>=0):
        return None
    direction=p['side']
    level=Decimal(str(q['bid' if direction==1 else 'ask']))
    tick=Decimal(str(q['tick']))
    units=level*(1-direction*Decimal('0.0002'))/tick
    fill=float(units.to_integral_value(rounding=ROUND_FLOOR if direction==1 else ROUND_CEILING)*tick)
    funding=sum(e['cost'] for e in p['funding_events'] if e['at']<=q['received'])
    return (fill-p['entry'])*direction*p['qty']-p['entry_fee']-fill*p['qty']*q['fee']-funding


def invalidated(s, tip):
    index=[(int(ts),sha) for ts,sha in (line.split() for line in
           git('log','--first-parent','--reverse','--format=%ct %H',tip).decode().splitlines())]
    cases=[]
    for p in s['closed']:
        times=[at for at,level,*_ in p.get('health_history',[]) if level=='INVALIDATED']
        if not times:
            continue
        at=min(times)
        k=p['symbol']
        item=dict(symbol=k,opened=p['opened'],invalidated=at,actual=p['net'],status='UNKNOWN')
        cases.append(item)
        # Require the contemporaneous trigger and its immediate next ordinary
        # scan. A gap never licenses a later better quote or a second trigger.
        found=False
        for ts,sha in index:
            if not at-60<=ts<=at+600:
                continue
            snap=state(sha)
            old=snap['positions'].get(k,{})
            if old.get('opened')!=p['opened'] or snap.get('handoff'):
                continue
            if not found:
                if old.get('reviewed_at')==at and old['health']=='INVALIDATED':
                    found=True
                    item['trigger']=sha
                continue
            row=snap['rows'][k]
            q=row['quote']
            item.update(next_scan=sha,lag=q.get('received',0)-at)
            if ('asof' not in q or 'received' not in q or not 0<item['lag']<=150
                    or old.get('funding_recovery') or p.get('funding_recovery')):
                break
            net=model_exit(p,q,at)
            if net is not None:
                item.update(model=net,saving=net-p['net'],status='MODEL_NEXT_SCAN_BBO',
                            would_cut_winner=p['net']>0)
            break
    return cases


def run(tip):
    shas=git('rev-list','--first-parent','--reverse',FIRST+'^..'+tip).decode().split()
    check(shas[0]==FIRST and shas[-1]==tip,'range')
    c=defaultdict(Counter)
    spans=[]
    caps=Counter()
    reasons=Counter()
    setups=Counter()
    momentum=Counter()
    series=defaultdict(list)
    previous={}
    previous_time=0
    last_minutes={}
    archive=defaultdict(dict)
    unique_m5=set()
    ready_outcomes=Counter()
    tapetimes=[]
    flags=Counter(terminal=0,btc_only=0,rejected=0)
    ready=[]
    unique_slots=set()
    jobs=set()
    for sha in shas:
        s=state(sha)
        check(s['revision_sha']==REV and s['mode']=='PAPER' and s['slots']==2 and len(s['rows'])==7,'revision/slots')
        if s.get('handoff'):
            continue
        check(s['updated']>previous_time,'scan order')
        previous_time=s['updated']
        pub=git('show',sha+':multi_scanner_state.json')
        events=git('show',sha+':multi_scanner_events.json')
        check(KEY.encode() not in pub+events,'leak')
        export=json.loads(pub)['zen']
        for f in ('positions','rows','stats','system_stats','updated'):
            check(export[f]==s[f],'dashboard '+f)
        size=len(encoded({KEY:s[KEY]}))
        caps['peak']=max(caps['peak'],size)
        caps['last']=size
        check(size<=262144,'global limit')
        caps['cycles']+=1
        jobs.add(s['health']['job_key'])
        check(len(s['positions'])<=2,'slots')
        for name,p in s['positions'].items():
            unique_slots.add((name,p['opened']))
        caps['429']+=s['health']['http429']
        caps['requests']+=s['health']['requests']
        for k,d in s['rows'].items():
            entry=s[KEY][k]
            caps['max_symbol']=max(caps['max_symbol'],len(encoded(entry)))
            check(len(encoded(entry))<=36864,'symbol limit')
            review(k,d,s['measurements'][k],entry,c[k],spans)
            check(classify_regime(d)==d['market_state'],'regime')
            outcome=archive_window(archive[k],k,entry,s['measurements'][k],d)
            c[k]['archive_'+outcome]+=1
            proof=d.get('defensive_admission')
            if proof:
                flags['terminal']+=1
                flags['btc_only']+=proof['flags']==FLAGS
                flags['rejected']+=bool(proof['reasons'])
            mins=entry['oi']['minutes']
            evicted={i for i,m in mins.items() if m.get('status')=='CAP'}
            c[k]['cap_rows']+=bool(evicted)
            c[k]['prior_proofs_now_cap']+=len(last_minutes.get(k,set()) & evicted)
            last_minutes[k]={i for i,m in mins.items() if 'prints' in m}
            at=d['data_quality']['decision_timestamp']
            ms=d['suite']['modules']
            rs=ms['Advanced RSI']['metrics']
            osc=ms['Mars']['metrics']['research_v2']['frames']['M5']
            wave=ms['Waves']['metrics']
            stamp=d['suite']['curves']['Mars'][-1][0]
            if (k,stamp) not in unique_m5:
                unique_m5.add((k,stamp))
                tapetimes.append(at-stamp)
                momentum['unique_m5']+=1
                momentum['upper_or_lower_exit']+=bool(rs['research_v2']['upper_exit'] or rs['research_v2']['lower_exit'])
                momentum['accelerating_aligned']+=osc['alignment']*rs['research_v2']['acceleration']>0
                momentum['absolute_histogram_sum']+=abs(rs['hist'])
                for name,seq in s['momentum_events'][k].items():
                    window=name.split('/')[-1]
                    momentum['timing_'+window]+='timing' in seq
                    momentum['ready_'+window]+=seq['sequence_ready']
            # Subsequent price variation is an outcome only, never a feature.
            series[k].append((at,d['quote'],d['market_state'],osc['alignment']))
            for side,x in d['engine']['sides'].items():
                for step in x.get('checks',{}).get('Momentum Scalp',[]):
                    momentum['checks']+=1
                    momentum['complete']+=not step['missing']
                    momentum.update(step['missing'])
                    momentum['aligned_accel']+=int(side)*rs['research_v2']['acceleration']>0
                    momentum['wave_extreme']+=bool(wave['extreme'])
                    momentum['aligned_hist']+=int(side)*rs['hist']>0
            cur={a['setup_id']:a for a in s['scenarios'].get(k,{}).values()}
            for id_,a in cur.items():
                setups['observations']+=1
                setups['repeated']+=id_ in previous.get(k,{})
                if a['current_state'] in ('READY','STRONG'):
                    setups['ready']+=1
                    ready.append([sha,a['setup_id'],a['review_blocks'],a['watch_ready'],
                                  [e['cause'] for e in d['suite']['geometry_rejections']
                                   if e['system']==a['strategy_id'] and e['family']==a['signal_family']
                                   and e['side']==a['direction']]])
                    ready_outcomes[d.get('reason') or d.get('reject') or d['status']]+=1
                    setups['stale_ready']+=at>=a['expires_at']
            retired={e[0] for e in s['scenario_log']}
            for old in previous.get(k,{}).values():
                if old['setup_id'] not in cur and old['setup_id'] not in retired:
                    setups['unexplained_removal']+=1
            previous[k]=cur
        for rec in s['execution_audit']['recent']:
            if rec['at']==s['updated']:
                reasons[rec.get('reason') or rec['stage']]+=1
    follow=defaultdict(list)
    for stream in series.values():
        for (at,a,regime,align),(bt,b,_,_) in zip(stream,stream[1:]):
            if not (a['asof']<=a['received']<=at<b['asof']<=b['received']<=bt<=at+150):
                continue
            ret=10000*((b['ask']+b['bid'])/(a['ask']+a['bid'])-1)
            follow[regime].append(ret)
            if align:
                follow['Mars_signed'].append(align*ret)
    book=portfolio(s)
    check(len(unique_slots)==len({(p['symbol'],p['opened']) for p in
          list(s['positions'].values())+s['closed'] if p.get('closed',float('inf'))>=START}),
          'entry coverage')
    return dict(first=FIRST,tip=tip,updated=s['updated'],caps=caps,by_symbol=c,
                counts={key:sum(v[key] for v in c.values()) for key in sorted(set().union(*c.values()))},
                ready_row_context=ready_outcomes,ready=ready,flags=flags,jobs=sorted(jobs),
                open_ids_seen=sorted(unique_slots),
                m5_age_s=[min(tapetimes),median(tapetimes),max(tapetimes)],interval_ms=[min(spans),median(spans),max(spans)],
                audit_events=reasons,setups=setups,momentum=momentum,
                next_scan_bps={k:[len(v),sum(v)/len(v),sum(map(abs,v))/len(v),
                                 sum(x>0 for x in v)] for k,v in follow.items()},
                portfolio=book,invalidated=invalidated(s,tip))


if __name__=='__main__':
    print(json.dumps(run(sys.argv[1]),indent=2,allow_nan=False))
