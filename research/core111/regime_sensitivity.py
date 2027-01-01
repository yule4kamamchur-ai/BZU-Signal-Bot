"""Offline M5 squeeze sensitivity; never consumed by native admission."""
import math
from statistics import mean
from collections import Counter
import zenalgo_config as C


def finite(x):
    return type(x) in (float,int) and math.isfinite(x)


def measure(row):
    """Reproduce current 14-bar ATR and compare prior-bar ATR, no future data.

    The alternative uses the same 12-bar range, 4.5 ATR and volume/ROC
    thresholds. It changes only the reference volatility available before
    the possible breakout. Neither measure is a realized outcome label.
    """
    bars=row.get('bars') or []
    n=C.ATR_LENGTH
    if row.get('valid') is not True or row.get('quality')!='OK':return None
    if len(bars)<n+2 or not finite(row.get('tick')) or row['tick']<=0:return None
    if not all(isinstance(b,list) and len(b)==5 and all(finite(x) for x in b) and type(b[0])==int and b[0]%300==0 and 0<b[3]<=min(b[1],b[4])<=max(b[1],b[4])<=b[2] for b in bars):return None
    if not finite(row.get('decision')) or not finite(row.get('asof')) or bars[-1][0]+300!=row['asof'] or row['asof']>row['decision']:return None
    if any(b[0]-a[0]!=300 for a,b in zip(bars,bars[1:])):return None
    if not finite(row.get('volume')) or row['volume']<0:return None
    true_ranges=[max(b[2],a[4])-min(b[3],a[4]) for a,b in zip(bars,bars[1:])]
    atr_now=max(mean(true_ranges[-n:]),row['tick'])
    atr_prior=max(mean(true_ranges[-n-1:-1]),row['tick'])
    leg=bars[-C.COMPRESSION-1:-1];last=bars[-1];high=max(b[2] for b in leg);low=min(b[3] for b in leg)
    def value(atr):
        width=(high-low)/atr;roc=(last[4]-leg[-1][4])/atr
        compressed=width<=C.COMPRESSION_WIDTH
        exp=int(roc>0)-int(roc<0) if compressed and abs(roc)>=C.RELEASE_ROC and (last[4]>high or last[4]<low) and row['volume']>=C.EXPANSION_VOLUME else 0
        return dict(width_atr=width,roc_atr=roc,compressed=compressed,expansion=exp)
    return dict(native=value(atr_now),prior=value(atr_prior),atr_now=atr_now,atr_prior=atr_prior)


def summarize(snapshots):
    counts=Counter();by={};seen=set();unique_counts=Counter()
    for snapshot in sorted(snapshots,key=lambda x:x.get('ts') or 0):
        for row in snapshot.get('rows',[]):
            c=by.setdefault(row['symbol'],Counter()); counts['observations']+=1;c['observations']+=1
            receipt=measure(row)
            if receipt is None:counts['missing']+=1;c['missing']+=1;continue
            # Recorded native metrics can only validate this independent reproduction if exact.
            recorded=row.get('squeeze') or {}; native=receipt['native'];prior=receipt['prior']
            same=all(type(recorded.get(k))==type(native[k]) and recorded[k]==native[k] if k in ('compressed','expansion') else finite(recorded.get(k)) and math.isclose(recorded[k],native[k],rel_tol=1e-10,abs_tol=1e-10) for k in native)
            if not same:counts['native_mismatch']+=1;c['native_mismatch']+=1;continue
            flags=dict(verified=1,native_squeeze=int(native['compressed']),prior_squeeze=int(prior['compressed']),native_expansion=int(bool(native['expansion'])),prior_expansion=int(bool(prior['expansion'])),compression_flip=int(native['compressed']!=prior['compressed']),expansion_flip=int(native['expansion']!=prior['expansion']))
            counts.update(flags);c.update(flags)
            ident=(row['symbol'],row['asof'])
            if ident not in seen:
                seen.add(ident);unique_counts.update(flags)
    return dict(total=dict(counts),per_symbol={k:dict(v) for k,v in by.items()},unique_first_symbol_m5=dict(unique_counts),scope='Sensitivity only; no outcome or independent regime labels; no change to trades.')


def extract(state,sha):
    return dict(sha=sha,ts=state['updated'],revision=state.get('revision_sha'),rows=[dict(symbol=symbol,market_state=v.get('market_state'),quality=v.get('data_quality',{}).get('quality'),asof=v['suite']['mtf']['M5']['asof'],valid=v['suite']['mtf']['M5']['valid'],decision=v['data_quality']['decision_timestamp'],tick=v['quote']['tick'],volume=v['engine']['flow']['volume'],squeeze=v['suite']['modules']['Squeeze']['metrics']['research_v2'],bars=v['suite']['visual']['tail']['M5'][-16:]) for symbol,v in state['rows'].items()])


if __name__=='__main__':
    # Reproduce offline when the listed immutable ledger commits are available.
    import json,subprocess
    from pathlib import Path
    evidence=json.loads(Path(__file__).with_name('regime_results.json').read_text())
    snapshots=[]
    for item in evidence['manifest']:
        sha=item['sha']
        state=json.loads(subprocess.check_output(['git','show',sha+':zenalgo_state.json']))
        snapshot=extract(state,sha)
        if any(snapshot[k]!=item[k] for k in ('sha','ts','revision')):raise ValueError('manifest mismatch')
        snapshots.append(snapshot)
    result=summarize(snapshots)
    for k in result:
        if result[k]!=evidence[k]:raise ValueError('result mismatch: '+k)
    print(json.dumps(result,indent=2))
