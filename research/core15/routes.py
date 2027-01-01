"""Frozen read-only route, M5 timing and subsequent mid-price diagnostics."""
from collections import Counter, defaultdict
import json
from statistics import mean, median
import subprocess
from zenalgo_suite import SYSTEMS
from zenalgo_config import CHANNEL_TILT, READY_SCORE, DIRECTION_GAP, SUITE_WAVE_EXTREME

BASE='1ad7d0148911ffd67512f6ebae0d64a1d126e0e2'
LAST='90c3e7a069f5aafbdff35f26d29b6c47eaf62a31'
REV='3ba3992c30a78f50f454b471df32c8edd60d5a69'


def git(*args):
    return subprocess.check_output(['git',*args])


def snapshots():
    ids=git('rev-list','--first-parent','--reverse',BASE+'..'+LAST).decode().split()
    if len(ids)!=137 or ids[-1]!=LAST:
        raise ValueError('missing state history')
    t=0
    for sha in ids:
        s=json.loads(git('show',sha+':zenalgo_state.json'))
        if s['revision_sha']!=REV or s['mode']!='PAPER' or s['slots']!=2:
            raise ValueError('wrong cohort')
        if s.get('handoff'):
            continue
        if t>=s['updated']:
            raise ValueError('unordered')
        t=s['updated']
        for d in s['rows'].values():
            d['suite']={k:d['suite'][k] for k in ('modules','mtf','candidates','geometry_rejections')}
            d['suite']['modules']={k:d['suite']['modules'][k] for k in
                ('Squeeze','Waves','Mars','Advanced RSI','Q')}
        yield dict(sha=sha,updated=t,rows=s['rows'],scenarios=s['scenarios'],
                   retired=s['scenario_log'],job=s['health']['job_key'],
                   executions=[x for x in s['execution_audit']['recent'] if x['at']==t],
                   positions={k:[v['opened'],v['signal']['system'],v['side']] for k,v in s['positions'].items()})


def classify(d):
    """Independent decision-order check from the saved MAs and market witnesses."""
    if d['data_quality']['quality']!='OK':
        return 'UNKNOWN',False
    ma=d['trend']['ma']
    tilt=d['engine']['tilt']
    sign=1 if ma[0]>ma[1]>ma[2] else -1 if ma[0]<ma[1]<ma[2] else 0
    trend=sign*tilt>0
    m=d['suite']['modules']
    sq=m['Squeeze']['metrics']['research_v2']
    if sq.get('expansion'):
        return 'EXPANSION',trend
    if sq.get('compressed'):
        return 'SQUEEZE',trend
    if m['Waves']['metrics']['extreme'] and d['engine']['flow']['vector'].startswith('CLIMAX'):
        return 'EXHAUSTION',trend
    if trend:
        return ('TREND_UP' if sign==1 else 'TREND_DOWN'),True
    return ('TRANSITION' if abs(tilt)>CHANNEL_TILT else 'RANGE'),False


def movement(a,b,horizon):
    t=a['data_quality']['decision_timestamp']
    u=b['data_quality']['decision_timestamp']
    x,y=a['quote'],b['quote']
    if (a['data_quality']['quality']==b['data_quality']['quality']=='OK'
            and all(0<q['bid']<=q['ask'] for q in (x,y))
            and x['asof']<=x['received']<=t<y['asof']<=y['received']<=u
            and abs(u-t-horizon)<=30):
        return 10000*((y['bid']+y['ask'])/(x['bid']+x['ask'])-1)


def describe(xs):
    if not xs:
        return {'n':0}
    return dict(n=len(xs),mean_bp=round(mean(xs),5),median_bp=round(median(xs),5),
                mean_abs_bp=round(mean(map(abs,xs)),5),positive=sum(x>0 for x in xs))


def check_momentum(d,side):
    """Side-specific gates. Do not replace the live branch with the research timing."""
    m=d['suite']['modules']
    w=m['Waves']['metrics']
    e=d['engine']['sides'][str(side)]['evidence']
    def match(k):
        return m[k]['available'] and m[k]['side']==side
    checks=dict(pressure=e['pressure'],slope=not e['steep_against'],reverse=e['reversal'],
                cross=w['cross']==side,extreme=(w['low']<=-SUITE_WAVE_EXTREME if side==1
                                              else w['high']>=SUITE_WAVE_EXTREME),
                mars=match('Mars'),rsi=match('Advanced RSI'),qqe=match('Q'),money=w['money']*side>0)
    return [key for key,value in checks.items() if not value]


def audit(snapshots):
    rows=list(snapshots)
    regimes=Counter()
    ma=Counter()
    pattern=Counter()
    momentum=Counter()
    timeline=Counter()
    windows=defaultdict(Counter)
    setup=Counter()
    common=Counter()
    blocked=defaultdict(Counter)
    routes={k:Counter() for k in SYSTEMS}
    route_regimes=defaultdict(Counter)
    outcomes=defaultdict(list)
    sets=defaultdict(set)
    lags=[]
    strength=[]
    acceleration=[]
    m5=set()
    unique_timing=set()
    ready_timing=[]
    previous={}
    before={}
    sessions=set()
    owners=set()
    for i,s in enumerate(rows):
        sessions.add(s['job'])
        t=s['updated']
        for k,d in s['rows'].items():
            side_data=d['engine']['sides']
            label,aligned=classify(d)
            if label!=d['market_state']:
                raise ValueError('unreconciled market state')
            regimes[label]+=1
            ma[d['trend']['regime']]+=1
            if 'BULL' in d['trend']['regime']:
                pattern['bull_'+label]+=1
                pattern['bull_positive_tilt']+=d['engine']['tilt']>0
            if aligned:
                pattern['tilt_aligned_'+label]+=1
            if k in before:
                pattern['changes']+=before[k]!=label
                pattern['comparisons']+=1
            before[k]=label
            if d.get('reason'):
                common[d['reason']]+=1
            m=d['suite']['modules']
            mars=m['Mars']['metrics']['research_v2']['frames']
            rsi=m['Advanced RSI']['metrics']
            accel=rsi['research_v2']['acceleration']
            stamp=d['suite']['mtf']['M5']['asof']
            when=d['data_quality']['decision_timestamp']
            if stamp>when:
                raise ValueError('future M5')
            if (k,stamp) not in m5:
                m5.add((k,stamp))
                lags.append(when-stamp)
                strength.append(abs(rsi['hist']))
                acceleration.append(abs(accel))
                timeline['aligned_acceleration']+=accel*mars['M5']['alignment']>0
                timeline['exits']+=bool(rsi['research_v2']['upper_exit'] or rsi['research_v2']['lower_exit'])
                timeline['all_tf_same']+=len({mars[tf]['alignment'] for tf in ('M1','M5','M15','H1')})==1 and mars['M5']['alignment']!=0
                for key,seq in m['Waves']['metrics']['sequence'].items():
                    w=windows[key.split('/')[-1]]
                    for stage in ('extreme','cross','money','mars','timing'):
                        w[stage]+=stage in seq
                    w['ready']+=seq['sequence_ready']
            for step in (1,3,5):
                if i+step>=len(rows):
                    continue
                move=movement(d,rows[i+step]['rows'][k],120*step)
                if move is None:
                    continue
                outcomes[(str(120*step),label)].append(move)
                if mars['M5']['alignment']:
                    outcomes[(str(120*step),'Mars')].append(move*mars['M5']['alignment'])
            for key,seq in m['Waves']['metrics']['sequence'].items():
                if seq['sequence_ready']:
                    side,window=key.split('/')
                    unique_timing.add((k,side,seq['timing']))
                    ready_timing.append(dict(symbol=k,side=side,window=window,sha=s['sha'],timing=seq['timing'],
                                             common=seq['common'],occupied=sorted(s['positions']),
                                             missing=side_data[side]['checks']['Momentum Scalp'][0]['missing']))
            for side in (-1,1):
                x=side_data[str(side)]
                missing=x['checks']['Momentum Scalp'][0]['missing']
                if missing!=check_momentum(d,side) or set(x['checks'])!=set(SYSTEMS):
                    raise ValueError('route checks mismatch')
                momentum['checks']+=1
                momentum.update(missing)
                momentum['missing_'+str(len(missing))]+=1
                if len(missing)==1:
                    momentum['only_'+missing[0]]+=1
                ok=True
                for gate in ('cross','extreme','money','mars','rsi','qqe','pressure','slope','reverse'):
                    ok=ok and gate not in missing
                    momentum['through_'+gate]+=ok
                for name,branches in x['checks'].items():
                    r=routes[name]
                    r['side_checks']+=1
                    r['pass']+=any(not b['missing'] for b in branches)
                if len(x['choices'])>1:
                    pattern['multiple_choices_same_side']+=1
                if x['choices'] and side_data[str(-side)]['choices']:
                    pattern['opposite_choices_half']+=1
                for name,family,zone in x['choices']:
                    r=routes[name]
                    r['choices']+=1
                    r['veto']+=bool(x['veto'])
                    r['regime_block']+=not x['regime']['allowed']
                    r['below_50_8']+=x['score']<READY_SCORE or x['score']-side_data[str(-side)]['score']<DIRECTION_GAP
                    if not any((p['system'],p['family'],p['side'],p['zone'])==(name,family,side,zone)
                               for p in d['suite']['candidates']+d['suite']['geometry_rejections']):
                        raise ValueError('unattributed choice')
            for plan in d['suite']['candidates']:
                routes[plan['system']]['plans']+=1
            cur={a['setup_id']:a for a in s['scenarios'].get(k,{}).values()}
            retired={e[0]:e[2] for e in s['retired']}
            for uid in previous.get(k,{}).keys()-cur.keys():
                setup['exit_'+retired.get(uid,'unexplained')]+=1
            for uid,a in cur.items():
                setup['observations']+=1
                setup['repeated']+=uid in previous.get(k,{})
                setup['watch_ready']+=a['watch_ready']
                setup['sequence']+=a.get('sequence_confirmed',False)
                setup['future_confirmation']+=any(ts>when for ts in a['confirmation_timestamps'].values())
                if a['current_state'] in ('READY','STRONG'):
                    sets['ready'].add(uid)
                    setup['ready']+=1
                    setup['expired_ready']+=when>=a['expires_at']
                    for reason in a['review_blocks']:
                        setup['ready_'+reason]+=1
                    if uid not in previous.get(k,{}):
                        setup['ready_first_seen']+=1
            previous[k]=cur
        for event in s['executions']:
            reason=event.get('reason') or event['stage']
            k=event['symbol']
            name=event['system']
            d=s['rows'][k]
            label=d['market_state']
            r=routes[name]
            r['audit_'+reason]+=1
            route_regimes[name][label]+=1
            b=blocked[reason]
            b['events']+=1
            b['post_full']+=event['positions_after']==2
            b['existing_slot']+=k in s['positions'] and s['positions'][k][0]<t
            b['other_geometry']+=any(p['side']==event['side'] and p['system']!=name
                                     for p in d['suite']['candidates'])
            if event.get('setup_id'):
                sets['id/'+reason].add(event['setup_id'])
                b['with_id']+=1
            sets['triggers/'+reason].add((k,event['side'],event['trigger']))
            if reason=='EXECUTED':
                if (k,t) in owners or k not in s['positions'] or s['positions'][k][1]!=name:
                    raise ValueError('owner mismatch')
                owners.add((k,t))
            if i+1<len(rows):
                ret=movement(d,rows[i+1]['rows'][k],120)
                if ret is not None:
                    for field in ('reason/'+reason,'route/'+name,'route_regime/'+name+'/'+label):
                        outcomes[('120',field)].append(ret*event['side'])
    for reason,b in blocked.items():
        b['unique_known_id']=len(sets['id/'+reason])
        b['symbol_side_trigger']=len(sets['triggers/'+reason])
    setup['unique_ready']=len(sets['ready'])
    return dict(start_exclusive=BASE,end_inclusive=LAST,revision=REV,cycles=len(rows),jobs=len(sessions),
                regimes=regimes,ma=ma,patterns=pattern,common=common,checks=momentum,sequence=windows,
                m5=dict(timeline,count=len(lags),lag_s=[round(f(lags),3) for f in (min,median,max)],
                        abs_hist=round(mean(strength),4),abs_acceleration=round(mean(acceleration),4)),
                timing_origins=len(unique_timing),timing_reviews=ready_timing,
                setup=setup,blockers=blocked,routes=routes,regime_by_route=route_regimes,
                follow={'/'.join(key):describe(xs) for key,xs in outcomes.items()})


if __name__=='__main__':
    print(json.dumps(audit(snapshots()),sort_keys=True,indent=2))
