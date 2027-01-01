"""CORE10.2 guarded authoritative position replay. No exchange client or writer.

A same-owner fixture must provide the *complete* causal closed-minute and
funding prefix actually being consumed; a fresh BBO by itself cannot advance
the canonical replay cursor. Hosted source/settlement integration is absent.
"""
from dataclasses import dataclass
import math
import os

from zenalgo_delta import Bar
from zenalgo_fast import quote

FLAG='MOON_FAST_OWNER_MANAGEMENT_ENABLED'


def enabled():
    return os.environ.get('MOON_FAST_OWNER_ENABLED')=='1' and os.environ.get(FLAG)=='1'


def finite(value):
    try:return type(value) in (int,float) and math.isfinite(value)
    except (OverflowError,TypeError):return False


@dataclass(frozen=True)
class ReplayEvidence:
    symbol:str
    opened:int
    checked:int
    bars:tuple
    bars_known_ms:int
    settlements:tuple
    funding_known_ms:int
    funding_through:int
    funding_complete:bool
    frontier:object=None


class OwnerReplayFeed:
    """One symbol, immutable validated prefix, exact observed exchange cursor.

    Constructor accepts only explicit evidence from the same owner. It never
    performs a GET and refuses a missing/incomplete/forward-known frontier.
    """
    def __init__(self,k,p,tick,at,evidence):
        if not enabled() or type(evidence) is not ReplayEvidence:
            raise ValueError('OWNER_REPLAY_EVIDENCE')
        if (not quote(tick,at) or type(p.get('opened'))!=int or type(p.get('checked'))!=int or
                p['opened']<=0 or p['checked']<=0 or evidence.symbol!=k or
                evidence.opened!=p['opened'] or evidence.checked!=p['checked'] or
                tick[0]<=max(p['opened']*1000,p['checked']*1000,p.get('owner_last_bbo_ms',0)) or
                tick[1]<p.get('owner_last_received_ms',0)):
            raise ValueError('OWNER_REPLAY_CURSOR')
        from zenalgo_owner_frontier import enabled as frontier_enabled, verify as verify_frontier
        if frontier_enabled():verify_frontier(k,p,tick,at,evidence)
        self.now=tick[0]//1000
        self._tick=tuple(tick);self._at=at;self._k=k;self._opened=p['opened'];self._checked=p['checked']
        # Production funding cadence/source completeness is not established
        # for crossing an hour. Same-hour fixture only; hand back at boundary.
        if self.now//3600!=p['checked']//3600 or at//3600000!=self.now//3600:
            raise ValueError('OWNER_FUNDING_BOUNDARY')
        self._start=max((p['opened']+59)//60*60,p['checked']//60*60)
        self._count=max(0,(self.now//60*60-self._start)//60)
        if (type(evidence.bars)!=tuple or len(evidence.bars)!=self._count or
                type(evidence.bars_known_ms)!=int or not 0<evidence.bars_known_ms<=at):
            raise ValueError('OWNER_BAR_FRONTIER')
        for i,b in enumerate(evidence.bars):
            if (type(b) is not Bar or type(b.t)!=int or b.t!=self._start+i*60 or
                    (b.t+60)*1000>evidence.bars_known_ms or (b.t+60)*1000>tick[0] or
                    not all(finite(x) for x in (b.o,b.h,b.l,b.c,b.v)) or b.v<0 or
                    not 0<b.l<=min(b.o,b.c)<=max(b.o,b.c)<=b.h):
                raise ValueError('OWNER_BAR_FRONTIER')
        if (evidence.funding_complete is not True or type(evidence.funding_through)!=int or
                evidence.funding_through!=self.now or type(evidence.funding_known_ms)!=int or
                not self.now*1000<=evidence.funding_known_ms<=at or type(evidence.settlements)!=tuple):
            raise ValueError('OWNER_FUNDING_FRONTIER')
        existing=p.get('funding_events')
        if not isinstance(existing,list):raise ValueError('OWNER_FUNDING_HISTORY')
        last=0;total=0.
        for r in existing:
            stamp=r['at'];rate=r['rate'];cost=r['cost']
            if (type(stamp)!=int or not p['opened']<stamp<=p['checked'] or stamp<=last or
                    not finite(rate) or not finite(cost)):
                raise ValueError('OWNER_FUNDING_HISTORY')
            last=stamp;total+=cost
        if not finite(p.get('funding')) or not math.isclose(total,p['funding'],rel_tol=1e-9,abs_tol=1e-9):
            raise ValueError('OWNER_FUNDING_HISTORY')
        frontier=p['checked']
        for item in evidence.settlements:
            if type(item)!=tuple or len(item)!=2:raise ValueError('OWNER_SETTLEMENT')
            stamp,rate=item
            if (type(stamp)!=int or not frontier<stamp<=self.now or stamp==p['opened'] or stamp*1000>=tick[0] or
                    not finite(rate)):
                raise ValueError('OWNER_SETTLEMENT')
            frontier=stamp
        self._bars=evidence.bars;self._settlements=evidence.settlements
        self.bars_known_at=evidence.bars_known_ms/1000.

    def accepts(self,k,p,tick,at):
        return (enabled() and k==self._k and p.get('opened')==self._opened and
                p.get('checked')==self._checked and tuple(tick)==self._tick and at==self._at and
                quote(tick,at) and self.now==tick[0]//1000)

    def settlements(self,k,since):
        if k!=self._k or since!=self._checked:raise ValueError('OWNER_REPLAY_SCOPE')
        return list(self._settlements)

    def bars(self,k,seconds,count):
        if k!=self._k or seconds!=60 or count!=self._count:raise ValueError('OWNER_REPLAY_SCOPE')
        return list(self._bars)
