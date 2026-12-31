"""Public MEXC GETs only. One Market instance per cycle."""
import json
import math
import os
from decimal import Decimal, InvalidOperation
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
import zenalgo_config as C
from zenalgo_delta import Bar


def positive(x):
    x = float(x)
    if not math.isfinite(x) or x<=0:
        raise ValueError("missing positive market value")
    return x


SETTLEMENT_DEDUP_FLAG='MOON_SETTLEMENT_DEDUP'


def normalized_settlements(rows,since,now):
    """Return each exact provider settlement once; ambiguous evidence is unknown.

    This is opt-in until reviewed. Owner cursors use whole seconds, so even
    two distinct millisecond events in the same cursor second are ambiguous.
    Duplicate identical timestamp/rate rows are idempotent, but contradictory
    rates are never guessed/averaged. No network or ledger mutation here.
    """
    seen={}
    for row in rows:
        try:
            raw=Decimal(str(row['settleTime']))
            if not raw.is_finite() or raw!=raw.to_integral_value() or raw<=0:raise ValueError('invalid settlement time')
            timestamp=int(raw);second=timestamp//1000
            if not since<second<=now:continue
            rate=Decimal(str(row['fundingRate']))
            if not rate.is_finite() or not math.isfinite(float(rate)):raise ValueError('invalid settlement rate')
        except (KeyError,TypeError,ValueError,OverflowError,InvalidOperation) as exc:
            raise ValueError('invalid funding settlement evidence') from exc
        previous=seen.get(second)
        item=(timestamp,rate)
        if previous is not None and previous!=item:
            raise ValueError('conflicting funding settlement at '+str(second))
        seen[second]=item
    return [(second,float(item[1])) for second,item in sorted(seen.items())]


class Market:
    def __init__(self, now):
        self.now = now
        self.cache = {}
        self.receipts_ms = {}
        self.minute_batches = {}
        self.closed_hours = {}
        self.warm_seconds = None
        self.calls = self.limited = 0
        self.last = 0
        self.fallback = []

    def request(self, url):
        time.sleep(max(0,self.last+C.HTTP_GAP-time.monotonic()))
        self.last = time.monotonic()
        with urlopen(url,timeout=C.TIMEOUT) as r:
            return json.load(r)

    def get(self, path, **params):
        base = "https://api.mexc.com/api/"
        url = base + ("v3/" if path=="klines" else "v1/contract/") + path
        if params:
            url += "?"+urlencode(params)
        if self.limited:
            raise RuntimeError("429 cooldown")
        if url not in self.cache:
            self.calls += 1
            try:
                data = self.request(url)
            except HTTPError as e:
                if e.code==429:
                    self.limited += 1
                raise
            if isinstance(data,dict):
                if str(data.get("code"))=="429":
                    self.limited += 1
                if not data.get("success"):
                    raise ValueError(f'{path} code={data.get("code")}')
                data = data["data"]
            self.receipts_ms[url] = time.time_ns()//1000000
            self.cache[url] = data
        return self.cache[url]

    def quotes(self):
        specs = {x["symbol"]:x for x in self.get("detail/country")}
        tickers = {x["symbol"]:x for x in self.get("ticker")}
        received = time.time()
        result = {}
        for k in C.SYMBOLS:
            a,t = specs[k],tickers[k]
            bid,ask = positive(t["bid1"]),positive(t["ask1"])
            if bid>ask or not 0<=time.time()-float(t["timestamp"])/1000<=C.MAX_QUOTE_AGE:
                raise ValueError("stale or crossed "+k)
            fee = a.get("takerFeeRate")
            if fee is None:
                self.fallback.append(k+":fee")
            result[k] = dict(asof=float(t["timestamp"])/1000,received=received,
                             funding_rate=float(t["fundingRate"]) if t.get("fundingRate") is not None else None,
                             enabled=int(a.get("state",0))==0,price=positive(t["lastPrice"]),bid=bid,ask=ask,
                             oi=positive(t["holdVol"]),tick=positive(a["priceUnit"]),
                             contract=positive(a["contractSize"]),step=positive(a["volUnit"]),
                             min_qty=positive(a["minVol"]),max_qty=positive(a["maxVol"]),
                             max_lev=positive(a["maxLeverage"]),
                             fee=C.TAKER_FALLBACK if fee is None else abs(float(fee)))
        return result

    @staticmethod
    def validate_batch(raw,seconds,end,count):
        bars=[]
        for i,row in enumerate(raw):
            t,o,h,l,c,v=row
            if (type(t)!=int or t!=end-(count-i)*seconds or
                not all(type(n) in (int,float) and math.isfinite(n) for n in (o,h,l,c,v)) or
                not 0<l<=min(o,c)<=max(o,c)<=h or v<0):
                raise ValueError("invalid preloaded bar")
            bars.append(Bar(t,o,h,l,c,v))
        if len(bars)!=count:raise ValueError("incomplete preloaded series")
        return tuple(bars)

    def bars(self,k,seconds=C.BAR_SECONDS,count=C.HISTORY):
        end = self.now//seconds*seconds
        if count>C.API_BARS:
            raise ValueError("missing history, recovery required")
        # Only reuse an exact suffix of this scan's validated, closed raw M1s.
        # Position replay uses prices from the same exchange window as analysis.
        if seconds==3600 and (k,count) in self.closed_hours and not self.limited:
            batch=self.closed_hours[k,count]
            if batch[-1].t+seconds==end:return list(batch)
        if seconds==60 and count>0:
            recent=self.minute_batches.get((k,end),())
            if len(recent)>=count:return list(recent[-count:])
        data = self.get("kline/"+k,interval="Day1" if seconds==86400 else "Min"+str(seconds//60),
                        start=end-count*seconds,end=end-1)
        bars = [Bar(int(t),*map(float,values)) for t,*values in
                zip(*(data[key] for key in ("time","open","high","low","close","vol")))
                if end-count*seconds<=int(t)<end]
        bars.sort(key=lambda b:b.t)
        if (not bars or bars[-1].t!=end-seconds or
            any(y.t-x.t!=seconds for x,y in zip(bars,bars[1:])) or
            any(not 0<b.l<=min(b.o,b.c)<=max(b.o,b.c)<=b.h or
                not math.isfinite(b.h+b.v) or b.v<0 for b in bars)):
            raise ValueError("invalid candles "+k)
        if seconds==60:self.minute_batches[k,end]=tuple(bars)
        return bars

    def optional(self,k,bar,contract):
        spot,tape = None,[]
        if C.USE_SPOT:
            try:
                values = self.get("klines",symbol=k.replace("_",""),
                                  interval=str(C.BAR_SECONDS//60)+"m",endTime=(bar.t+C.BAR_SECONDS)*1000-1,limit=C.SPOT_WINDOW)
                spot = next((float(r[5]) for r in values if int(r[0])==bar.t*1000),None)
                if spot is None:
                    self.fallback.append(k+":spot_missing")
            except (OSError,ValueError,KeyError,IndexError,TypeError):
                self.fallback.append(k+":spot")
        if C.USE_TAPE:
            try:
                from zenalgo_data import unique_prints
                prints=unique_prints(self.get("deals/"+k,limit=1000),bar,contract,C.BAR_SECONDS)
                if prints is None:self.fallback.append(k+":deal_conflict")
                else:tape=[(side,qty) for side,qty,_,_ in prints.values()]
            except (OSError,ValueError,KeyError,IndexError,TypeError):
                self.fallback.append(k+":deals")
        return spot,tape

    def settlements(self,k,since):
        rows = self.get("funding_rate/history",symbol=k,page_num=1,
                        page_size=C.FUNDING_PAGE)["resultList"]
        if not rows or min(int(r["settleTime"])//1000 for r in rows)>since:
            raise ValueError("missing funding history "+k)
        if os.getenv(SETTLEMENT_DEDUP_FLAG)=='1':
            return normalized_settlements(rows,since,self.now)
        return sorted((int(r["settleTime"])//1000,float(r["fundingRate"])) for r in rows
                      if since<int(r["settleTime"])//1000<=self.now)
