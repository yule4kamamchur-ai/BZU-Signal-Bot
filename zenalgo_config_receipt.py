"""Optional diagnostics only. No API call or write in the admission path."""
import json
import os
import re
from zenalgo_defensive import FLAG_NAMES
from zenalgo_config import CYCLE_SECONDS, SIGNAL_AGE

KEY='moon_config_v1'
FLAG='MOON_CONFIG_RECEIPT_ENABLED'


def revision(flags):
    return ''.join(str(int(flags[k])) for k in FLAG_NAMES)


def desired(now):
    try:
        with open('moon-desired.json','rb') as f:
            data=json.loads(f.read(4097))
        sampled,updated=data['observed_at'],data['updated_at']
        values=data['flags']
        if (type(sampled) is int and type(updated) is int and
                0<updated<=sampled<=now and now-sampled<=CYCLE_SECONDS and
                isinstance(values,dict) and set(values)==set(FLAG_NAMES)
                and all(type(v) is bool for v in values.values())):
            return values,updated,sampled
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        pass
    return None,None,None


def begin(state,flags,now,handoff):
    if os.getenv(FLAG)!='1':
        state.pop(KEY,None)
        return
    wanted,updated,sample=desired(now)
    def identity(name,pattern=r'[0-9]{1,20}'):
        val=os.getenv('GITHUB_'+name,'')
        return val if re.fullmatch(pattern,val) else None
    current=dict(run_id=identity('RUN_ID'),run_attempt=identity('RUN_ATTEMPT'),
                 workflow_sha=identity('SHA','[a-f0-9]{40}'),effective_revision=revision(flags))
    prev=state.get(KEY)
    if not isinstance(prev,dict):
        prev={}
    since=prev.get('effective_since')
    if (not current['run_id'] or type(since) is not int or not 0<since<=now or
            any(prev.get(k)!=v for k,v in current.items())):
        since=now
    watermark=prev.get('watermark')
    if not (isinstance(watermark,list) and len(watermark)==2 and
            type(watermark[0]) is int and 0<watermark[0]<=now and
            isinstance(watermark[1],str) and re.fullmatch('[01]{3}',watermark[1])):
        watermark=None
    if updated and watermark and (updated<watermark[0] or
            (updated==watermark[0] and watermark[1]!=revision(wanted))):
        wanted=updated=sample=None
    if updated:
        watermark=[updated,revision(wanted)]
    mismatch=None if wanted is None else flags!=wanted
    status={k:('UNKNOWN' if wanted is None else
               ('PENDING_HANDOFF' if handoff else 'CONFIG_MISMATCH') if wanted[k]!=flags[k]
               else 'ACTIVE' if flags[k] else 'OFF') for k in FLAG_NAMES}
    state[KEY]=dict(current,watermark=watermark,effective_since=since,evaluated_at=now,effective_flags=flags.copy(),
                    desired_flags=wanted,config_revision=revision(wanted) if wanted else None,
                    config_source='repo_variables' if wanted else 'UNKNOWN',
                    config_updated_at=updated,observed_at=sample,config_mismatch=mismatch,
                    handoff_pending=bool(handoff),status=status)


def record(state,d,proof,symbol,now):
    config=state.get(KEY)
    if not config or config['evaluated_at']!=now or os.getenv(FLAG)!='1':
        return
    at=proof['evaluated_at']
    proof[KEY]=dict(config,evaluated_at=at)
    reason=proof['delta'].get('reason')
    tape=(d.get('suite') or {}).get('tape')
    tape=tape if isinstance(tape,dict) else {}
    code=None
    if 'M1_DELTA_UNCONFIRMED' in proof['reasons']:
        code='UNKNOWN'
        if reason in ('LOW_COUNT','COVERAGE','STALE','DUPLICATE','MISSING_SOURCE','PROXY'):
            code=reason
        elif reason in ('DELTA_SOURCE_CLOCK','DELTA_MINUTE_CLOCK','DECISION_CLOCK'):
            code='CLOCK'
            if (reason=='DELTA_MINUTE_CLOCK' and type(tape.get('at')) is int and
                    type(d.get('trigger_bar')) is int and tape['at']==d['trigger_bar']+60 and at>tape['at']+SIGNAL_AGE):
                code='STALE'
        elif not tape.get('source'):
            code='MISSING_SOURCE'
        elif tape['source']=='OHLCV_PROXY':
            code='PROXY'
    proof['delta_detail']=code
    key=[now,symbol,proof['side']]
    history=state.setdefault('moon_owner_history_v1',[])
    if not any(r['id']==key for r in history):
        history.append(dict(id=key,config=proof[KEY],reasons=proof['reasons'][:],delta_detail=code))
        del history[:-32]
