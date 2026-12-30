"""Recheck only existing candidates against the strict measured perpetual leg."""
import sys,json
from collections import Counter
from research.detectors import git
from zenalgo_core import flow_review,pressure_block
from zenalgo_config import LEDGER,DELTA_LENGTH


def replay(tip,count):
    seen=set()
    c=Counter()
    for rev in git('rev-list','--reverse','--max-count='+str(count),tip).decode().split():
        st=json.loads(git('show',rev+':zenalgo_state.json'))
        if st.get('mode')!='PAPER' or st.get('ledger')!=LEDGER:continue
        for k,d in st['rows'].items():
            if d.get('core',{}).get('basis')!='DEALS_14_OI':continue
            end=d['trigger_bar']+60
            if (k,end) in seen:continue
            seen.add((k,end))
            history={x['at']:x for x in st['measurements'][k]}
            chain=[history.get(end-i*60) for i in range(DELTA_LENGTH)]
            if any(not x or not x.get('valid') or x.get('disputed') or not x.get('ohlcv') for x in chain):
                c['incomplete']+=1;continue
            metrics=d['suite']['modules']['Delta']['metrics']['research_v2']
            metrics['volume14']=sum(x['ohlcv'][4] for x in chain)
            core=flow_review(d)
            if not core['measured'] or core['scores']!=d['core']['scores']:
                c['unverified']+=1;continue
            c['measured']+=1
            for p in d['suite']['candidates']:
                s=p['side']
                c['plans']+=1
                conflict=pressure_block(core,p['system'],s)
                if not conflict:continue
                c[conflict]+=1
                if core['passed'][str(s)] and not p.get('reject') and p.get('risk_usdt'):
                    c['economic_and_score']+=1
                pos=st['positions'].get(k,{})
                if pos.get('entry_cycle')==st['updated'] and pos['side']==s and all(
                    pos['signal'][i]==p[i] for i in ('system','family','zone')):c['filled']+=1
    print('MEASURED',dict(c))


if __name__=='__main__':replay(sys.argv[1],int(sys.argv[2]))
