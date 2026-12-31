"""Research harness. Never imports a live account or submits orders."""
import sys,gzip,json,collections,hashlib
from pathlib import Path
from zenalgo_engine import size,manage,exit_value
from zenalgo_audit import summary,mark_excursions
from zenalgo_delta import Bar
from zenalgo_suite import SYSTEMS
from research.download import load
from research.causal_time import timing,finite
import zenalgo_config as C

class BarInputs:
    """Use only observations available by bar open, including the trail anchor."""
    def __init__(self):
        self.current={}
        self.pending=collections.deque()
    def add(self,t,k,row):
        q=row['q']
        if max(q.get('asof',t),q.get('received',t))>t:
            raise ValueError('future BBO')
        if self.pending and t<self.pending[-1][0]:raise ValueError('unsorted observations')
        self.pending.append((t,k,row))
    def at(self,k,t):
        while self.pending and self.pending[0][0]<=t:
            _,key,row=self.pending.popleft()
            self.current[key]=row
        return self.current[k]


class Book:
    def __init__(self):
        self.cash=C.START;self.open={};self.closed=[];self.blocks=collections.Counter()
        self.peak=self.cash;self.mdd=0;self.executed=0
    def enter(self,k,t,c,q):
        if k in self.open:return self.block('DUPLICATE')
        if len(self.open)>=C.SLOTS:return self.block('SLOTS')
        free=self.cash+min(-sum(x['entry_fee']+x['funding'] for x in self.open.values()),
                           sum(x['unrealized'] for x in self.open.values()))-sum(x['margin'] for x in self.open.values())
        plan=dict(c);p=size(plan,q,free)
        if not p:return self.block(plan['reject'])
        if p['risk']+sum(x['risk'] for x in self.open.values())>C.RISK_CAP:return self.block('CAP')
        p.update(opened=t,symbol=k,signal={i:c.get(i) for i in ('system','family','session','regime')})
        p['unrealized']=exit_value(p,q['price'],q)[2]
        self.open[k]=p;self.executed+=1
        return True
    def block(self,key):self.blocks[key]+=1;return False
    def advance(self,k,b,q,rate,trail,seconds):
        p=self.open[k]
        if p['opened']<b.t:p['funding']+=p['side']*rate*p['qty']*b.o
        if manage(p,q,b,trail):
            self.cash+=p['net'];p['closed']=b.t+seconds
            self.closed.append(self.open.pop(k))
        else:mark_excursions(p,b)
    def mark(self):
        value=self.cash+sum(p["unrealized"] for p in self.open.values())
        self.peak=max(self.peak,value);self.mdd=max(self.mdd,self.peak-value)
    def stats(self):
        return dict(summary(self.closed),executed=self.executed,open=len(self.open),mdd=self.mdd,
                    floating=sum(p['unrealized'] for p in self.open.values()),rejected=dict(self.blocks))

def run(root):
    data=json.loads(gzip.decompress((root/'snapshots.gz').read_bytes()))
    start=data[0]['ts']//3600*3600-3600;end=data[-1]['ts']//60*60
    bars={};meta={};fund={}
    for k in C.SYMBOLS:
        raw,meta[k]=load(root,k,start,end,60)
        if meta[k]['missing'] or meta[k]['duplicates']:raise ValueError(k)
        bars[k]={r[0]:Bar(*r) for r in raw}
        fund[k]={int(t):x for t,x in json.loads((root/(k+'-funding.json')).read_text()).items()}
    reasons=collections.Counter();counts=collections.Counter();seen=set()
    gates={'50/8':(50,8,True),'65/12':(65,12,True),'no_gap':(50,0,True),
           'no_score':(0,8,True),'no_regime':(50,8,False),'independent':(0,None,False)}
    books={name:Book() for name in (*gates,*SYSTEMS,'TV','CV','PBV')}
    prev={};cursor=start;lags=[];inputs=BarInputs();availability=collections.Counter();candidate_availability=collections.Counter()
    scheduled=[]
    for snap in data:
        available={}
        for k,d in snap['rows'].items():
            at,basis=timing(d)
            availability[basis]+=1
            if at is not None:available[k]=(at,d)
        if available:scheduled.append((max(at for at,_ in available.values()),snap,available))
    def step(through):
        nonlocal cursor
        while cursor+60<=min(through,end):
            for book in books.values():
                for k in list(book.open):
                    b=bars[k][cursor]
                    if b.t>=book.open[k]['opened']:
                        row=inputs.at(k,cursor)
                        trail=row['vwap']-book.open[k]['side']*C.ATR_BUFFER*row['atr']
                        book.advance(k,b,row['q'],fund[k].get(cursor,0),trail,60)
                book.mark()
            cursor+=60
    for t,snap,available in sorted(scheduled,key=lambda row:row[0]):
        step(t)
        if t>=end:continue
        candidates=[]
        for k,(_,d) in available.items():
            inputs.add(t,k,d)
            prev[k]=d['q'];reasons[d['reason'] or d['status']]+=1
            for b in books.values():
                if k in b.open:b.open[k]['trail']=d['vwap']-b.open[k]['side']*C.ATR_BUFFER*d['atr']
            at,basis=timing(d,tape=d.get('tape_timing',{}))
            if at is None or d.get('quality') not in (None,'OK') or t-d['q']['asof']>C.MAX_QUOTE_AGE:
                candidate_availability[basis if at is None else 'DATA_QUALITY_OR_STALE']+=len(d['cand']);continue
            for c in d['cand']:
                if not finite(c.get('trigger_bar')) or c['trigger_bar']+60>d['decision']:
                    candidate_availability['FUTURE_BAR']+=1;continue
                candidate_availability[basis]+=1
                s=c['side'];name=c['system'];key=(k,c['trigger_bar'],s,name,c['family'])
                if key in seen:continue
                seen.add(key);counts[name]+=1;lags.append(t-c['trigger_bar']-60)
                score,opp=(d['long'],d['short']) if s>0 else (d['short'],d['long'])
                side=d['sides'][str(s)]
                candidates.append((score,score-opp,side,k,c))
        for score,gap,x,k,c in sorted(candidates,key=lambda a:(a[0],a[-1]['support']),reverse=True):
            plan=dict(c,risk_target=x['regime']['risk'])
            for name in (c['system'],c['family']):books[name].enter(k,t,plan,prev[k])
            for name,(threshold,diff,regime) in gates.items():
                b=books[name]
                if score<threshold:b.block('READINESS')
                elif diff is not None and gap<diff:b.block('GAP')
                elif regime and not x['regime']['allowed']:b.block('REGIME')
                elif x['veto']:b.block(x['veto'])
                else:b.enter(k,t,plan,prev[k])
        for b in books.values():
            for k,p in b.open.items():
                if k in available:
                    d=available[k][1];p['trail']=d['vwap']-p['side']*C.ATR_BUFFER*d['atr']
    step(end)
    return dict(start=data[0]['ts'],end=data[-1]['ts'],rev=data[-1]['rev'],source='stored geometry across revisions; counterfactual, not exact baseline',snapshots=len(data),
                candidates=len(seen),counts=counts,reasons=reasons,availability=availability,candidate_availability=candidate_availability,lag_seconds=sorted(lags),manifest=meta,
                assumptions='Frozen most recent observed spread for exits, first full M1 after snapshot. Approximate fills, intraminute exposure omitted. No historical live tape. No trading authorization.',
                results={name:b.stats() for name,b in books.items()})
if __name__=='__main__':
    result=run(Path(sys.argv[1]))
    Path('docs/modernization/REPLAY.json').write_text(json.dumps(result,indent=2))
