from statistics import mean
from math import sqrt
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


def vwap(bars):
    groups = {k:periods(bars,k) for k in "DWM"}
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
