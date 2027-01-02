"""Bounded, prospective recovery of delayed funding for an OPEN PAPER position.

The replay cursor remains authoritative for price decisions. Newly discovered
historical funding is accounted after this cycle's ordinary lifecycle decision,
so it cannot retroactively change a previously proposed/replayed stop.
"""
import math
import os
import zenalgo_config as C
from zenalgo_market import Market

FLAG = "MOON_LATE_FUNDING_RECONCILIATION_ENABLED"
LOOKBACK = 3600
MAX_PENDING = C.FUNDING_PAGE


def enabled():
    # An absent Actions variable expands to an empty string, also ON.
    return os.getenv(FLAG, "") in ("", "1")


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def query(p, k, feed):
    since = p["checked"]
    opened = p.get("opened", since)
    cutoff = max(opened-1, since-LOOKBACK)
    # One existing funding page / same GET URL. Optional overlap may be
    # truncated, but native coverage validation must still be satisfied.
    if type(feed) is Market:
        return feed.settlements(k, cutoff, required_since=since)
    return feed.settlements(k, cutoff)


class Recovery:
    """Deduplicate provider rows and retain only bounded unresolved receipts."""
    def __init__(self, p, rows, now):
        self.since = p["checked"]
        self.opened = p.get("opened", self.since)
        self.now = now
        self.pending = {}
        self.timely = []
        self.late = []
        old = p.get("funding_recovery", {})
        self.overflow = bool(old.get("overflow"))
        self.invalid = bool(old.get("invalid_timestamp"))
        booked = {}
        for ev in p["funding_events"]:
            at, rate = ev.get("at"), ev.get("rate")
            if finite(at) and int(at)==at:
                booked.setdefault(int(at),set()).add(rate if finite(rate) else None)

        groups = {}
        conflicts = set()
        invalid_rates = set()
        unverified = set()
        fresh_valid = set()
        for ev in old.get("pending", []):
            at, rate = ev.get("at"), ev.get("rate")
            if not self.valid_at(at):
                continue
            at = int(at)
            if ev.get("reason") in ("RATE_CONFLICT", "BOOKED_RATE_CONFLICT"):
                conflicts.add(at)
            if ev.get("reason")=="RATE_UNKNOWN":
                unverified.add(at)
            if finite(rate):
                groups.setdefault(at,set()).add(rate)
            else:
                groups.setdefault(at,set())
        for at, rate in rows:
            if not finite(at) or int(at)!=at:
                self.invalid = True
                continue
            if not self.valid_at(at):
                continue
            at = int(at)
            if not finite(rate):
                invalid_rates.add(at)
                groups.setdefault(at,set())
            else:
                groups.setdefault(at,set()).add(rate)
                fresh_valid.add(at)
        for at, rates in sorted(groups.items()):
            if at in booked:
                if at in conflicts or rates-booked[at] or at in invalid_rates:
                    self.remember(at,None,"BOOKED_RATE_CONFLICT")
                continue
            if at in conflicts or len(rates)>1:
                self.remember(at,None,"RATE_CONFLICT")
                continue
            if (not rates or at in invalid_rates or
                (at in unverified and at not in fresh_valid)):
                # A single malformed duplicate is not a validated rate.
                self.remember(at,next(iter(rates),None),"RATE_UNKNOWN")
                continue
            rate = next(iter(rates))
            if at<=self.since:
                self.late.append((at,rate))
            else:
                self.timely.append((at,rate))

    def valid_at(self, at):
        return (finite(at) and int(at)==at and self.opened<=at<=self.now)

    def remember(self, at, rate, reason):
        self.pending[at] = dict(at=at, rate=rate, reason=reason)

    def finish(self, p, k, feed, replay, closed=None):
        # A newly discovered late receipt pertains only to an interval that
        # this open position survived. Never touch a historical closed ledger.
        eligible=[(at,rate) for at,rate in self.late if closed is None or at<=closed]
        end=feed.now//60*60
        bars=list(replay)
        if eligible:
            # Full scan normally already validated C.MINUTE_HISTORY closed
            # M1s. Never make a new live price GET for funding recovery.
            if type(feed) is Market:
                bars.extend(feed.minute_batches.get((k,end),()))
            else:
                wanted=min(at//60*60 for at,_ in eligible)
                if 0<end-wanted<=C.MINUTE_HISTORY*60:
                    try:
                        bars.extend(feed.bars(k,60,(end-wanted)//60))
                    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
                        pass
        prices={}
        for b in bars:
            if type(b.t)==int and b.t%60==0 and b.t<end and finite(b.o) and b.o>0:
                prices.setdefault(b.t,set()).add(b.o)
        for at, rate in eligible:
            minute=at//60*60
            candidates=prices.get(minute,set())
            if len(candidates)!=1:
                self.remember(at,rate,"PRICE_UNKNOWN")
                continue
            price=next(iter(candidates))
            charge=p["side"]*p["qty"]*price*rate
            if not finite(charge):
                self.remember(at,rate,"PRICE_UNKNOWN")
                continue
            p["funding"]+=charge
            p["funding_events"].append(dict(at=at,rate=rate,cost=charge,late=True,
                                            price=price,price_minute=minute))
            if os.getenv("MOON_FUNDING_SOURCE_ENABLED")=="1":
                p["funding_events"][-1].update(price_source="M1_OPEN",settlement_price_status="MODELLED")
            # Apply accounting delta after the authoritative replay/fast close.
            if closed is None:
                p["unrealized"]-=charge
            else:
                p["net"]-=charge
        pending=[self.pending[at] for at in sorted(self.pending)
                 if closed is None or at<=closed]
        if len(pending)>MAX_PENDING:
            self.overflow=True
            pending=pending[-MAX_PENDING:]
        if pending or self.overflow or self.invalid:
            p["funding_recovery"]=dict(pending=pending,overflow=self.overflow,
                                       invalid_timestamp=self.invalid)
        else:
            p.pop("funding_recovery",None)
