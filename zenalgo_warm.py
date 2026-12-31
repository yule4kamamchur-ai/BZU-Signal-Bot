"""Read-only prefetch of closed H1 data while the PAPER watcher is still running."""
from dataclasses import astuple
import json
import os
from pathlib import Path
import signal
import time

import zenalgo_config as C
from zenalgo_market import Market

LEAD=12
SIZE_LIMIT=4000000


def wanted():
    return {**dict.fromkeys(C.SYMBOLS,C.HISTORY),
            **dict.fromkeys(('BTC_USDT','ETH_USDT'),C.MACRO_LOOKBACK+1)}


def eligible(parent,now):
    due=parent+C.CYCLE_SECONDS
    return C.BAR_SECONDS==3600 and due-LEAD<=now<due and now//3600==due//3600


def prepare(root,parent,feed,clock=time.time):
    due=parent+C.CYCLE_SECONDS
    if not eligible(parent,feed.now) or not eligible(parent,clock()):return
    rows={}
    for k,count in wanted().items():
        if clock()>=due-1 or feed.limited:return
        bars=feed.bars(k,3600,count)
        if len(bars)!=count:return
        rows[k]=[astuple(b) for b in bars]
    end=clock()
    if not feed.now<=end<due or feed.limited:return
    packet=dict(parent=parent,start=feed.now,end=end,rows=rows)
    tmp=root/'.warm.tmp'
    tmp.write_text(json.dumps(packet,separators=(',',':'),allow_nan=False))
    tmp.replace(root/'.warm')


def restore(root,parent,feed):
    """One matching scheduled cycle, same UTC hour, no spot, M1 or ticker cache."""
    try:
        f=root/'.warm'
        if f.stat().st_size>SIZE_LIMIT:return
        p=json.loads(f.read_text())
        due=parent+C.CYCLE_SECONDS
        if not (p['parent']==parent and eligible(parent,p['start']) and
                p['start']<=p['end']<due<=feed.now<=due+10 and
                feed.now//3600==due//3600 and set(p['rows'])==set(wanted())):return
        rows={}
        for k,count in wanted().items():
            src=p['rows'][k]
            if len(src)!=count:return
            rows[k,count]=Market.validate_batch(src,3600,int(feed.now//3600)*3600,count)
        feed.closed_hours=rows
        feed.warm_seconds=round(p['end']-p['start'],3)
    except (ValueError,TypeError,KeyError,OSError,IndexError,OverflowError,RecursionError,AttributeError):
        return


def run(root):
    if os.environ.get('GITHUB_JOB')!='continue-paper':return
    st=json.loads((root/'zenalgo_state.json').read_text())
    if st.get('mode')!='PAPER' or st.get('ledger')!=C.LEDGER:return
    parent=st['updated'];due=parent+C.CYCLE_SECONDS
    if due<=time.time() or due//3600!=(due-LEAD)//3600:return
    time.sleep(max(0,due-LEAD-time.time()))
    cooldown=root/'.cooldown'
    if cooldown.exists() and float(cooldown.read_text())>time.time():return
    if not eligible(parent,time.time()) or time.time()>=due-4:return
    feed=Market(int(time.time()))
    def expire(*_):raise TimeoutError('warm window closed')
    signal.signal(signal.SIGALRM,expire)
    signal.setitimer(signal.ITIMER_REAL,max(.01,due-time.time()-.75))
    try:
        prepare(root,parent,feed)
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        if feed.limited:cooldown.write_text(str(time.time()+C.COOL_OFF))


if __name__=='__main__':run(Path('runtime'))
