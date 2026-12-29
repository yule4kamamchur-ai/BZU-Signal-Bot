"""Replay both directions from persisted inputs. No reranking or hypothetical fills."""
import json,sys,subprocess
from collections import Counter
from pathlib import Path
from zenalgo_checks import accumulate,LABELS
from zenalgo_systems import routes
from zenalgo_suite import SYSTEMS,extra_routes
from zenalgo_config import LEDGER

def git(*args):
    return subprocess.check_output(['git',*args])

def audit(ref,n=200):
    history=git("rev-list","--max-count="+str(n),ref).decode().split()
    result=dict(ref=ref,commits=len(history),unique_bars=0,excluded=Counter(),
                matched=0,mismatches=0,sides={'1':{},'-1':{}},labels=LABELS)
    seen=set()
    for sha in reversed(history):
        state=json.loads(git('show',sha+':zenalgo_state.json'))
        if state.get('ledger')!=LEDGER or state.get('mode')!='PAPER':
            result['excluded']['other_ledger_commits']+=1;continue
        for k,d in state['rows'].items():
            sides=d.get('engine',{}).get('sides',{})
            if 'suite' not in d or not all(i in sides for i in ('1','-1')) or not d.get('trigger_bar'):
                result['excluded']['missing_inputs']+=1;continue
            key=(k,d['trigger_bar'])
            if key in seen:
                result['excluded']['duplicate_bar']+=1;continue
            seen.add(key)
            result.setdefault('start',state['updated']);result['end']=state['updated']
            result['unique_bars']+=1
            for sign in ('1','-1'):
                a=sides[sign];x=a['evidence'];trace={}
                choices=routes(x,trace)+extra_routes(x,d['suite'],int(sign),a['regime'],trace)
                assert set(trace)==set(SYSTEMS)
                if [list(c) for c in choices]!=a['choices']:
                    result['mismatches']+=1
                else:result['matched']+=1
                accumulate(result['sides'][sign],trace)
    return result
if __name__=='__main__':
    result=audit(sys.argv[1])
    Path('docs/modernization/DETECTORS.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print({k:v for k,v in result.items() if k not in ('sides','labels')})
    for sign,s in result['sides'].items():
        print(sign,{k:v['passed'] for k,v in s.items()})
        for n in ('Market Regime','Momentum Scalp'):print(n,s[n])
