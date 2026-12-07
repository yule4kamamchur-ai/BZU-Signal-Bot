"""One explicitly requested PAPER cash/session reset, never an exchange order.
Keep complete historical/learning rows in the normal book; reset only cash and
presentation counters. Ordinary scans cannot initiate a reset.
"""
from copy import deepcopy
import math
import os
import mexc_universe_v1718 as universe
import mexc_manual_v17165 as manual

KEY = 'v172_financial_session'
RESET_ID = 'PAPER_CLEAN_START_20261207'
FIELDS = ('trades','wins','net_usd','net_r','gross_profit','gross_loss')


def requested():
    return os.getenv('BZU_PAPER_FINANCIAL_RESET','false').lower() == 'true'


def session_history(book, history):
    s=book.get(KEY)
    return [h for h in history if h['closed_ts']>s['started_ts']] if s else history


def _totals(book, history):
    vals=[float(h['net_usd']) for h in history]; a=book.get('archived',{})
    return dict(trades=len(vals)+a.get('trades',0),wins=sum(v>0 for v in vals)+a.get('wins',0),net_usd=sum(vals)+a.get('net',0),gross_profit=sum(max(v,0) for v in vals)+a.get('gross_profit',0),gross_loss=sum(max(-v,0) for v in vals)+a.get('gross_loss',0))


def attempt(sc, book, data, now):
    """Run after normal chronological advancement. All-or-nothing on a copy.
    Quote-proxy manual settlements reuse the existing PAPER cost calculation.
    Never count an administrative cancellation as an unfilled trading sample.
    """
    import mexc_profit_v168 as p
    if book.get(KEY,{}).get('id') == RESET_ID:
        return {'status':'ALREADY_RESET'}
    # Validate every remaining OPEN position before changing anything.
    for a in p.positions(book):
        if a.get('phase') == 'PENDING_LIMIT':continue
        r=data.get(a['symbol'],({},))[0]
        try:
            bid,ask=float(r['bid']),float(r['ask']);ts=int(r['quote_ts'])
            if a.get('phase')!='OPEN' or r.get('quote_valid') is not True or not(0<=now-ts<=30000 and ts>=max(int(a['opened_ts']),int(a.get('processed_until_ts',0)))) or not(math.isfinite(bid) and math.isfinite(ask) and 0<bid<=ask):
                raise ValueError('quote')
        except (KeyError,TypeError,ValueError,OverflowError):
            return {'status':'WAITING_FRESH_QUOTE','symbol':a['symbol']}
    if not any(x[0].get('analysis_fresh') for x in data.values()) or not any(x[0].get('quote_valid') is True and 0<=now-int(x[0].get('quote_ts') or 0)<=30000 for x in data.values()):
        return {'status':'WAITING_FRESH_QUOTE'}
    b=deepcopy(book); cancelled=[]; settled=[]
    for a in list(p.positions(b)):
        k=p.slot(a['symbol']); ak=k+'_active'; hk=k+'_history'
        if a.get('phase')=='PENDING_LIMIT':
            cancelled.append({'reason':'ADMIN_PAPER_SESSION_RESET','quality':'ADMIN_CANCEL','ts':now,'record':deepcopy(a)})
            b[ak]=None
            continue
        base=data[a['symbol']][0]; n=len(b.get(hk,[]))
        # This is an internal, owner-requested session operation, NOT an issue.
        # Use the established manual quote path and remove the internal sentinel.
        req=dict(issue=0,symbol=a['symbol'],opened_ts=a['opened_ts'],trade_id=a.get('trade_id') or a.get('signal_id'),requested_ts=int(base['quote_ts']),actor='PAPER_FINANCIAL_RESET')
        sc._advance_single_slot(k,sc._slot_group(base['cluster']),{'instruments':[deepcopy(base)]},b,now_ms=now,advance_only=True,manual_request=req)
        if b.get(ak) or len(b.get(hk,[]))!=n+1:
            return {'status':'WAITING_FRESH_QUOTE','symbol':a['symbol']}
        h=b[hk][-1]
        if h.get('manual_request_id')==0:
            h.pop('manual_request_id');h['reason_ua']='Фінансовий перезапуск PAPER';h['financial_reset_id']=RESET_ID
        settled.append({'symbol':a['symbol'],'exit':h['exit'],'net_usd':h['net_usd'],'reason':h['reason']})
    assert not p.positions(b)
    hist=p.rows(b,'_history'); totals=_totals(b,hist)
    bal,eq=p.account_equity(b)
    if not(math.isfinite(bal) and math.isfinite(eq) and math.isfinite(totals['net_usd'])):
        raise ValueError('Cannot reset invalid PAPER accounting')
    b[KEY]=dict(id=RESET_ID,started_ts=now,baseline=totals,asset_baseline=universe.asset_stats(b,hist),origin_baseline=manual.origin_stats(b,hist,totals['trades'],totals['wins'],totals['net_usd']),prior_capital=deepcopy(b.get(p.CAPITAL_KEY)),prior_balance_usdt=bal,prior_peak_usdt=b.get('peak'),prior_mdd_usdt=b.get('mdd'),prior_cycles=b.get('cycles',0),prior_admissions=b.get('admissions',0),closed=settled,cancelled=cancelled)
    b[p.CAPITAL_KEY]=dict(effective_ts=now,starting_balance_usdt=p.INITIAL_BALANCE,pre_upgrade_realised_usdt=totals['net_usd'],cash_adjustment_usdt=p.INITIAL_BALANCE-bal,prior_peak_usdt=b.get('peak',p.INITIAL_BALANCE),prior_mdd_usdt=b.get('mdd',0.))
    b['peak']=p.INITIAL_BALANCE;b['mdd']=0.
    book.clear();book.update(b)
    return {'status':'RESET_DONE','closed':len(settled),'cancelled':len(cancelled),'prior_balance_usdt':round(bal,2),'started_ts':now}


def present(book, summary, history, now):
    """Derive session stats by subtracting the saved all-time baseline.
    This remains correct when old/new rows move to the existing cold archives.
    Learning still reads the unchanged all-time history and evidence.
    """
    s=book.get(KEY)
    if not s:return
    h=session_history(book,history);t=_totals(book,history);base=s['baseline']
    n=t['trades']-base['trades'];w=t['wins']-base['wins'];net=round(t['net_usd']-base['net_usd'],2)
    gp=max(0.,t['gross_profit']-base['gross_profit']);gl=max(0.,t['gross_loss']-base['gross_loss'])
    cut=max(now-7*86400000,s['started_ts']+1);covered=book.get('archived_last_closed_ts',0)<cut
    summary.update(started_ts=s['started_ts'],cycles=book.get('cycles',0)-s['prior_cycles'],admissions=book.get('admissions',0)-s['prior_admissions'],trades=n,wins=w,wr_pct=100*w/n if n else None,pf=gp/gl if gl else None,realised_usdt=net,policy_realised_usdt=net,recent_closed=sorted(h,key=lambda x:x['closed_ts'],reverse=True)[:3],weekly_closed_usdt=round(sum(x['net_usd'] for x in h if x['closed_ts']>=cut),2) if covered else None,weekly_full=covered and s['started_ts']<=now-7*86400000,financial_session={'id':s['id'],'started_ts':s['started_ts'],'starting_balance_usdt':summary['initial_deposit'],'prior_history_preserved':True})
    for sym,a in summary['asset_stats'].items():
        old=s['asset_baseline'].get(sym,{})
        for k in FIELDS:a[k]=round(a[k]-old.get(k,0),8)
        a['wr_pct']=100*a['wins']/a['trades'] if a['trades'] else None
        a['pf']=a['gross_profit']/a['gross_loss'] if a['gross_loss']>0 else None
    for origin,a in summary['close_origin_stats'].items():
        old=s['origin_baseline'].get(origin,{})
        for k in ('trades','wins','net_usd'):a[k]=round(a[k]-old.get(k,0),2)
