"""Storage-only compaction of the OLD opportunity ledger.
Never delete resolved trade records, active/pending trades, or candidate dedup keys.
Resolved transient lifecycle buffers are no longer needed for replaying the ledger's outcomes.
Window diagnostics can only be emitted from recent closed bars (<15 minutes).
"""
TRANSIENT=('trail_m5','trail_partial','v163_m1_trail','action_alert','time_stop_countdown_min')
DIAGNOSTIC_TTL_MS=60*60*1000


def compact(memory,now):
    ledger=memory.get('opportunity_ledger')
    if not isinstance(ledger,dict):return {'mode':'NO_LEDGER'}
    count=0
    for row in ledger.get('resolved',[]):
        if not isinstance(row,dict):continue
        for key in TRANSIENT:
            if key in row:
                del row[key];count+=1
    events=ledger.get('events',{});before=len(events)
    # Never remove candidate dedup keys. Keep one hour of pure diagnostic keys,
    # well beyond the 15-minute scan window, including clock-skewed/future keys.
    for key,ts in list(events.items()):
        if key.endswith((':WINDOW',':ELAPSED')) and isinstance(ts,(int,float)) and now-ts>=DIAGNOSTIC_TTL_MS:
            del events[key]
    return {'mode':'RESOLVED_BUFFERS_AND_DIAGNOSTIC_KEYS_ONLY','removed_transient_fields':count,
            'removed_diagnostic_keys':before-len(events),'resolved_retained':len(ledger.get('resolved',[])),
            'pending_retained':len(ledger.get('pending',{})),'diagnostic_key_ttl_minutes':60}
