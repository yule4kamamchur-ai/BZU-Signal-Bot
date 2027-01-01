"""Recompose local module directions from pinned PAPER inputs. No live imports."""
from collections import Counter
import json
from math import fsum, isclose
from statistics import mean
import subprocess

BEFORE = "1ad7d0148911ffd67512f6ebae0d64a1d126e0e2"
LAST = "90c3e7a069f5aafbdff35f26d29b6c47eaf62a31"
MAIN = "3ba3992c30a78f50f454b471df32c8edd60d5a69"
WEIGHTS = dict(volume=12,delta=18,oi=12,basis=8,stable=5,trend=15,
               structure=10,value=10,relative=5,vector=5)


def sign(x):
    return (x>0)-(x<0)


def engine(sides):
    scores={s:sum(w for k,w in WEIGHTS.items() if sides[str(s)]['votes'][k]) for s in (1,-1)}
    winner=sign(scores[1]-scores[-1])
    if not winner or scores[winner]<50 or scores[winner]-scores[-winner]<8:
        return 0
    x=sides[str(winner)]
    return winner if x['regime']['allowed'] and not x['veto'] else 0


def doji(tail,volumes):
    t,o,h,l,c=tail[-1]
    if t+300!=volumes[-1][0]:
        raise ValueError("M5 alignment")
    return ((abs(c-o)/(h-l) if h>l else 0)<=.12 and
            volumes[-1][1]>=1.3*mean(v for _,v in volumes[-11:-1]))


def oi_vote(x):
    if not x["valid"]:
        return 0
    p,q=x["price_pct"],x["oi_pct"]
    return sign(p) if q<0 or (q>0 and p*x['delta']>0) else 0


def check_row(d,symbol,at,counts):
    suite=d['suite']
    m=suite['modules']
    p=d['engine']['flow']
    c=suite['curves']
    px=d['price']
    def metric(k):
        return m[k]['metrics']
    def spread(name,a,b):
        x=metric(name)
        return sign(x[a]-x[b])
    bars=suite['visual']['tail']['M5']
    if bars[-1][0]+300!=suite['chart_asof'] or suite['chart_asof']>at:
        raise ValueError("M5 cutoff")
    f=sign(p['flow'])
    oi=oi_vote(d['oi'])
    z=sign(p['z'] or 0)
    w=spread('Waves','wave','signal')
    a=spread('Advanced RSI','rsi','ma')
    mars=spread('Mars','ma','signal')
    r=metric('Dominator')['returns']
    relative=sign(r[symbol]-r['BTC_USDT'])
    trend=sign(px-d['trend']['avg'])
    haze=m['Haze']['side']
    season=metric('Seasonality Match')
    irregular=metric('Bender')['divergence']['regular']
    active=doji(bars,c['M5 volume'])
    mon=metric('MoniThor')['markets'][symbol]
    expected={
        'Five Elements':sign(f+oi+z),
        'Engine':engine(d['engine']['sides']),
        'Boxer':sign(px-metric('Boxer')['W'][1]),
        'Delta':f,
        'Squeeze':0 if d['trend']['squeeze']=='RELEASE' else z,
        'Bender':sign(c['Bender'][-1][1]),
        'Q':spread('Q','rsi','trail'),
        'Control':sign(px-metric('Avenger')['poc']),
        'Coin X':relative,
        'Advanced RSI':a,
        'Heavy Delta':sign(f+(metric('Heavy Delta')['block'] or {}).get('side',0)),
        'Crypto Trend':sign(sum(d['macro'][k] for k in ('btc','eth','sol','ethbtc'))),
        'Ultimate':sign(sum(map(sign,metric('Ultimate')['mtf'].values()))),
        'Waves':w,
        'Detector':sign(p['cumulative']),
        'Mars':mars,
        'Platinum':sign(f+trend+w+mars+a+haze+sign(px-d['engine']['anchors']['D'])),
        'Seasonality Match':sign(season['mean_pct']) if season['samples']>=8 else 0,
        'Doji':(irregular or sign(c['Delta'][-1][1]-c['Delta'][-2][1])) if active else 0,
        'MoniThor':mon['side'] if mon['valid'] else 0,
        'Zen':sign(trend+f+haze),
        'Avenger':spread('Avenger','fast','slow'),
        'Dominator':relative,
        'Advanced Open Interest':oi,
    }
    for name,v in expected.items():
        x=m[name]
        counts[name]['rows']+=1
        counts[name]['available']+=x['available']
        counts[name]['nonzero']+=x['side']!=0
        counts[name]['mismatch']+=v!=x['side']
        counts[name]['future_scan']+=x['asof']>at or x['asof']>d['data_quality']['decision_timestamp']
    diag=counts['_diagnostics']
    diag['doji_mismatch']+=active!=metric('Doji')['active']
    diag['duplicate_relative']+=m['Coin X']['side']==m['Dominator']['side']
    diag['m1_vs_m5_opposite']+=sign(p['flow'])*sign(metric('Bender')['pressure'])<0
    for route in ('Market Regime','Momentum Scalp'):
        x=d['engine']['sides']['1']['supports'][route]
        if x['family_mean'] is not None:
            diag[route+'_family_diff']+=not isclose(x['score'],x['family_mean'],abs_tol=1e-10)
            diag[route+'_family_opposite']+=x['score']*x['family_mean']<0
    vols=dict(c['M5 volume'])
    recent=bars[-14:]
    total=fsum(vols[b[0]+300] for b in recent)
    dx=fsum((cl-o)/(h-l)*vols[t+300] for t,o,h,l,cl in recent if h>l)
    diag['pressure_mismatch']+=not isclose(100*dx/total if total else 0,metric('Bender')['pressure'],abs_tol=1e-8)
    atr=max(d['quote_tick'],mean(max(b[2],prev[4])-min(b[3],prev[4]) for prev,b in zip(bars[-15:-1],recent)))
    prev=bars[-13:-1]
    width=(max(x[2] for x in prev)-min(x[3] for x in prev))/atr
    diag['width_mismatch']+=not isclose(width,metric('Squeeze')['research_v2']['width_atr'],abs_tol=1e-8)


def git(*args):
    return subprocess.check_output(['git',*args])


def audit():
    from collections import defaultdict
    counts=defaultdict(Counter)
    commits=git('rev-list','--reverse','--first-parent',BEFORE+'..'+LAST).decode().split()
    at=0
    for sha in commits:
        s=json.loads(git('show',sha+':zenalgo_state.json'))
        if s['revision_sha']!=MAIN or s['updated']<=at or len(s['rows'])!=7:
            raise ValueError("unexpected revision, timestamp or universe")
        at=s['updated']
        for symbol,d in s['rows'].items():
            check_row(d,symbol,at,counts)
    return dict(before=BEFORE,last=LAST,main=MAIN,scans=len(commits),results=counts)


if __name__=='__main__':
    print(json.dumps(audit(),sort_keys=True,indent=2))
