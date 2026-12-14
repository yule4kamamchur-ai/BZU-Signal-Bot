"""Owner-authenticated GitHub issue commands for the main PAPER book only.
No MEXC private API, no browser credentials, no client-supplied execution price.
"""
from __future__ import annotations
import datetime as dt
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PREFIX = 'Atlas PAPER CLOSE '
TITLE = re.compile(r'Atlas PAPER CLOSE (UKOIL|XPT|SOL|LINK|LTC|APT|ORDI|SUI|NEAR|ATOM)_USDT ([0-9]{13})\Z')
BODY = re.compile(r'trade_id=([A-Za-z0-9_:./+-]{1,220})\Z')
TTL = 15 * 60 * 1000
TERMINAL = {'EXECUTED', 'ALREADY_CLOSED', 'STALE_POSITION', 'EXPIRED', 'NOT_OPEN', 'CANCELLED_PENDING'}


def parse_issue(issue, owner, owner_id):
    """Only a currently open, owner-authored command with an exact trade identity."""
    try:
        user = issue['user']
        if (not owner_id or user['id'] != int(owner_id) or user['login'].casefold() != owner.casefold()
                or issue.get('author_association') != 'OWNER' or issue.get('state') != 'open'
                or 'pull_request' in issue or 'edited_at' in issue and issue.get('edited_at')):
            return None
        title = TITLE.fullmatch(issue['title']); body = BODY.fullmatch((issue.get('body') or '').strip())
        if not title or not body: return None
        when = int(dt.datetime.fromisoformat(issue['created_at'].replace('Z', '+00:00')).timestamp() * 1000)
        opened = int(title[2]); number = int(issue['number'])
        if number <= 0 or opened > when or when <= 0: return None
        return dict(issue=number, symbol=title[1]+'_USDT', opened_ts=opened, trade_id=body[1], requested_ts=when, actor=user['login'])
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return None


def same_trade(a, req):
    if not (a and a.get('symbol') == req['symbol'] and a.get('opened_ts') == req['opened_ts']
            and (a.get('trade_id') or a.get('signal_id')) == req['trade_id']):
        return False
    if req.get('kind') == 'CANCEL_PENDING' and req.get('placed_ts') is not None:
        return a.get('placed_ts') == req.get('placed_ts')
    return True


def manual_result(active, item, now, req):
    """Call ONLY after normal chronological lifecycle returned no exit."""
    if not same_trade(active, req) or active.get('phase') != 'OPEN': return None
    if not 0 <= now-req['requested_ts'] <= TTL or item.get('quote_valid') is not True: return None
    try:
        bid, ask = float(item['bid']), float(item['ask']); ts = int(item['quote_ts']); side = int(active['side'])
        if side not in (-1, 1) or not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask): return None
        if not 0 <= now-ts <= 30_000 or ts < max(req['requested_ts'], active['opened_ts'], int(active.get('processed_until_ts', 0))): return None
    except (KeyError, TypeError, ValueError, OverflowError): return None
    price = bid if side == 1 else ask
    # Preserve the existing quality flag. A manual PAPER fill is a quote proxy,
    # not an exchange execution or a fabricated historical touch.
    quality = active.get('quality', 'MANUAL_QUOTE_PROXY')
    if quality == 'OBSERVED_M1': quality = 'MANUAL_QUOTE_PROXY'
    active['v1714_exit_evidence'] = dict(source='MANUAL_QUOTE', quote=price, quote_ts=ts, processed_at_ts=now,
                                          applied_stop=active.get('stop'), stop_effective_ts=active.get('stop_effective_ts'))
    active['processed_until_ts'] = max(int(active.get('processed_until_ts', 0)), ts)
    return dict(reason='MANUAL_CLOSE', exit=price, closed_ts=now, quality=quality,
                close_origin='MANUAL', manual_request_id=req['issue'], manual_requested_ts=req['requested_ts'], manual_actor=req['actor'])


def is_manual(row):
    return row.get('close_origin') == 'MANUAL' or row.get('reason') == 'MANUAL_CLOSE'


def prepare_requests(book, requests, now, active, history):
    """Durable terminal receipts; pending quotes are retried on a later scan."""
    prior = book.setdefault('v17165_manual_results', {})
    selected = {}; results = {}
    for req in sorted(requests, key=lambda x:(x['requested_ts'], x['issue'])):
        key = str(req['issue'])
        if key in prior:
            results[key] = prior[key]; continue
        r = {k:req[k] for k in ('issue','symbol','opened_ts','requested_ts')}
        r['status'] = 'PENDING_QUOTE'
        found = next((h for h in history if same_trade(h, req)), None)
        a = next((a for a in active if same_trade(a, req)), None)
        if found:
            r.update(status='EXECUTED' if found.get('manual_request_id')==req['issue'] else 'ALREADY_CLOSED', net_usd=found.get('net_usd'), reason=found.get('reason'))
        elif now-req['requested_ts'] > TTL: r['status'] = 'EXPIRED'
        elif not a: r['status'] = 'STALE_POSITION'
        elif req.get('kind') == 'CANCEL_PENDING' and a.get('phase') == 'PENDING_LIMIT':
            if req['requested_ts'] <= now: selected.setdefault(a['symbol'], req)
        elif a.get('phase') != 'OPEN': r['status'] = 'NOT_OPEN'
        elif req['requested_ts'] <= now: selected.setdefault(a['symbol'],req)
        results[key]=r
    return selected, results


def finalize_requests(book, requests, results, history, now, unfilled=()):
    prior=book.setdefault('v17165_manual_results',{})
    for req in requests:
        key=str(req['issue']); r=results.get(key)
        if not r or r['status'] in TERMINAL: continue
        h=next((h for h in history if same_trade(h, req)),None)
        if h:
            r.update(status='EXECUTED' if h.get('manual_request_id')==req['issue'] else 'ALREADY_CLOSED', net_usd=h.get('net_usd'), reason=h.get('reason'))
        elif req.get('kind') == 'CANCEL_PENDING':
            u=next((u for u in unfilled if u.get('manual_request_id')==req['issue'] or (u.get('symbol')==req['symbol'] and u.get('placed_ts')==req.get('placed_ts') and (u.get('signal_id') or u.get('trade_id'))==req['trade_id'])),None)
            if u:
                r.update(status='CANCELLED_PENDING', reason=u.get('reason'))
    for key,r in results.items():
        if r['status'] in TERMINAL: prior.setdefault(key,{**r,'processed_ts':now})
    # A stale issue can never be executed again even after receipt eviction.
    book['v17165_manual_results']=dict(sorted(prior.items(),key=lambda x:x[1].get('processed_ts',0))[-100:])
    return list(results.values())


def archive_manual(book, rows):
    a=book.setdefault('v17165_archived_manual', {'trades':0,'wins':0,'net_usd':0.})
    for h in rows:
        if is_manual(h):
            a['trades']+=1; a['wins']+=int(h['net_usd']>0); a['net_usd']+=h['net_usd']


def origin_stats(book, hist, trades, wins, net):
    a=book.get('v17165_archived_manual',{}); manual=[h for h in hist if is_manual(h)]
    n=a.get('trades',0)+len(manual); w=a.get('wins',0)+sum(h['net_usd']>0 for h in manual); p=a.get('net_usd',0)+sum(h['net_usd'] for h in manual)
    return {'MANUAL':dict(trades=n,wins=w,net_usd=round(p,2)), 'BOT':dict(trades=trades-n,wins=wins-w,net_usd=round(net-p,2))}


def control_config():
    repo=os.getenv('GITHUB_REPOSITORY',''); owner=os.getenv('GITHUB_REPOSITORY_OWNER','')
    return {'mode':'GITHUB_ISSUE_OWNER', 'repo':repo, 'expiry_min':TTL//60000} if (os.getenv('GITHUB_ACTIONS')=='true' and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo) and repo.split('/')[0].casefold()==owner.casefold() and os.getenv('GITHUB_REPOSITORY_OWNER_ID')) else {'mode':'UNAVAILABLE'}


def api(path, method='GET', data=None):
    token=os.environ['GH_TOKEN']; url='https://api.github.com/repos/'+os.environ['GITHUB_REPOSITORY']+path
    req=Request(url, data=json.dumps(data).encode() if data is not None else None, method=method,
                headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'Atlas-PAPER-control'})
    with urlopen(req, timeout=5) as res: return json.load(res)


def collect(path):
    requests=[]
    try:
        cfg=control_config()
        if cfg['mode']!='GITHUB_ISSUE_OWNER': raise RuntimeError('not GitHub Actions')
        owner=os.environ['GITHUB_REPOSITORY_OWNER']; owner_id=os.environ['GITHUB_REPOSITORY_OWNER_ID']
        # Query only owner's open issues. Bounded pages, no research downloads.
        for page in range(1,4):
            issues=api('/issues?'+urlencode(dict(state='open',creator=owner,per_page=100,page=page)))
            for issue in issues:
                parsed=parse_issue(issue,owner,owner_id)
                if parsed: requests.append(parsed)
            if len(issues)<100: break
    except Exception as e:
        # Fail closed for manual operations, but do not interrupt normal scans.
        print('::warning::Manual request lookup unavailable: '+type(e).__name__)
    Path(path).write_text(json.dumps(requests,allow_nan=False),encoding='utf-8')


def acknowledge(state_path, request_path):
    state=json.loads(Path(state_path).read_text()); requests=json.loads(Path(request_path).read_text())
    if state.get('main_status')!='OK':return
    allowed={r['issue'] for r in requests}
    for r in state.get('manual_control',{}).get('results',[]):
        if r.get('issue') not in allowed or r.get('status') not in TERMINAL:continue
        try:
            number=r['issue']; issue=api(f'/issues/{number}')
            if issue.get('state')!='open': continue
            if not parse_issue(issue,os.environ['GITHUB_REPOSITORY_OWNER'],os.environ['GITHUB_REPOSITORY_OWNER_ID']):continue
            # Only acknowledge after the state commit was successfully pushed.
            msg=f"Atlas PAPER: {r['status']} · {r['symbol']}"
            if r.get('net_usd') is not None: msg+=f" · {r['net_usd']:+.2f} USDT (model)"
            if r.get('reason'):msg+=' · '+str(r['reason'])
            api(f'/issues/{number}/comments','POST',{'body':msg})
            api(f'/issues/{number}','PATCH',{'state':'closed'})
        except Exception as e: print('::warning::Manual receipt acknowledgement failed: '+type(e).__name__)


def collect_workflow(memory_path, output_path, *, symbol='ALL', cancel_pending=True, actor='manual', run_id=0, now_ms=None):
    """Build manual close/cancel requests from the current V168_PROFIT_5_7 positions."""
    from mexc_storage_v17181 import load_memory
    import mexc_profit_v168 as p
    mem = load_memory(Path(memory_path)) if Path(memory_path).exists() else {}
    book = mem.get('parallel_v164', {}).get('books', {}).get(p.PROFILE, {})
    target = str(symbol or 'ALL').strip().upper()
    stamp = int(now_ms if now_ms is not None else time.time() * 1000)
    base_id = int(run_id or 0) * 100 if int(run_id or 0) > 0 else stamp * 100
    who = str(actor or '').strip() or 'human'
    requests = []
    for idx, a in enumerate(p.positions(book), 1):
        sym = a.get('symbol')
        if target != 'ALL' and sym != target:
            continue
        phase = a.get('phase')
        trade_id = a.get('trade_id') or a.get('signal_id')
        if not sym or not trade_id:
            continue
        if phase == 'OPEN' and a.get('opened_ts') is not None:
            requests.append({
                'issue': base_id + idx,
                'symbol': sym,
                'opened_ts': a['opened_ts'],
                'trade_id': trade_id,
                'requested_ts': stamp,
                'actor': who,
                'source': 'WORKFLOW_MANUAL_CLOSE',
                'kind': 'CLOSE_OPEN',
            })
        elif phase == 'PENDING_LIMIT' and cancel_pending:
            requests.append({
                'issue': base_id + idx,
                'symbol': sym,
                'opened_ts': None,
                'placed_ts': a.get('placed_ts'),
                'trade_id': trade_id,
                'requested_ts': stamp,
                'actor': who,
                'source': 'WORKFLOW_MANUAL_CLOSE',
                'kind': 'CANCEL_PENDING',
            })
    Path(output_path).write_text(json.dumps(requests, allow_nan=False), encoding='utf-8')
    return requests


if __name__=='__main__':
    if sys.argv[1]=='collect':collect(sys.argv[2])
    elif sys.argv[1]=='acknowledge':acknowledge(sys.argv[2],sys.argv[3])
    elif sys.argv[1]=='collect-workflow':
        import argparse
        ap=argparse.ArgumentParser()
        ap.add_argument('cmd')
        ap.add_argument('--memory',type=Path,default=Path('multi_scanner_memory.json'))
        ap.add_argument('--output',type=Path,required=True)
        ap.add_argument('--symbol',default='ALL')
        ap.add_argument('--cancel-pending',default='true')
        ap.add_argument('--actor',default=os.getenv('GITHUB_ACTOR','human'))
        ap.add_argument('--run-id',type=int,default=int(os.getenv('GITHUB_RUN_ID') or 0))
        ns=ap.parse_args()
        reqs=collect_workflow(ns.memory,ns.output,symbol=ns.symbol,cancel_pending=str(ns.cancel_pending).lower() in ('true','1','yes'),actor=ns.actor,run_id=ns.run_id)
        print(f"[MANUAL-CLOSE] prepared={len(reqs)} symbol={ns.symbol} actor={ns.actor}")
