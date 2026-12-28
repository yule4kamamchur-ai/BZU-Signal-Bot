"""Same-origin historical candles for browsers without MEXC REST access."""
import json
import time
from pathlib import Path
from zenalgo_market import Market
from zenalgo_config import SYMBOLS

if __name__ == "__main__":
    market = Market(int(time.time()))
    for symbol in SYMBOLS:
        series = {}
        for frame, interval in zip(("M1","M5","M15","H4"),("Min1","Min5","Min15","Hour4")):
            data = market.get("kline/"+symbol,interval=interval,limit=240)
            rows = list(zip(*(data[k] for k in ("time","open","high","low","close"))))
            assert len(rows)>50, (symbol,frame,len(rows))
            series[frame] = sorted(rows)[-240:]
        Path("site",symbol+".json").write_text(json.dumps(series,separators=(",",":")))
    print("Chart history",len(SYMBOLS),market.calls,market.limited)
