"""Small public revision/event index; the full snapshot remains authoritative."""
from __future__ import annotations
import argparse
import json
from pathlib import Path


def event_index(state: dict) -> dict:
    updated = int(state.get('updated_ts') or 0)
    attempt = int(state.get('last_attempt_ts') or 0)
    active = []
    for item in state.get('instruments', []):
        if item.get('status') != 'IN_TRADE' or item.get('phase') == 'PENDING_LIMIT':
            continue
        active.append({k: item.get(k) for k in ('symbol', 'signal_id', 'trade_id', 'opened_ts', 'side', 'stop', 'stop_effective_ts')})
    closed = sorted(state.get('closed_history') or [], key=lambda h: int(h.get('closed_ts') or 0))[-16:]
    return {
        'schema': 1, 'main_profile': state.get('main_profile'),
        'updated_ts': updated, 'last_attempt_ts': attempt,
        'revision': max(updated, attempt),
        'active': active,
        'closed': [{k: h.get(k) for k in ('symbol', 'signal_id', 'trade_id', 'opened_ts', 'closed_ts', 'side', 'net_usd', 'reason', 'close_origin')} for h in closed],
    }


def write_index(state_path: Path, event_path: Path) -> None:
    data = event_index(json.loads(state_path.read_text(encoding='utf-8')))
    tmp = event_path.with_suffix(event_path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    tmp.replace(event_path)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--state', type=Path, default=Path('multi_scanner_state.json'))
    p.add_argument('--output', type=Path, default=Path('multi_scanner_events.json'))
    a = p.parse_args()
    write_index(a.state, a.output)
