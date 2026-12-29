"""Single-owner attribution, no simulated duplicate trades and no history reset."""
from zenalgo_suite import SYSTEMS
from zenalgo_audit import summary

def performance(state):
    track=state.setdefault("attribution",{})
    def names(p):
        sig=p.get("signal") or {}
        return sig.get("system") or "Legacy",sig.get("family") or "Legacy"
    def group(items,key):
        result={}
        closed=state["closed"]; active=list(state["positions"].values())
        labels=sorted(set(items)|{names(p)[key] for p in closed+active})
        for name in labels:
            trades=sorted((p for p in closed if names(p)[key]==name),key=lambda p:p["closed"])
            opened=[p for p in active if names(p)[key]==name]
            nets=[p["net"] for p in trades]
            win=sum(x for x in nets if x>0); loss=-sum(x for x in nets if x<0)
            pnl=sum(nets); mark=pnl+sum(p["unrealized"] for p in opened)
            peak=drawdown=curve=0.
            for val in nets:
                curve+=val; peak=max(peak,curve); drawdown=max(drawdown,peak-curve)
            cache=track.setdefault(str(key)+":"+name,dict(peak=peak,mdd=drawdown))
            cache["peak"]=max(cache["peak"],peak,mark)
            cache["mdd"]=max(cache["mdd"],drawdown,cache["peak"]-mark)
            result[name]=dict(trades=len(nets),open=len(opened),wins=sum(x>0 for x in nets),
                              wr=100*sum(x>0 for x in nets)/len(nets) if nets else None,
                              pf=win/loss if loss else "∞" if win else None,net=pnl,
                              equity_pnl=mark,mdd=cache["mdd"],realized_mdd=drawdown)
            result[name].update(summary(trades))
        return result
    return dict(systems=group(SYSTEMS,0),families=group(("TV","CV","PBV"),1),asof=state["updated"])
