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
