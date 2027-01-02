from statistics import mean
import os
from math import sqrt, isfinite
import zenalgo_config as C
from zenalgo_profile import periods, historical, utc


def weighted(bars):
    prices = [(b.h+b.l+b.c)/3 for b in bars]
    vol = sum(b.v for b in bars)
    if not vol:
        raise ValueError("zero VWAP volume")
    mid = sum(p*b.v for p,b in zip(prices,bars))/vol
    variance = sum(b.v*(p-mid)**2 for p,b in zip(prices,bars))/vol
    return mid,variance


def daily_trail(row, side):
    # A missing anchor disables only a new VWAP lock, never an existing stop.
    anchor = row["vwap"]["anchors"]["D"]
    return None if anchor is None else anchor-side*C.ATR_BUFFER*row["atr"]


def vwap(bars, frames=None):
    groups = {k:periods(bars,k) for k in "DWM"}
    if os.getenv("MOON_VWAP_FAILSAFE_ENABLED") == "1":
        current = {}
        for unit, windows in groups.items():
            window = windows[-1]
            total = sum(b.v for b in window)
            if total > 0 and isfinite(total) and all(b.v >= 0 for b in window):
                moments = weighted(window)
                if all(map(isfinite, moments)):
                    current[unit] = moments
        # The available M1 batch may be a truncated suffix. A zero tail
        # does not invalidate positive volume in earlier closed H1s.
        # Do not substitute an earlier UTC day or an unfinished M1 for missing
        # current-day data. A conflict requires complete elapsed-day coverage.
        prior_day = False
        minute_scope = None
        if frames is not None:
            day = frames["now"]//86400*86400
            cutoff = frames["now"]//60*60
            minutes = [b for b in frames.get("m1", ()) if day <= b.t and b.t+60 <= cutoff]
            if not any(b.v > 0 for b in minutes):
                complete = (len(minutes) == (cutoff-day)//60 and
                            all(b.t == day+i*60 for i,b in enumerate(minutes)))
                if bars[-1].t < day:
                    prior_day = True
                    current.clear()
                    minute_scope = "NO_CURRENT_H1"
                elif not minutes:
                    minute_scope = "NO_CLOSED_M1"
                elif complete and "D" in current:
                    # Entire elapsed day is zero in M1, yet H1 reports positive
                    # volume. Neither source can establish a reliable daily lock.
                    current.pop("D", None)
                    minute_scope = "H1_M1_CONFLICT"
                else:
                    minute_scope = "ZERO_DAY" if complete else "PARTIAL_ZERO"
                # Missing positive M1 data rules out new geometry that would
                # otherwise fall back to an unrelated rolling 24-hour range.
                # The independently valid H1 D anchor remains usable for the
                # existing H1-derived trail when M1 coverage is only partial.
        if len(current) != len(groups) or minute_scope is not None:
            monday = [] if prior_day else [b for b in groups["W"][-1] if utc(b).weekday()==0]
            result = dict(status="UNKNOWN", anchors={u:current[u][0] if u in current else None for u in groups},
                          vein=None, sd=None, bands=[], history=[],
                          daily_open=None if prior_day else groups["D"][-1][0].o,
                          monday=[min(b.l for b in monday),max(b.h for b in monday)] if monday else [])
            if minute_scope is not None:
                result["minute_scope"] = minute_scope
            return result
    else:
        current = {k:weighted(g[-1]) for k,g in groups.items()}
    vein = mean(v for v,_ in current.values())
    sd = sqrt(mean(var+(v-vein)**2 for v,var in current.values()))
    history = []
    for day in groups["D"][1:-1][-C.NAKED_DAYS:]:
        if any(b.v for b in day):
            history.append(historical("VWAP",weighted(day)[0],
                                      [b for b in bars if b.t>day[-1].t]))
    monday = [b for b in groups["W"][-1] if utc(b).weekday()==0]
    return dict(anchors={k:v for k,(v,_) in current.items()}, vein=vein, sd=sd,
                bands=[vein+sign*i*sd for i in C.VEIN_BANDS for sign in (-1,1)],
                history=history, daily_open=groups["D"][-1][0].o,
                monday=[min(b.l for b in monday),max(b.h for b in monday)] if monday else [])
