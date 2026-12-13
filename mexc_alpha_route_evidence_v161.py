"""Research-only opportunity evidence, time-gated by resolved outcome.
Fixed-bracket labels are NOT realised PAPER trades or calibrated probabilities.
"""
from __future__ import annotations
import argparse,bisect,gzip,json,math,hashlib
from pathlib import Path
from collections import defaultdict
from mexc_alpha_cache_v161 import data_for,M,DAY,verify_manifest
from mexc_alpha_audit_v160 import label
from mexc_evidence import SHADOW_FAMILIES

HALF_LIFE=5*DAY

def make_labels(data,cache):
    cfg=verify_manifest(data,cache);start,end=cfg['start'],cfg['end'];labels=[]
    for f in sorted(cache.glob('*USDT.jsonl.gz')):
        sym=f.name.split('.')[0];bars,idx=data_for(data,sym,start,end);raw=bars[60];indices=idx[60];seen=set()
        with gzip.open(f,'rt') as src:
            for line in src:
                base=json.loads(line);t=base['quote_ts'];ix=bisect.bisect_left(indices,t)
                candidates=[c for c in base.get('_alpha_candidates',[]) if c['status']=='READY' and c['valid'] and not c.get('research_variant') and c['family'] not in SHADOW_FAMILIES]
                for c in sorted(candidates,key=lambda c:c['rank_score'],reverse=True):
                    key=(c['signal_event_key'],c['family'],c['trigger_tf'],c['order_type'])
                    if key in seen:continue
                    seen.add(key)
                    x={**c,'decision_ts':t};result=label(x,raw,ix,end)
                    if result['quality']!='OBSERVED_M1' or result['net_r'] is None or not isinstance(result['closed_ts'],int) or result['closed_ts']<=t:continue
                    labels.append({**{k:c[k] for k in ('family','side','trigger_tf','order_type','regime','signal_event_key')},'symbol':sym,'decision_ts':t,'closed_ts':result['closed_ts'],'net_r':result['net_r'],'filled':result['filled']})
    return sorted(labels,key=lambda x:(x['closed_ts'],x['decision_ts'],x['symbol'],x['signal_event_key'],x['family'],x['trigger_tf'],x['order_type']))

class RouteEvidence:
    def __init__(self,labels):
        self.labels=labels;self.i=0;self.stats={};self.now=None
    @staticmethod
    def keys(c,symbol):
        f,s,tf,r,g=(c[k] for k in ('family','side','trigger_tf','order_type','regime'))
        return [('family',f,s),('route',f,s,tf,r),('asset',symbol,f,s,tf,r),('regime',f,s,tf,r,g),('local',symbol,f,s,tf,r,g)]
    def _decayed(self,key,t):
        prev=self.stats.get(key)
        if not prev:return 0.,0.
        w,v,last=prev;factor=2**(-(t-last)/HALF_LIFE);return w*factor,v*factor
    def advance(self,t):
        if self.now is not None and t<self.now:raise ValueError('Time reversal')
        self.now=t
        while self.i<len(self.labels) and self.labels[self.i]['closed_ts']<t:
            r=self.labels[self.i];self.i+=1;ct=r['closed_ts'];v=max(-3.,min(4.,r['net_r']))
            # Each route contributes one event; opportunity without fill contributes 0R.
            # Discount unknown funding and execution proxies; no future/ambiguous labels.
            for key in self.keys(r,r['symbol']):
                w,z=self._decayed(key,ct);self.stats[key]=(w+.5,z+.5*v,ct)
    def estimate(self,c,symbol,t):
        if t!=self.now:raise ValueError('Call advance at the decision time')
        vals=[self._decayed(k,t) for k in self.keys(c,symbol)];priors=(12.,10.,6.,8.,6.);weights=(.15,.30,.15,.25,.15)
        expected=sum(w*v/(n+p) for (n,v),p,w in zip(vals,priors,weights))
        return {'expected_r':expected,'effective_route_n':vals[1][0],'effective_context_n':vals[3][0],'labels_available':self.i,'status':'STATIC_OPPORTUNITY_PROXY_UNVALIDATED'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);a=p.parse_args();r=make_labels(a.data,a.cache);(a.cache/'route_labels.json').write_text(json.dumps(r,separators=(',',':')));(a.cache/'route_manifest.json').write_text(json.dumps({'cache_manifest_sha256':hashlib.sha256((a.cache/'manifest.json').read_bytes()).hexdigest(),'labels_sha256':hashlib.sha256((a.cache/'route_labels.json').read_bytes()).hexdigest(),'labels':len(r)},indent=2));print('Resolved opportunity labels',len(r),flush=True)
if __name__=='__main__':main()
