"""Counterfactual re-evaluation of saved zones, without writes to the ledger."""
import json,sys
from collections import Counter
from research.detectors import git
from zenalgo_systems import routes,geometry,zone_side_ok
from zenalgo_suite import extra_routes
from zenalgo_engine import atr,size
from zenalgo_delta import Bar
import zenalgo_config as C


def frame(state,k,d):
    end=d['trigger_bar']+60
    tail=d['suite']['visual']['tail']
    f={}
    for name,seconds in [('M1',60),('M5',300),('M15',900),('H1',3600)]:
        seq=d['chart'] if name=='H1' else tail[name]
        if (len(seq)<C.ATR_LENGTH+1 or seq[-1][0]+seconds!=end//seconds*seconds
                or any(y[0]-x[0]!=seconds for x,y in zip(seq,seq[1:]))):return
        f[name.lower()]=[Bar(*x,0) for x in seq]  # geometry uses only OHLC
    f['controls']={key:d['profile'][key]['prev'] for key in 'DWM'}
    f['controls'].update({key:v for key,v in state['calendar'][k]['anchors'].items() if key.startswith('prev_')})
    f['atr']=max(atr(f['m5']),d['quote_tick'])
    return f


def measured(d):
    end=d['trigger_bar']+60
    windows=d['suite']['windows']
    w,m=windows['14'],windows['1']
    if (w['end']!=end or m['end']!=end or w['reason'] or m['reason'] not in (None,'LOW_COUNT')
            or w['minutes']!=14 or m['minutes']!=1):return
    last=m['buy']-m['sell']
    total=w['buy']+w['sell']
    if (total<=0 or abs(last)<=m['unmatched']+1e-10*max(1,m['buy']+m['sell'])
            or abs(w['delta'])<=w['unmatched']+1e-10*max(1,total)):return
    p=d['engine']['flow']
    # Keep spot unchanged. Replace only the perpetual term of the blend.
    blend=p['flow']+(w['delta']-p['cumulative'])/total/(2 if p['spot'] else 1)
    return last,w['delta'],blend


def evaluate(d,f,flow=None):
    sides=d['engine']['sides']
    scores={int(key):x['score'] for key,x in sides.items()}
    if flow:
        last,cum,blend=flow
        for s in scores:
            vote=last*s>0 and cum*s>0
            scores[s]+=C.WEIGHTS['delta']*(vote-sides[str(s)]['votes']['delta'])
    winner=max(scores,key=scores.get)
    if scores[winner]<C.READY_SCORE or scores[winner]-scores[-winner]<C.DIRECTION_GAP:winner=0
    stages=Counter();plans=set();all_plans={}
    for key,x in sides.items():
        s=int(key);e=dict(x['evidence'])
        if flow:
            e.update(pressure=last*s>0 or blend*s>0,detector=cum*s>0 and d['engine']['flow']['volume']>=1)
        choices=routes(e)+extra_routes(e,d['suite'],s,x['regime'])
        if not flow and [list(c) for c in choices]!=[list(c) for c in x['choices']]:return
        if s==winner and not choices:stages['NO_ROUTE']+=1
        for n,family,z in choices:
            active=s==winner
            if not zone_side_ok(d['price'],z,s):
                if active:stages['ZONE_SIDE']+=1
                continue
            g=geometry(d,f,z,s,n)
            if not g:
                if active:stages['NO_STRUCTURE']+=1
                continue
            ident=(n,family,s,z['name'],z['lo'],z['hi'])
            all_plans[ident]=g['sl'],g['tp']
            if not active:continue
            if x['veto'] or not x['regime']['allowed']:stages['REGIME']+=1;continue
            if abs(d['price']-f['m1'][-1].c)>C.MAX_SIGNAL_DRIFT*f['atr']:stages['DRIFT']+=1;continue
            idea=dict(g,side=s,risk_target=x['regime']['risk'])
            if size(idea,d['quote'],C.START):plans.add(ident)
            else:stages[idea['reject']]+=1
    if not flow:
        saved={(p['system'],p['family'],p['side'],p['zone']['name'],p['zone']['lo'],p['zone']['hi']):
               (p['sl'],p['tp']) for p in d['suite']['candidates']}
        if saved.keys()!=all_plans.keys():return
        # Published candidates include tick rounding after successful sizing.
        for ident,levels in all_plans.items():
            if any(abs(a-b)>d['quote_tick']*1.000001 for a,b in zip(levels,saved[ident])):return
    return winner,plans,stages


def collect(state,seen,stats):
    if state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER:return
    for k,d in state['rows'].items():
        if '14' not in d.get('suite',{}).get('windows',{}):continue
        end=d['trigger_bar']+60
        if (k,end) in seen:continue
        seen.add((k,end))
        stats['rows']+=1
        if not end<=state['updated']<end+60 or d['data_quality']['quality']!='OK':continue
        flow=measured(d)
        if flow is None:stats['missing']+=1;continue
        f=frame(state,k,d)
        old=evaluate(d,f) if f else None
        if old is None:stats['mismatch']+=1;continue
        new=evaluate(d,f,flow)
        stats['paired']+=1
        if old[0]!=new[0]:
            stats['switch' if old[0] and new[0] else 'gain' if new[0] else 'loss']+=1
            if new[0]:
                stats['changed_with_plan']+=bool(new[1])
                stats.update({'changed_'+reason:v for reason,v in new[2].items()})
        for prefix,result in [('base',old),('deals',new)]:
            stats[prefix+'_pass']+=bool(result[0])
            stats[prefix+'_economic']+=bool(result[1])
        for prefix,a,b in [('added',new,old),('removed',old,new)]:
            for plan in a[1]-b[1]:stats[prefix+'_'+plan[0]]+=1
        p=state['positions'].get(k)
        if p and p['entry_cycle']==state['updated']:
            sig=p['signal']
            key=(sig['system'],sig['family'],p['side'])
            for label,res in [('base',old),('deals',new)]:
                stats['fill_'+k+'_'+label]+=int(any(i[:3]==key for i in res[1]))


if __name__=='__main__':
    stats=Counter();seen=set();survey=Counter()
    for rev in git('rev-list','--reverse','--max-count='+sys.argv[2],sys.argv[1]).decode().split():
        st=json.loads(git('show',rev+':zenalgo_state.json'))
        collect(st,seen,stats)
        w=st.get('watch',{}).get('stats',{})
        for item in w.get('planSurvey',{}).values():
            survey['periods']+=item['checks'];survey['missing']+=item['missing']
        for item in w.get('priceChecks',{}).values():survey.update(item['reasons'])
    print('ATTRIBUTION',json.dumps(stats,sort_keys=True))
    print('SURVEY',json.dumps(survey,sort_keys=True))
