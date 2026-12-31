#!/usr/bin/env bash
set -euo pipefail
publication_start=$(python3 -c 'import time; print(time.monotonic_ns())')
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
# Overlap read-only observation with publication. The next scan still waits
# for a successful ledger push and a completed observer. No second writer.
observer=''
if [[ "${GITHUB_JOB:-}" == continue-paper && "${1:-}" != --final ]]; then
  bash zenalgo_observe.sh </dev/null &
  observer=$!
  trap 'wait "$observer" || true' EXIT
fi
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
# Emit elapsed time only after remote acknowledgement. Never rewrite the committed ledger.
python3 - "$publication_start" "$next" <<'PYTIME' || echo "::warning::Publication timer unavailable"
import sys,time
print('PAPER publication_ms',round((time.monotonic_ns()-int(sys.argv[1]))/1e6,2),'commit',sys.argv[2])
PYTIME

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
  pin_backup moon-core8-pre-d3ccac1 backup/moon-core8-d3ccac1 d3ccac112e6abf0f2cd2a338bc1d19558eb3921c || echo "::warning::Check Core 8 backup tag"
  pin_backup moon-core7-pre-bf38575 backup/moon-core7-bf38575 bf385759cae901899b1b043fc680d23f89e4932b || echo "::warning::Check Core 7 backup tag"
  pin_backup moon-core6-pre-ddf9b8c backup/moon-core6-ddf9b8c ddf9b8cbe4048fd808641bbda2969cf614b6d905 || echo "::warning::Check Core 6 backup tag"
  pin_backup moon-core4-pre-4bfa5fb backup/moon-core4-4bfa5fb 4bfa5fb87acba696f2f64fb71e49dbc4a233d072 || echo "::warning::Check Core 4 backup tag"
  pin_backup moon-flow-pre-9272b07 backup/moon-flow-9272b07 9272b0716d6cd7e5788f9c6ae55c54db451f1c3e || echo "::warning::Check evidence backup tag"
  pin_backup moon-scan-pre-4b7cb08 backup/moon-scan-4b7cb08 4b7cb08b325f93c7586c571e79a647669fd5e08b || echo "::warning::Check scan backup tag"
  pin_backup moon-final-pre-6fcda60 backup/moon-final-6fcda60 6fcda607615e2a0c6fbb4f6a7ae29f3ab9bfd8cf || echo "::warning::Check MOON final backup tag"
  pin_backup rollback-bzu-v2-d45ff44 backup/bzu-v2-code-d45ff44 d45ff441656770561a829e3509d9bb43ecbdb433 || echo "::warning::Check code backup tag"
  pin_backup rollback-bzu-v2-d45ff44-state backup/bzu-v2-state-e417669 e41766943934e01eb54afc218a5f3b013ae09725 || echo "::warning::Check ledger backup tag"
fi
if [[ -n "$observer" ]]; then
  trap - EXIT
  wait "$observer"
fi
