"""Reproduce with python3 -m research.core STATE_SHA COUNT DIR after fetching state history."""
import json,math,sys
from collections import Counter,defaultdict
from pathlib import Path
from research.flow_audit import frames,replay,MODES,load,download,Bar,SYSTEMS
from zenalgo_engine import exit_value,size
from zenalgo_audit import summary
from zenalgo_systems import missing_plan
import zenalgo_config as C

EXTRA=('readiness_only','score_replace','sequence','tape_against','tape_unknown','aligned','zone_return','structure_return','oi_vote')
FIELDS=('executed','trades','wr','pf','expectancy','mdd','net','average_net_rr','daily')
def simple(x):
    return [round(x[k],4) if isinstance(x[k],float) else x[k] for k in FIELDS]

class Audit:
    def __init__(self):
        self.wait={};self.blocks=Counter();self.health=defaultdict(list)
        self.cover=Counter();self.momentum=Counter();self.final=[];self.refused=defaultdict(list);self.stages=Counter()
    def snapshot(self,st):
        self.final=st['closed']
        for k,p in st['positions'].items():
            d=st['rows'][k];q=d['quote'];at=p.get('reviewed_at')
            if (not at or d.get('data_quality',{}).get('quality')!='OK' or
                at!=d['data_quality']['decision_timestamp'] or not p['opened']<at or
                not 0<=at-q['asof']<=C.MAX_QUOTE_AGE):continue
            net=exit_value(p,(q['ask']+q['bid'])/2,q)[2]
            self.health[k,p['opened']].append((at,p['health'],net))
    def exits(self):
        data={}
        for label in ('hold','WEAKENING','AT_RISK','INVALIDATED','repeat'):
            trades=[];changed=0;better=0
            for p in self.final:
                hist=[x for x in self.health[p['symbol'],p['opened']] if x[0]<p['closed']]
                if not hist:continue
                t=p.copy();prev=None
                for at,h,value in hist:
                    if h==label or (label=='repeat' and prev and at-prev[0]<=150 and
                       h in ('WEAKENING','AT_RISK','INVALIDATED') and prev[1]==h):
                        changed+=1;better+=int(value>t['net'])
                        t.update(net=value,closed=at);break
                    prev=(at,h)
                trades.append(t)
            m=summary(trades)
            data[label]=[changed,better]+[m[k] for k in ('trades','net','wr','pf','expectancy','realized_mdd')]
        return data
    def inspect(self,st,k,d,at):
        tape=d['suite']['tape'];eng=d['engine']
        for side,x in eng['sides'].items():
            s=int(side)
            for b in x.get('checks',{}).get('Momentum Scalp',[]):
                self.momentum['total']+=1
                self.momentum.update(b['missing'])
                active=set(b['missing'])
                for stage in ('extreme','cross','mars','rsi','qqe','money','reverse','slope','pressure'):
                    if stage in active:break
                    self.stages[stage]+=1
                for n in (1,2,3,5):
                    seq=st.get('momentum_events',{}).get(k,{}).get(f'{s}/{n}',{})
                    if 'timing' in seq:self.stages[f'timing{n}']+=1
                    if seq.get('sequence_ready'):self.stages[f'ready{n}']+=1
                if not b['missing']:self.momentum['full']+=1
            for n,f,z in x['choices']:
                self.blocks['CHOICES']+=1
                p=next((p for p in d['suite'].get('candidates',[]) if
                    (p['system'],p['family'],p['side'],p['zone'])==(n,f,s,z)),None)
                if not p:
                    why=missing_plan(d,z,s);self.blocks[why]+=1
                    self.wait[k,n,f,s,z['name'],why]=(at,z,d['atr'])
                else:
                    plan=dict(p,risk_target=x['regime']['risk'])
                    accepted=size(plan,d['quote'],C.START)
                    common=x['score']>=C.READY_SCORE and x['score']-eng['sides'][str(-s)]['score']>=C.DIRECTION_GAP
                    if not accepted:self.blocks[plan['reject']]+=1
                    elif not x['regime']['allowed'] or x['veto']:self.blocks['REGIME']+=1
                    else:self.blocks['ECONOMIC']+=1
                    if x['veto']:continue
                    out=self.refused[k,at]
                    if not accepted:
                        if common and x['regime']['allowed'] and plan['reject']=='NET_RR':out.append(('NET_RR',plan))
                    elif not common and x['regime']['allowed']:out.append(('READINESS',plan))
                    elif common and not x['regime']['allowed']:out.append(('REGIME',plan))
                    elif common:
                        if not tape['valid']:out.append(('TAPE_UNKNOWN',plan))
                        elif s*tape['delta']<=0:out.append(('TAPE_AGAINST',plan))
                        reason=next((v['reason'] for v in st.get('execution_audit',{}).get('recent',[]) if
                            v['at']==st['updated'] and (v['symbol'],v['system'],v['family'],v['side'])==(k,n,f,s)),None)
                        if reason in ('SLOTS','OCCUPIED'):out.append((reason,plan))
        if tape['valid']:self.cover['actual']+=1
        v=d['suite']['modules']['Engine']['metrics'].get('research_v2',{})
        if v.get('1',{}).get('tape_score') is not None:self.cover['both_scores']+=1
    def classify(self,st,k,d,p,flags):
        s=p['side'];n=p['system'];f=p['family'];z=p['zone'];t=st['updated']
        v=d['suite']['modules']['Engine']['metrics'].get('research_v2',{})
        a,b=[v.get(str(i),{}).get('tape_score') for i in (s,-s)]
        common='common' in flags
        if (common if a is None or b is None else a>=C.READY_SCORE and a-b>=C.DIRECTION_GAP):
            flags.add('score_replace')
        if not common:
            self.blocks['READINESS']+=1;flags.add('readiness_only');return
        if d['engine']['sides'][str(s)]['regime']['mode']=='ALIGNED':flags.add('aligned')
        if v.get(str(s),{}).get('tape_oi_vote') is True:flags.add('oi_vote')
        if 'm1' not in flags:flags.add('tape_against' if d['suite']['tape']['valid'] else 'tape_unknown')
        if p.get('confirmation',{}).get('ready'):flags.add('sequence')
        for why,tag in [('ZONE_SIDE','zone_return'),('NO_STRUCTURE','structure_return')]:
            key=(k,n,f,s,z['name'],why)
            if key not in self.wait:continue
            at,old,atr=self.wait[key]
            if 0<t-at<=300 and max(abs(z[x]-old[x]) for x in ('lo','hi'))<=.25*atr:
                flags.add(tag);del self.wait[key]

def main(ref,count,root,*,audit=None,extra=()):
    root.mkdir(exist_ok=True)
    if audit is None:audit=Audit()
    rows,quality,_,codes=frames(ref,count,audit)
    start=rows[0]['t']//60*60;end=rows[-1]['t']//60*60
    print('SAMPLE',len(rows),start,end,audit.cover,audit.blocks,audit.momentum,flush=True)
    print('HEALTH',json.dumps(audit.exits()),flush=True)
    download(root,start)
    bars={};rates={};source={}
    for k in C.SYMBOLS:
        raw,info=load(root,k,start-120,end,60)
        if info['missing'] or info['duplicates']:raise ValueError(k)
        bars[k]={b[0]:Bar(*b) for b in raw};source[k]=info
        rates[k]={int(t):v for t,v in json.loads((root/(k+'-funding.json')).read_text()).items()}
        if not rates[k] or min(rates[k])>start:raise ValueError(k+' funding')
    excluded=0
    for r in rows:
        b=bars[r['k']][r['bar']]
        if (not r['volume'] or not math.isclose(r['volume'],b.v*r['q']['contract'],rel_tol=1e-7)
            or (r['close'] and r['close']!=b.c) or abs(r['q']['price']-b.c)>C.MAX_SIGNAL_DRIFT*r['atr']):
            r['plans']=[];excluded+=1
        else:r['refused']=audit.refused[r['k'],r['t']]
    print('EXCLUDED',excluded,'STAGES',audit.stages)
    from research.refusals import outcomes
    rejected=outcomes(rows,bars,rates,end)
    for key,r in rejected.items():
        print('REJECTED',key,dict(r['counts']),{k:r['summary'][k] for k in ('trades','net','pf','wr','realized_mdd','expectancy','exits')})
    modes=MODES+EXTRA+extra
    cut=[start]+[start+int((end-start)*f/60)*60 for f in C.TEST_WINDOWS]+[end]
    from research.portfolio_core import portfolio
    portfolios=portfolio(rows,bars,rates,start,end)
    for mode,m in portfolios.items():
        print('PORTFOLIO',mode,{k:m[k] for k in ('executed','trades','net','pf','wr','mdd','expectancy','floating')})
    full=replay(rows,bars,rates,start,end,modes)
    parts=[replay(rows,bars,rates,a,b,modes) for a,b in zip(cut,cut[1:])]
    for n,x in full.items():
        for v,r in x.items():
            r['splits']=[simple(y[n][v]) for y in parts]
            r['sample_ok']=all(y[1]>=min_n for y,min_n in zip(r['splits'],C.MIN_CALIBRATION_CLOSES))
        print('CORE',n,json.dumps({v:simple(r) for v,r in x.items() if r['executed'] or v=='common'}))
    result=dict(ref=ref,rows=len(rows),codes=codes,cut=cut,excluded=excluded,quality=quality,
        coverage=audit.cover,health=audit.exits(),blocks=audit.blocks,momentum=audit.momentum,
        systems=full,portfolios=portfolios,refusals=rejected,stages=audit.stages,sources=source,fields=FIELDS,funding=json.loads((root/'funding.json').read_text()))
    (root/'core.json').write_text(json.dumps(result,allow_nan=False,indent=2))

if __name__=='__main__':main(sys.argv[1],int(sys.argv[2]),Path(sys.argv[3]))
