"""Audit aligned, overlapping Δ14 windows in one saved state. No outcome inference."""
from collections import Counter
import sys,json
from zenalgo_delta import split,Bar
from zenalgo_evidence import window
import zenalgo_config as C


def audit(history):
    totals=Counter()
    length=C.DELTA_LENGTH
    for i in range(length-1,len(history)):
        part=history[i-length+1:i+1]
        end=part[-1]['at']
        totals['windows']+=1
        if any(b['at']-a['at']!=60 for a,b in zip(part,part[1:])):
            totals['GAP']+=1;continue
        w=window(history,end,length)
        if w['reason']:
            totals[w['reason']]+=1;continue
        totals['exact']+=1
        totals['thin' if w['thin'] else 'dense']+=1
        proxy=0.
        for row in part:
            b=Bar(row['at']-60,*row['ohlcv'])
            buy,sell,_=split(b)
            proxy+=buy-sell
        totals['flat' if abs(proxy)<=1e-10*(w['buy']+w['sell']) else
               'opposite' if proxy*w['direction']<0 else 'same']+=1
    return dict(totals)


if __name__=='__main__':
    s=json.load(sys.stdin)
    for k,rows in s['measurements'].items():
        print(k,json.dumps(audit(rows),sort_keys=True))
