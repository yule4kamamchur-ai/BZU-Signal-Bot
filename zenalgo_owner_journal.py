"""CORE11.1 durable single-authority/outbox rehearsal (OFF, local fixtures only).

A durable host owns the ledger in SQLite; Git is an ordered *projection*.
All computation remains with the native scan/fast owner. This deliberately
has no hosted caller, website, daemon, exchange I/O or real order path.
"""
from contextlib import contextmanager, closing
from copy import deepcopy
from dataclasses import asdict, dataclass
import fcntl
from hashlib import sha1
import json
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat

import zenalgo_config as C
from zenalgo_credit import KEY as CREDIT
from zenalgo_fast_owner import Lease, position_limits, state_digest
from zenalgo_owner_publish import (FILES, FIXTURE_MARKER, REF, LocalGitTransport,
                                   PublicationHold, _digest, _sha)
from zenalgo_owner_server import clock, decide, encode
from zenalgo_adapter import export, journal

FLAG = 'MOON_DURABLE_OWNER_JOURNAL_ENABLED'
EVENT = re.compile(r'[A-Za-z0-9._:/-]{1,256}\Z')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS authority (
  id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL,
  fence INTEGER NOT NULL, token TEXT, last_scan INTEGER NOT NULL,
  revision TEXT NOT NULL, deadline INTEGER NOT NULL,
  acquired INTEGER NOT NULL, clock_floor INTEGER NOT NULL,
  ordinary_done INTEGER NOT NULL, projection_generation INTEGER NOT NULL,
  projection_parent TEXT NOT NULL, identity TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
  generation INTEGER PRIMARY KEY, event_id TEXT UNIQUE NOT NULL,
  request_digest TEXT NOT NULL, expected_generation INTEGER NOT NULL,
  fence INTEGER NOT NULL, committed_ms INTEGER NOT NULL,
  digest TEXT NOT NULL, anchor TEXT NOT NULL,
  canonical BLOB NOT NULL, dashboard BLOB NOT NULL, events BLOB NOT NULL,
  projection_parent TEXT, projection_child TEXT, acknowledged INTEGER NOT NULL DEFAULT 0
);
'''


class JournalHold(PublicationHold):
    """Fail closed; never bypass an unverified authority or new generation."""


def require(ok, reason):
    if not ok:
        raise JournalHold(reason)


def enabled():
    return os.getenv(FLAG) == '1'


def request_hash(obj):
    from hashlib import sha256
    return sha256(json.dumps(obj,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()


@dataclass(frozen=True)
class Ticket:
    fence: int
    token: str
    revision: str
    scan_ms: int
    expires_ms: int


def _payloads(row):
    result = {name:bytes(row[col]) for name,col in zip(FILES,('canonical','dashboard','events'))}
    require(_digest(result)==row['digest'],'CORRUPT_SNAPSHOT')
    return result


def _native_state(payloads):
    require(set(payloads)==set(FILES),'INCOMPLETE_TREE')
    try:
        state, display, events = (json.loads(payloads[k]) for k in FILES)
        require(state['mode']=='PAPER' and state['ledger']==C.LEDGER and
                state['schema']=='zenalgo-paper-1' and state['start']==C.START and
                type(state['updated']) is int and state['updated']>0 and
                display['updated_ts']==events['updated_ts']==state['updated']*1000 and
                display['revision']==events['revision'] and
                display['last_attempt_ts']==events['last_attempt_ts'] and
                display['revision']==display['last_attempt_ts'] and
                isinstance(state['positions'],dict) and isinstance(state['closed'],list),
                'NATIVE_SNAPSHOT')
        _sha(state['revision_sha'])
        return state
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
        raise JournalHold('NATIVE_SNAPSHOT') from exc


# Existing trades must not silently disappear or change economic identity.
IDENTITY_FIELDS=('symbol','opened','entry_cycle','entry','initial_sl','tp','qty','contracts',
                 'leverage','risk','margin','entry_fee','fee_rate','signal','side')


def _near(a,b):
    if type(a) in (float,int) and type(b) in (float,int):
        return math.isfinite(a) and math.isfinite(b) and math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-8)
    return type(a) is type(b) and a==b


def _identity(p):
    require(isinstance(p,dict) and isinstance(p.get('symbol'),str) and
            type(p.get('opened')) is int and p['opened']>0,'TRADE_IDENTITY')
    return p['symbol'],p['opened']


def _funding_consistent(p,old=None):
    f=p['funding_events']
    require(isinstance(f,list) and (old is None or f[:len(old['funding_events'])]==old['funding_events']),
            'FUNDING_HISTORY_MUTATION')
    times=[r['at'] for r in f]
    require(times==sorted(set(times)) and all(
            type(r['at']) in (int,float) and math.isfinite(r['at']) and r['at']>=p['opened'] and
            (not 'closed' in p or r['at']<=p['closed']) and
            type(r['cost']) in (int,float) and math.isfinite(r['cost']) and
            type(r['rate']) in (int,float) and math.isfinite(r['rate'])
            for r in f) and _near(sum(r['cost'] for r in f),p['funding']),'FUNDING_ACCOUNTING')


def _validate_continuity(old,new,*,fast):
    try:
        from zenalgo import stats
        prev=old['positions'];held=new['positions'];closes=new['closed'][len(old['closed']):]
        all_ids=[_identity(p) for p in new['closed']]
        require(len(all_ids)==len(set(all_ids)),'DUPLICATE_CLOSE')
        terminal={_identity(p):p for p in closes}
        require(len(terminal)==len(closes),'DUPLICATE_CLOSE')
        used_terminal=set()
        for symbol,p0 in prev.items():
            ident=_identity(p0)
            require(ident[0]==symbol,'TRADE_IDENTITY')
            if symbol in held:
                p=held[symbol]
                require(_identity(p)==ident and ident not in terminal,'HELD_IDENTITY_OR_DUPLICATE')
                require(p['side']*(p['sl']-p0['sl'])>=-1e-10,'PROTECTION_WIDENED')
            else:
                p=terminal.get(ident)
                require(p is not None,'MISSING_HELD_CLOSE')
                used_terminal.add(ident)
                require(type(p['closed']) in (int,float) and math.isfinite(p['closed']) and
                        p['opened']<=p['closed']<(new['updated']+C.CYCLE_SECONDS if fast else new['updated']+1) and
                        p.get('reason') in ('STOP','TAKE_PROFIT','BE_STOP','PROFIT_LOCK_STOP','MANUAL') and
                        p['exit']>0 and p['exit_fee']>=0 and
                        _near(p['net'],p['side']*(p['exit']-p['entry'])*p['qty']-
                              p['entry_fee']-p['exit_fee']-p['funding']),'CLOSE_ECONOMICS')
            require(all(p.get(k)==p0.get(k) for k in IDENTITY_FIELDS),'HELD_FINANCIAL_IDENTITY')
            _funding_consistent(p,p0)
        require(set(terminal)==used_terminal,'UNATTRIBUTED_CLOSE')
        for k,p in held.items():
            ident=_identity(p)
            require(ident[0]==k and ident not in set(all_ids),'TRADE_IDENTITY')
            if k not in prev:
                require(k not in {sym for sym,_ in terminal} and
                        new['updated']<=p['opened']<new['updated']+C.CYCLE_SECONDS and
                        p['entry_cycle']==new['updated'] and 'closed' not in p and
                        _near(p['entry_fee'],p['fee_rate']*p['entry']*p['qty']),
                        'NEW_POSITION_IDENTITY')
                _funding_consistent(p)
        require(position_limits(new),'NATIVE_POSITION_LIMITS')
        require(type(new['peak']) in (float,int) and type(new['mdd']) in (float,int) and
                math.isfinite(new['peak']) and math.isfinite(new['mdd']) and
                new['peak']>=old['peak'] and new['mdd']>=old['mdd'],'PEAK_MDD_CONTINUITY')
        recomputed=deepcopy(new)
        metrics=stats(recomputed);reported=new['stats']
        partial=(fast and isinstance(new.get('fast_owner_management'),dict) and
                 new['fast_owner_management'].get('complete') is False and
                 new['fast_owner_management'].get('equity_mark_quality')=='PARTIAL')
        if partial:
            require(not set(held)-set(prev) and new['peak']==old['peak'] and new['mdd']==old['mdd'],
                    'PARTIAL_ACCOUNT_MUTATION')
            metrics.update(equity=None,pnl=None,free=None,mdd=old['mdd'])
        else:
            require(_near(recomputed['peak'],new['peak']) and _near(recomputed['mdd'],new['mdd']),
                    'PEAK_MDD_RECONCILIATION')
        metrics['risk']=sum(p['risk'] for p in held.values())
        metrics['margin']=sum(p['margin'] for p in held.values())
        require(all(k in reported and _near(reported[k],v) for k,v in metrics.items()),
                'ACCOUNT_RECONCILIATION')
    except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError) as exc:
        raise JournalHold('LEDGER_CONTINUITY') from exc


def _anchor(identity,generation,digest):
    # Native Lease.parent is a 40-hex identity binding. In this rehearsal it
    # is a local authority ID, NOT an actual Git SHA or a publication receipt.
    return sha1(f'MOON_LOCAL_JOURNAL_V1:{identity}:{generation}:{digest}'.encode()).hexdigest()


class OwnerJournal:
    """A private *local* authority, not a second hosted ledger writer.

    Sharing a directory on transient runner disk is NOT cross-runner durability.
    The required deployment boundary is a persistent single-host authority,
    server clock and fencing transactions; the fixture constructor will reject
    production roots even if the feature flag is set.
    """
    def __init__(self,root,*,allow_local_fixture=False,clock_ms=clock):
        require(enabled(),'OFF')
        require(allow_local_fixture is True,'LOCAL_FIXTURE_REQUIRED')
        root=Path(root)
        require(not root.is_symlink() and root.is_dir(),'LOCAL_FIXTURE_REQUIRED')
        self.root=root.resolve(strict=True)
        marker=self.root/'.moon-owner-fixture'
        require(stat.S_IMODE(self.root.stat().st_mode)&0o077==0 and
                not marker.is_symlink() and marker.is_file() and
                marker.read_text()==FIXTURE_MARKER,'LOCAL_FIXTURE_REQUIRED')
        require(callable(clock_ms),'CLOCK_REQUIRED')
        self.clock_ms=clock_ms
        self.path=self.root/'owner.sqlite3'
        self.publisher_lock=self.root/'.owner_projection.lock'
        with closing(self._connect()) as db:
            db.executescript(SCHEMA)

    def _connect(self):
        require(enabled(),'OFF')
        for path in (self.path,self.publisher_lock,*(Path(str(self.path)+x) for x in ('-wal','-shm','-journal'))):
            require(not path.is_symlink() and (not path.exists() or
                    (path.is_file() and path.stat().st_nlink==1)),'NONREGULAR_JOURNAL')
        db=sqlite3.connect(self.path,timeout=5,isolation_level=None)
        db.row_factory=sqlite3.Row
        try:
            require(db.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal','JOURNAL_MODE')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('PRAGMA foreign_keys=ON')
            return db
        except BaseException:
            db.close()
            raise

    @contextmanager
    def _tx(self):
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.execute('COMMIT')
            except BaseException:
                if db.in_transaction:db.execute('ROLLBACK')
                raise

    @staticmethod
    def _meta(db):
        result=db.execute('SELECT * FROM authority WHERE id=1').fetchone()
        require(result is not None,'UNSEEDED')
        return result

    @staticmethod
    def _snapshot(db,generation):
        s=db.execute('SELECT * FROM snapshots WHERE generation=?',(generation,)).fetchone()
        require(s is not None,'MISSING_GENERATION')
        return s

    def _now(self,m=None):
        now=self.clock_ms()
        require(type(now) is int and now>0 and (m is None or now>=m['clock_floor']),'CLOCK_ROLLBACK')
        return now

    def _transport(self,t):
        require(type(t) is LocalGitTransport and t.fixture_root==self.root,'LOCAL_PROJECTION_ONLY')

    def seed(self,transport,parent):
        """One-time copy from a verified exact immutable local Git anchor."""
        self._transport(transport)
        parent=_sha(parent)
        require(transport.head()==parent,'SEED_PARENT_MOVED')
        names=transport._git(['ls-tree','--name-only',parent]).decode().splitlines()
        require(sorted(names)==sorted(FILES),'INCOMPLETE_TREE')
        payloads={k:transport._git(['show',parent+':'+k]) for k in FILES}
        state=_native_state(payloads)
        with self._tx() as db:
            require(db.execute('SELECT 1 FROM authority').fetchone() is None,'ALREADY_SEEDED')
            require(transport.head()==parent,'SEED_PARENT_MOVED')
            now=self._now()
            require(now>=state['updated']*1000,'FUTURE_SEED')
            digest=_digest(payloads);identity=secrets.token_hex(16)
            anchor=_anchor(identity,0,digest)
            db.execute('INSERT INTO authority VALUES(1,0,0,NULL,-1,?,0,?,?,1,0,?,?)',
                       (state['revision_sha'],now,now,parent,identity))
            db.execute('''INSERT INTO snapshots VALUES(0,'seed',?,0,0,?,?,?,?,?,?,NULL,?,1)''',
                       (digest,now,digest,anchor,*(payloads[k] for k in FILES),parent))
        return self.load()

    def load(self):
        """Read one coherent immutable generation, independent of projection."""
        with closing(self._connect()) as db:
            db.execute('BEGIN')
            m=self._meta(db)
            s=self._snapshot(db,m['generation'])
            out=dict(generation=m['generation'],anchor=s['anchor'],payloads=_payloads(s),
                     pending=m['generation']-m['projection_generation'],
                     published=m['projection_generation'],projection_parent=m['projection_parent'])
            db.execute('COMMIT')
            return out

    def claim(self,expected_generation,revision,scan_ms):
        """One-use scan window. Same ticket covers ordinary + fast operations.

        A restarted owner may inspect the durable state, but cannot reacquire
        the same scan after a crash. A newer window can claim only after the
        previous deadline or a valid release; stale tokens are always fenced.
        """
        _sha(revision)
        with self._tx() as db:
            m=self._meta(db);now=self._now(m)
            require(type(expected_generation) is int and expected_generation==m['generation'],'STALE_GENERATION')
            s=_native_state(_payloads(self._snapshot(db,m['generation'])))
            require(revision==m['revision']==s['revision_sha'],'REVISION_CHANGED')
            require(type(scan_ms) is int and scan_ms%1000==0 and
                    s['updated']*1000<=scan_ms<=now and scan_ms>m['last_scan'],'SCAN_ALREADY_CLAIMED')
            require(m['token'] is None or now>=m['deadline'],'OWNER_BUSY')
            require(m['last_scan']<0 or scan_ms>=m['last_scan']+C.CYCLE_SECONDS*1000,'PREMATURE_SCAN')
            deadline=min(scan_ms+C.CYCLE_SECONDS*1000,(scan_ms//3600000+1)*3600000)
            require(now<deadline,'EXPIRED_SCAN')
            token=secrets.token_hex(24);fence=m['fence']+1
            done=int(s['updated']*1000==scan_ms)
            db.execute('UPDATE authority SET fence=?,token=?,last_scan=?,deadline=?,acquired=?,clock_floor=?,ordinary_done=? WHERE id=1',
                       (fence,token,scan_ms,deadline,now,now,done))
        return Ticket(fence,token,revision,scan_ms,deadline)

    @staticmethod
    def _fenced(m,t,now):
        require(isinstance(t,Ticket) and t.fence==m['fence'] and
                t.token==m['token'] and t.revision==m['revision'] and
                t.scan_ms==m['last_scan'] and t.expires_ms==m['deadline'] and
                m['acquired']<=now<t.expires_ms,'LEASE_OR_FENCE')

    def release(self,ticket):
        with self._tx() as db:
            m=self._meta(db);now=self._now(m);self._fenced(m,ticket,now)
            db.execute('UPDATE authority SET token=NULL,clock_floor=? WHERE id=1',(now,))

    @staticmethod
    def _event(db,event_id,request,ticket,expected):
        require(isinstance(event_id,str) and EVENT.fullmatch(event_id) and event_id!='seed','EVENT_ID')
        row=db.execute('SELECT * FROM snapshots WHERE event_id=?',(event_id,)).fetchone()
        if row is None:return None
        require(isinstance(ticket,Ticket) and row['request_digest']==request and
                row['fence']==ticket.fence and row['expected_generation']==expected,'EVENT_CONFLICT')
        # Verify the exact bytes before acknowledging a repeated decision.
        _payloads(row)
        return OwnerJournal._receipt(row)

    @staticmethod
    def _receipt(row):
        return dict(status='DURABLE_LOCAL_FIXTURE',event_id=row['event_id'],
                    generation=row['generation'],authority_id=row['anchor'],
                    digest=row['digest'],committed_ms=row['committed_ms'])

    def _before(self,ticket,expected,event_id,request,*,fast):
        with self._tx() as db:
            prior=self._event(db,event_id,request,ticket,expected)
            if prior is not None:
                return prior,None
            m=self._meta(db);now=self._now(m)
            self._fenced(m,ticket,now)
            require(type(expected) is int and m['generation']==expected,'STALE_GENERATION')
            require(bool(m['ordinary_done'])==fast,'ORDINARY_SCAN_REQUIRED' if fast else 'ORDINARY_ALREADY_COMMITTED')
            snap=self._snapshot(db,expected);payloads=_payloads(snap)
            result=(_native_state(payloads),snap['anchor'],m['acquired'],now)
            db.execute('UPDATE authority SET clock_floor=? WHERE id=1',(now,))
            return None,result

    @staticmethod
    def _insert_transition(db,values):
        db.execute('''INSERT INTO snapshots
          (generation,event_id,request_digest,expected_generation,fence,committed_ms,digest,anchor,canonical,dashboard,events)
          VALUES(?,?,?,?,?,?,?,?,?,?,?)''',values)

    def _commit(self,ticket,expected,event_id,request,payloads,*,fast,decision_ms=None):
        candidate=_native_state(payloads)
        digest=_digest(payloads)
        with self._tx() as db:
            prior=self._event(db,event_id,request,ticket,expected)
            if prior is not None:
                require(prior['digest']==digest,'EVENT_CONFLICT')
                return prior
            m=self._meta(db);now=self._now(m);self._fenced(m,ticket,now)
            require(m['generation']==expected,'STALE_GENERATION')
            if fast:
                require(type(decision_ms) is int and 0<=now-decision_ms<=C.WATCH_MAX_AGE_MS,'DECISION_COMMIT_DEADLINE')
            require(bool(m['ordinary_done'])==fast,'ORDINARY_SCAN_REQUIRED' if fast else 'ORDINARY_ALREADY_COMMITTED')
            old=_native_state(_payloads(self._snapshot(db,expected)))
            require(candidate['revision_sha']==ticket.revision and
                    candidate['updated']*1000==ticket.scan_ms and
                    candidate['closed'][:len(old['closed'])]==old['closed'] and
                    candidate.get(CREDIT)==old.get(CREDIT),'HISTORY_OR_CREDIT_MUTATION')
            _validate_continuity(old,candidate,fast=fast)
            # Projection lag does not block protection. Never drop or purge
            # authoritative generations; actual storage failure aborts atomically.
            generation=expected+1;anchor=_anchor(m['identity'],generation,digest)
            self._insert_transition(db,(generation,event_id,request,expected,ticket.fence,now,digest,anchor,
                                        *(payloads[k] for k in FILES)))
            db.execute('UPDATE authority SET generation=?,acquired=?,clock_floor=?,ordinary_done=1 WHERE id=1',
                       (generation,now,now))
            return self._receipt(self._snapshot(db,generation))

    def commit_scan(self,ticket,expected_generation,state,event_id):
        """Reject caller-built state. Use run_scan for actual native computation."""
        raise JournalHold('ORDINARY_NATIVE_CYCLE_REQUIRED')

    def _commit_precomputed_fixture(self,ticket,expected_generation,state,event_id):
        """Private regression seam for continuity and projection-lag tests only."""
        candidate=deepcopy(state)
        require(isinstance(ticket,Ticket),'LEASE_OR_FENCE')
        journal(candidate)
        display,events=export(candidate)
        payloads={k:(json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode()
                  for k,obj in zip(FILES,(candidate,display,events))}
        request=request_hash(dict(ticket=asdict(ticket),payload=_digest(payloads),phase='SCAN'))
        prior,_=self._before(ticket,expected_generation,event_id,request,fast=False)
        if prior is not None:return prior
        return self._commit(ticket,expected_generation,event_id,request,payloads,fast=False)

    def run_scan(self,ticket,expected_generation,event_id,feed):
        """Run the actual native ordinary scan on the acknowledged local state.

        Exact offline Fixture only. No network, new owner or private orders;
        the same authority and fence protect subsequent fast ticks.
        """
        from zenalgo import cycle
        from zenalgo_fixture import Fixture
        require(isinstance(ticket,Ticket) and type(feed) is Fixture and
                feed.now*1000==ticket.scan_ms and os.getenv('GITHUB_SHA')==ticket.revision,
                'ORDINARY_FIXTURE_ONLY')
        request=request_hash(dict(ticket=asdict(ticket),phase='NATIVE_SCAN',feed_now=feed.now))
        prior,current=self._before(ticket,expected_generation,event_id,request,fast=False)
        if prior is not None:return prior
        s,_,_,_=current
        candidate=cycle(deepcopy(s),feed)
        journal(candidate)
        display,events=export(candidate)
        payloads={k:(json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode()
                  for k,obj in zip(FILES,(candidate,display,events))}
        return self._commit(ticket,expected_generation,event_id,request,payloads,fast=False)

    def tick(self,ticket,expected_generation,event_id,feed,raw,evidence,seen,held):
        """Native management/admission + one SQLite transaction. No Git wait."""
        require(isinstance(ticket,Ticket),'LEASE_OR_FENCE')
        try:
            request=request_hash(dict(ticket=asdict(ticket),raw=raw,evidence={k:asdict(v) for k,v in evidence.items()},
                                      feed_now=feed.now,limited=feed.limited,phase='FAST'))
        except (TypeError,ValueError,AttributeError,OverflowError) as exc:
            raise JournalHold('REQUEST_EVIDENCE') from exc
        prior,current=self._before(ticket,expected_generation,event_id,request,fast=True)
        if prior is not None:return prior
        s,anchor,acquired,now=current
        lease=Lease(anchor,ticket.revision,state_digest(s),s['updated'],acquired)
        candidate,info=decide(s,lease,feed,raw,evidence,seen,held,now,self.clock_ms)
        if candidate is None:
            return dict(status='NO_COMMIT',info=info)
        candidate['owner_authority']=dict(kind='LOCAL_JOURNAL_FIXTURE',previous_generation=expected_generation,
                                           authority_id=anchor,fence=ticket.fence)
        return self._commit(ticket,expected_generation,event_id,request,encode(candidate),fast=True,decision_ms=now)

    def publish_next(self,transport):
        """Ordered projection; publication lock is *not* a trading lease.

        Persist the exact expected parent/child before sending. The network or
        Git transport is never called with the SQLite write transaction held.
        Readers can observe a lagging display; it is not the authority.
        """
        self._transport(transport)
        with self.publisher_lock.open('a+b') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:raise JournalHold('PROJECTION_BUSY') from exc
            with self._tx() as db:
                m=self._meta(db)
                generation=m['projection_generation']+1
                if generation>m['generation']:return None
                row=self._snapshot(db,generation);payloads=_payloads(row)
                parent=m['projection_parent'];child=row['projection_child']
                require(row['projection_parent'] in (None,parent),'PROJECTION_PARENT_CONFLICT')
            if child is None:
                require(transport.head()==parent,'REMOTE_PARENT_CHANGED')
                child=transport.build(parent,payloads)
                transport.verify(parent,child,payloads)
                with self._tx() as db:
                    m=self._meta(db);row=self._snapshot(db,generation)
                    require(m['projection_generation']==generation-1 and
                            m['projection_parent']==parent and row['projection_child'] is None,'PROJECTION_MOVED')
                    db.execute('UPDATE snapshots SET projection_parent=?,projection_child=? WHERE generation=?',
                               (parent,child,generation))
            transport.verify(parent,child,payloads)
            head=transport.head()
            if head==parent:
                transport.push(parent,child)
                head=transport.head()
            require(head==child,'REMOTE_PARENT_CHANGED')
            with self._tx() as db:
                m=self._meta(db);row=self._snapshot(db,generation)
                require(m['projection_generation']==generation-1 and m['projection_parent']==parent and
                        row['projection_parent']==parent and row['projection_child']==child,'PROJECTION_MOVED')
                db.execute('UPDATE snapshots SET acknowledged=1 WHERE generation=?',(generation,))
                db.execute('UPDATE authority SET projection_generation=?,projection_parent=? WHERE id=1',
                           (generation,child))
            return dict(status='PROJECTED_LOCAL_FIXTURE',generation=generation,parent=parent,child=child)
