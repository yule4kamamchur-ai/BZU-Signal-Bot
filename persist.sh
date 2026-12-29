#!/usr/bin/env bash
set -euo pipefail
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
tree=$(for name in zenalgo_state.json multi_scanner_state.json multi_scanner_events.json; do
  printf '100644 blob %s\t%s\n' "$(git hash-object -w "runtime/$name")" "$name"
done | git mktree)
parent=$(cat runtime/parent)
next=$(git commit-tree "$tree" -p "$parent" -m "ZenAlgo PAPER cycle [skip ci]")
git push origin "$next:refs/heads/zenalgo-state"
echo "$next" > runtime/parent

# Pin both pre-upgrade backups, once. Never replace an existing Git tag.
if [[ "${GITHUB_REF:-}" == refs/heads/main && "${GITHUB_JOB:-}" == scan ]]; then
  pin_backup() {
    local name=$1 branch=$2 expected=$3
    if [[ -z "$(git ls-remote --refs origin "refs/tags/$name")" ]]; then
      git fetch --depth=1 origin "refs/heads/$branch" || return 1
      [[ "$(git rev-parse FETCH_HEAD)" == "$expected" ]] || return 1
      git push origin "$expected:refs/tags/$name" || return 1
    fi
  }
  pin_backup rollback-bzu-v2-d45ff44 backup/bzu-v2-code-d45ff44 d45ff441656770561a829e3509d9bb43ecbdb433 || echo "::warning::Check code backup tag"
  pin_backup rollback-bzu-v2-d45ff44-state backup/bzu-v2-state-e417669 e41766943934e01eb54afc218a5f3b013ae09725 || echo "::warning::Check ledger backup tag"
fi
# Use only the gap before the next scheduled scan. This is a read-only observer.
if [[ "${GITHUB_JOB:-}" == continue-paper ]]; then
  timeout 120s node zenalgo_watch.cjs runtime/zenalgo_state.json runtime/.watch || echo "::warning::Observer unavailable"
fi
