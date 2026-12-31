"""CORE10.1 same-owner admission adapter, default OFF, no automatic runtime wiring.

Only the actual ledger owner may invoke this after acknowledged publication and
contemporaneous position/settlement management. The existing hosted watcher and
persist.sh are deliberately NOT callers. Executable window persistence accepts
only the explicit isolated local-Git fixture authorization; no live operation.
"""
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import fcntl
import json
import math
import os
from pathlib import Path
import re
import time

import zenalgo_config as C
from zenalgo_fast import apply, inspect_plan, preview, quote
from zenalgo_engine import exit_value
from zenalgo_owner_publish import LocalGitTransport,publish_fixture,_atomic

FLAG='MOON_FAST_OWNER_ENABLED'
FILES=('zenalgo_state.json','multi_scanner_state.json','multi_scanner_events.json')
FIXTURE_MARKER='MOON_LOCAL_GIT_FIXTURE_V1\n'
FIXTURE_ACK='ACKNOWLEDGED_LOCAL_FIXTURE'
INTERVAL_MS=2000


def enabled():
    return os.environ.get(FLAG)=='1'


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def state_digest(state):
    # Native equal-readiness ties follow the original rows insertion order.
    # A canonical JSON hash alone would erase that priority information.
    return digest([state,list(state.get('rows',{}))])


def payload_digest(root):
    hashes={name:sha256((root/name).read_bytes()).hexdigest() for name in FILES}
    return digest(hashes)


def _sha(value):
    return isinstance(value,str) and re.fullmatch(r'[0-9a-f]{40}',value) is not None


@dataclass(frozen=True)
class Lease:
    parent:str
    revision:str
    state_digest:str
    updated:int
    acquired_ms:int


@dataclass(frozen=True)
class AccountReceipt:
    """Trusted same-owner management receipt; never emitted by an observer.

    It binds the *already managed* canonical account snapshot to the current
    lease. Each held position needs its own original fresh executable BBO and
    identity, and the owner must explicitly preserve just-closed symbols.
    The adapter independently verifies marks and pending protection.
    """
    parent:str
    revision:str
    state_digest:str
    at_ms:int
    funding_hour:int
    managed:bool
    settled:bool
    closed_complete:bool
    marks:dict
    closed_in_cycle:tuple


def after_fixture_ack(root,receipt,revision,now,transport,*,expected_parent=None,expected_state=None):
    """A completed fixture CAS and all three locally staged payloads must agree."""
    if (type(transport) is not LocalGitTransport or not isinstance(receipt,dict) or receipt.get('status')!=FIXTURE_ACK or
            not _sha(receipt.get('parent')) or not _sha(receipt.get('child')) or
            receipt['parent']==receipt['child'] or not _sha(revision) or type(now)!=int or now<=0):
        return None
    if expected_parent is not None and receipt['parent']!=expected_parent:return None
    try:
        if not regular_runtime(root):return None
        done=json.loads((root/'.owner_completed_publication.json').read_text())
        if ((root/'.owner_pending_publication.json').exists() or
                any(done.get(name)!=receipt.get(name) for name in ('parent','child','digest')) or
                (root/'parent').read_text().strip()!=receipt['child'] or
                payload_digest(root)!=receipt.get('digest') or transport.head()!=receipt['child']):return None
        transport.verify(receipt['parent'],receipt['child'],{name:(root/name).read_bytes() for name in FILES})
        state=json.loads((root/FILES[0]).read_text())
        if (state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER or
                state.get('schema')!='zenalgo-paper-1' or state.get('start')!=C.START or
                state.get('revision_sha')!=revision or state.get('handoff') or
                type(state.get('updated'))!=int or not 0<state['updated']*1000<=now):return None
        if expected_state is not None and state_digest(state)!=state_digest(expected_state):return None
        return Lease(receipt['child'],revision,state_digest(state),state['updated'],now)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError,OverflowError):return None


def lease_valid(state,lease,at,parent,revision):
    return (isinstance(lease,Lease) and type(at)==int and not state.get('handoff') and
            _sha(parent) and _sha(revision) and parent==lease.parent and
            revision==lease.revision==state.get('revision_sha') and
            state.get('updated')==lease.updated and state.get('mode')=='PAPER' and
            state.get('ledger')==C.LEDGER and state.get('schema')=='zenalgo-paper-1' and
            state.get('start')==C.START and state_digest(state)==lease.state_digest and
            lease.updated*1000<=lease.acquired_ms<=at<(lease.updated+C.CYCLE_SECONDS)*1000)


def read_books(root):
    """Existing atomic WS BBO cache only. No exchange client or new socket."""
    try:
        path=root/'.book'
        if path.stat().st_size>16384:return {}
        rows=json.loads(path.read_text())
        return rows if isinstance(rows,dict) else {}
    except (OSError,ValueError,TypeError):return {}


def fresh_books(rows,raw,at,after):
    """Latest-only bounded queue by known symbol; preserve exchange/arrival."""
    if not isinstance(rows,dict) or not isinstance(raw,dict) or len(rows)>len(C.SYMBOLS):return {}
    out={}
    for k in rows:
        r=raw.get(k)
        if not isinstance(r,dict) or r.get('symbol')!=k or r.get('via') not in ('push.depth.full','push.ticker'):continue
        try:
            tick=[r['timestamp'],r['received'],r['bid1'],r['ask1']]
            if quote(tick,at) and after<tick[0] and at-tick[0]<=500:
                out[k]=tick
        except (TypeError,ValueError,KeyError,IndexError,OverflowError):continue
    return out


def position_limits(state):
    try:
        positions=state['positions']
        if len(positions)>C.SLOTS:return False
        for p in positions.values():
            numeric=(p['risk'],p['leverage'],p['qty'],p['margin'],p['entry'])
            economics=(p['entry_fee'],p['funding'],p['unrealized'])
            if (not all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in numeric) or
                    not all(type(x) in (int,float) and math.isfinite(x) for x in economics) or p['entry_fee']<0 or
                    not C.RISK_MIN<=p['risk']<=C.RISK_MAX+1e-10 or p['leverage']>C.LEVERAGE or
                    not math.isclose(p['margin'],p['qty']*p['entry']/p['leverage'],rel_tol=1e-9,abs_tol=1e-8) or
                    type(p['side'])!=int or p['side'] not in (-1,1)):return False
        return sum(p['risk'] for p in positions.values())<=C.RISK_CAP+1e-10
    except (KeyError,TypeError,ValueError,OverflowError):return False


def _account_ok(state,lease,account,books,at):
    if (not isinstance(account,AccountReceipt) or
            account.parent!=lease.parent or account.revision!=lease.revision or
            account.state_digest!=lease.state_digest or type(account.at_ms)!=int or
            not lease.acquired_ms<=account.at_ms<=at or at-account.at_ms>C.WATCH_MAX_AGE_MS or
            type(account.funding_hour)!=int or account.funding_hour!=at//3600000 or at//3600000!=lease.updated//3600 or
            account.managed is not True or account.settled is not True or account.closed_complete is not True or
            not isinstance(account.marks,dict) or set(account.marks)!=set(state['positions']) or
            not isinstance(account.closed_in_cycle,tuple) or
            any(not isinstance(k,str) for k in account.closed_in_cycle)):
        return 'ACCOUNT_UNVERIFIED'
    if not position_limits(state):return 'ACCOUNT_LIMITS'
    scan=state.get('fast_owner_scan',{})
    if (not isinstance(scan,dict) or scan.get('parent')!=lease.updated or
            scan.get('revision')!=lease.revision or not isinstance(scan.get('closed_in_cycle'),list) or
            any(not isinstance(k,str) for k in scan['closed_in_cycle']) or
            not set(scan['closed_in_cycle']).issubset(account.closed_in_cycle)):
        return 'CLOSED_SET_UNVERIFIED'
    # There is no reconstruction of marks from stale position.unrealized.
    # Validate the exact current executable BBO and check that the actual
    # owner-managed position is already in its stable post-management state.
    try:
        for k,p in state['positions'].items():
            item=account.marks[k]
            opened,tick=item
            if (type(opened)!=int or opened<=0 or opened!=p['opened'] or
                    list(tick)!=books.get(k) or not quote(tick,account.at_ms) or
                    tick[0]<=opened*1000 or not quote(tick,at)):
                return 'ACCOUNT_MARK'
            if p.get('checked')!=lease.updated:return 'ACCOUNT_MARK'
            settlements=p.get('funding_events')
            if not isinstance(settlements,list):return 'ACCOUNT_SETTLEMENT'
            last=0;total=0.
            for r in settlements:
                stamp=r['at'];cost=r['cost'];rate=r['rate']
                if (type(stamp) not in (int,float) or not math.isfinite(stamp) or
                        not opened<=stamp<=p['checked'] or stamp>=tick[0]/1000. or stamp<=last or
                        type(cost) not in (int,float) or not math.isfinite(cost) or
                        type(rate) not in (int,float) or not math.isfinite(rate)):
                    return 'ACCOUNT_SETTLEMENT'
                last=stamp;total+=cost
            if not math.isclose(total,p['funding'],rel_tol=1e-9,abs_tol=1e-9):
                return 'ACCOUNT_SETTLEMENT'
            d=state['rows'][k]
            bid,ask=tick[2:]
            q=dict(d['quote'],bid=bid,ask=ask,price=(bid+ask)/2)
            probe=deepcopy(p)
            trail=d['vwap']['anchors']['D']-p['side']*C.ATR_BUFFER*d['atr']
            if apply(probe,q,tick,trail):return 'ACCOUNT_PENDING_PROTECTION'
            net=exit_value(p,q['price'],q)[2]
            if not math.isfinite(net) or not math.isclose(net,p['unrealized'],rel_tol=1e-9,abs_tol=1e-9):
                return 'ACCOUNT_MARK'
    except (KeyError,TypeError,ValueError,IndexError,OverflowError,ArithmeticError):
        return 'ACCOUNT_MARK'
    return None


def _quote_from(row,tick):
    t,received,bid,ask=tick
    return dict(row['quote'],bid=bid,ask=ask,price=(bid+ask)/2.,asof=t/1000.,
                received=received/1000.,via='BBO')


def process_batch(state,feed,lease,account,raw_books,clock_ms,seen,*,parent,revision):
    """Run real owner admission on a *copy* of one acknowledged state.

    Returns candidate state (or None) and diagnostic receipts. This never
    writes, publishes, fetches exchange data or changes the caller's state.
    Caller must hold the one ledger-owner lock and publish+verify the entire
    candidate before any confirmation is emitted. No watcher may call this.
    """
    from zenalgo import Market,_admit,stats
    if not enabled():return None,dict(status='OFF',receipts=[])
    at=clock_ms()
    if not lease_valid(state,lease,at,parent,revision):
        return None,dict(status='LEASE_OR_HANDOFF',receipts=[])
    if type(feed) is not Market or feed.now!=lease.updated or getattr(feed,'limited',True):
        return None,dict(status='OWNER_FEED',receipts=[])
    if at//3600000!=lease.updated//3600:
        return None,dict(status='FUNDING_BOUNDARY',receipts=[])
    books=fresh_books(state['rows'],raw_books,at,lease.acquired_ms)
    fresh={k:tick for k,tick in books.items() if tick[0]>seen.get(k,0)}
    # Consume all genuine observations before account checks. A hold cannot
    # let a later invocation move backward to a more attractive older quote.
    seen.update({k:tick[0] for k,tick in fresh.items()})
    previous=state.get('fast_owner',{})
    if isinstance(previous,dict) and previous.get('scan_parent')==lease.updated and previous.get('blocked_scan'):
        return None,dict(status='SCAN_INVALIDATED',receipts=[])
    # Causal invalidation is independent of account admission. A failed
    # account receipt cannot hide a real invalidation and permit later reclaim.
    # Conservatively stop this whole scan generation, durably, instead of
    # pretending the immutable older native sequence is still usable.
    for k,tick in fresh.items():
        for a in state.get('scenarios',{}).get(k,{}).values():
            if not a.get('watch_ready'):continue
            try:invalid=inspect_plan(state,k,a,tick,at)=='INVALIDATED'
            except (KeyError,TypeError,ValueError,IndexError,OverflowError):invalid=False
            if invalid:
                stopped=deepcopy(state)
                old=previous.get('fills',[]) if previous.get('scan_parent')==lease.updated else []
                stopped['fast_owner']=dict(scan_parent=lease.updated,previous_parent=lease.parent,
                                            revision=lease.revision,fills=old,blocked_scan=True,
                                            invalidated=dict(symbol=k,setup=a['setup_id'],
                                                             exchange=tick[0],received=tick[1]))
                return stopped,dict(status='UNPUBLISHED_RETIREMENT',receipts=[
                    dict(symbol=k,code='INVALIDATED',setup=a['setup_id'])],fills=[])
    why=_account_ok(state,lease,account,books,at)
    if why:return None,dict(status=why,receipts=[])
    # Native ranking uses original rows insertion order for equal scores,
    # never the socket/cache arrival order.
    def readiness(k):
        e=state['rows'][k].get('engine',{})
        return max(e.get('long',0),e.get('short',0))
    work=deepcopy(state)
    work['stats']=stats(work)
    closed=set(account.closed_in_cycle)
    receipts=[];filled=[]
    for k in sorted(state['rows'],key=readiness,reverse=True):
        tick=fresh.get(k)
        if tick is None:continue
        now=clock_ms()
        if now<at or now>=lease.updated*1000+C.CYCLE_SECONDS*1000 or now//3600000!=lease.updated//3600:
            receipts.append(dict(symbol=k,code='WINDOW_END'));break
        if now-account.at_ms>C.WATCH_MAX_AGE_MS or not quote(tick,now):
            receipts.append(dict(symbol=k,code='STALE'));continue
        if any(x not in books or not quote(books[x],now) for x in work['positions']):
            receipts.append(dict(symbol=k,code='ACCOUNT_MARK'));break
        if k in work['positions'] or k in closed:
            receipts.append(dict(symbol=k,code='SYMBOL_BUSY' if k in work['positions'] else 'JUST_CLOSED'));continue
        if len(work['positions'])>=C.SLOTS:
            receipts.append(dict(symbol=k,code='SLOTS'));continue
        d=work['rows'][k];work['stats']=stats(work)
        if now>=(d.get('trigger_bar',-120)+120)*1000:
            receipts.append(dict(symbol=k,code='STALE_SIGNAL'));continue
        # Only confirmed native route selected by the actual final-plan
        # preference order can yield a currently executable preview.
        matched=None;checks=[]
        for a in work.get('scenarios',{}).get(k,{}).values():
            if not a.get('watch_ready'):continue
            try:
                reason=inspect_plan(work,k,a,tick,now)
                checks.append(reason)
                if reason!='PRICE_OK':continue
                model=preview(work,k,a,tick,now)
                if model and model.get('setup')==a.get('setup_id'):
                    matched=(a,model);break
            except (KeyError,TypeError,ValueError,IndexError,OverflowError):
                checks.append('MALFORMED')
        if matched is None:
            receipts.append(dict(symbol=k,code=checks[-1] if checks and checks[-1]!='PRICE_OK' else
                                 'OWNER_PREVIEW_REJECTED' if checks else 'NO_READY_PLAN'));continue
        a,model=matched
        trial=deepcopy(work)
        row=trial['rows'][k];row['status']='READY'
        q=_quote_from(row,tick);ref=a['review_price'];used_book=[]
        def direct_book(actual,symbol,original,*,after):
            at_book=clock_ms()
            if (actual is not feed or symbol!=k or not quote(tick,at_book) or
                    tick[0]/1000.<after or at_book//3600000!=lease.updated//3600):
                return None
            used_book.append(tick[0])
            return dict(q)
        _admit(trial,feed,{k:row},{k:q},{k:(ref['close'],ref['atr'])},closed,False,
               owner_clock=lambda:clock_ms()/1000.,owner_book=direct_book)
        p=trial['positions'].get(k)
        if not p:
            receipts.append(dict(symbol=k,code=row.get('reason') or 'OWNER_REJECTED'));continue
        proof=p['signal']['execution_review'];actual=round(proof['at']*1000)
        if (len(used_book)!=1 or actual<now or actual>=(d['trigger_bar']+120)*1000 or
                actual-account.at_ms>C.WATCH_MAX_AGE_MS or actual//3600000!=lease.updated//3600 or
                any(x not in books or not quote(books[x],actual) for x in work['positions']) or
                not quote(tick,actual) or proof.get('sequence')!=a['setup_id'] or
                p.get('scenario',{}).get('setup_id')!=a['setup_id'] or
                model['model']!={name:p[name] for name in model['model']} or
                set(trial['positions'])!=set(work['positions'])|{k} or
                trial['closed']!=state['closed'] or
                any(trial['positions'][x]!=old for x,old in work['positions'].items()) or
                trial['start']!=state['start'] or trial['updated']!=state['updated'] or
                trial['ledger']!=state['ledger'] or trial.get('revision_sha')!=lease.revision or
                not position_limits(trial)):
            receipts.append(dict(symbol=k,code='OWNER_INVARIANT'));continue
        # A previously admitted symbol in this same batch is already marked
        # by the actual owner at this BBO; subsequent sizing recomputes free.
        work=trial;filled.append(dict(symbol=k,setup=a['setup_id'],opened=p['opened'],
                                      exchange=tick[0],received=tick[1],
                                      decision_to_fill_ms=proof['decision_to_fill_ms']))
        receipts.append(dict(symbol=k,code='OWNER_CANDIDATE',setup=a['setup_id']))
    if not filled:return None,dict(status='NO_ADMISSION',receipts=receipts)
    work['stats']=stats(work)
    work['stats']['risk']=sum(p['risk'] for p in work['positions'].values())
    work['stats']['margin']=sum(p['margin'] for p in work['positions'].values())
    prev=state.get('fast_owner',{})
    old_fills=prev.get('fills',[]) if prev.get('scan_parent')==lease.updated else []
    # Bounded same-cycle IDs never erase native used-state or the closed ledger.
    work['fast_owner']=dict(scan_parent=lease.updated,previous_parent=lease.parent,
                            revision=lease.revision,fills=(old_fills+filled)[-len(C.SYMBOLS):])
    return work,dict(status='UNPUBLISHED_CANDIDATE',receipts=receipts,fills=filled)


def regular_runtime(root):
    for name in (*FILES,'parent','.lock','.book','.owner_pending_publication.json',
                 '.owner_completed_publication.json','.owner_publish.lock','.fast_owner_window_claim.json'):
        path=root/name
        if path.is_symlink() or (path.exists() and not path.is_file()):return False
    return True


def _fixture_allowed(root,fixture_root,transport):
    """Do not expose a production writer even when the feature flag is set."""
    try:
        site=Path(fixture_root)
        target_path=Path(root)
        if site.is_symlink() or target_path.is_symlink() or type(transport) is not LocalGitTransport:return False
        authority=site.resolve(strict=True)
        target=target_path.resolve(strict=True)
        marker=authority/'.moon-owner-fixture'
        return (target.is_dir() and target!=authority and authority in target.parents and
                authority==transport.fixture_root and target not in (transport.checkout,transport.remote) and
                authority.stat().st_mode&0o777==0o700 and not marker.is_symlink() and marker.is_file() and
                marker.read_text()==FIXTURE_MARKER and regular_runtime(target))
    except (OSError,ValueError,TypeError):return False


def run_window(root,*,fixture_root,initial_receipt,revision,feed,account_source,transport,payload_builder,
               current_revision,book_source=None,clock_ms=lambda:time.time_ns()//1000000,
               sleep=time.sleep,max_ticks=1):
    """Execute the real owner adapter through a bounded local fixture window.

    The one native .lock is held across lease validation, each admission and
    the acknowledgement/readback. Never nest this inside run()'s own lock.
    Production callers do not exist: distributed durable publication and a
    genuine contemporaneous management receipt must first be integrated.
    """
    if not enabled():return dict(status='OFF',checks=0,receipts=[])
    root=Path(root)
    if (not _fixture_allowed(root,fixture_root,transport) or type(max_ticks)!=int or
            not 1<=max_ticks<=C.CYCLE_SECONDS*1000//INTERVAL_MS or
            not all(callable(x) for x in (account_source,payload_builder,current_revision,clock_ms,sleep))):
        return dict(status='FIXTURE_AUTHORITY',checks=0,receipts=[])
    receipts=[];checks=[];seen={}
    with (root/'.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return dict(status='OWNER_BUSY',checks=0,receipts=[])
        lease=after_fixture_ack(root,initial_receipt,revision,clock_ms(),transport)
        if lease is None:return dict(status='PUBLICATION_LEASE',checks=0,receipts=[])
        claim=root/'.fast_owner_window_claim.json'
        try:
            if claim.exists():
                old_claim=json.loads(claim.read_text())
                if type(old_claim.get('scan_parent'))!=int or old_claim['scan_parent']>=lease.updated:
                    return dict(status='WINDOW_ALREADY_CLAIMED',checks=0,receipts=[])
            # Durable local conservative claim: no restart can revisit this
            # scan even if it lost a buffered invalidation before publication.
            # A hosted ephemeral runner cannot provide this guarantee; hence
            # the adapter remains isolated fixture only.
            _atomic(claim,json.dumps(dict(scan_parent=lease.updated,revision=lease.revision,
                                          parent=lease.parent,state_digest=lease.state_digest),sort_keys=True))
        except (OSError,ValueError,TypeError,AttributeError):
            return dict(status='WINDOW_CLAIM_HOLD',checks=0,receipts=[])
        def result(status):
            return dict(status=status,checks=len(checks),check_at_ms=checks,receipts=receipts,
                        last_acknowledged_parent=lease.parent)
        for i in range(max_ticks):
            if i:sleep(max(0,(checks[-1]+INTERVAL_MS-clock_ms())/1000.))
            now=clock_ms()
            if now>=(lease.updated+C.CYCLE_SECONDS)*1000:return result('WINDOW_END')
            # Re-read published state under the same lock, never a watch copy.
            try:
                state=json.loads((root/FILES[0]).read_text())
                parent=(root/'parent').read_text().strip()
                if (not regular_runtime(root) or transport.head()!=lease.parent or
                        not lease_valid(state,lease,now,parent,current_revision())):
                    return result('LEASE_OR_HANDOFF')
                raw=(book_source or read_books)(root)
                account=account_source(deepcopy(state),lease,now,deepcopy(raw))
                checks.append(now)
                candidate,info=process_batch(state,feed,lease,account,raw,clock_ms,seen,
                                             parent=parent,revision=current_revision())
                if candidate is None:
                    receipts.append(info)
                    if info['status'] in ('LEASE_OR_HANDOFF','FUNDING_BOUNDARY','SCAN_INVALIDATED'):
                        return result(info['status'])
                    continue
                # No receipt is called committed until the explicit fixture
                # CAS has acknowledged the exact three new payloads.
                if (current_revision()!=lease.revision or not regular_runtime(root) or
                        transport.head()!=lease.parent or (root/'parent').read_text().strip()!=lease.parent):
                    return result('LEASE_OR_HANDOFF')
                # The trusted fixture builder supplies all three JSON payloads;
                # the canonical candidate may never be silently edited by it.
                payloads=payload_builder(deepcopy(candidate))
                if (not isinstance(payloads,dict) or set(payloads)!=set(FILES) or
                        any(not isinstance(v,str) for v in payloads.values()) or
                        state_digest(json.loads(payloads[FILES[0]]))!=state_digest(candidate)):
                    return result('FIXTURE_PAYLOAD')
                for name in FILES:json.loads(payloads[name])
                if not regular_runtime(root):return result('FIXTURE_AUTHORITY')
                # Atomic local files, one atomic bare Git generation: if a
                # crash occurs before the CAS, the old acknowledged lease
                # rejects partial staging. A new generation requires recovery
                # from the authoritative parent/pending receipt, not a retry
                # with a different payload.
                for name in FILES:_atomic(root/name,payloads[name])
                ack=publish_fixture(root,transport,allow_local_fixture=True)
                successor=after_fixture_ack(root,ack,revision,clock_ms(),transport,
                                            expected_parent=lease.parent,expected_state=candidate)
                if successor is None:return result('PUBLICATION_UNVERIFIED')
                lease=successor
                receipts.append(dict(info,status='COMMITTED_LOCAL_FIXTURE',publication=ack))
                if info['status']=='UNPUBLISHED_RETIREMENT':return result('SCAN_INVALIDATED')
            except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError,OverflowError):
                return result('OWNER_OR_PUBLICATION_ERROR')
        return result('WINDOW_COMPLETE')
