"""One atomic, restartable PAPER cycle. No account, keys or order API."""
import argparse, os
from zenalgo_core import flow_review, refresh, final_plan
from zenalgo_route_retry import newer_alternatives
from zenalgo_data import enrich, load_watch, read_tape
from zenalgo_evidence import evidence, record as record_evidence
from zenalgo_fast import verified, reconcile
from zenalgo_v3 import observe, manage_thesis, link, transition, quality
from math import ceil
from zenalgo_credit import credited, reconcile as apply_credit
from zenalgo_timeline import between,account
from zenalgo_audit import research, mark_excursions, dimensions
from dataclasses import replace, astuple
import json
from pathlib import Path
import time
import fcntl
import zenalgo_config as C
from zenalgo_delta import Bar
from zenalgo_market import Market
from zenalgo_engine import analyze, manage, size, exit_value
from zenalgo_trend import macro
from zenalgo_frames import frames,spot as spot_bars


SCHEMA = "zenalgo-paper-1"


def fresh():
    return dict(ledger=C.LEDGER,schema=SCHEMA,start=C.START,positions={},closed=[],prior={},profiles={},
                used={},peak=C.START,mdd=0.,updated=0)


def stats(state):
    closed = [p["net"] for p in state["closed"]]
    active = list(state["positions"].values())
    balance = C.START+sum(closed)-sum(p["entry_fee"]+p["funding"] for p in active)
    equity = C.START+sum(closed)+sum(p["unrealized"] for p in active)
    peak = state["peak"] = max(state["peak"],equity)
    state["mdd"] = max(state["mdd"],peak-equity)
    wins = [x for x in closed if x>0]
    loss = -sum(x for x in closed if x<0)
    cash = credited(state)
    return dict(balance=balance+cash,equity=equity+cash,pnl=equity-C.START,mdd=state["mdd"],
                wr=100*len(wins)/len(closed) if closed else None,
                pf=sum(wins)/loss if loss else ("∞" if wins else None),
                trades=len(closed),free=min(balance,equity)+cash-sum(p["margin"] for p in active))


def snapshot(d):
    return {key:d.get(key) for key in ("market_state","core","execution_review","entry_flow","data_quality","trend","macro","flow","oi","channel","zone",
                                       "proof","system","family","engine","abc","target_source","net_rr","price","near","daily","bar","status","reason","reject","geometry","trigger_bar","grid","sl","tp")}


def advance(p,k,q,feed,trail,manual,fast=(),prior_trail=None,*,owner_tick=None,owner_at_ms=None):
    from zenalgo_close_chronology import enabled as chronology_enabled, record as record_chronology
    want_chronology=chronology_enabled()
    owner_mode=owner_tick is not None or owner_at_ms is not None
    if owner_mode:
        from zenalgo_owner_management import OwnerReplayFeed,enabled as management_enabled
        if (not management_enabled() or type(feed) is not OwnerReplayFeed or manual or fast or
                not feed.accepts(k,p,owner_tick,owner_at_ms)):
            raise ValueError("owner replay not authorized")
        # Preserve real original executable BBO, never a stale midpoint.
        q=dict(q,bid=owner_tick[2],ask=owner_tick[3],price=sum(owner_tick[2:])/2)
    def owner_clock():
        if owner_mode:return owner_at_ms/1000.
        return time.time() if type(feed) is Market else feed.now
    def annotate_terminal(basis,**details):
        record_chronology(p,basis,owner_clock(),**details)
    since = p["checked"]
    start_clock=time.monotonic()
    pending = [(at,rate) for at,rate in feed.settlements(k,since)
               if at>=p.get('opened',since)]
    if type(feed) is Market:
        from zenalgo_owner_frontier import native_enabled, native_guard
        if native_enabled():native_guard(feed,k,p,pending)
        feed.funding_ms[k]=round(1000*(time.monotonic()-start_clock),2)
    # Revisit the previous, then-unfinished minute, except the entry minute.
    start = max((p.get("opened",since)+59)//60*60, since//60*60)
    count = (feed.now//60*60-start)//60
    bars = feed.bars(k,60,count) if count>0 else []
    bars_known_at=(feed.bars_known_at if owner_mode else owner_clock()) if want_chronology and count>0 else None
    if len(bars)!=max(0,count):
        raise ValueError("incomplete position replay")
    x = q["price"]
    # The entry minute is never replayed as a whole. Only post-fill quotes qualify.
    early=[e for e in fast if e['tick'][0]<min(start,feed.now//60*60)*1000]
    if early and reconcile(p,q,early,prior_trail):
        if want_chronology:annotate_terminal('VERIFIED_BBO',event=(p.get('fast_events') or [None])[-1])
        return True
    for b in bars+[Bar(feed.now,x,x,x,x,0)]:
        while pending and pending[0][0]<=b.t:
            at,rate = pending.pop(0)
            charge = p["side"]*p["qty"]*b.o*rate
            p["funding"] += charge
            p["funding_events"].append(dict(at=at,rate=rate,cost=charge))
        current = b.t==feed.now
        minute=b.t//60*60
        actions=[e for e in fast if e['tick'][0]//60000==minute//60]
        old=p['sl']
        saved=p.pop('fast_partial',None) if not current else None
        if saved and saved[0]==minute:
            old=saved[1]
            # Never apply the later protected level to a pre-upgrade low/high.
            if (b.l<=old if p['side']>0 else b.h>=old):
                p.update(sl=old,stop_reason=saved[2])
                actions=[]
        previous_reason=p['stop_reason']
        if actions and reconcile(p,q,actions,prior_trail,None if current else b):
            if want_chronology:annotate_terminal('VERIFIED_BBO',event=(p.get('fast_events') or [None])[-1])
            return True
        if old!=p['sl']:
            if current:
                previous=p.get('fast_partial')
                # Optional same-owner replay never overwrites the earliest
                # pre-upgrade SL of this minute with a newer protected SL.
                preserve=(os.environ.get('MOON_FAST_OWNER_ENABLED')=='1' and
                          os.environ.get('MOON_FAST_OWNER_MANAGEMENT_ENABLED')=='1' and
                          isinstance(previous,list) and len(previous)==3 and previous[0]==minute)
                if not preserve:p['fast_partial']=[minute,old,previous_reason]
            else:
                # Only later quotes or this close can hit the upgraded stop.
                b=replace(b,o=b.c,l=b.c) if p['side']>0 else replace(b,o=b.c,h=b.c)
        last_close = b.t+60 == feed.now//60*60
        if current and owner_mode:
            # Native closed bars and settlement prefix have already run above.
            # Exactly one apply on the direct executable quote. No subsequent
            # midpoint manage or normal snapshot guard on this same point.
            from zenalgo_fast import apply
            previous=p['sl'];previous_reason=p['stop_reason']
            event=apply(p,q,owner_tick,trail)
            p['owner_last_bbo_ms']=owner_tick[0]
            p['owner_last_received_ms']=owner_tick[1]
            p['checked']=feed.now
            if event:
                p.setdefault('fast_events',[]).append(event)
                if event['terminal']:
                    if want_chronology:annotate_terminal('VERIFIED_BBO',event=event)
                    return True
                saved=p.get('fast_partial')
                if p['sl']!=previous and not (isinstance(saved,list) and len(saved)==3 and saved[0]==minute):
                    p['fast_partial']=[minute,previous,previous_reason]
            # apply deliberately returns no event on a midpoint-only TP.
            # Even then the held mark must reflect this exact real BBO.
            p['unrealized']=exit_value(p,q['price'],q)[2]
            mark_excursions(p,Bar(owner_tick[0]/1000.,q['price'],q['price'],q['price'],q['price'],0))
            continue
        if current and os.environ.get('MOON_SNAPSHOT_BBO_PROTECTION')=='1':
            from zenalgo_position_review import snapshot_protection
            guarded=snapshot_protection(p,q,b,time.time() if type(feed) is Market else feed.now,
                                        manual=manual)
            if guarded is True:
                if want_chronology:annotate_terminal('SNAPSHOT_BBO',quote=q)
                return True
            if guarded is False:
                mark_excursions(p,b)
                continue
        if manage(p,q,b,trail if last_close else None,manual and current,
                  protect=not current):
            if want_chronology:
                if current:annotate_terminal('SNAPSHOT_MARK',quote=q)
                else:annotate_terminal('M1_INTERVAL',bar=b,bars_known_at=bars_known_at)
            return True
        mark_excursions(p,b)
    p["checked"] = feed.now
    return False


def cycle(state, feed, manual=None, *, handoff=False):
    if state.get("schema")!=SCHEMA or state["start"]!=C.START or feed.now<=state["updated"]:
        raise ValueError("wrong ledger or non-monotonic cycle")
    positions = state["positions"]
    if type(feed) is Market:feed.funding_ms={}
    if manual and manual not in positions:
        raise ValueError("no active position")
    data = {k:feed.bars(k) for k in C.SYMBOLS}
    for k in ("BTC_USDT","ETH_USDT"):
        data[k] = feed.bars(k,count=C.MACRO_LOOKBACK+1)
    market = macro({k:[x.c for x in bars[-C.MACRO_LOOKBACK-1:]] for k,bars in data.items()})
    stable=spot_bars(feed,"USDC_USDT").get(feed.now//60*60-60)
    quotes = feed.quotes()
    rows = {}
    candles = {}
    bounds = {}
    returns={k:100*(v[-1].c/v[-C.MACRO_LOOKBACK-1].c-1) for k,v in data.items()}
    moni={}
    for k in C.SYMBOLS:
        prior=state["prior"].get(k,{})
        old=prior.get("oi",0)
        change=100*(quotes[k]["oi"]/old-1) if old and 0<feed.now-prior.get("ts",0)<=C.MAX_OI_GAP else None
        recent=data[k][-C.VECTOR_LOOKBACK-1:-1]
        avg=sum(b.v for b in recent)/len(recent)
        moni[k]=dict(oi_pct=change,relative_volume=data[k][-1].v/avg if avg else None,
                     valid=change is not None,side=(1 if quotes[k]["price"]>prior.get("price",0) else -1 if quotes[k]["price"]<prior.get("price",0) else 0) if change is not None and change>0 else 0)
    for k in C.SYMBOLS:
        q = quotes[k]
        bars = [replace(b,v=b.v*q["contract"]) for b in data[k]]
        obs = state.setdefault("optional",{}).get(k)
        if obs and obs["bar"]==bars[-1].t and obs["spot"] is not None:
            spot,tape = obs["spot"],obs["tape"]
        else:
            spot,tape = feed.optional(k,bars[-1],q["contract"])
            state["optional"][k] = dict(bar=bars[-1].t,spot=spot,tape=tape)
        try:
            frame=frames(feed,k,q["contract"],state.setdefault("calendar",{}).setdefault(k,{}))
        except (OSError,ValueError,KeyError,IndexError,TypeError):
            if feed.limited:
                raise
            feed.fallback.append(k+":M1_unavailable")
            frame=dict(m1=[],m15=[],now=feed.now)
        frame["stable"]=stable.c if stable else None
        frame["symbol"]=k
        frame["market_breadth"]=dict(returns=returns,moni=moni)

        d = analyze(bars,q,state["prior"].get(k),market,state["profiles"].setdefault(k,{}),spot,tape,frame)
        state["prior"][k] = dict(price=q["price"],oi=q["oi"],ts=feed.now)
        d["quote"] = q
        candles[k]=frame["m1"]
        enrich(state,k,d,frame,bars,q,feed)
        if d.get("suite"):
            from zenalgo_visual import projection
            projection(d,frame,state.get("rows",{}).get(k,{}))
            d["suite"]["intermediate"]=between(bars,d,frame,state.get("updated"))
        for candidate in d.get("suite",{}).get("candidates",[]):
            regime=d["engine"]["sides"][str(candidate["side"])]["regime"]
            plan=dict(candidate,risk_target=regime["risk"])
            projected=size(plan,q,C.START)
            candidate.update(net_rr=plan.get("net_rr"),cost_r=plan.get("cost_r"),reject=plan.get("reject"))
            if projected:
                candidate.update(entry=projected["entry"],sl=projected["sl"],tp=projected["tp"],
                                 risk_usdt=projected["risk"],reward_usdt=exit_value(projected,projected["tp"],q)[2])

        decision=time.time() if type(feed) is Market else feed.now
        if type(feed) is Market and d.get('suite'):
            d['suite']['visual']['samples'][-1][0]=ceil(decision)
        if d.get('suite'):
            from zenalgo_five_market_proof import attach as attach_five_market_sources
            attach_five_market_sources(state,k,d,frame,feed,decision)
            from zenalgo_events import journal as record_events
            record_events(state,k,d,frame,decision)
        observe(state,k,d,frame,decision)
        evidence(state,k,d)
        if d.get('suite'):
            d['core']=flow_review(d)
            bounds[k]=(frame['m1'][-1].c,frame['atr'])
            tape=d['suite']['tape']
            measured=tape['valid'] and not tape.get('disputed') and tape['at']==d['trigger_bar']+60
            from zenalgo_receipts import exact_minute,flow_quality
            d['entry_flow']=dict(exact_m1=exact_minute(tape,d['trigger_bar']+60),
                quality=flow_quality(tape,d['trigger_bar']+60),source='DEALS' if measured else 'OHLCV_PROXY',
                delta=tape['delta'] if measured else tape['proxy'],at=tape['at'],spot_delta=tape.get('spot_delta'),
                trades=tape.get('trades'),coverage=tape.get('coverage'),via=tape.get('via'),
                mtf={name:v['ohlc'] for name,v in d['suite']['mtf'].items()
                     if v.get('valid') and v['asof']<=decision})
        vw,profile = d["vwap"],d["profile"]
        d["daily"] = dict(open=vw["daily_open"],monday=vw["monday"],pct=profile["daily_pct"])
        def nearest(items):
            return min(items,key=lambda z:abs(z["price"]-q["price"]),default=None)
        d["near"] = dict(vein=vw["vein"],vwap=nearest([dict(name=u,price=x)
            for u,x in vw["anchors"].items()]+vw["history"]),
            npoc=nearest([i for i in profile["naked"] if i["name"]=="nPOC"]))
        d["chart"] = [astuple(b)[:5] for b in bars[-C.CHART_LENGTH:]]
        rows[k] = d
    if feed.limited:
        raise RuntimeError("429 cooldown")
    closed = set()
    for k,p in list(positions.items()):
        d = rows[k]
        trail = d["vwap"]["anchors"]["D"]-p["side"]*C.ATR_BUFFER*d["atr"]
        fast=verified(state,k,feed.now)
        parent=state.get('rows',{}).get(k)
        prior_trail=parent['vwap']['anchors']['D']-p['side']*C.ATR_BUFFER*parent['atr'] if fast else None
        if advance(p,k,quotes[k],feed,trail,manual==k,fast,prior_trail):
            if p.get('scenario'):transition(p['scenario'],'CLOSED',p['closed'])
            state["closed"].append(positions.pop(k))
            closed.add(k)
        else:
            manage_thesis(p,d,d["data_quality"]["decision_timestamp"])
    _admit(state,feed,rows,quotes,bounds,closed,handoff)
    from zenalgo_checks import record
    from zenalgo_v3 import count_funnel
    count_funnel(state,rows,feed.now)
    record(state,rows,feed.now)
    account(state,rows,feed.now)
    record_evidence(state,rows,feed.now)
    research(state,rows,candles,feed)
    state["handoff"]=handoff
    state["revision_sha"]=os.environ.get("GITHUB_SHA")
    if os.environ.get('MOON_FAST_OWNER_ENABLED')=='1':
        # The actual scan owner's just-closed set, not inferred from historic
        # exit timestamps (replayed exits can predate this scan).
        state['fast_owner_scan']=dict(parent=feed.now,revision=state['revision_sha'],
                                      closed_in_cycle=sorted(closed))
    state["limits"]=dict(rr=C.MIN_NET_RR,cap=C.RISK_CAP,target=C.RISK_TARGET,leverage=C.LEVERAGE,
                         readiness=C.READY_SCORE,gap=C.DIRECTION_GAP)
    # Apply once after the normal cycle. Only the authorized main PAPER scan
    # may create a receipt. All subsequent readers honor it unconditionally.
    if (type(feed) is Market and not handoff and not manual and
            os.getenv("GITHUB_REF") == "refs/heads/main" and
            os.getenv("GITHUB_JOB") == "scan" and
            os.getenv("MOON_CREDIT_20270101") == "1"):
        apply_credit(state, feed.now, stats(state)["balance"])
    state.update(expected=len(C.SYMBOLS),slots=C.SLOTS,interval=C.CYCLE_SECONDS,updated=feed.now,rows=rows,stats=stats(state),
                 health=dict(requests=feed.calls,http429=feed.limited,fallback=feed.fallback))
    from zenalgo_performance import performance
    state["system_stats"]=performance(state)
    state["system_stats"]["groups"]=dimensions(state["closed"])
    state["stats"]["risk"]=sum(a["risk"] for a in positions.values())
    state["stats"]["margin"]=sum(a["margin"] for a in positions.values())
    return state


def _admit(state,feed,rows,quotes,bounds,closed,handoff,*,owner_clock=None,owner_book=None):
    """One cycle owner, after settlements and exits. Never called by the observer.

    Optional CORE10.1 owner injection: only a trusted same-owner transaction
    may provide an already-received book and real clock. No Fixture shortcut.
    Existing scan callers use the unchanged refresh/time path.
    """
    if owner_clock is not None or owner_book is not None:
        if (os.environ.get('MOON_FAST_OWNER_ENABLED')!='1' or type(feed) is not Market or
                not callable(owner_clock) or not callable(owner_book)):
            raise ValueError("fast owner admission not authorized")
    clock=owner_clock if owner_clock is not None else time.time
    book=owner_book if owner_book is not None else refresh
    positions=state['positions']
    def readiness(pair):
        engine=pair[1].get("engine",{})
        return max(engine.get("long",0),engine.get("short",0))
    for k,d in sorted(rows.items(),key=readiness,reverse=True):
        trigger=d.get("trigger_bar",d["bar"])
        setup=d.get("setup_bar",trigger)
        newer=newer_alternatives(d,state["used"].get(k),trigger)
        if k in positions:
            d.update(status="IN_TRADE")
        elif d["status"]=="READY":
            if handoff:
                d.update(status="WAIT_CONFIRM",reason="HANDOFF")
                continue
            at=clock() if type(feed) is Market else feed.now
            if type(feed) is Market:
                d['owner_timing']=dict(queue_ms=round(1000*(at-d['data_quality']['decision_timestamp'])))
            if type(feed) is Market and quality(d,at)['quality']!='OK':
                d.update(status="WAIT_CONFIRM",reason="DATA_QUALITY")
            elif k in closed or (state["used"].get(k)==setup and not newer):
                d.update(status="WAIT_CONFIRM",reason="USED")
            elif feed.now-trigger-(60 if "trigger_bar" in d else C.BAR_SECONDS)>C.SIGNAL_AGE:
                d.update(status="WAIT_CONFIRM",reason="STALE_SIGNAL")
            elif len(positions)>=C.SLOTS:
                d.update(status="WAIT_CONFIRM",reason="SLOTS")
            else:
                free=stats(state)["free"]
                entry_quote=quotes[k]
                if type(feed) is Market:
                    start_clock=time.monotonic()
                    entry_quote=book(feed,k,entry_quote,after=d['data_quality']['decision_timestamp'])
                    d['owner_timing']['refresh_ms']=round(1000*(time.monotonic()-start_clock),2)
                    if feed.limited:raise RuntimeError("429 cooldown")
                    at=clock()
                    if k not in bounds or quality(d,at)['quality']!='OK':
                        d.update(status="WAIT_CONFIRM",reason="DATA_QUALITY");continue
                    p,why=final_plan(state,k,d,entry_quote,free,at,*bounds[k])
                    if not p:
                        d.update(status="WAIT_CONFIRM",reason=why);continue
                    d['execution_review']['owner_timing']=dict(d['owner_timing'])
                    setup=d["setup_bar"]
                else:p = None if newer is not None else size(d,entry_quote,free)
                if not p:
                    for alt in (newer if newer is not None else d.get("alternatives",[])):
                        if state["used"].get(k)==alt.get("setup_bar"):
                            continue
                        candidate=size(alt,quotes[k],free)
                        if candidate:
                            d.update(alt)
                            p=candidate
                            setup=d.get("setup_bar",trigger)
                            break

                if p and sum(a["risk"] for a in positions.values())+p["risk"]>C.RISK_CAP+1e-10:
                    d.update(status="WAIT_CONFIRM",reason="RISK_CAP")
                    continue
                if p:
                    if type(feed) is Market:
                        d['data_quality']['execution_timestamp']=at
                    p.update(symbol=k,opened=ceil(at),entry_cycle=feed.now,checked=feed.now,signal=snapshot(d))
                    e=d.get('engine',{})
                    p["signal"].update(regime=e.get("sides",{}).get(str(p["side"]),{}).get("regime",{}).get("mode"),
                                       session="+".join(e.get("sessions",{})) or "OTHER")
                    p["unrealized"] = exit_value(p,(entry_quote["ask"]+entry_quote["bid"])/2,entry_quote)[2]
                    link(state,k,p,d,at)
                    positions[k] = p
                    state["used"][k] = setup
                    d["status"] = "IN_TRADE"
                else:
                    d.update(status="WAIT_CONFIRM",reason=d.get("reject","SIZE_OR_COST"))


def run_fast_owner(root, **contract):
    """Explicit same-owner adapter; no observer or hosted workflow invokes it.

    The fixture publication lease and account barriers are validated by the
    runtime adapter. Existing run()/cycle() behavior is unchanged.
    """
    if os.environ.get('MOON_FAST_OWNER_ENABLED')!='1':
        return dict(status='OFF',checks=0,receipts=[])
    from zenalgo_fast_owner import run_window
    return run_window(root,**contract)


def dump(path,obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,allow_nan=False,ensure_ascii=False,separators=(",",":"))+"\n")
    tmp.replace(path)


def run(root, smoke=False, manual=None, *, handoff=False):
    root.mkdir(parents=True,exist_ok=True)
    file = root/"zenalgo_state.json"
    with (root/".lock").open("w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if smoke:
            from zenalgo_fixture import Fixture
            if file.exists():
                raise ValueError("use an empty directory for smoke")
            feed = Fixture()
        else:
            feed = Market(int(time.time()))
        if not file.exists() and not smoke and os.environ.get('GITHUB_JOB') in ('scan','continue-paper'):
            raise ValueError("PAPER ledger missing; refusing implicit reset")
        state = json.loads(file.read_text()) if file.exists() else fresh()
        if not smoke and state.get("mode","PAPER")!="PAPER":
            raise ValueError("fixture is not a PAPER ledger")
        if state.get("ledger") != C.LEDGER:
            raise ValueError("unexpected ledger, preserving existing history")
        cooldown = root/".cooldown"
        if not smoke and cooldown.exists() and time.time()<float(cooldown.read_text()):
            raise RuntimeError("429 cooldown")
        try:
            load_watch(root,state)
            if not smoke:
                feed.tape_root=root
                feed.rolling=read_tape(root,time.time())
                feed.book_path=root/'.book'
                if os.environ.get('GITHUB_JOB')=='continue-paper':
                    from zenalgo_warm import restore
                    restore(root,state['updated'],feed)
            prior=state['updated']
            previous_job=state.get('health',{}).get('job_key')
            cycle(state,feed,manual,handoff=handoff)
            if not smoke:
                job='/'.join(os.getenv(v,'') for v in ('GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT','GITHUB_JOB'))
                state['health'].update(job_key=job,job_changed=previous_job!=job if previous_job else None,
                    cycle_seconds=feed.now-prior if prior else None,funding_ms=feed.funding_ms,
                    preloaded_h1=len(feed.closed_hours),
                    prefetch_seconds=feed.warm_seconds,scan_seconds=round(time.time()-feed.now,3))
        finally:
            if feed.limited:
                cooldown.write_text(str(time.time()+C.COOL_OFF))
        state["mode"] = "FIXTURE" if smoke else "PAPER"
        from zenalgo_adapter import export, journal
        journal(state)
        display, events = export(state)
        dump(root/"multi_scanner_state.json",display)
        dump(root/"multi_scanner_events.json",events)
        dump(file,state)
        print(json.dumps(dict(mode=state["mode"],assets=len(state["rows"]),**state["stats"],
                              **state["health"]),ensure_ascii=False))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir",type=Path,default=Path("runtime"))
    parser.add_argument("--smoke",action="store_true")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--manual",choices=C.SYMBOLS)
    mode.add_argument("--handoff",action="store_true")
    args = parser.parse_args()
    run(args.dir,args.smoke,args.manual,handoff=args.handoff)
