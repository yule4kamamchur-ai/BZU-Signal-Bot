"""Synchronous continuation of the scan owner. No daemon or watcher entrypoint.

A scan commit is a one-use ticket. Claim it by a direct child of exactly
that commit (same tree, distinct nonce). A fresh runner can recover the
acknowledged tree, but can never reopen that window. The next full scan
fences the old owner by advancing the same ref. No exchange I/O here.
"""
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import secrets
import subprocess
import time

import zenalgo_config as C
from zenalgo_adapter import export, journal
from zenalgo_fast_owner import (Lease, lease_valid, manage_account, process_batch,
                               read_books, regular_runtime, state_digest)
from zenalgo_market import Market
from zenalgo_owner_management import enabled
from zenalgo_owner_publish import FILES, REF, PublicationHold, _atomic, _sha

MAIN='refs/heads/main'
SCAN='ZenAlgo PAPER cycle [skip ci]'


def clock():
    return time.time_ns()//1_000_000


def require(ok, reason):
    if not ok:
        raise PublicationHold(reason)


class Origin:
    def __init__(self, revision):
        self.revision=_sha(revision)

    def git(self,*args,data=None):
        try:
            return subprocess.run(['git','-c','core.hooksPath=/dev/null',*args],
                input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                timeout=12,check=True,env=dict(os.environ,GIT_TERMINAL_PROMPT='0')).stdout
        except (OSError,subprocess.SubprocessError) as exc:
            raise PublicationHold('GIT_UNCONFIRMED') from exc

    def head(self):
        remote={ref:_sha(sha) for sha,ref in (line.split() for line in
                self.git('ls-remote','--refs','origin',REF,MAIN).decode().splitlines())}
        require(remote.get(MAIN)==self.revision,'REVISION_CHANGED')
        return _sha(remote.get(REF))

    def prepare(self,parent,payloads,subject):
        _sha(parent)
        require(set(payloads)==set(FILES),'INCOMPLETE_TREE')
        rows=[]
        for name in FILES:
            blob=_sha(self.git('hash-object','-w','--stdin',data=payloads[name]).decode().strip())
            rows.append(f'100644 blob {blob}\t{name}\n')
        tree=_sha(self.git('mktree',data=''.join(rows).encode()).decode().strip())
        child=_sha(self.git('commit-tree',tree,'-p',parent,'-m',subject).decode().strip())
        require(self.git('show','-s','--format=%T %P',child).decode().split()==[tree,parent],
                'NOT_DIRECT_CHILD')
        return child

    def push(self,parent,child):
        self.git('push','--no-follow-tags',f'--force-with-lease={REF}:{parent}',
                 'origin',f'{child}:{REF}')

    def publish(self,parent,child,deadline):
        require(self.git('show','-s','--format=%P',_sha(child)).decode().strip()==_sha(parent),
                'NOT_DIRECT_CHILD')
        for _ in range(2):
            head=self.head()
            if head==child:return child
            require(head==parent,'FENCED')
            require(clock()<deadline,'LEASE_EXPIRED')
            try:self.push(parent,child)
            except PublicationHold:pass  # resolve uncertain ACK only by exact child
        require(self.head()==child,'ACK_UNKNOWN')
        return child

    def claim(self,parent,payloads,deadline):
        require(self.git('show','-s','--format=%s',_sha(parent)).decode().strip()==SCAN,
                'ALREADY_CLAIMED')
        require(sorted(self.git('ls-tree','--name-only',parent).decode().splitlines())==sorted(FILES)
                and all(self.git('show',parent+':'+k)==payloads[k] for k in FILES),'SCAN_MISMATCH')
        child=self.prepare(parent,payloads,'MOON claim '+secrets.token_hex(16)+' [skip ci]')
        return self.publish(parent,child,deadline)


def decide(state,lease,feed,raw,evidence,seen,held,now,clock_ms=clock):
    authority=dict(parent=lease.parent,revision=lease.revision)
    managed,account,review=manage_account(state,lease,raw,evidence,now,held,**authority)
    if review['status'] in ('FUNDING_BOUNDARY','LEASE_OR_HANDOFF','MANAGEMENT_OFF'):
        return None,review
    basis=state if managed is None else managed
    current=Lease(lease.parent,lease.revision,state_digest(basis),lease.updated,lease.acquired_ms)
    candidate,info=process_batch(basis,feed,current,account,raw,clock_ms,seen,**authority)
    if candidate is None and managed is not None and current.state_digest!=lease.state_digest:
        candidate=managed
    return candidate,dict(info,management=review)


def encode(state):
    journal(state,owner_tick=True)
    display,events=export(state)
    return {name:(json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode()
            for name,obj in zip(FILES,(state,display,events))}


def continue_scan(root,feed,source):
    """Call only synchronously after ordinary publication and before next scan.
    source returns genuine ReplayEvidence per symbol, omitting unknowns.
    Any exception terminates this runner. Recover from remote on a fresh job.
    """
    if not enabled() or os.getenv('MOON_HOSTED_OWNER')!='1':return {'status':'OFF'}
    require(os.getenv('GITHUB_JOB')=='continue-paper' and os.getenv('GITHUB_REF')==MAIN
            and os.getenv('GITHUB_REPOSITORY')=='yule4kamamchur-ai/BZU-Signal-Bot'
            and type(feed) is Market and not feed.limited and callable(source),'OWNER_CONTEXT')
    root=Path(root)
    require(regular_runtime(root),'RUNTIME')
    repo=Origin(os.environ['GITHUB_SHA'])
    require(repo.git('rev-parse','HEAD').decode().strip()==repo.revision and
            repo.git('remote','get-url','--push','origin').decode().strip().removesuffix('.git')==
            'https://github.com/'+os.environ['GITHUB_REPOSITORY'],'ORIGIN')
    with (root/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        data={k:(root/k).read_bytes() for k in FILES}
        s=json.loads(data[FILES[0]])
        parent=_sha((root/'parent').read_text().strip())
        start=clock()
        lease=Lease(parent,repo.revision,state_digest(s),feed.now,start)
        require(lease_valid(s,lease,start,parent,repo.revision) and
                s.get('fast_owner_scan',{}).get('parent')==feed.now,'STALE_SCAN')
        stop=min(feed.now+C.CYCLE_SECONDS,(feed.now//3600+1)*3600)*1000
        parent=repo.claim(parent,data,stop)
        _atomic(root/'parent',parent+'\n')
        acquired=clock()
        held={};seen={};checks=[];acks=[]
        while clock()<stop:
            if checks:time.sleep(max(0,(checks[-1]+2000-clock())/1000))
            raw=read_books(root)
            now=clock()
            if now>=stop:break
            require(now>=(checks[-1]+2000 if checks else acquired),'CLOCK_ROLLBACK')
            checks.append(now)
            lease=Lease(parent,repo.revision,state_digest(s),feed.now,acquired)
            evidence=source(deepcopy(s),now,deepcopy(raw))
            candidate,info=decide(s,lease,feed,raw,evidence,seen,held,now,clock)
            if candidate is not None:
                data=encode(candidate)
                child=repo.prepare(parent,data,'MOON owner transition [skip ci]')
                sent=clock()
                parent=repo.publish(parent,child,stop)
                acks.append(dict(child=parent,elapsed_ms=clock()-sent))
                for k in FILES:_atomic(root/k,data[k].decode())
                _atomic(root/'parent',parent+'\n')
                s=json.loads(data[FILES[0]])
                acquired=clock()
            if info['status'] in ('FUNDING_BOUNDARY','SCAN_INVALIDATED','LEASE_OR_HANDOFF'):break
        return dict(status='HANDOFF',checks=checks,acknowledgements=acks,parent=parent)
