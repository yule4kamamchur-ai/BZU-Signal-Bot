"""Pinned directional and executable-zone study. Offline hypotheses, no orders."""
import json,math,sys
from collections import Counter
from pathlib import Path
from research.core6 import Evidence,CUT,frames,load,download,Bar,metrics,SYSTEMS,portfolio,replay,MODES,EXTRA
from zenalgo_systems import zone_side_ok
from zenalgo_core import within_drift
import zenalgo_config as C

PARTICIPATION=('opening','closing','no_closing','no_cover','not_exit','not_exit_pbv','delta_oi_true',
               'support_without_exit','trend_pair','price_oi','price_pair','no_pbv','no_avenger','no_orderflow')
VARIANTS=PARTICIPATION+('near','price_ok','h4','h1','both','mtf','oi','btc_eth','btc_oi','delta_oi',
          'regime_ok','delta_opp','neutral','fresh','support','btc_seq','macro_opposed')


def distance(zone,x):
    return max(zone['lo']-x,x-zone['hi'],0.)


class Direction(Evidence):
    def __init__(self):
        super().__init__()
        self.filled={}
        self.delay=[]
    def snapshot(self,st):
        super().snapshot(st)
        if st.get('revision_sha','').startswith('bf38575'):
            w=st.get('watch',{}).get('stats',{})
            self.delay.append([st['updated'],w.get('startDelayMs'),w.get('hotQuotes',0),
                *[(w.get(key) or {}).get('max') for key in ('fastGapMs','fullGapMs','unbufferedGapMs','planGapMs')]])
    def inspect(self,st,k,d,at):
        super().inspect(st,k,d,at)
        p=st['positions'].get(k)
        atr=self.atr.get((k,st['updated']))
        if not atr or not p or p.get('entry_cycle')!=st['updated']:return
        sig=p['signal'];z=sig['zone'];rev=sig.get('execution_review') or {}
        if not rev:return
        px=rev['ask' if p['side']>0 else 'bid']
        self.filled[k,p['opened']]=dict(k=k,opened=p['opened'],side=p['side'],system=sig['system'],
            cohort=rev['basis'],setup=(sig.get('entry_confirmation') or {}).get('ready'),
            near_scan=distance(z,d['price'])/atr,near_execution=distance(z,px)/atr,
            near_mid=distance(z,rev['price'])/atr,age=rev['age_ms'],lag=rev['at']-sig['trigger_bar']-60,
            btc=d['macro']['btc']*p['side'],oi=d['oi']['tag'],zone=z['name'])
    def classify(self,st,k,d,p,flags):
        super().classify(st,k,d,p,flags)
        if 'common' not in flags:return
        s=p['side'];m=d['macro'];mtf=d['suite']['mtf'];q=d['quote']
        x=d['engine']['sides'][str(s)];z=p['zone'];atr=self.atr.get((k,st['updated']))
        if not atr:return
        px=q['ask' if s>0 else 'bid'];mid=(q['ask']+q['bid'])/2
        if max(distance(z,v) for v in (px,mid))<=C.NEAR_ATR*atr:flags.add('near')
        close=d['suite']['tape']['ohlcv'][3]
        if ('near' in flags and all(zone_side_ok(v,z,s) for v in (px,mid)) and
                within_drift(mid,px,close,atr)):flags.add('price_ok')
        def match(tf):
            v=mtf.get(tf,{})
            return v.get('valid') and v['asof']<=st['updated'] and v['ohlc']*s>0
        if match('H4'):flags.add('h4')
        if match('H1'):flags.add('h1')
        if match('H4') and match('H1'):flags.add('both')
        if match('M15') and match('M5'):flags.add('mtf')
        if x['votes']['oi']:flags.add('oi')
        if 'btc' in flags and m['eth']*s>0:flags.add('btc_eth')
        if 'btc' in flags and 'oi' in flags:flags.add('btc_oi')
        if 'tape' in flags and 'oi' in flags:flags.add('delta_oi')
        if 'btc' in flags and 'sequence' in flags:flags.add('btc_seq')
        if m['btc']*s<0:flags.add('macro_opposed')
        if x['regime']['score']>=0:flags.add('regime_ok')
        if 'not_against' not in flags:flags.add('delta_opp')
        if not ({'tape','delta_opp'}&flags):flags.add('neutral')
        if z.get('fresh'):flags.add('fresh')
        if x['votes']['trend'] and x['votes']['structure']:flags.add('support')
        flags.update(interest(p,d,flags))


def interest(plan,d,flags):
    # Entry-time classifications, not inferred motivations of individual traders.
    s=plan['side'];tag=d['oi']['tag'];out=set()
    if not d['oi']['valid']:return out
    opening,closing,cover=('LONG_ENTER','SHORT_CLOSE','LONG_CLOSE') if s>0 else ('SHORT_ENTER','LONG_CLOSE','SHORT_CLOSE')
    if tag==opening:out.add('opening')
    if tag==closing:out.add('closing')
    if tag!=closing:out.add('no_closing')
    if tag!=cover:out.add('no_cover')
    if tag not in (closing,cover):out.add('not_exit')
    if plan['family']!='PBV' or 'not_exit' in out:out.add('not_exit_pbv')
    if 'tape' in flags and tag==opening:out.add('delta_oi_true')
    if 'support' in flags and 'not_exit' in out:out.add('support_without_exit')
    if 'both' in flags and tag==opening:out.add('trend_pair')
    if 'price_ok' in flags and tag==opening:out.add('price_oi')
    if 'price_ok' in flags and 'both' in flags:out.add('price_pair')
    if plan['family']!='PBV':out.add('no_pbv')
    if plan['system']!='Avenger Flow':out.add('no_avenger')
    if plan['system']!='Orderflow':out.add('no_orderflow')
    return out


def run(tip,count):
    root=Path('sample');root.mkdir(exist_ok=True)
    obs=Direction()
    rows,_,_,codes=frames(tip,count,obs)
    start=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    print('WINDOW',len(rows),start,end,len(obs.times),flush=True)
    download(root,start)
    bars={};rates={};sources={}
    for k in C.SYMBOLS:
        raw,info=load(root,k,start-120,end,60)
        if info['missing'] or info['duplicates']:raise ValueError(k)
        sources[k]=info
        bars[k]={b[0]:Bar(*b) for b in raw}
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>start:raise ValueError(k)
    excluded=Counter()
    for r in rows:
        b=bars[r['k']][r['bar']]
        if (r['k'],r['cycle']) not in obs.times:reason='timestamp'
        elif not r['volume'] or not math.isclose(r['volume'],b.v*r['q']['contract'],rel_tol=1e-7):reason='volume'
        elif r['close']!=b.c:reason='close'
        elif (r['k'],r['cycle']) not in obs.atr:reason='missing_m5'
        elif abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*obs.atr[r['k'],r['cycle']]:reason='drift'
        elif r['t']>=end:reason='end'
        else:reason=None
        if reason:
            excluded[reason]+=1;r['plans']=[];continue
        for p,f in r['plans']:
            obs.c['LONG' if p['side']>0 else 'SHORT'].update(f)
    for p in obs.audit.final:
        entry=obs.filled.get((p['symbol'],p['opened']))
        if entry:entry['net']=p['net']
    print('FILL7',json.dumps(list(obs.filled.values())))
    print('EVENT7',json.dumps([excluded,obs.c['LONG'],obs.c['SHORT'],obs.delay]))
    base=min(r['t']//60*60 for r in rows if r['plans'])
    cuts=[base]+[base+int((end-base)*f/60)*60 for f in C.TEST_WINDOWS]+[end]
    def accept(flags,mode):
        if mode.startswith('onlyS_'):return 'short' in flags and mode[6:] in flags
        if mode.startswith('gateS_'):return 'long' in flags or mode[6:] in flags
        return mode in flags
    sets=['common','long','short','sequence','strict','near','price_ok','btc','tape','delta_oi','macro_opposed']
    variants=['btc','h4','h1','both','mtf','oi','btc_eth','btc_oi','tape','regime_ok','aligned',
              'sequence','support','not_against','near','price_ok','delta_opp','neutral','macro_opposed',*PARTICIPATION]
    books={};results={}
    for label,a,b in [('all',base,end),('new',CUT,end),*[(str(i),x,y) for i,(x,y) in enumerate(zip(cuts,cuts[1:]))]]:
        res=replay(rows,bars,rates,a,b,MODES+EXTRA+VARIANTS)
        results[label]=res
        if label=='all':
            for name in SYSTEMS:
                print('SYS7',json.dumps([name,metrics(res[name]['long']),metrics(res[name]['short'])]))
        for mode in sets+[side+v for side in ('onlyS_','gateS_') for v in variants]:
            trial=[dict(r,plans=[(p,{'common'}) for p,f in r['plans'] if accept(f,mode)]) for r in rows]
            m=portfolio(trial,bars,rates,a,b)['native']
            books[label+'/'+mode]=m
            print('PORT7',json.dumps([label,mode,metrics(m)]))
    (root/'core7.json').write_text(json.dumps(dict(tip=tip,codes=codes,sources=sources,counts=obs.c,systems=results,
         books=books,cuts=cuts,latency=obs.delay,fills=list(obs.filled.values())),allow_nan=False))

if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]))
