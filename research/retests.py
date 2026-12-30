"""Replay native returns to a previously rejected zone. No invented SL or target."""
import json,sys
from collections import Counter,defaultdict
from research.detectors import git
from research.core2 import frame
from zenalgo_systems import geometry,missing_plan
from zenalgo_engine import size
from zenalgo_core import sequence
import zenalgo_config as C


def match(a,z):
    return bool(a and a.get('setup_id') and a['zone']['name']==z['name'] and
                max(abs(a['zone'][i]-z[i]) for i in ('lo','hi'))<=a['buffer'])


class Returns:
    def __init__(self):
        self.pending={}
        self.counts=defaultdict(Counter)
        self.five=defaultdict(Counter)
        self.seen=set()
        self.events=[]

    def check(self,k,book,at):
        for identity,(start,deadline,reason) in list(self.pending.items()):
            sym,key,uid=identity
            if sym!=k:continue
            a=book.get(key)
            if at>deadline:outcome='timeout'
            elif not a or a.get('setup_id')!=uid:outcome='retired'
            elif at>=a['expires_at']:outcome='expired'
            else:continue
            self.counts[reason][outcome]+=1
            del self.pending[identity]

    def refuse(self,k,key,a,z,at,reason):
        c=self.counts[reason];c['observations']+=1
        if not match(a,z) or not a['created_at']<=at<a['expires_at']:
            c['no_identity']+=1;return
        identity=k,key,a['setup_id']
        if identity in self.pending:
            c['already_pending']+=1;return
        self.pending[identity]=(at,at+300,reason)
        c['episodes']+=1

    def recover(self,k,key,a,z,at,d,p,owned):
        if not match(a,z):return
        identity=k,key,a['setup_id']
        if identity not in self.pending:return
        start,deadline,reason=self.pending[identity]
        if not start<at<=deadline or at>=a['expires_at']:return
        c=self.counts[reason];c['returned_geometry']+=1
        del self.pending[identity]
        s=p['side'];x=d['engine']['sides'][str(s)]
        q=d['quote'];idea=dict(p,risk_target=x['regime']['risk'])
        sized=size(idea,q,C.START)
        leader=x['score']>=C.READY_SCORE and x['score']-d['engine']['sides'][str(-s)]['score']>=C.DIRECTION_GAP
        if sized:c['economic']+=1
        if sized and leader and x['regime']['allowed'] and not x['veto']:c['common']+=1
        if owned:c['executed']+=1
        if 0<=at-q['asof']<=C.WATCH_MAX_AGE_MS/1000:c['fresh_scan_quote']+=1
        self.events.append(dict(symbol=k,key=key,setup=a['setup_id'],reason=reason,start=start,at=at,
             delay=at-start,scan_age_ms=round((at-q['asof'])*1000),reject=None if sized else idea['reject'],
             sl=p['sl'],tp=p['tp'],executed=owned))

    def visit(self,st):
        if st.get('mode')!='PAPER' or st.get('ledger')!=C.LEDGER:return
        for k,d in st['rows'].items():
            if 'trigger_bar' not in d or not d.get('engine'):continue
            stamp=(k,d['trigger_bar'])
            if stamp in self.seen:continue
            self.seen.add(stamp)
            quality=d.get('data_quality',{})
            at=quality.get('decision_timestamp')
            if quality.get('quality')!='OK' or not at or not d['trigger_bar']+60<=st['updated']<d['trigger_bar']+120:continue
            if not d['quote']['asof']<=at:continue
            pos=st['positions'].get(k,{})
            entered=pos.get('entry_cycle')==st['updated']
            book=dict(st.get('scenarios',{}).get(k,{}))
            if entered and pos.get('scenario'):
                a=pos['scenario']
                book[f"{a['strategy_id']}/{a['signal_family']}/{a['direction']}"]=a
            self.check(k,book,at)
            for side,x in d['engine']['sides'].items():
                s=int(side)
                for name,family,z in x['choices']:
                    key=f'{name}/{family}/{s}';a=book.get(key)
                    owned=entered and pos['side']==s and pos['signal']['system']==name and pos['signal']['family']==family and pos['signal']['zone']==z
                    p=next((v for v in d['suite']['candidates'] if (v['system'],v['family'],v['side'],v['zone'])==(name,family,s,z)),None)
                    if name=='Five Elements':
                        c=self.five[family+'/'+side];c['routes']+=1
                        c['geometry']+=bool(p);c['economic']+=bool(p and p.get('risk_usdt') and not p.get('reject'))
                        if match(a,z):
                            c['identity']+=1
                            marks=a['confirmation_timestamps']
                            for label in ('touch','reaction','flow','oi'):c[label]+=label in marks
                            c['sequence']+=bool(a.get('sequence_confirmed'))
                            c['watch_ready']+=bool(a.get('watch_ready'))
                            if p and not owned:c['proof']+=sequence(a,p,d,at)
                        c['executed']+=owned
                    if p:
                        self.recover(k,key,a,z,at,d,p,owned);continue
                    reason=missing_plan(d,z,s)
                    self.refuse(k,key,a,z,at,reason)
                    if reason=='NO_STRUCTURE':
                        audit={}
                        if 'tail' in d['suite'].get('visual',{}):
                            f=frame(st,k,d)
                            if f:geometry(d,f,z,s,name,audit=audit)
                        self.counts[reason][audit.get('cause','UNVERIFIED')]+=1

    def report(self):
        for reason,c in self.counts.items():
            remaining=sum(why==reason for _,_,why in self.pending.values())
            assert c['episodes']==remaining+sum(c[x] for x in ('returned_geometry','retired','expired','timeout'))
            print('RETURNS',reason,json.dumps(dict(c,censored=remaining)))
        for k,c in sorted(self.five.items()):print('ELEMENTS',k,json.dumps(c))


if __name__=='__main__':
    r=Returns()
    for rev in git('rev-list','--reverse','--max-count='+sys.argv[2],sys.argv[1]).decode().split():
        r.visit(json.loads(git('show',rev+':zenalgo_state.json')))
    r.report()
    with open('returns.json','w') as dest:json.dump(r.events,dest,allow_nan=False,indent=2)
