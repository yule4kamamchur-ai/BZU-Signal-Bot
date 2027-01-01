"""Conservative offline execution *model* for source-audited recorded BBO.

Never promotes declared coverage to provider truth. A separate source audit
must verify raw bytes, clocks, sequence and effective schedule/spec history.
No production entrypoint and no fallback to chart OHLCV, current ticker or
zero funding. A gap/ambiguous event freezes unresolved reservations; no later
hypothetical profits are computed after it. Multiple assets share one book.
"""
from collections import Counter
from copy import deepcopy
from math import isfinite

import zenalgo_config as C
from zenalgo_engine import size, exit_value
from zenalgo_fast import apply, quote
from .execution_evidence import numeric, spec_ok, DIGEST, SHA


class Hold(ValueError):pass


def _require(ok,why):
    if not ok:raise Hold(why)


def _ms(x):return type(x) is int and x>0


def _hash(x):return isinstance(x,str) and bool(DIGEST.fullmatch(x))


def verified_spec(spec,t):
    """Validate supplied effective-dated receipt; no lookup of today's rules."""
    return (isinstance(spec,dict) and spec_ok(spec) and _hash(spec.get('digest')) and
            all(_ms(spec.get(k)) for k in ('effective_from','effective_to','known_ms')) and
            spec['effective_from']<=t<spec['effective_to'] and spec['known_ms']<=t)


class RecordedBook:
    def __init__(self,coverage,*,cutoff_ms,initial=C.START):
        # A later manifest may *certify* absence retrospectively; it must not
        # supply future rates, prices, selection or order decisions. Funding
        # rates and marks only enter when their original received event arrives.
        _require(_ms(cutoff_ms) and numeric(initial) and initial>0,'CLOCK_OR_CAPITAL')
        _require(isinstance(coverage,dict) and set(coverage)==set(C.SYMBOLS),'FUNDING_COVERAGE')
        for symbol,r in coverage.items():
            _require(isinstance(r,dict) and _hash(r.get('digest')) and
                all(_ms(r.get(k)) for k in ('start','end','verified_ms')) and
                r['start']<r['end']<=r['verified_ms']<=cutoff_ms and
                isinstance(r.get('due'),(tuple,list)) and all(_ms(t) and r['start']<=t<r['end'] for t in r['due']) and
                list(r['due'])==sorted(set(r['due'])),'FUNDING_COVERAGE')
        self.coverage=deepcopy(coverage);self.cutoff=cutoff_ms;self.initial=initial
        self.positions={};self.closed=[];self.books={};self.seen=set();self.candidates=set();self.settled=set();self.last=0
        self.rejected=Counter();self.peak=initial;self.mdd=0.;self.maxrisk=0.;self.status='READY';self.reason=None

    def _clock(self,t):
        _require(_ms(t) and self.last<t<=self.cutoff,'NONMONOTONIC_OR_FUTURE_EVENT')
        self.last=t

    def _active(self):
        return [p for p in self.positions.values()]

    def _account(self):
        net=sum(p['net'] for p in self.closed); held=self._active()
        balance=self.initial+net-sum(p['entry_fee']+p['funding'] for p in held)
        equity=self.initial+net+sum(p['unrealized'] for p in held)
        margin=sum(p['margin'] for p in held);risk=sum(p['risk'] for p in held)
        return dict(balance=balance,equity=equity,margin=margin,free=min(balance,equity)-margin,risk=risk)

    def _mark(self):
        # Mark-to-market drawdown on observed complete quote states only.
        a=self._account();self.peak=max(self.peak,a['equity']);self.mdd=max(self.mdd,self.peak-a['equity']);self.maxrisk=max(self.maxrisk,a['risk'])

    def _covered(self,symbol,t):
        r=self.coverage[symbol];_require(r['start']<=t<r['end'],'FUNDING_COVERAGE_BOUNDARY')

    def _due(self,t,except_event=None):
        for k,p in self.positions.items():
            self._covered(k,t)
            for due in self.coverage[k]['due']:
                if p['opened_ms']<due<=t and (k,due) not in self.settled and (k,due)!=except_event:raise Hold('SETTLEMENT_NOT_AVAILABLE')

    def _reject(self,why):
        self.rejected[why]+=1
        return why

    def _hold(self,why):
        self.status='CENSORED_HOLD';self.reason=why
        return self.reason

    def _native_book(self,event):
        k=event['symbol'];spec=event['spec'];tick=event['tick'];t=event['checked_ms'];seq=event['seq'];epoch=event['epoch']
        _require(k in C.SYMBOLS and event['source']=='MEXC_WS_BBO_RECORDED' and _hash(event.get('digest')) and isinstance(epoch,str) and bool(epoch) and type(seq) is int and seq>=0,'BOOK_SOURCE')
        _require(isinstance(tick,(tuple,list)) and len(tick)==4 and quote(tick,t),'BOOK_CLOCK')
        ex,recv,bid,ask=tick
        _require(verified_spec(spec,ex),'SPEC_INVALID')
        last=self.books.get(k)
        # Sequence is a source-audited event sequence, not manufactured from
        # snapshots. A 2-second heartbeat is a necessary gap bound only.
        if last:
            _require(epoch==last['epoch'] and seq==last['seq']+1 and last['tick'][0]<ex and last['tick'][1]<=recv,'SEQUENCE_GAP_OR_DUPLICATE')
            if k in self.positions:_require(ex-last['tick'][0]<=C.WATCH_MAX_AGE_MS,'BBO_PATH_GAP')
        self._covered(k,ex)
        return dict(spec,bid=bid,ask=ask,price=(bid+ask)/2),tick

    def event(self,event):
        """Consume one immutable owner-visible event in receipt order.

        Candidate decisions belong to the quote on which they were submitted.
        The caller freezes original route qualification and rank; this model
        only replays the economic/position layer, never creates signals.
        """
        if self.status!='READY':return self.reason
        original=deepcopy(self.__dict__)
        try:
            eid=event['id'];t=event['checked_ms'];kind=event['kind']
            _require(isinstance(eid,str) and eid and eid not in self.seen,'DUPLICATE_EVENT')
            self._clock(t); self.seen.add(eid)
            if kind=='FUNDING':
                self._funding(event);self._mark();return 'FUNDING_RECORDED'
            _require(kind=='QUOTE','UNSUPPORTED_EVENT')
            q,tick=self._native_book(event);k=event['symbol'];self._due(t)
            # A quote crossing the settlement timestamp at the same clock has
            # no certified order. Funding event must precede subsequent quote.
            _require(tick[0] not in self.coverage[k]['due'] or k not in self.positions,'SETTLEMENT_QUOTE_TIE')
            # Before consuming any new point, check other held clocks. This
            # preserves portfolio mark/risk consistency without stale re-use.
            for sk,p in self.positions.items():
                if sk!=k:_require(t-self.books[sk]['tick'][0]<=C.WATCH_MAX_AGE_MS,'HELD_MARK_STALE')
            self.books[k]=deepcopy(event)
            closed_here=False
            if k in self.positions:
                p=self.positions[k]; ex=tick[0]
                _require(p['opened_ms']<ex,'PRE_ENTRY_QUOTE')
                _require(p['entry_spec']['contract']==q['contract'],'CONTRACT_MULTIPLIER_CHANGED')
                tr=event.get('trail'); known=event.get('trail_known_ms')
                _require(numeric(tr) and _ms(known) and known<=ex,'TRAIL_UNAVAILABLE_OR_FUTURE')
                # Native fast simulation; executable side handling, adverse
                # SL gap, TP cross, BE/profit lock use exact current BBO.
                action=apply(p,q,tick,tr)
                if action and action['terminal']:
                    p['model_closed_known_ms']=t;p['model_terminal_basis']='RECORDED_BBO_MODEL'
                    self.closed.append(deepcopy(p));del self.positions[k];closed_here=True
                else:p['unrealized']=exit_value(p,q['price'],q)[2]
            candidates=event.get('candidates',[])
            _require(isinstance(candidates,list),'CANDIDATE_RECORDS')
            for c in candidates:self._enter(k,c,q,tick,t,closed_here)
            self._mark();return 'QUOTE_MODELED'
        except Hold as exc:
            self.__dict__.clear();self.__dict__.update(original);return self._hold(str(exc))
        except (KeyError,IndexError,TypeError,ValueError,OverflowError,ArithmeticError):
            self.__dict__.clear();self.__dict__.update(original);return self._hold('MALFORMED_EVENT')

    def _funding(self,event):
        symbol=event['symbol'];due=event['settled_ms'];known=event['received_ms'];now=event['checked_ms']
        _require(symbol in C.SYMBOLS and event['source']=='MEXC_SETTLEMENT_RECORDED' and _hash(event.get('digest')) and
            _ms(due) and _ms(known) and due<=known<=now and due in self.coverage[symbol]['due'] and
            (symbol,due) not in self.settled and numeric(event.get('rate')) and numeric(event.get('mark')) and event['mark']>0,
            'SETTLEMENT_RECEIPT')
        self._due(now,except_event=(symbol,due));p=self.positions.get(symbol)
        _require(all(now-self.books[k]['tick'][0]<=C.WATCH_MAX_AGE_MS for k in self.positions),'HELD_MARK_STALE')
        if p:
            _require(p['opened_ms']<due and self.books[symbol]['tick'][0]<due,'SETTLEMENT_ORDER')
            # Same event cannot be charged twice; use original settlement mark.
            cost=p['side']*p['qty']*event['mark']*event['rate'];p['funding']+=cost
            p['funding_events'].append(dict(at=due/1000,rate=event['rate'],cost=cost))
            p['unrealized']-=cost
        self.settled.add((symbol,due))

    def _enter(self,k,c,q,tick,t,closed_here):
        cid=c['candidate_id']; d=c['decision_known_ms']; ex=tick[0]
        _require(isinstance(cid,str) and cid and _ms(d) and d<=ex<=t and c.get('symbol')==k and _hash(c.get('decision_digest')) and isinstance(c.get('revision'),str) and bool(SHA.fullmatch(c['revision'])),'CANDIDATE_CLOCK_OR_ID')
        if cid in self.candidates:return self._reject('DUPLICATE_CANDIDATE')
        self.candidates.add(cid)
        if closed_here or k in self.positions:return self._reject('SAME_SYMBOL_OR_CLOSE')
        if len(self.positions)>=C.SLOTS:return self._reject('SLOTS')
        if ex in self.coverage[k]['due'] or t in self.coverage[k]['due']:return self._reject('ENTRY_SETTLEMENT_TIE')
        self._due(t)
        a=self._account();plan=dict(side=c['side'],sl=c['sl'],tp=c['tp'],risk_target=c.get('risk_target',C.RISK_TARGET))
        _require(type(plan['side']) is int and plan['side'] in (-1,1) and all(numeric(plan[x]) and plan[x]>0 for x in ('sl','tp','risk_target')) and C.RISK_MIN<=plan['risk_target']<=C.RISK_MAX,'CANDIDATE_GEOMETRY')
        p=size(plan,q,a['free'])
        if not p:return self._reject(plan.get('reject','SIZE'))
        if p['risk']+a['risk']>C.RISK_CAP+1e-10:return self._reject('RISK_CAP')
        p.update(symbol=k,candidate_id=cid,opened=t/1000,opened_ms=t,entry_book=deepcopy(tick),entry_spec={x:q[x] for x in ('contract','step','tick','fee','effective_from','effective_to','known_ms','digest')},
                 unrealized=exit_value(p,q['price'],q)[2],model_basis='RECORDED_BBO_MODEL')
        self.positions[k]=p;return 'MODELED_ADMISSION'

    def result(self):
        # Never present a frozen incomplete book as profitable full backtest.
        incomplete=bool(self.positions) or self.status!='READY' or not self.seen
        a=self._account();closed=[dict(id=p['candidate_id'],symbol=p['symbol'],side=p['side'],entry=p['entry'],exit=p['exit'],net=p['net'],reason=p['reason'],known_ms=p['model_closed_known_ms']) for p in self.closed]
        return dict(scope='RECORDED_BBO_PAPER_MODEL_NOT_EXCHANGE_EXECUTION',status=self.status,reason=self.reason,
                    closed_prefix=closed,open_right_censored=sorted(self.positions),rejected=dict(self.rejected),
                    realized_prefix_net=sum(p['net'] for p in self.closed),
                    flat_processed_prefix_net=None if incomplete else a['balance']-self.initial,
                    observed_prefix_mdd=self.mdd if self.seen else None,
                    full_net=None,full_mdd=None,final_source_watermark='UNPROVEN',max_observed_reserved_risk=self.maxrisk,
                    venue_completeness='REQUIRES_INDEPENDENT_SOURCE_AUDIT')
