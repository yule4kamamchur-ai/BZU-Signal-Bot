"""Causal entry caps based on marked PAPER equity, not the initial balance.
No forced liquidation or retroactive resizing. Existing reservations are retained.
"""
from __future__ import annotations
import math
SLOTS=('oil','cm','metal')

def equity(book, initial=100.):
    try:
        realised=float(book.get('archived',{}).get('net',0.))+sum(float(h['net_usd']) for k in book.get("_v167_slots",SLOTS) for h in book.get(k+'_history',[]))
        opened=sum(float((book.get(k+'_active') or {}).get('pnl_usd',0.)) for k in book.get("_v167_slots",SLOTS))
        return initial+realised, initial+realised+opened
    except (TypeError,ValueError,KeyError,OverflowError):
        # An incomplete accounting record cannot authorize more exposure.
        return float('nan'),float('nan')

def limits(book, initial=100., pct=3., leverage=5., *, flex=False, resize=False):
    if not all(math.isfinite(float(x)) and x>0 for x in (initial,pct,leverage)) or pct>5 or leverage>5:
        raise ValueError('Invalid v16.5 risk policy')
    balance,marked=equity(book,initial)
    # Do not spend unrealised gains or increase the original absolute risk cap.
    capital=max(0.,min(initial,balance,marked)) if all(math.isfinite(x) for x in (balance,marked)) else 0.
    return {'deposit_usdt':capital,'risk_pct':pct,'risk_usd':capital*pct/100.,'notional_usd':capital*leverage,
            'equity_usdt':marked if math.isfinite(marked) else None,'balance_usdt':balance if math.isfinite(balance) else None,
            'risk_policy':'EQUITY_CAPPED','flex_allocation':flex,'resize_request':resize,'max_leverage':leverage}
