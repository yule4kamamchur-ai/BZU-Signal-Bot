"""Optional isolated producer, outside the scan. Requires repo variables read access."""
import datetime
import json
import os
from pathlib import Path
import subprocess
import time

NAMES=('BLOCK_SHORT_BTC_UP','BLOCK_SHORT_LONG_CLOSE','REQUIRE_CONFIRMED_M1_DELTA')


def refresh():
    start=int(time.time())
    flags={}
    stamps=[]
    for name in NAMES:
        raw=subprocess.check_output(['gh','api','repos/yule4kamamchur-ai/BZU-Signal-Bot/actions/variables/'+name],
                                    timeout=4,stderr=subprocess.DEVNULL)
        row=json.loads(raw)
        if row['name']!=name or row['value'].lower() not in ('0','1','true','false'):
            raise ValueError
        flags[name]=row['value'].lower() in ('1','true')
        stamps.append(int(datetime.datetime.fromisoformat(row['updated_at'].replace('Z','+00:00')).timestamp()))
    tmp=Path('moon-desired.tmp')
    tmp.write_text(json.dumps(dict(flags=flags,updated_at=max(stamps),observed_at=start)))
    os.replace(tmp,'moon-desired.json')


if __name__=='__main__':
    try:
        refresh()
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,AttributeError):
        Path('moon-desired.json').unlink(missing_ok=True)
        raise SystemExit('desired configuration unavailable')
