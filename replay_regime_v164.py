"""Causal historical candle-only profiles. No synthetic order-flow labels."""
import argparse,json
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from mexc_alpha_cache_v161 import verify_manifest,DAY
from mexc_replay_v154 import iso_ms
from mexc_regime_v164 import CANDLE_PROFILES,choose
from replay_adaptive_v163 import run

def execute(args):
    return run(args,chooser=choose,schema='REGIME_CANDLE_V164')

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--split',required=True);p.add_argument('--profiles',nargs='+',choices=CANDLE_PROFILES,default=list(CANDLE_PROFILES));p.add_argument('--workers',type=int,default=3);p.add_argument('--forward',action='store_true');a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    cfg=verify_manifest(a.data,a.cache);split=iso_ms(a.split)
    if not cfg['start']<split<cfg['end']:p.error('Split must be inside test window')
    if not 1<=a.workers<=4:p.error('Workers must be 1..4')
    if cfg['interval'] not in (120,180,300):p.error('Unsupported cadence')
    if a.forward and (cfg['start']<iso_ms('2026-12-01') or cfg['end']-cfg['start']<7*DAY):p.error('v16.4 forward needs >=7 days starting on/after 2026-12-01')
    from mexc_portfolio_intelligence import contract_spec
    import mexc_multi_scanner as sc
    specs=json.loads((a.data/'contract_specs.json').read_text())['specs'];missing=[s['symbol'] for s in sc.INSTRUMENTS if contract_spec(specs.get(s['symbol'])) is None]
    if missing:p.error('Missing contract specs: '+', '.join(missing))
    with ProcessPoolExecutor(max_workers=a.workers) as pool:list(pool.map(execute,[(a.data,a.cache,a.out,pr,split) for pr in a.profiles]))
    for profile in a.profiles:
        path=a.out/(profile+'.json');z=json.loads(path.read_text());z.update(historical_flow='UNAVAILABLE',interval_sec=cfg['interval'],development_reused_history=cfg['start']<iso_ms('2026-12-01'),notes='Candle-only replay. No historical funding or order-flow snapshots. Fixed $100, risk cap 3 USDT, 5x notional. Scan MDD, no forced close. Research thresholds are not calibrated forecasts.');path.write_text(json.dumps(z,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
