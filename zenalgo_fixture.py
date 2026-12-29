"""Deterministic public endpoint responses. Never touches the network."""
import math
import time
from urllib.parse import urlparse,parse_qs
from zenalgo_market import Market
import zenalgo_config as C


class Fixture(Market):
    def __init__(self,now=1798462805):
        super().__init__(now)

    def quotes(self):
        quotes=super().quotes()
        for q in quotes.values():q.update(asof=self.now,received=self.now)
        return quotes

    def request(self,url):
        u = urlparse(url)
        args = parse_qs(u.query)
        path = u.path.split("/")[-1]
        if path=="country":
            data = [dict(symbol=s,priceUnit=.001,contractSize=.1,volUnit=1,
                         minVol=1,maxVol=100000,maxLeverage=10,takerFeeRate=.0004) for s in C.SYMBOLS]
        elif path=="ticker":
            data = [dict(symbol=s,lastPrice=100,bid1=99.99,ask1=100.01,
                         timestamp=int(time.time()*1000),holdVol=1000) for s in C.SYMBOLS]
        elif path=="klines":
            if args["symbol"][0]=="ORDIUSDT":
                return []
            if args["interval"][0]=="1m":
                end=(int(args["endTime"][0])+1)//1000
                c=1 if args["symbol"][0]=="USDCUSDT" else 100
                return [[t*1000,c,c,c,c,25] for t in range(end-60*int(args["limit"][0]),end,60)]
            return [[int(args["endTime"][0])+1-C.BAR_SECONDS*1000,100,101,99,100,25]]
        elif "/deals/" in u.path:
            data = []
        elif path=="history":
            data = dict(resultList=[dict(settleTime=(self.now-86400)*1000,fundingRate=.001)])
        else:
            step = 86400 if args["interval"][0]=="Day1" else int(args["interval"][0][3:])*60
            ts = list(range(int(args["start"][0]),int(args["end"][0])+1,step))
            xs = [100+math.sin(t/20000)+2*math.cos(t/90000) for t in ts]
            data = dict(time=ts,open=xs,high=[x+.4 for x in xs],low=[x-.4 for x in xs],
                        close=[x+.2*math.cos(t/5000) for t,x in zip(ts,xs)],
                        vol=[100+t//step%17 for t in ts])
        return dict(success=True,data=data)
