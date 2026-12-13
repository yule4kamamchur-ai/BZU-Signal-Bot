"""Lossless cold archives for diagnostic streams and rows evicted by existing caps.
Never read cold data in live decisions. Never change the existing learning windows.
Archive chunks are immutable, content-addressed, and referenced only after atomic write.
"""
from __future__ import annotations
import gzip, hashlib, json, math, os, re, tempfile
from pathlib import Path
from contextvars import ContextVar
from functools import wraps

KEY='v1716_storage'
STAGE='_v1716_archive_staging'
ARCHIVE='research_archive'
_ACTIVE=ContextVar('v1716_archive_active',default=False)

def archival_cycle(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        token=_ACTIVE.set(True)
        try:return fn(*args,**kwargs)
        finally:_ACTIVE.reset(token)
    return wrapped


def dumps(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False)


def size(obj):
    return len(dumps(obj).encode('utf-8'))


def stage(book, stream, rows):
    if rows and _ACTIVE.get():
        book.setdefault(STAGE,{}).setdefault(stream,[]).extend(rows)


def _write_chunk(memory, directory, stream, rows, fields=None):
    if not rows:return
    manifest=memory.setdefault(KEY,{'version':1,'streams':{}})
    meta=manifest['streams'].setdefault(stream,{'count':0,'chunks':[]})
    start=meta['count']
    obj={'stream':stream,'start':start,'rows':rows}
    if fields is not None:obj['fields']=list(fields)
    raw=dumps(obj).encode('utf-8'); digest=hashlib.sha256(raw).hexdigest()
    safe=re.sub(r'[^a-zA-Z0-9_-]','_',stream)
    filename=f'{safe}-{start:012d}-{digest[:16]}.json.gz'
    directory.mkdir(parents=True,exist_ok=True)
    dest=directory/filename
    if dest.exists():
        if hashlib.sha256(gzip.decompress(dest.read_bytes())).hexdigest()!=digest:
            raise ValueError('Archive chunk integrity mismatch')
    else:
        fd,tmp=tempfile.mkstemp(prefix='.archive-',suffix='.tmp',dir=directory)
        try:
            with os.fdopen(fd,'wb') as f:
                f.write(gzip.compress(raw,compresslevel=6,mtime=0));f.flush();os.fsync(f.fileno())
            os.replace(tmp,dest)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    meta['chunks'].append({'file':filename,'start':start,'count':len(rows),'sha256':digest})
    meta['count']+=len(rows)


def archive_diagnostics(memory, directory):
    """Keep recent diagnostic samples only. Both are write-only in live algorithms.
    Pre-cycle call prevents the old rolling limits from deleting pre-upgrade data.
    Batch to avoid rewriting a growing archive on each GitHub cycle.
    """
    # Same maximum hot counts (767 observations / 255 samples), but larger
    # batches reduce new archive-file and manifest overhead. Existing chunks
    # are immutable; read_stream supports different chunk lengths.
    streams=[(memory.get('opportunity_ledger',{}),'observations','opportunity_observations',128,640,None),
             (memory.get('parallel_v164',{}),'samples','microstructure_samples',64,192,memory.get('parallel_v164',{}).get('sample_fields'))]
    for book,key,name,keep,batch,fields in streams:
        rows=book.get(key,[]);n=max(0,(len(rows)-keep)//batch*batch)
        if n:
            _write_chunk(memory,directory,name,rows[:n],fields)
            del rows[:n]
        if key=='samples' and key in book:
            book['sample_bytes']=sum(len(json.dumps(x))+12 for x in rows)


def flush_staged(memory,directory):
    # Staged records travel with their transactional book; failed model updates
    # cannot commit archived outcomes. Existing caps still apply to hot evidence.
    groups=[('legacy',memory),('opportunity',memory.get('opportunity_ledger',{}))]
    groups.extend(('paper_'+name,b) for name,b in memory.get('parallel_v164',{}).get('books',{}).items())
    for prefix,book in groups:
        for key,rows in list(book.get(STAGE,{}).items()):
            # Small staging buffer avoids a new file for each individual close.
            n=len(rows)//128*128
            if n:
                _write_chunk(memory,directory,prefix+'_'+key,rows[:n]);del rows[:n]
            if not rows:book[STAGE].pop(key,None)
        if book.get(STAGE)=={}:book.pop(STAGE,None)


def read_stream(memory,directory,stream):
    meta=memory.get(KEY,{}).get('streams',{}).get(stream,{})
    offset=int(meta.get('pruned_count',0) or 0)  # rows retired by mexc_archive_retention; 0 for every untouched stream
    for ref in meta.get('chunks',[]):
        filename=ref['file']
        if Path(filename).name!=filename:raise ValueError('Invalid archive path')
        raw=gzip.decompress((directory/filename).read_bytes())
        if hashlib.sha256(raw).hexdigest()!=ref['sha256']:raise ValueError('Archive digest mismatch')
        obj=json.loads(raw)
        if obj['stream']!=stream or obj['start']!=offset or ref['start']!=offset or len(obj['rows'])!=ref['count']:raise ValueError('Archive sequence mismatch')
        offset+=len(obj['rows']);yield obj
    if offset!=meta.get('count',0):raise ValueError('Archive count mismatch')


def _best(options):
    def key(o):
        rank=o.get('decision_rank') or []
        return (bool(o.get('eligible')),bool(o.get('money_ok')),rank[0] if len(rank)>0 and rank[0] is not None else -1,rank[1] if len(rank)>1 and rank[1] is not None else o.get('expected_usd') if o.get('expected_usd') is not None else -math.inf,-o['rr'])
    opts=[o for o in options if not o.get('research_only') and isinstance(o.get('rr'),(int,float)) and math.isfinite(o['rr'])]
    return len(opts),max(opts,key=key) if opts else None


def compact_summary(summary):
    # Preserve all actual financial statistics, route summaries, and the exact
    # best displayed candidate. Full raw candidate lists are ephemeral per scan.
    if not isinstance(summary,dict):return
    for d in summary.get('v168',{}).values():
        if 'target_options' in d:
            count,best=_best(d.pop('target_options'));d['target_option_count']=count;d['best_target_option']=best
        if isinstance(d.get('smc_zones'),list):d['smc_zones']=d['smc_zones'][:4]


def compact_public(state):
    """Called after all trading/notification inputs have been determined.
    No changes to trade history, live prices, candles, risk or actual decisions.
    """
    for summary in state.get('parallel_v164',{}).get('accounts',{}).values():
        compact_summary(summary)
    main=state.get('main_summary')
    if isinstance(main,dict):
        # Main summary duplicates the primary account; UI needs headline fields.
        if state.get('parallel_v164',{}).get('accounts',{}).get(state.get('main_profile')):
            state['main_summary']={k:v for k,v in main.items() if k not in ('v168','potential_calibration','recent_closed','open_positions','research24_validation','position_exit_comparison')}
        else:compact_summary(main)
    for row in state.get('instruments',[]):
        row.pop('v168_diagnostics',None)
        if 'candidate_diagnostics' in row:row['candidate_diagnostic_count']=len(row.pop('candidate_diagnostics'))
    if state.get('top_pick'):
        # The published primary top pick is a reference to an instrument row.
        state['top_pick']={'symbol':state['top_pick']['symbol']}


def compact_retired_summaries(memory):
    """Drop redundant cached presentation copies only in closed research books.

    Verify that the exact ordered rows still exist as the suffix of the
    original research history. Never change the history itself, active
    positions, learner windows, or a book that has not been retired.
    The count remains available in the public summary.
    """
    removed=0
    for book in memory.values():
        if not isinstance(book,dict) or book.get('positions'):
            continue
        summary=book.get('v168_archived_summary')
        history=book.get('history')
        if not isinstance(summary,dict) or summary.get('v168_retirement')!='ARCHIVED' or not isinstance(history,list):
            continue
        rows=summary.get('recent_trades')
        if not isinstance(rows,list) or not rows or len(rows)>len(history) or rows!=history[-len(rows):]:
            continue
        copy=dict(summary);copy['recent_trades_count']=len(copy.pop('recent_trades'))
        book['v168_archived_summary']=copy
        removed+=len(rows)
    return removed


def compact_dashboard_research(state):
    """Remove only duplicate research presentation rows, never the ledger.

    Current dashboard has no research detail tables. Keep profile statistics,
    asset summaries and active positions for diagnostics; research trades are
    available in the canonical memory and archive exporter. The main profile,
    visible slots, closed_history, notifications and charts are not touched.
    """
    if state.get('main_profile') != 'V168_PROFIT_5_7':
        return
    def light(summary):
        if not isinstance(summary,dict) or not isinstance(summary.get('recent_trades'),list):return summary
        result=dict(summary);result['recent_trades_count']=len(result.pop('recent_trades'))
        return result
    if 'h1_trend' in state:state['h1_trend']=light(state['h1_trend'])
    if isinstance(state.get('portfolio_research'),dict):
        state['portfolio_research']={name:light(summary) for name,summary in state['portfolio_research'].items()}
    legacy=state.get('legacy_paper')
    if isinstance(legacy,dict):
        legacy=dict(legacy);state['legacy_paper']=legacy
        if isinstance(legacy.get('slots'),dict):legacy['slots']=dict(legacy['slots'])
        if isinstance(legacy.get('closed_history'),list):
            legacy['closed_history_count']=len(legacy['closed_history'])
            legacy.pop('closed_history')
        for k,slot in list((legacy.get('slots') or {}).items()):
            if isinstance(slot,dict) and isinstance(slot.get('history'),list):
                # copy before pruning: legacy summaries can share references.
                clean=dict(slot);clean['history_count']=len(clean.pop('history'))
                legacy['slots'][k]=clean
    state['dashboard_research_mode']='SUMMARY_ONLY_MEMORY_RETAINED'


def metrics(memory,state,*,measure_dashboard=True):
    streams=memory.get(KEY,{}).get('streams',{})
    return {'mode':'HOT_COLD_V1716','archived_observations':streams.get('opportunity_observations',{}).get('count',0),'archived_samples':streams.get('microstructure_samples',{}).get('count',0),'hot_observations':len(memory.get('opportunity_ledger',{}).get('observations',[])),'hot_samples':len(memory.get('parallel_v164',{}).get('samples',[])),'archive_chunks':sum(len(x['chunks']) for x in streams.values()),'archived_evicted_rows':sum(x['count'] for k,x in streams.items() if k not in ('opportunity_observations','microstructure_samples')),'memory_bytes':size(memory),'dashboard_bytes':size(state) if measure_dashboard else 0}
