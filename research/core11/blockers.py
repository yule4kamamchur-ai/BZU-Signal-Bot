"""Freeze rejection data before looking forward. No assumed fills, PnL or order priority."""
from collections import Counter,defaultdict
import json
from research.core11.audit import END,REV,git,read,distribution


def run():
    counts=Counter();causes=Counter();seen=set();follow=defaultdict(dict)
    sizes=Counter();quotes=defaultdict(dict);repeats=Counter();bad=Counter()
    for h in reversed(git('rev-list','-240',END).decode().splitlines()):
        s=read(h)
        assert s['revision_sha']==REV
        now=s['updated']
        for k,d in s['rows'].items():
            q=d['quote'];t=d['data_quality']['decision_timestamp']
            if q['asof']<=q['received']<=t and 0<q['bid']<=q['ask'] and t-q['asof']<=2:
                quotes[k][now]=(q['bid'],q['ask'],q['asof'],t)
        for x in s['execution_audit']['recent']:
            if x['at']!=now:continue
            k=x['symbol'];side=x['side'];r=x.get('reason') or x.get('stage')
            key=k,side,x['trigger'],x['system'],x['family']
            if key in seen:continue
            seen.add(key)
            counts[r]+=1
            if r=='NO_STRUCTURE':causes[str(x.get('cause'))]+=1
            if r=='SIZE':sizes[str((x.get('size_receipt') or {}).get('cause','UNKNOWN'))]+=1
            if x.get('setup_id'):repeats[x['setup_id']]+=1
            # Same direction and symbol at this cut count once per reason.
            follow[r].setdefault((k,side,now),x['trigger'])
    out={}
    for reason,group in follow.items():
        moves=[]
        for k,side,at in group:
            entry=quotes[k].get(at);later=quotes[k].get(at+960)
            if not entry or not later or later[2]<=entry[3]:
                bad[reason]+=1;continue
            a=entry[1] if side==1 else entry[0]
            b=later[0] if side==1 else later[1]
            moves.append(10000*side*(b/a-1))
        out[reason]=dict(groups=len(group),unavailable=bad[reason],quote_move_bps=distribution(moves))
    return dict(end=END,reason_counts=counts,geometry=causes,size=sizes,
                repeated_setup_ids=sum(1 for n in repeats.values() if n>1),
                screen=out,scope='16-minute bid/ask change only, age <=2s both ends. No fill, fee, funding, depth, SL/TP or economic inference.')

if __name__=='__main__':print(json.dumps(run(),indent=1))
