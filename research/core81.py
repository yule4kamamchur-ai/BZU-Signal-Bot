"""Read-only MOON snapshot audit. python3 -m research.core81 < zenalgo_state.json"""
from collections import defaultdict,Counter
from statistics import mean
from math import isclose,isfinite
import json,sys
import zenalgo_config as C
from zenalgo_receipts import oi_state,exact_minute
from zenalgo_math import oi_intervals


def results(rows):
    net=peak=dd=win=loss=0.
    for p in sorted(rows,key=lambda p:p['closed']):
        x=p['net']
        net+=x
        win+=max(x,0)
        loss+=max(-x,0)
        peak=max(peak,net)
        dd=max(dd,peak-net)
    return dict(n=len(rows),net=round(net,4),ev=round(net/len(rows),4) if rows else None,
                pf=round(win/loss,3) if loss else None,closed_mdd=round(dd,4))


def replay(closed,slots,skip_unwind=False):
    """Fixed fills and fees. No synthetic entries for unrecorded rejected plans."""
    kept=[]
    peak=0
    for p in sorted(closed,key=lambda p:p['opened']):
        if skip_unwind and p['side']<0 and quadrant(p)=='LONG_CLOSE':continue
        active=[q for q in kept if q['closed']>p['opened']]
        risk=sum(q['risk'] for q in active)+p['risk']
        if len(active)>=slots or risk>C.RISK_CAP+1e-10:continue
        kept.append(p)
        peak=max(peak,risk)
    return dict(results(kept),peak_risk=round(peak,5))


def quadrant(p):
    oi=p['signal'].get('oi') or {}
    return oi_state(oi.get('price_pct'),oi.get('oi_pct')) if oi.get('valid') else 'UNKNOWN'


def groups(closed,positions=()):
    buckets=defaultdict(list)
    for p in closed:
        side='SHORT' if p['side']<0 else 'LONG'
        sig=p['signal']
        tag=quadrant(p)
        active=[q for q in list(closed)+list(positions) if q['opened']<p['opened']<q.get('closed',float('inf'))]
        tie=any(q is not p and q['opened']==p['opened'] for q in closed)
        slot='tie' if tie else 'overlap' if active else 'solo'
        for name in ('all',side,slot,side+'/'+slot,side+'/'+tag):
            buckets[name].append(p)
        if side=='SHORT':
            flow=sig.get('entry_flow') or {}
            real=(flow.get('source')=='DEALS' and flow.get('at')==sig.get('trigger_bar',-60)+60)
            buckets['SHORT/'+('down' if flow['delta']<0 else 'nonnegative') if real else 'SHORT/missing'].append(p)

    return {k:results(v) for k,v in sorted(buckets.items())}


def checks(m,t,oi):
    r={k:v['research_v2'] for k,v in m.items() if 'research_v2' in v}
    z=m['Five Elements']['z']
    d=r['Delta']
    b=r['Bender']
    a=m['Advanced RSI']
    q=m['Q']
    v=r['Detector']['volume']
    p=r['Platinum']
    season=r['Seasonality Match']
    x=r['MoniThor']
    zen=r['Zen']
    close=lambda a,b:isclose(a,b,abs_tol=1e-8)
    return {
      'Five Elements':r['Five Elements']['coverage']==sum(h is not None for h in z.values()),
      'Engine':r['Engine']['1']['gap']==-r['Engine']['-1']['gap'],
      'Avenger':0<=r['Avenger']['efficiency']<=1+1e-10,
      'Delta':close(d['aggressor_ratio'],(t['buy']-t['sell'])/(t['buy']+t['sell'])) if t['valid'] else None,
      'Squeeze':r['Squeeze']['compressed']==(r['Squeeze']['width_atr']<=C.COMPRESSION_WIDTH),
      'Bender':close(b['divergence'],b['spot']-b['perp']) if b['divergence'] is not None else None,
      'Q':close(r['Q']['distance'],q['rsi']-q['trail']),
      'Coin X':all(isfinite(y) for y in r['Coin X'].values()) if None not in r['Coin X'].values() else None,
      'Dominator':0<=r['Dominator']['percentile']<=1 if r['Dominator']['peer_count'] else None,
      'Advanced RSI':close(r['Advanced RSI']['histogram'],a['rsi']-a['ma']),
      'Heavy Delta':abs(r['Heavy Delta']['imbalance'])<=1/C.TAPE_COVERAGE if r['Heavy Delta']['imbalance'] is not None else None,
      'Advanced Open Interest':r['Advanced Open Interest']['price_oi_state']==oi_state(oi['price_pct'],oi['oi_pct']) if oi['valid'] else None,
      'Ultimate':all(abs(h['proxy_ratio'])<=1.00000001 for h in r['Ultimate'].values() if h['proxy_ratio'] is not None) if r['Ultimate'] else None,
      'Waves':all(close(h['spread'],h['wave']-h['signal']) for h in r['Waves']['frames'].values()) if r['Waves']['frames'] else None,
      'Detector':all(close(u+w,y) for u,w,y in zip(v['perp'],v['spot'],v['total'])) if v.get('total') else None,
      'Mars':all(close(h['histogram'],h['ma']-h['signal']) for h in r['Mars']['frames'].values()) if r['Mars']['frames'] else None,
      'Platinum':close(p['score'],mean(y for y in p['groups'] if y is not None)),
      'Seasonality Match':season['interval'][0]<=season['positive']<=season['interval'][1] if season['interval'] else None,
      'Doji':0<=r['Doji']['body']<=1 and min(r['Doji']['upper'],r['Doji']['lower'])>=0,
      'MoniThor':close(x['joint'],x['oi_z']*x['volume_z']) if x['joint'] is not None else None,
      'Zen':close(mean(zen['orbit']),zen['gravity'])}


def audit(s):
    positions=s['positions']
    print(groups(s['closed'],positions.values() if isinstance(positions,dict) else positions))
    for slots in (1,2):
        for skip in (False,True):
            print(slots,skip,replay(s['closed'],slots,skip))
    totals=Counter()
    for k,row in s['rows'].items():
        suite=row.get('suite',row)
        if 'tape' not in suite:
            print(k,'NO_TAPE');continue
        t=suite['tape']
        metrics=row.get('metrics') or {name:v['metrics'] for name,v in suite['modules'].items()}
        verdict=checks(metrics,t,row['oi'])
        totals.update(verdict.values())
        history=row.get('history') or s['measurements'][k]
        print(k,t['valid'],exact_minute(t,s['updated']//60*60),len(oi_intervals(history[:-1])),
              {k:v for k,v in verdict.items() if v is not True})
    print(totals)
    if totals[False]:raise SystemExit(1)


if __name__=='__main__':audit(json.load(sys.stdin))
