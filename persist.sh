#!/usr/bin/env bash
set -euo pipefail
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
tree=$(for name in zenalgo_state.json multi_scanner_state.json multi_scanner_events.json; do
  printf '100644 blob %s\t%s\n' "$(git hash-object -w "runtime/$name")" "$name"
done | git mktree)
parent=$(cat runtime/parent)
next=$(git commit-tree "$tree" -p "$parent" -m "ZenAlgo PAPER cycle [skip ci]")
# A lost acknowledgement must not create another ledger commit. A concurrent
# writer must never be overwritten. Retry the same object only on our parent.
ref=refs/heads/zenalgo-state
published=false
for delay in 0 3 10 25; do
  if (( delay )); then sleep "$delay"; fi
  if ! remote=$(git ls-remote --refs origin "$ref"); then continue; fi
  head=${remote%%[[:space:]]*}
  if [[ "$head" == "$next" ]]; then published=true; break; fi
  if [[ "$head" != "$parent" ]]; then
    echo "::error::Ledger changed or unavailable; preserving remote history"
    exit 1
  fi
  if git push origin "$next:$ref"; then published=true; break; fi
done
if [[ "$published" != true ]]; then
  remote=$(git ls-remote --refs origin "$ref")
  [[ "${remote%%[[:space:]]*}" == "$next" ]] || exit 1
fi
printf '%s\n' "$next" > runtime/parent.tmp
mv runtime/parent.tmp runtime/parent

# Pin pre-upgrade backups, once. Never replace an existing Git tag.
if [[ "${GITHUB_REF:-}" == refs/heads/main && "${GITHUB_JOB:-}" == scan ]]; then
  pin_backup() {
    local name=$1 branch=$2 expected=$3
    if [[ -z "$(git ls-remote --refs origin "refs/tags/$name")" ]]; then
      git fetch --depth=1 origin "refs/heads/$branch" || return 1
      [[ "$(git rev-parse FETCH_HEAD)" == "$expected" ]] || return 1
      git push origin "$expected:refs/tags/$name" || return 1
    fi
  }
  pin_backup moon-flow-pre-9272b07 backup/moon-flow-9272b07 9272b0716d6cd7e5788f9c6ae55c54db451f1c3e || echo "::warning::Check evidence backup tag"
  pin_backup moon-scan-pre-4b7cb08 backup/moon-scan-4b7cb08 4b7cb08b325f93c7586c571e79a647669fd5e08b || echo "::warning::Check scan backup tag"
  pin_backup moon-final-pre-6fcda60 backup/moon-final-6fcda60 6fcda607615e2a0c6fbb4f6a7ae29f3ab9bfd8cf || echo "::warning::Check MOON final backup tag"
  pin_backup rollback-bzu-v2-d45ff44 backup/bzu-v2-code-d45ff44 d45ff441656770561a829e3509d9bb43ecbdb433 || echo "::warning::Check code backup tag"
  pin_backup rollback-bzu-v2-d45ff44-state backup/bzu-v2-state-e417669 e41766943934e01eb54afc218a5f3b013ae09725 || echo "::warning::Check ledger backup tag"
fi
# Use only the gap before the next scheduled scan. This is a read-only observer.
if [[ "${GITHUB_JOB:-}" == continue-paper ]]; then
  # Overlap the next scan with a bounded WS reader. It exits by itself
  # and cannot write the ledger, publish updates or generate new entries.
  if [[ -f zenalgo_bridge.cjs ]]; then
    (
      delay=$(python3 - <<'PYTHON'
import json,time
with open('runtime/zenalgo_state.json') as f:s=json.load(f)
if s['mode']=='PAPER' and s['positions']:
    print(max(0,s['updated']+s['interval']-9-time.time()))
PYTHON
)
      if [[ -n "$delay" ]]; then
        sleep "$delay"
        timeout 60s node zenalgo_bridge.cjs runtime/zenalgo_state.json runtime/.watch.bridge || echo "::warning::Scan observer unavailable"
      fi
    ) </dev/null &
  fi
  timeout 120s node zenalgo_watch.cjs runtime/zenalgo_state.json runtime/.watch || echo "::warning::Observer unavailable"
fi
