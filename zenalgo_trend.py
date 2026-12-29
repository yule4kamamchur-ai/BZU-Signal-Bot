from collections import deque
from statistics import mean, pstdev
from zenalgo_delta import smooth
import zenalgo_config as C


class Average:
    def __init__(self):
        self.buf = deque(maxlen=C.AVG)

    def push(self, value):
        self.buf.append(value)
        return mean(self.buf)


def cross(previous, current, old_avg, avg):
    if previous <= old_avg and current > avg and current > previous:
        return 1
    if previous >= old_avg and current < avg and current < previous:
        return -1
    return 0


def trend(bars):
    xs = [b.c for b in bars]
    if len(xs) < max(*C.MAS, C.AVG+1):
        raise ValueError("warmup")
    avg = Average()
    for x in xs[-C.AVG-1:-1]:
        old = avg.push(x)
    mid = avg.push(xs[-1])
    sd = pstdev(avg.buf)
    width = 2*C.BAND_SD*sd/mid
    sq = ("ACTIVE" if width <= C.SQUEEZE_ACTIVE else
          "WARNING" if width <= C.SQUEEZE_WARNING else "RELEASE")
    stack = [smooth(xs, n) for n in C.EMAS]
    prior = smooth(xs[:-1], C.EMAS[-1])
    a,b,c,d = mas = [mean(xs[-n:]) for n in C.MAS]
    regime = ("FULL_BULL" if a>b>c>d else "FULL_BEAR" if a<b<c<d else
              "BULLISH" if a>b>c else "BEARISH" if a<b<c else "NEUTRAL")
    return dict(avg=mid, prev_avg=old, bands=[mid-C.BAND_SD*sd, mid+C.BAND_SD*sd],
                squeeze=sq, emas=stack, ma=mas, regime=regime,
                cross=cross(prior, stack[-1], old, mid))


def macro(series):
    def move(xs):
        r = xs[-1]/xs[-C.MACRO_LOOKBACK-1]-1
        return int(r>C.MACRO_FLAT)-int(r < -C.MACRO_FLAT)
    signs = {k: move(v) for k,v in series.items()}
    btc, eth, sol = [signs[k+"_USDT"] for k in ("BTC","ETH","SOL")]
    ratio = move([e/b for e,b in zip(series["ETH_USDT"], series["BTC_USDT"])])
    up = mean(signs[k] > 0 for k in C.SYMBOLS)
    down = mean(signs[k] < 0 for k in C.SYMBOLS)
    if btc>0 and eth>=0 and sol>=0 and up>=C.BREADTH:
        tag = "BTC_UP_ALT_UP"
    elif btc<0 and eth<=0 and sol<=0 and down>=C.BREADTH:
        tag = "BTC_DOWN_ALT_DOWN"
    elif ratio>0 and sol>=0 and up>=C.BREADTH:
        tag = "ALT_STRONG"
    else:
        tag = "MIXED"
    return dict(tag=tag, btc=btc, eth=eth, sol=sol, ethbtc=ratio, breadth=up,down_breadth=down,
                btc_return=series["BTC_USDT"][-1]/series["BTC_USDT"][0]-1)
