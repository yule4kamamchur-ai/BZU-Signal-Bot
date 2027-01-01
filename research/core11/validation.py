"""Read-only chronological checks. Independent periods, same active revision."""
from collections import Counter, defaultdict
import json
import re
from research.core11.audit import ROOT,END,REV,git,read,distribution
from zenalgo_indicator_diagnostics import five_factor_sources,reference_wilder
from zenalgo_delta import Bar
from zenalgo_evidence import window

def matrix():
    docs=ROOT.parents[1]/'docs'/'modernization'
    rows=json.loads((docs/'FIDELITY_MATRIX.json').read_text())['indicators']
    visual=(docs/'VISUAL_FIDELITY.md').read_text()
    mappings={x[0]:x[1:] for line in (docs/'MOON.md').read_text().splitlines() if line.startswith('| ')
              for x in [[k.strip() for k in line.strip('|').split('|')]] if len(x)==5}
    result=[]
    for r in rows:
        if r['status']!='PARTIAL':continue
        name=r['name']
        link=re.search(r'\| '+re.escape(name)+r' \| \[Wiki\]\(([^)]+)',visual)
        result.append(dict(name=name,source=link[1] if link else r['reference'],source_scope='wiki' if link else 'catalog',
            vendor_formula='UNKNOWN',vendor_error='UNKNOWN',vendor_visual_equivalence='UNKNOWN',
            native_method=r['method'],timeframe=r['timeframe'],inputs=r['inputs'],
            warmup={'Delta':'14 consecutive strict M1 for measured vote','Advanced RSI':'15 M5 closes for Wilder reference',
                    'Q':'114 M5 closes for local SMA-seeded RSI EMA100 reference'}.get(name,'UNKNOWN'),
            limitation=r['limitation'],chart=mappings.get(name,[None,None,'UNKNOWN'])[2],
            causality='local prefix checks only' if name in ('Q','Advanced RSI','Delta') else 'UNKNOWN',
            status='PARTIAL'))
    assert len(result)==21
    return result


def run():
    periods=[defaultdict(Counter),defaultdict(Counter)]
    history=git('rev-list','-240',END).decode().splitlines()[::-1]
    err=defaultdict(list);seen=set();receipts=Counter();scenarios=Counter()
    for i,h in enumerate(history):
        s=read(h)
        assert s['revision_sha']==REV and not s['handoff']
        for k,d in s['rows'].items():
            c=periods[i//120][k]
            cut=d['data_quality']['decision_timestamp']
            end=d['trigger_bar']+60
            hist=s['measurements'][k]
            a=window(hist,end,1,cutoff_ms=int(cut*1000),economics=True)
            b=window(hist,end,14,cutoff_ms=int(cut*1000),economics=True)
            q=d['quote']
            known=q['asof']<=q['received']<=cut and q['oi']==d['oi']['oi'] and d['oi']['valid']
            strict=not b['reason'] and b['thin']==0
            c.update(dict(n=1,strict_m1=int(not a['reason']),strict14=int(strict),
                    exact_aggregate14_including_thin=int(not b['reason']),oi=int(known),
                    paired_point=int(strict and known),proxy=int(d['core']['basis']=='OHLCV_PROXY')))
            proof=five_factor_sources(d,hist,cut)
            receipts[proof['status']]+=1
            if proof['status']=='OBSERVED_NOT_ADMISSION':
                receipts['five_clocked_'+str(proof['clocked_factor_count'])]+=1
                receipts['five_native_'+str(proof['native_non_null_z'])]+=1
            for scenario in s['scenarios'].get(k,{}).values():
                scenarios['watch_ready']+=int(bool(scenario.get('watch_ready')))
                scenarios.update('guard/'+g for g in scenario.get('review_blocks',[]))
                scenarios.update('step/'+g for g in scenario.get('confirmation_timestamps',{}))
            suite=d['suite'];tail=suite['visual']['tail']['M5']
            if not tail or (k,tail[-1][0]) in seen:continue
            seen.add((k,tail[-1][0]))
            ref=reference_wilder([Bar(*bar,None) for bar in tail],cut)
            for name,module,key in [('adx','ADX','adx'),('rsi','Advanced RSI','rsi'),('q_ema100','Q','ema100')]:
                actual=suite['modules'][module]['metrics'].get(key)
                if ref[name] is not None and actual is not None:
                    err[name].append(abs(actual-ref[name]))
    return dict(end=END,revision=REV,periods=periods,split=history[120],five=receipts,
                scenario_observations=scenarios,unique_m5=len(seen),
                local_tail_wilder_absolute_difference={k:distribution(err[k]) for k in ('rsi','adx','q_ema100')},
                indicators=matrix())

if __name__=='__main__': print(json.dumps(run(),ensure_ascii=False,indent=1))
