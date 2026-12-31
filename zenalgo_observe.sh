#!/usr/bin/env bash
set -euo pipefail
# Called once after checkout/recovery, then after each confirmed publication.
# This command has no git writes, no exchange orders and no ledger mutation.
# Use only the gap before the next scheduled scan. This is a read-only observer.
if [[ "${GITHUB_JOB:-}" == continue-paper || ( "${GITHUB_JOB:-}" == scan && "${1:-}" == --resume ) ]]; then
  # Overlap the next scan with a bounded WS reader. It exits by itself
  # and cannot write the ledger, publish updates or generate new entries.
  if [[ -f zenalgo_bridge.cjs ]]; then
    (
      delay=$(python3 - <<'PYTHON'
import json,time
with open('runtime/zenalgo_state.json') as f:s=json.load(f)
if s['mode']=='PAPER' and s['positions'] and time.time()<s['updated']+s['interval']:
    print(max(0,s['updated']+s['interval']-9-time.time()))
PYTHON
)
      if [[ -n "$delay" ]]; then
        sleep "$delay"
        timeout 60s node zenalgo_bridge.cjs runtime/zenalgo_state.json runtime/.watch.bridge || echo "::warning::Scan observer unavailable"
      fi
    ) </dev/null &
  fi
  # Only the already closed H1 batch can be fetched ahead of the deadline.
  # The reader never updates the ledger or takes over live observation.
  warm_pid=''
  if [[ "${GITHUB_JOB:-}" == continue-paper && -f zenalgo_warm.py ]]; then
    python3 zenalgo_warm.py </dev/null &
    warm_pid=$!
  fi
  timeout 120s node zenalgo_watch.cjs runtime/zenalgo_state.json runtime/.watch || echo "::warning::Observer unavailable"
  if [[ -n "$warm_pid" ]]; then
    wait "$warm_pid" || echo "::warning::Closed H1 prefetch unavailable, using regular requests"
  fi
fi
