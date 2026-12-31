"""CORE10.1 independent, non-networked owner risk transaction contract.

Runs the real native position ``advance`` and ranked ``_admit`` functions on
copy-isolated deterministic fixtures. Not an alternative executor, no path to a
production ledger, no workflow flag or external request. Existing owner must
reproduce these invariants before enabling any intercycle admission.
"""
from copy import deepcopy
from dataclasses import astuple
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory, NamedTemporaryFile
from unittest.mock import patch
import fcntl
import json
import os

import zenalgo as native
import zenalgo_config as C
from zenalgo_fast import apply, quote, inspect_plan, preview
from research.mike_core10.fast_owner_prototype import make_intent, exact_setup

BASE = '198f1d863521f8be855269e6cdfd3ca7fd69f36a'
FIXTURE = 'CORE101_RISK_CONTRACT_ONLY'


def digest(x):
    return sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def fail(reason):
    return None,dict(code=reason,opened=[],new_closed=[])


def finite(*values):
    return all(type(v) in (int,float) and isfinite(v) for v in values)


def original_config():
    return (C.START,C.RISK_MIN,C.RISK_TARGET,C.RISK_MAX,C.RISK_CAP,C.LEVERAGE,C.SLOTS,C.MIN_NET_RR,C.MAX_COST_R)


def strict_quote(tick,at):
    try:return bool(tick and quote(tick,at))
    except (TypeError,ValueError,IndexError,OverflowError):return False


def bbo(q,tick):
    ex,received,bid,ask=tick
    return dict(q,asof=ex/1000.,received=received/1000.,bid=bid,ask=ask,
                price=(bid+ask)/2.,via='SYNTHETIC_BBO')


class FixtureReplay:
    """Trusted deterministic owner fixtures. No network method exists.

    ``bars`` and ``settlements`` supplied by the synthetic harness only.
    An absent symbol is unknown, not an empty successful API result.
    """
    def __init__(self,now,bars,settlements):
        self.now=now;self._bars=bars;self._settlements=settlements
    def get(self,*_,**__):raise AssertionError('No network in risk contract')
    def bars(self,k,seconds,count):
        if k not in self._bars:raise ValueError('Closed bars missing')
        rows=self._bars[k][-count:]
        if len(rows)!=count or rows[-1].t+seconds!=self.now//seconds*seconds or any(b.t-a.t!=seconds for a,b in zip(rows,rows[1:])):
            raise ValueError('Incomplete closed bars')
        return rows
    def settlements(self,k,since):
        if k not in self._settlements:raise ValueError('Settlement frontier unknown')
        rows=[(t,r) for t,r in self._settlements[k] if since<t<=self.now]
        if any(not finite(t,r) for t,r in rows) or len({t for t,_ in rows})!=len(rows):
            raise ValueError('Duplicate/conflicting settlement evidence')
        return sorted(rows)


def valid_entry_account(state):
    """Independent invariant postcondition, never relax native admission checks."""
    ps=list(state['positions'].values());stats=native.stats(deepcopy(state))
    if len(ps)>C.SLOTS:return False
    for p in ps:
        if (not finite(*(p.get(k) for k in ('risk','margin','leverage','qty','entry','entry_fee','funding','unrealized'))) or
                not C.RISK_MIN<=p['risk']<=C.RISK_MAX+1e-10 or not 0<p['leverage']<=C.LEVERAGE or
                min(p['qty'],p['entry'],p['margin'])<=0 or p['entry_fee']<0 or
                not isclose(p['margin'],p['qty']*p['entry']/p['leverage'],rel_tol=1e-9,abs_tol=1e-8)):
            return False
    if sum(p['risk'] for p in ps)>C.RISK_CAP+1e-10:return False
    return finite(stats['balance'],stats['equity'],stats['free']) and stats['free']>=-1e-8


def accounting(state):
    state['stats']=native.stats(state)
    state['stats']['risk']=sum(p['risk'] for p in state['positions'].values())
    state['stats']['margin']=sum(p['margin'] for p in state['positions'].values())


def native_rank_admit(state,rows,books,at,closed_in_cycle,*,handoff=False):
    """Invoke the existing single-owner Market admission path without GET/I/O.

    `rows` must already be selected from the authoritative full owner state in
    original order; native readiness sort then breaks ties exactly as before.
    Each quote retains its real fixture timestamp and is revalidated by
    ``final_plan``. No cached preview is an authorization.
    """
    feed=object.__new__(native.Market)
    feed.now=state['updated'];feed.limited=False
    def forbidden(*_,**__):raise AssertionError('No network in fixture contract')
    feed.get=forbidden
    def book_read(actual_feed,k,original,*,after):
        if actual_feed is not feed:return None
        q=books.get(k)
        return deepcopy(q) if q and q['asof']>=after else None
    bounds={k:(exact_setup(state,k,d['_risk_contract_setup'])['review_price']['close'],
               exact_setup(state,k,d['_risk_contract_setup'])['review_price']['atr']) for k,d in rows.items()}
    for d in rows.values():d.pop('_risk_contract_setup',None)
    with patch.object(native,'refresh',side_effect=book_read),patch.object(native.time,'time',return_value=at/1000.):
        native._admit(state,feed,rows,{k:books[k] for k in rows},bounds,set(closed_in_cycle),handoff)


def evaluate_batch(state,intents,ticks,at,*,generation,expected_generation,closed_in_cycle=(),bars=None,settlements=None,handoff=False):
    """One owner fixture transaction. Manage/settle held symbols, then rank.

    All held quotes must be fresh, complete, post-entry, executable; no stale
    unrealized margin may be reused. Actual ``advance`` replays closed bars
    and settles funding. Existing verified-BBO management is simulated by
    ``apply``/``reconcile`` only in the same funding hour. Crossing an hour
    forces old snapshot admission HOLD even if management succeeds. A real
    runtime must receive these facts from its protected owner under one lock;
    this fixture is not a production authorization or proof of hosted cadence.
    """
    if state.get('mode')!='PAPER' or state.get('schema')!=native.SCHEMA or state.get('ledger')!=C.LEDGER or state.get('start')!=C.START:return fail('WRONG_LEDGER')
    if generation!=expected_generation:return fail('STALE_GENERATION')
    if state.get('revision_sha')!=BASE:return fail('STALE_REVISION')
    if type(at)!=int or not state['updated']*1000<at<(state['updated']+C.CYCLE_SECONDS)*1000:return fail('STALE_PARENT')
    if original_config()!=(100.,2.,2.5,3.,5.,5,2,1.20,.20):return fail('RISK_POLICY_CHANGED')
    work=deepcopy(state);before_closed=deepcopy(state['closed']);prior=set(state['positions']);closed=set(closed_in_cycle)
    fresh={};reasons={}
    # The entire current-account witness is indivisible. A stale held market
    # cannot be evaluated using a cached margin mark or omitted from this batch.
    try:
        for k,p in work['positions'].items():
            tick=ticks.get(k)
            if not strict_quote(tick,at) or tick[0]<=p['opened']*1000:return fail('HELD_BBO_UNKNOWN')
            if not finite(p.get('checked')) or p['checked']>at//1000:return fail('HELD_CLOCK_INVALID')
            fresh[k]=bbo(work['rows'][k]['quote'],tick)
        feed=FixtureReplay(at//1000,bars or {},settlements or {})
        crosses_hour=at//3600000!=state['updated']//3600
        for k,p in list(work['positions'].items()):
            q=fresh[k];tick=ticks[k];last=p['checked']
            # A fast event must be the native executable-side calculation,
            # never a midpoint-only mark if bid/ask actually hit SL.
            same_hour=(not crosses_hour and tick[0]//3600000==last//3600)
            event=apply(deepcopy(p),q,tick,None) if same_hour else None
            terminal=native.advance(p,k,q,feed,None,False,[event] if event else ())
            if terminal:
                work['closed'].append(work['positions'].pop(k));closed.add(k)
                gross=p['side']*(p['exit']-p['entry'])*p['qty']
                if not isclose(p['net'],gross-p['entry_fee']-p['exit_fee']-p['funding'],rel_tol=1e-10,abs_tol=1e-8):return fail('EXIT_ACCOUNTING')
            elif p['checked']!=feed.now:return fail('MANAGEMENT_INCOMPLETE')
        accounting(work)
    except (KeyError,TypeError,ValueError,IndexError,OverflowError,ArithmeticError):return fail('ACCOUNT_UNKNOWN')
    # Explicit handoff/hour restriction permits protective management but
    # forbids any admission against an older analyzed snapshot.
    if work.get('handoff') or handoff or crosses_hour:
        return work,dict(code='HANDOFF_HOLD' if work.get('handoff') or handoff else 'FUNDING_BOUNDARY_HOLD',
                         opened=[],new_closed=sorted(prior-set(work['positions'])),closed_in_cycle=sorted(closed))
    if not valid_entry_account(work):
        return work,dict(code='ACCOUNT_RISK_HOLD',opened=[],new_closed=sorted(prior-set(work['positions'])),closed_in_cycle=sorted(closed))
    # Retain the owner's own order of symbols (not incoming socket order),
    # and run preview only as the same narrow eligibility check already used.
    rows={};candidate_books={}
    for k,d in work['rows'].items():
        if k not in intents:continue
        if k in work['positions']:reasons[k]='SYMBOL_BUSY';continue
        if k in closed:reasons[k]='JUST_CLOSED';continue
        intent=intents[k];sid=intent.get('setup')
        if intent!=make_intent(work,k,sid):reasons[k]='STALE_SETUP';continue
        tick=ticks.get(k)
        if not strict_quote(tick,at):reasons[k]='STALE_BBO';continue
        a=exact_setup(work,k,sid)
        verdict=inspect_plan(work,k,a,tick,at)
        if verdict!='PRICE_OK':reasons[k]=verdict;continue
        model=preview(work,k,a,tick,at)
        if not model or model.get('setup')!=sid:reasons[k]='PREVIEW_UNVERIFIED';continue
        d.update(status='READY',_risk_contract_setup=sid);rows[k]=d
        candidate_books[k]=bbo(d['quote'],tick)
    try:
        native_rank_admit(work,rows,candidate_books,at,closed)
        accounting(work)
    except (KeyError,TypeError,ValueError,IndexError,OverflowError,ArithmeticError):return fail('ADMISSION_INVALID')
    remaining=set(work['positions']);new={k for k,p in work['positions'].items()
        if k not in prior or p['opened']!=state['positions'][k]['opened']}
    # A symbol previously closed in this same owner generation may never be
    # reopened, even if no active record remains. Old history is append-only.
    if (new&closed or work['closed'][:len(before_closed)]!=before_closed or not valid_entry_account(work)):
        return fail('TRANSACTION_INVARIANT')
    for k in new:
        p=work['positions'][k];sid=intents[k]['setup']
        if (p.get('scenario',{}).get('setup_id')!=sid or p.get('signal',{}).get('execution_review',{}).get('sequence')!=sid):return fail('ROUTE_MISMATCH')
    for k,d in rows.items():
        if k not in new:reasons[k]=d.get('reason') or d.get('status')
    return work,dict(code='BATCH_FIXTURE',opened=[k for k in work['positions'] if k in new],new_closed=sorted(prior-remaining),
                     closed_in_cycle=sorted(closed),rejected=reasons)


class AtomicBatchFixture:
    """Disposable local atomic envelope, no external paths or real ledger.

    Persist generation, same-cycle close set, per-symbol original clock and
    receipt together. The owner lock spans check and replace. Exact retry
    after lost acknowledgment returns same committed outcome; stale generation
    cannot overwrite it. This is NOT durable across a hosted runner loss.
    """
    def __init__(self,state):
        self._tmp=TemporaryDirectory(prefix='moon-core101-risk-fixture-');self.root=Path(self._tmp.name)
        self.file=self.root/'fixture.json';self.lock=self.root/'owner.lock'
        self._commit(dict(fixture=FIXTURE,state=deepcopy(state),generation=0,receipts={},closed_in_cycle=[],book_clock={},last_at=0))
    def __enter__(self):return self
    def __exit__(self,*_):self._tmp.cleanup()
    def read(self):
        d=json.loads(self.file.read_text())
        if d['fixture']!=FIXTURE:raise ValueError('Not a disposable fixture')
        return d
    def _commit(self,d):
        temp=None
        try:
            with NamedTemporaryFile(mode='w',dir=self.root,delete=False) as f:
                temp=Path(f.name);json.dump(d,f,sort_keys=False,allow_nan=False);f.flush();os.fsync(f.fileno())
            os.replace(temp,self.file)
            fd=os.open(self.root,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            if temp is not None and temp.exists():temp.unlink()
    def offer(self,intents,ticks,at,*,expected_generation,bars=None,settlements=None,handoff=False):
        receipt=digest([intents,ticks,at,expected_generation,handoff,
                        {k:[astuple(b) for b in v] for k,v in (bars or {}).items()},settlements or {}])
        with self.lock.open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return dict(code='OWNER_BUSY')
            d=self.read()
            if receipt in d['receipts']:return deepcopy(d['receipts'][receipt])
            if expected_generation!=d['generation']:return dict(code='STALE_GENERATION')
            if at<d['last_at'] or any(t[0]<=d['book_clock'].get(k,0) for k,t in ticks.items() if strict_quote(t,at)):
                return dict(code='NON_MONOTONIC_BBO')
            work,result=evaluate_batch(d['state'],intents,ticks,at,generation=d['generation'],expected_generation=expected_generation,
                closed_in_cycle=d['closed_in_cycle'],bars=bars,settlements=settlements,handoff=handoff)
            if work is None:return result
            result=dict(result,receipt=receipt)
            d['state']=work;d['generation']+=1;d['receipts'][receipt]=result;d['closed_in_cycle']=result['closed_in_cycle'];d['last_at']=at
            d['book_clock'].update({k:t[0] for k,t in ticks.items() if strict_quote(t,at)})
            self._commit(d)
            return deepcopy(result)
