"""Read-only projection. Gate settings are sampled by the cycle, never inferred."""
import math
from zenalgo_defensive import FLAG_NAMES

START=1798796455  # 2027-01-01 11:40:55 Europe/Kyiv
LEDGER='bzu-paper-20261229-01'


def number(x):
    return type(x) in (int,float) and math.isfinite(x)


def vector(flags):
    if (isinstance(flags,dict) and set(flags)==set(FLAG_NAMES) and
            all(type(flags[name]) is bool for name in FLAG_NAMES)):
        return [flags[name] for name in FLAG_NAMES]


def classify(p):
    opened=p.get('opened')
    if type(opened) is not int or opened<=0:
        return 'unknown'
    if opened<START:
        return 'prior'
    sig=p.get('signal')
    proof=sig.get('defensive_admission') if isinstance(sig,dict) else None
    if not isinstance(proof,dict):
        return 'unknown'
    at=proof.get('evaluated_at')
    flags=vector(proof.get('flags'))
    if (not number(at) or at<START or math.ceil(at)!=opened or flags is None
            or proof.get('reasons')!=[] or type(p.get('side')) is not int
            or type(proof.get('side')) is not int or p['side'] not in (1,-1)
            or proof['side']!=p['side']):
        return 'unknown'
    return 'btc' if flags==[True,False,False] else 'other'


def project(s,flags):
    if (s.get('mode')!='PAPER' or s.get('ledger')!=LEDGER
            or type(s.get('updated')) is not int or s['updated']<START
            or s['stats']['trades']!=len(s['closed'])):
        return None
    closed=[]
    opened=unknown=other=0
    seen=set()
    for is_open,items in [(False,s['closed']),(True,s['positions'].values())]:
        for p in items:
            identity=p['symbol'],p['opened']
            if identity in seen:
                return None
            seen.add(identity)
            kind=classify(p)
            if kind=='btc':
                if is_open:
                    opened+=1
                elif (number(p.get('closed')) and p['closed']>=p['opened']
                      and number(p.get('net'))):
                    closed.append(p['net'])
                else:
                    unknown+=1
            elif kind=='unknown':
                unknown+=1
            elif kind=='other':
                other+=1
    return dict(start=START,scan=s['updated'],flags=vector(flags),closed=len(closed),
                opened=opened,net=math.fsum(closed) if closed else None,other=other,unknown=unknown)


def attach(display,state,flags):
    try:
        result=project(state,flags)
        if result is not None:
            display['zen']['paper_cohort']=result
    except (KeyError,AttributeError,TypeError,ValueError,ArithmeticError):
        # Incomplete data must not stop the ledger writer.
        return
