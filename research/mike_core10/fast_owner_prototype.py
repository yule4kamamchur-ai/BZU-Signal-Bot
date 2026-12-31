"""Offline CORE10 transactional admission contract, NOT a live PAPER runner.

Only a disposable fixture ledger is possible here. The normal owner's
_admit() and final_plan() are evaluated with a constructed *non-networked*
Market sentinel, injected synthetic clock and freshly supplied BBO. No
production ledger, exchange GET, API credential, workflow or Git write.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory, NamedTemporaryFile
from unittest.mock import patch
import fcntl
import json
import os

import zenalgo as owner
import zenalgo_config as C
from zenalgo_fast import quote, inspect_plan, preview

REVISION='3eb89f2e0954e7eb163ae27aed4096df79e953e8'
FIXTURE_ONLY='CORE10_SYNTHETIC_ONLY'


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def exact_setup(state,k,setup_id):
    candidates=[a for a in state.get('scenarios',{}).get(k,{}).values()
                if a.get('setup_id')==setup_id]
    return candidates[0] if len(candidates)==1 else None


def make_intent(state,k,setup_id):
    """Bind an intent to one exact frozen scan+scenario, never a fill price."""
    a=exact_setup(state,k,setup_id)
    row=state.get('rows',{}).get(k)
    if not a or not row:return None
    return dict(symbol=k,setup=setup_id,parent=state['updated'],revision=state.get('revision_sha'),
                proof=digest([row,a]))


def account_certificate(state,at):
    """Fixture certificate contract for the actual future single owner's
    completed mark/exit/funding reconciliation. NOT generated in live code.

    A real implementation must obtain this from the owner under the same
    ledger lock after managing positions, not from a watcher or caller.
    """
    return dict(at=at,positions=digest(state['positions']),settled=True,
                marked=True,managed=True,fixture=FIXTURE_ONLY)


def evaluate(state,intent,tick,at,closed_in_cycle,account_review=None):
    """Copy and re-run real admission; discard every mismatch. No writes."""
    def refuse(reason):return None,dict(code=reason)
    if state.get('mode')!='PAPER' or state.get('ledger')!=C.LEDGER or state.get('schema')!=owner.SCHEMA:
        return refuse('LEDGER')
    if state.get('handoff'):return refuse('HANDOFF')
    if type(at)!=int:return refuse('CLOCK')
    k=intent.get('symbol');sid=intent.get('setup')
    if not isinstance(k,str) or not isinstance(sid,str):return refuse('INTENT')
    if intent.get('parent')!=state['updated'] or intent.get('revision')!=state.get('revision_sha') or not state.get('revision_sha'):
        return refuse('STALE_SNAPSHOT')
    if k in state['positions']:return refuse('SYMBOL_BUSY')
    if k in closed_in_cycle:return refuse('JUST_CLOSED')
    if len(state['positions'])>=C.SLOTS:return refuse('SLOTS')
    try:
        if not quote(tick,at):return refuse('BBO_UNAVAILABLE')
        if not state['updated']*1000<tick[0]<=at<(state['updated']+C.CYCLE_SECONDS)*1000:
            return refuse('STALE_SNAPSHOT')
        if tick[0]//3600000!=state['updated']//3600 or at//3600000!=state['updated']//3600:
            return refuse('FUNDING_BOUNDARY')
        a=exact_setup(state,k,sid)
        if not a or intent!=make_intent(state,k,sid):return refuse('STALE_SETUP')
        d=state['rows'][k]
        if at>=(d['trigger_bar']+120)*1000:return refuse('STALE_SIGNAL')
        if at>=a['expires_at']*1000:return refuse('SEQUENCE_EXPIRED')
        # The actual owner must first manage and reprice *all* other positions.
        # This prototype does not emulate funding, exits or a portfolio mark;
        # by default it refuses non-empty accounts. Only a trusted synthetic
        # fixture reconciler may certify the pre-reconciled fixture at this tick.
        if state['positions']:
            if account_review is None or account_review(deepcopy(state),at)!=account_certificate(state,at):
                return refuse('ACCOUNT_UNVERIFIED')
        work=deepcopy(state)
        work['stats']=owner.stats(work)
        scenario=exact_setup(work,k,sid)
        check=inspect_plan(work,k,scenario,tick,at)
        if check!='PRICE_OK':return refuse(check)
        model=preview(work,k,scenario,tick,at)
        if not model or model.get('setup')!=sid:return refuse('OWNER_PREVIEW_REJECTED')
        row=work['rows'][k]
        # preview() authorizes ONLY an originally native-ready, measured,
        # still-confirmed retry in its explicit WAIT_CONFIRM reason set.
        row['status']='READY'
        t,received,bid,ask=tick
        q=dict(row['quote'],bid=bid,ask=ask,price=(bid+ask)/2.,
               received=received/1000.,asof=t/1000.,via='BBO')
        feed=object.__new__(owner.Market)
        feed.now=work['updated'];feed.limited=False
        def forbidden(*args,**kwargs):
            raise AssertionError('network forbidden in offline prototype')
        feed.get=forbidden
        def fresh_book(actual_feed,symbol,original,*,after):
            # Only this exact owner, symbol and sufficiently new quote.
            if actual_feed is not feed or symbol!=k or t/1000.<after:
                return None
            return dict(q)
        ref=scenario['review_price']
        # No real I/O and no timing changes outside this offline process.
        with patch.object(owner,'refresh',side_effect=fresh_book) as refresh,patch.object(owner.time,'time',return_value=at/1000.):
            owner._admit(work,feed,{k:row},{k:q},{k:(ref['close'],ref['atr'])},
                         set(closed_in_cycle),False)
        if k not in work['positions']:
            return refuse(row.get('reason') or 'OWNER_REJECTED')
        p=work['positions'][k]
        if refresh.call_count!=1 or set(work['positions'])!=set(state['positions'])|{k}:
            return refuse('OWNER_SCOPE')
        if p['signal']['execution_review'].get('sequence')!=sid or p.get('scenario',{}).get('setup_id')!=sid:
            return refuse('OWNER_ROUTE_MISMATCH')
        if model['model']!={name:p[name] for name in model['model']}:
            return refuse('OWNER_MODEL_MISMATCH')
        # The owner's native checks are authoritative. Independently verify
        # that unrelated state has not changed before the fixture commit.
        if (work['closed']!=state['closed'] or work['start']!=state['start'] or
                any(work['positions'][x]!=position for x,position in state['positions'].items()) or
                len(work['positions'])>C.SLOTS or sum(x['risk'] for x in work['positions'].values())>C.RISK_CAP+1e-10):
            return refuse('INVARIANT')
        work['stats']=owner.stats(work)
        work['stats']['risk']=sum(x['risk'] for x in work['positions'].values())
        work['stats']['margin']=sum(x['margin'] for x in work['positions'].values())
        return work,dict(code='OPENED_FIXTURE',symbol=k,setup=sid,opened=p['opened'],
                         model=model['model'],decision_to_fill_ms=p['signal']['execution_review']['decision_to_fill_ms'],
                         refresh_calls=refresh.call_count)
    except (KeyError,TypeError,ValueError,IndexError,OverflowError,ArithmeticError):
        return refuse('MALFORMED_EVIDENCE')


class OfflineOwner:
    """One disposable ledger, exclusive file lock, one atomic commit per offer.

    No external path is accepted: even a caller providing a native snapshot
    cannot write that snapshot's source file. This is a synthetic contract.
    """
    def __init__(self,state,*,closed_in_cycle=(),account_review=None):
        self._tmp=TemporaryDirectory(prefix='moon-core10-owner-fixture-')
        self._root=Path(self._tmp.name)
        self._file=self._root/'fixture.json'
        self._lock=self._root/'owner.lock'
        self._review=account_review
        self._commit(dict(kind=FIXTURE_ONLY,state=deepcopy(state),receipts={},generation=0,
                          last_at=0,book_clock={},closed_in_cycle=sorted(set(closed_in_cycle))))

    def close(self):self._tmp.cleanup()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def read(self):
        doc=json.loads(self._file.read_text())
        if doc.get('kind')!=FIXTURE_ONLY:raise ValueError('wrong fixture envelope')
        return doc

    def _commit(self,doc):
        # Entire fixture state and receipt are one commit. Before replace no
        # ledger mutation exists; after replace the exact retry is idempotent.
        tmp=None
        try:
            with NamedTemporaryFile(mode='w',dir=self._root,delete=False) as out:
                tmp=Path(out.name)
                json.dump(doc,out,sort_keys=True,allow_nan=False,separators=(',',':'))
                out.flush();os.fsync(out.fileno())
            os.replace(tmp,self._file)
            fd=os.open(self._root,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            if tmp is not None and tmp.exists():tmp.unlink()

    def offer(self,intent,tick,at):
        if not isinstance(intent,dict) or not isinstance(tick,(list,tuple)) or len(tick)!=4:
            return dict(code='MALFORMED_EVIDENCE')
        try:rid=digest([intent,tick])
        except (TypeError,ValueError,OverflowError):return dict(code='MALFORMED_EVIDENCE')
        with self._lock.open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return dict(code='OWNER_BUSY')
            doc=self.read()
            if rid in doc['receipts']:
                return deepcopy(doc['receipts'][rid])
            k=intent.get('symbol')
            # One new observation per symbol and nondecreasing owner clock.
            # Rejections consume genuine fresh market observations too: no
            # later decision can go backwards to an older, more attractive BBO.
            fresh=False
            try:fresh=isinstance(k,str) and k in doc['state'].get('rows',{}) and quote(tick,at)
            except (TypeError,ValueError,IndexError,OverflowError):pass
            if fresh and (at<doc['last_at'] or tick[0]<=doc['book_clock'].get(k,0)):
                candidate,result=None,dict(code='NON_MONOTONIC_BBO')
            else:
                candidate,result=evaluate(doc['state'],intent,tick,at,doc['closed_in_cycle'],self._review)
                if fresh:
                    doc['book_clock'][k]=tick[0]
                    doc['last_at']=at
            result=dict(result,receipt=rid,fixture=FIXTURE_ONLY)
            if candidate is not None:doc['state']=candidate
            doc['receipts'][rid]=result
            doc['generation']+=1
            self._commit(doc)
            return deepcopy(result)


def demo():
    from test_core9b_owner import ready
    st,_,_,_=ready('Starter',1)
    st['revision_sha']=REVISION
    with OfflineOwner(st) as executor:
        intent=make_intent(st,'X','id')
        cases=[([361000,361100,99.99,100.01],364100), # stale quote
               ([365900,366000,99.99,100.01],366100), # fresh after 2 s
               ([365900,366000,99.99,100.01],368100)] # exact retry
        out=[executor.offer(intent,tick,at) for tick,at in cases]
        final=executor.read()
        print(json.dumps(dict(label=FIXTURE_ONLY,codes=[r['code'] for r in out],
                              positions=len(final['state']['positions']),
                              commits=final['generation'],duplicate_same_receipt=out[1]==out[2],
                              exchange_requests=0),sort_keys=True))


if __name__=='__main__':demo()
