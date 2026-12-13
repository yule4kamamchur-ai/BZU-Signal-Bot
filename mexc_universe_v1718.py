"""Atlas v17.1.8 universe migration. PAPER only; no new exposure on retired symbols."""
import math

ACTIVE_SYMBOLS=('SOL_USDT','LINK_USDT','LTC_USDT','APT_USDT','ORDI_USDT','SUI_USDT','NEAR_USDT')
# Preserve the historical Asset-DNA classification for retired ATOM records.
NEW_SYMBOLS=('SUI_USDT','NEAR_USDT','ATOM_USDT')
RETIRED_SYMBOLS=('XPT_USDT','UKOIL_USDT','ATOM_USDT')
SUSPENDED_RESEARCH_SYMBOLS=('UKOIL_USDT','ATOM_USDT')


def slots(book, active_slots):
    # The slot index is also the accounting index, NOT just the scan universe.
    prefix=active_slots[0].split('_',1)[0]+'_' if active_slots else ''
    known=[k[:-8] for k in book if prefix and k.startswith(prefix) and k.endswith('_usdt_history')]
    known.extend(k[:-7] for k in book if prefix and k.startswith(prefix) and k.endswith('_usdt_active'))
    return list(dict.fromkeys([*book.get('_v167_slots',[]),*active_slots,*known]))


def _contains_retired(row):
    if isinstance(row,dict):
        return row.get('symbol') in RETIRED_SYMBOLS or any(_contains_retired(v) for v in row.values() if isinstance(v,(dict,list)))
    if isinstance(row,list):return any(_contains_retired(v) for v in row)
    return False


def retire(memory, now):
    """Preserve complete unfinished research payloads outside learner queues.
    Cancel unfilled PAPER orders administratively. Preserve open retired research
    as suspended snapshots; never invent a close or remove a primary open trade.
    Safe to repeat. No financial outcomes or training labels are synthesized.
    """
    archived=memory.setdefault('v1718_retired_research',{})
    books=memory.get('parallel_v164',{}).get('books',{})
    def move(owner, field, stream):
        pending=owner.get(field,{})
        if not isinstance(pending,dict):return
        for key,row in list(pending.items()):
            if not _contains_retired(row):continue
            archived.setdefault(stream,{})[key]={'retired_ts':now,'reason':'ADMIN_SYMBOL_RETIRED','record':row}
            del pending[key]
    for name in ('opportunity_ledger','geometry_research_book','execution_shadow_v162','slot_opportunity_v1622'):
        move(memory.get(name,{}),'pending',name)
    for name,book in [('legacy',memory),*books.items()]:
        move(book,'v168_probes',name+'_probes')
        move(book.get('v1715_exit_comparison',{}),'active',name+'_exit_comparison')
        for key,a in list(book.items()):
            if not key.endswith('_active') or not isinstance(a,dict) or a.get('symbol') not in RETIRED_SYMBOLS or a.get('phase')!='PENDING_LIMIT':continue
            archived.setdefault(name+'_unfilled',{})[str(a.get('trade_id') or a.get('signal_id') or key)+':'+str(a.get('placed_ts'))]={'retired_ts':now,'reason':'ADMIN_SYMBOL_RETIRED','record':a}
            book[key]=None
    # Research and legacy retired positions must not force ongoing market requests.
    # Preserve the entire unfinished record; the primary account is drain-only if
    # a retired position actually exists when this migration is installed.
    def suspend(owner, field, stream):
        row=owner.get(field)
        if not isinstance(row,dict) or row.get('symbol') not in SUSPENDED_RESEARCH_SYMBOLS:return
        key=str(row.get('trade_id') or row.get('signal_id') or field)+':'+str(row.get('placed_ts') or row.get('opened_ts'))
        archived.setdefault(stream,{})[key]={'retired_ts':now,'reason':'ADMIN_SYMBOL_SUSPENDED_OPEN','record':row}
        owner[field]=None
    for name,book in [('legacy',memory),*books.items()]:
        if name=='V168_PROFIT_5_7':continue
        for key in list(book):
            if key.endswith('_active'):suspend(book,key,name+'_suspended_open')
    for name,book in list(memory.items()):
        if not isinstance(book,dict):continue
        ps=book.get('positions')
        if isinstance(ps,dict):
            for sym in SUSPENDED_RESEARCH_SYMBOLS:
                if sym in ps:
                    suspend(ps,sym,name+'_suspended_open')
                    if ps.get(sym) is None:ps.pop(sym,None)
    return {name:len(v) for name,v in archived.items()}


def add_stats(dest,history):
    for h in history:
        sym=h.get('symbol')
        if not sym:continue
        v=float(h['net_usd']); r=float(h.get('net_r') or 0)
        d=dest.setdefault(sym,dict(trades=0,wins=0,net_usd=0.,net_r=0.,gross_profit=0.,gross_loss=0.))
        d['trades']+=1;d['wins']+=int(v>0);d['net_usd']+=v;d['net_r']+=r;d['gross_profit']+=max(v,0);d['gross_loss']+=max(-v,0)
    return dest


def asset_stats(book, history):
    from copy import deepcopy
    d=add_stats(deepcopy(book.get('v1718_archived_asset_stats',{})),history)
    for sym in (*ACTIVE_SYMBOLS,*RETIRED_SYMBOLS):
        d.setdefault(sym,dict(trades=0,wins=0,net_usd=0.,net_r=0.,gross_profit=0.,gross_loss=0.))
    complete=sum(x['trades'] for x in book.get('v1718_archived_asset_stats',{}).values())==book.get('archived',{}).get('trades',0)
    for sym,x in d.items():
        x.update(active=sym in ACTIVE_SYMBOLS,wr_pct=100*x['wins']/x['trades'] if x['trades'] else None,pf=x['gross_profit']/x['gross_loss'] if x['gross_loss'] else None,complete=complete)
    return d


def adaptive_profile(symbol, five, hour, bid, ask, now):
    """Only the three new assets get a new geometry policy. Closed observed ATR
    and current two-sided spread, not fixed assumed prices or fabricated depth.
    Structural stop still requires a confirmed H1 pivot. The upper bound
    expands only for these symbols in higher observed volatility (max 5%).
    """
    from mexc_direction import contiguous,scale
    if symbol not in NEW_SYMBOLS:return None
    five=[b for b in five if b.ts+300000<=now];hour=[b for b in hour if b.ts+3600000<=now]
    if not (0<bid<=ask and math.isfinite(ask) and contiguous(five,300000,16) and contiguous(hour,3600000,16) and 0<=now-(five[-1].ts+300000)<300000 and 0<=now-(hour[-1].ts+3600000)<3600000):return None
    mid=(bid+ask)/2; a5=scale(five); ah=scale(hour)
    if not (a5>0 and ah>0 and math.isfinite(a5) and math.isfinite(ah)):return None
    spread=(ask-bid)/mid; hvol=ah/mid; mvol=a5/mid
    # Research defaults, bounded; do not enlarge a stop to satisfy cash sizing.
    floor=max(.012,min(.018,.75*hvol)); ceiling=max(.030,min(.050,1.20*hvol))
    limit=min(.0015,max(.0003,.20*mvol))
    return dict(policy='V17181_ADAPTIVE_ATR_SPREAD',atr_m5_pct=mvol*100,atr_h1_pct=hvol*100,spread_bps=spread*10000,spread_limit_bps=limit*10000,liquidity_ok=spread<=limit,stop_min=floor,stop_max=ceiling,offset_atr=max(.50,min(.80,.55+spread/max(mvol,1e-12))),spread_proxy=True)
