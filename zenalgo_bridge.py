"""Provisional PAPER checks during analysis. No trades or ledger access for writes."""
import json
import sys
import time
from copy import deepcopy
from pathlib import Path
import zenalgo_config as C
from zenalgo_vwap import daily_trail
from zenalgo_fast import apply, quote


def capture(state, lines, clock):
    if state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER:return
    boundary=(state['updated']+C.CYCLE_SECONDS)*1000
    last={};terminal=set()
    book=deepcopy(state['positions'])
    for line in lines:
        try:
            k,tick=json.loads(line)
            at=clock()
            if k not in book or not quote(tick,at):continue
            t=tick[0]
            if not boundary-1000<=t<=at<boundary+45000 or t<=last.get(k,0):continue
            p=book[k]
            if p['checked']!=state['updated'] or p['opened']*1000>=t:continue
            d=state['rows'][k]
            trail=daily_trail(d,p['side'])
            # A provisional exit can precede the new snapshot's quote cutoff.
            # Keep subsequent raw books for independent replay on the surviving
            # position, but never apply a second exit to this provisional copy.
            event=None if k in terminal else apply(p,d['quote'],tick,trail)
            last[k]=t
            yield dict(k=k,opened=p['opened'],side=p['side'],tick=tick,at=at,
                       event=event)
            if event and event['terminal']:terminal.add(k)
        except (KeyError,TypeError,ValueError,IndexError):continue


def accepted(state, data, now):
    """Keep only causal observations of a position that survived the scan."""
    if state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER:return []
    parent=state.get('watch',{}).get('parent')
    updated=state['updated']
    if not parent or data.get('parent')!=parent or not 0<updated-parent<=C.CYCLE_SECONDS+10:return []
    items=data['items']
    if not isinstance(items,list) or len(items)>C.WATCH_MAX_QUOTES:return []
    result=[];last={}
    for row in items:
        k=row['k'];p=state['positions'].get(k)
        if not p or (p['opened'],p['side'])!=(row['opened'],row['side']) or p['checked']!=updated:continue
        tick=row['tick'];at=row['at'];t=tick[0]
        if not quote(tick,at) or at>now or at>(parent+C.CYCLE_SECONDS+45)*1000:continue
        if t<=max(updated*1000,state['rows'][k]['quote']['asof']*1000,p['opened']*1000):continue
        if t//3600000!=updated//3600 or t<=last.get(k,0):continue
        last[k]=t
        result.append((json.dumps([k,tick]),at))
    return result


def read_window(state,root,now):
    try:
        path=Path(str(root)+'.'+str(state['watch']['parent']))
        if path.stat().st_size>1000000:return []
        return accepted(state,json.loads(path.read_text()),now)
    except (OSError,KeyError,TypeError,ValueError,AttributeError,IndexError,OverflowError):
        return []


if __name__=='__main__':
    with open(sys.argv[1]) as source:state=json.load(source)
    for row in capture(state,sys.stdin,lambda:time.time_ns()//1000000):
        print(json.dumps(row,allow_nan=False),flush=True)
