"""Chronological paper execution (v15.2).
Supports:
- Causal M1 bar processing (stop updates effective AFTER the processed bar)
- Two-stage TP1 (50% partial lock + auto-BE) + Runner (50% to TP2 / structural trail)
- Alpha-Decay Time-Stop (tighten SL at 45m, early exit at 60m if stalled without impulse)
"""
from __future__ import annotations
import math
from mexc_geometry import POLICY, compute_net_be_price, compute_tp1_price, stale_tighten_stop, structural_trail
from mexc_opportunity import cost_r


def advance(active, item, now, *, round_price, legacy_cursor=0):
    side = int(active['side'])
    entry = float(active['entry'])
    risk = float(active['risk'])
    tp = float(active['tp'])
    stop = float(active['stop'])
    tick = float(item.get('tick') or active.get('tick') or .001)
    runner=bool(active.get('v171_runner'))
    if runner:
        from mexc_asset_dna_v171_carry import trend_series, protect as runner_protect
        trends=trend_series(item,now)
        from mexc_runner_v1713 import enabled as retention_enabled, Context, protect as adaptive_protect
        adaptive=bool(active.get('v1713_policy') or active.get('v1715_policy'))
        ctx=Context(item,now) if adaptive else None
        import mexc_position_v1715 as position
        pos_mode='ORIGINAL_RUNNER'
        if adaptive and active.get('v1715_policy') and active.get('sizing'):
            pos_mode=active.get('_v1715_variant') or (position.local_exit.VARIANT if position.local_exit.setting()=='PAPER' and position.local_exit.eligible(active) else 'ADAPTIVE')
        intelligence=pos_mode!='ORIGINAL_RUNNER'
        if intelligence:
            full=item.get('_potential_series') or {}
            pos_item={**item,**{key:full[tf] for key,tf in zip(('candles_5m','candles_15m','_trend_h1','_trend_h4'),('Min5','Min15','Min60','Hour4')) if full.get(tf)}}
            pos_ctx=Context(pos_item,now)
            if active.get('phase')!='PENDING_LIMIT':position.seed(active,now)
    pending = active.get('phase') == 'PENDING_LIMIT'
    start = int(active.get('placed_ts' if pending else 'opened_ts', now))
    if 'processed_until_ts' not in active:
        active['processed_until_ts'] = max(start, int(legacy_cursor or start))
        active['quality'] = 'LEGACY_CURSOR_MIGRATION'
    cursor = max(int(active['processed_until_ts']),int(active.get("stop_effective_ts",0)))
    # A quote-triggered stop becomes effective only at that quote, never earlier in the minute.
    peak = float(active.get('peak_r', 0.))
    quality = active.get('quality', 'OBSERVED_M1')
    if cursor > now:
        return None
    m1 = 'candles_1m' in item
    step = 60000 if m1 else 300000
    if not m1:
        quality = 'LEGACY_M5'
    bars = {int(c['t']) * 1000: c for c in (item.get('candles_1m') if m1 else item.get('candles_5m') or []) or []}
    quote = float(item.get('bid' if side == 1 else 'ask') or item.get('price') or entry)
    quote_ts = int(item.get('quote_ts', now))
    quote_ok = item.get('quote_valid', not m1) and 0 <= now - quote_ts <= 60000 and quote_ts >= start and quote > 0
    expires = int(active.get('expires_ts', start + 8 * 60000))

    tp1_enabled = bool(active.get('tp1_enabled', False))
    tp1_r = float(active.get('tp1_r', 1.0))
    tp1_price = float(active.get('tp1') or compute_tp1_price(entry, risk, side, tick, tp1_r=tp1_r)) if tp1_enabled else None
    partial_pct = float(active.get('partial_pct', 0.50))
    time_stop_enabled = bool(active.get('time_stop_enabled', False))
    stale_tighten_min = int(active.get('stale_tighten_min', 45))
    stale_exit_min = int(active.get('stale_exit_min', 60))

    def _exit_reason(base_reason):
        if runner and base_reason=='BE_STOP':return 'PROFIT_LOCK_STOP'
        if active.get('tp1_hit'):
            if base_reason == 'TAKE_PROFIT':
                return 'TP1_RUNNER_TP'
            if base_reason in ('BE_STOP', 'STOP'):
                return 'TP1_BE_STOP'
        return base_reason

    def _trigger_tp1(ts):
        nonlocal stop, cursor, quality
        if not tp1_enabled or active.get('tp1_hit') or tp1_price is None:
            return
        be_price = compute_net_be_price(
            entry, side, tick,
            fee_rate=float(active.get('fee_rate', 0.)),
            slip_rate=float(active.get('slippage_rate', 0.)),
        )
        moved = False
        if side * (be_price - stop) > tick / 2:
            stop = be_price
            moved = True
        cursor=max(cursor,ts)
        if ts % step and quality=="OBSERVED_M1": quality="QUOTE_TP1_UNOBSERVED_INTRABAR"
        active.update(
            tp1_hit=True,
            tp1_hit_ts=ts,
            tp1_fill_price=tp1_price,
            partial_pct=partial_pct,
            remaining_pct=round(1.0 - partial_pct, 2),
            be_armed=True,
            stop_effective_ts=ts,
            trail_reason='TP1_50_BE',
            time_stop_countdown_min=None,
            action_alert={
                'code': 'TP1_50_BE',
                'level': 'success',
                'ts': ts,
                'title_ua': f'⚡ УВАГА: ФІКСУЄМО {int(round(partial_pct * 100))}% (TP1 +{tp1_r:.2f} R) · СТОП ПЕРЕНЕСЕНО В Б/У',
                'detail_ua': (
                    f'Фіксація {partial_pct:.0%} по {tp1_price}. '
                    f'{"Стоп залишку перенесено в Б/У (" + str(stop) + "). " if moved else ""}'
                    f'Решта {1-partial_pct:.0%} іде як Runner до TP {tp}.'
                ),
            },
        )

    def finish(reason, price, ts):
        close_r = None
        if not reason.startswith('LIMIT_') and risk > 0:
            if active.get('tp1_hit') and active.get('tp1_fill_price') is not None:
                pp = float(active.get('partial_pct', 0.50))
                g1 = side * (float(active['tp1_fill_price']) - entry) / risk
                g2 = side * (price - entry) / risk
                gross = pp * g1 + (1.0 - pp) * g2
            else:
                gross = side * (price - entry) / risk
            cost = cost_r(active, price, partial=bool(active.get('tp1_hit')))
            fund_r = float(active.get('funding_r') or 0.)
            close_r = round(gross - cost - fund_r, 4)
        be_reasons = list(active.get('be_trigger_reasons') or [])
        be_target_net_r = active.get('be_target_net_r')
        active.update(
            stop=stop, peak_r=peak, processed_until_ts=cursor, quality=quality,
            close_r=close_r, be_trigger_reasons=be_reasons, be_target_net_r=be_target_net_r,
        )
        return {
            'reason': _exit_reason(reason), 'exit': price, 'closed_ts': ts, 'quality': quality,
            'peak_r': round(peak, 4), 'close_r': close_r,
            'be_trigger_reasons': be_reasons, 'be_target_net_r': be_target_net_r,
        }

    def fill(ts):
        nonlocal pending, start, quality
        pending = False
        start = ts
        quality = 'AMBIGUOUS_LIMIT_FILL' if quality == 'OBSERVED_M1' or (str(active.get('model_schema','')).startswith('MEXC_V167_') and quality=='PARTIAL_ENTRY_BAR' and not active.get('data_gap')) else quality
        active.update(phase='OPEN', opened_ts=ts, opened_kyiv=None, peak_r=0., be_armed=False)

    def cross(lo, hi, o, ts):
        # Stop-first if both levels touched; adverse gaps execute at open, not the old stop.
        stop_hit = lo <= stop if side == 1 else hi >= stop
        tp_hit = hi >= tp if side == 1 else lo <= tp
        if stop_hit:
            if tp_hit and not runner and quality == 'OBSERVED_M1':
                active['ambiguous_ohlc'] = True
            return ('BE_STOP' if active.get('be_armed') else 'STOP', min(o, stop) if side == 1 else max(o, stop))
        if tp_hit and not runner:
            return ('TAKE_PROFIT', tp)
        return None

    # A delayed scan cannot activate a new Runner stop inside already elapsed bars.
    decision_bar = None
    for ts, c in sorted(bars.items()):
        end = ts + step
        if end <= cursor or end > now:
            continue
        if ts > cursor:
            quality = 'DATA_GAP'
            active['data_gap'] = True
        partial = ts < cursor or ts < start
        try:
            o, h, l, cl = map(float, (c['o'], c['h'], c['l'], c['c']))
        except (KeyError, ValueError, TypeError):
            quality = 'DATA_GAP'
            continue
        if not all(math.isfinite(v) for v in (o, h, l, cl)) or not 0 < l <= min(o, cl) <= max(o, cl) <= h:
            quality = 'DATA_GAP'
            continue
        if partial:
            if runner and adaptive and not pending and ts < int(active.get('stop_effective_ts', 0)) < end:
                # Intraminute low/high cannot establish whether a touch preceded activation.
                # Only the close (or a later executable quote) is admissible here.
                if (l <= stop if side == 1 else h >= stop) and side*(cl-stop)>0:
                    active['v1714_partial_stop_touch'] = dict(bar_start_ts=ts,bar_end_ts=end,stop=stop,stop_effective_ts=active['stop_effective_ts'],low=l,high=h,close=cl,observed_ts=now)
            if quality == 'OBSERVED_M1':
                could_touch = (l <= stop or h >= tp or h >= entry + .9 * risk) if side == 1 else (h >= stop or l <= tp or l <= entry - .9 * risk)
                if pending:
                    could_touch = True
                if could_touch:
                    quality = 'PARTIAL_ENTRY_BAR'
            o = h = l = cl
            active['partial_entry_bar'] = True
        if pending:
            if ts >= expires or end > expires:
                return finish('LIMIT_EXPIRED', entry, expires)
            if active.get("alpha_limit_strict"):
                touched = l <= entry-tick+1e-12 if side == 1 else h >= entry+tick-1e-12
            else:
                touched = l <= entry if side == 1 else h >= entry
            if touched and end <= expires:
                fill(end)
                if (l <= stop if side == 1 else h >= stop):
                    cursor = end
                    return finish('STOP', min(o, stop) if side == 1 else max(o, stop), end)
                cursor = end
                continue
            if (side == 1 and tp > entry and h >= entry + 0.75 * (tp - entry)) or (side == -1 and tp < entry and l <= entry - 0.75 * (entry - tp)):
                return finish('LIMIT_MISSED_TARGET', entry, end)
            # v17.7 one-time reprice from distal to prox on the SAME order, SAME stop, SAME dollar risk.
            if (active.get('v177_two_step_limit') and active.get('v177_limit_stage') == 'DISTAL'
                    and end < expires and not (l <= stop if side == 1 else h >= stop)):
                prox_e = float(active.get('v177_prox_entry') or 0.0)
                if prox_e > 0 and (l <= prox_e if side == 1 else h >= prox_e):
                    old_risk = float(active.get('risk') or (side * (entry - stop)))
                    new_risk = side * (prox_e - stop)
                    if old_risk > 0 and new_risk > 0:
                        scale_f = min(1.0, old_risk / new_risk)
                        sz = active.get('sizing')
                        if isinstance(sz, dict):
                            for qk in ('qty', 'contracts', 'position_usdt', 'notional_usdt'):
                                if isinstance(sz.get(qk), (int, float)) and sz[qk] > 0:
                                    sz[qk] = sz[qk] * scale_f
                            if 'contracts' in sz and isinstance(sz.get('contracts'), (int, float)):
                                sz['contracts'] = max(1, int(sz['contracts']))
                            if isinstance(sz.get('qty'), (int, float)) and isinstance(sz.get('position_usdt'), (int, float)):
                                sz['position_usdt'] = sz['qty'] * prox_e
                        active['entry'] = entry = prox_e
                        active['risk'] = new_risk
                        active['v177_limit_stage'] = 'PROX'
                        active['v177_repriced_ts'] = end
            cursor = end
            continue

        hit = cross(l, h, o, end)
        cursor = end
        if hit:
            if runner and adaptive:
                active['v1714_exit_evidence'] = dict(source='M1_CLOSE' if partial else 'M1_OHLC',bar_start_ts=ts,bar_end_ts=end,open=o,high=h,low=l,close=cl,applied_stop=stop,stop_effective_ts=active.get('stop_effective_ts'),processed_at_ts=now)
            # For new partial policy a direct target hit includes the already-crossed TP1.
            if hit[0]=='TAKE_PROFIT' and active.get('idea_review_enabled') and tp1_enabled and not active.get('tp1_hit') and tp1_price is not None and side*(tp-tp1_price)>0:
                _trigger_tp1(end)
            return finish(hit[0], hit[1], end)

        peak = max(peak, (h - entry) / risk if side == 1 else (entry - l) / risk)

        # Two-stage TP1 (50% partial lock + auto-BE) checked after bar close (causal: BE applies to later bars).
        if tp1_enabled and not active.get('tp1_hit') and tp1_price is not None:
            tp1_touched = (h >= tp1_price) if side == 1 else (l <= tp1_price)
            if tp1_touched:
                _trigger_tp1(end)

        # Confirmed structural M5 trailing (post-bar update).
        if runner:
            if not partial and step==60000:
                if adaptive:
                    decision_bar = (end,cl)
                else:
                    stop=runner_protect(active,stop,peak,cl,end,tick,trends)
        elif active.get('alpha_exit_policy') in ('V166_STATIC','V167_TREND','V167_REVERSAL'):
            pass  # Preserve the tested fixed stop/target hypothesis.
        elif active.get('geometry_policy') == POLICY:
            if not partial:
                prev_stop = stop
                stop = structural_trail(active, (o, h, l, cl), stop, peak, end, tick, step)
                if side * (stop - prev_stop) > tick / 2:
                    active['action_alert'] = {
                        'code': 'STRUCTURAL_TRAIL',
                        'level': 'success',
                        'ts': end,
                        'title_ua': f'🛡 УВАГА: СТОП ПЕРЕНЕСЕНО ЗА M5-СТРУКТУРОЮ ({stop})',
                        'detail_ua': f'Підтверджено структурний M5-свінг. Новий стоп: {stop}.',
                    }
        else:
            lock = .55 if peak >= 1.40 else .05 if peak >= .90 else None
            if lock is not None:
                new = round_price(entry + side * lock * risk, tick)
                if side * (new - stop) > 0:
                    stop = new
                    active.update(be_armed=True, stop_effective_ts=end)

        # Research-only M1 profit protection; old stop/TP were checked above.
        if not partial and active.get('alpha_exit_policy') in ('V163_M1_SWING','V163_M1_LOCK'):
            from mexc_adaptive_alpha_v163 import protect_m1
            stop=protect_m1(active,(o,h,l,cl),stop,peak,end,tick,step)

        if not partial and active.get('alpha_exit_policy')=='V165_CORE_LOCK':
            from mexc_core_v165 import protect
            stop=protect(active,(o,h,l,cl),stop,peak,end,tick,step)

        # Alpha-Decay Time-Stop (only when trade has NOT hit TP1 and has no momentum after 45–60 min).
        if time_stop_enabled and not active.get('tp1_hit'):
            elapsed_min = (end - start) / 60000.0
            cur_r = side * (cl - entry) / risk if risk > 0 else 0.0
            if elapsed_min >= stale_exit_min and peak < 0.55 and -0.25 <= cur_r <= 0.45:
                return finish('STALE_EXIT', cl, end)
            if elapsed_min >= stale_tighten_min and peak < 0.55 and -0.35 <= cur_r <= 0.45:
                prev_stop = stop
                stop = stale_tighten_stop(active, stop, cl, end, tick)
                rem_min = max(1, int(round(stale_exit_min - elapsed_min)))
                active['time_stop_countdown_min'] = rem_min
                if side * (stop - prev_stop) > tick / 2 or not active.get('action_alert'):
                    active['action_alert'] = {
                        'code': 'STALE_TIGHTEN',
                        'level': 'warn',
                        'ts': end,
                        'title_ua': f'⏱ УВАГА: СТОП ПЕРЕНЕСЕНО (ТАЙМ-СТОП) · ЗАКРИТТЯ ЧЕРЕЗ ~{rem_min} ХВ',
                        'detail_ua': f'Немає імпульсу {int(elapsed_min)} хв. Стоп підтягнуто до {stop}. Якщо ціна не піде, угоду буде закрито достроково через ~{rem_min} хв.',
                    }

    if now - cursor > step * 2:
        quality = 'DATA_GAP'
        active['data_gap'] = True

    # All available closed bars have been checked against the previously active
    # stop. A new adaptive stop is decided only now, never at an earlier candle
    # during catch-up. Use an executable quote newer than the last full M1;
    # exact close-time simulation can instead use that observed close.
    if runner and adaptive and not pending and decision_bar is not None:
        end,cl=decision_bar
        fresh_decision_quote=quote_ok and quote_ts>=cursor and quote_ts>=end and quote_ts>start
        if fresh_decision_quote and side*(quote-stop)<=0:
            active['v1714_exit_evidence']=dict(source='QUOTE',quote=quote,quote_ts=quote_ts,applied_stop=stop,stop_effective_ts=active.get('stop_effective_ts'),processed_at_ts=now)
            if quote_ts>cursor and quality=='OBSERVED_M1':quality='QUOTE_EXIT_UNOBSERVED_INTRABAR'
            return finish('BE_STOP' if active.get('be_armed') else 'STOP',quote,quote_ts)
        if end==now//step*step and (fresh_decision_quote or now==end):
            price=quote if fresh_decision_quote else cl
            old_stop=stop
            review=None
            if intelligence:
                review=position.assess(active,pos_ctx,price,stop,peak,end,now,tick)
                active['v1715_decision']=review
                if review.get('confirmed_exit') and fresh_decision_quote and pos_mode!='EARLY_PROTECTION':
                    ev=(review.get('analogue') or {}).get('lower_delta_usd')
                    if pos_mode=='EXPECTED_VALUE_HOLD' and not review.get('anchor_break') and ev is not None and ev>0:
                        review.update(state='REVIEW',reason='EV_RESEARCH_HOLD',next_action='WAIT_CONFIRMATION',confirmed_exit=False)
                    else:
                        # Do not amend a stop on the same decision that exits.
                        # The price is the fresh quote; the execution record is
                        # stamped at the actual scan, not an earlier candle.
                        cursor=max(cursor,quote_ts)
                        if quote_ts>end and quality=='OBSERVED_M1':quality='QUOTE_EXIT_UNOBSERVED_INTRABAR'
                        review.update(executed_ts=now,execution_quote_ts=quote_ts,applied_stop=stop,stop_tightened=False)
                        if active.get('v1713_runner_state'):active['v1713_runner_state']['exit_pending']=False
                        active['v1714_exit_evidence']=dict(source='THESIS_QUOTE',quote=quote,quote_ts=quote_ts,applied_stop=stop,stop_effective_ts=active.get('stop_effective_ts'),processed_at_ts=now)
                        return finish('V172_LOCAL_REVERSAL' if review.get('reason')=='LOCAL_REVERSAL_CONFIRMED' else 'V1715_THESIS_INVALIDATED',quote,now)
            stop=adaptive_protect(active,stop,peak,price,end,tick,trends,pos_ctx if intelligence else ctx,quality,review=review)
            if intelligence and pos_mode in ('ADAPTIVE','EARLY_PROTECTION','EXPECTED_VALUE_HOLD',position.local_exit.VARIANT) and review.get('early_stop') is not None and side*(review['early_stop']-stop)>tick*.5 and position.net_per_unit(active,review['early_stop'])>0:
                stop=review['early_stop']
                is_1r_be=review.get('reason')==position.local_exit.FALLBACK_REASON
                policy=position.local_exit.FALLBACK_REASON if is_1r_be else position.local_exit.POLICY if review.get('reason')=='LOCAL_STRUCTURAL_LOCK' else position.POLICY
                active.update(be_armed=True,trail_reason=policy)
                if is_1r_be:
                    active['be_trigger_reasons']=list(review.get('be_trigger_reasons') or [])
                    active['be_target_net_r']=review.get('be_target_net_r')
                    active.setdefault('v172_local_exit',{})['be_1r_applied']=dict(
                        ts=now,stop=stop,peak_r=round(peak,4),
                        be_trigger_reasons=active['be_trigger_reasons'],
                        be_target_net_r=active['be_target_net_r'],
                    )
                active['action_alert']=dict(
                    code=policy,level='success',ts=now,
                    title_ua=f'Захист 1R→BE: SL {stop}' if is_1r_be else f'Захист прибутку: SL {stop}',
                    detail_ua='Розворот після 1R та вичерпання імпульсу: перенос SL в чистий BE, діє з поточного сканування.' if is_1r_be else 'Підтверджений структурний рівень, діє з поточного сканування.',
                )
            rs=active['v1713_runner_state']
            rs.update(decision_ts=now,decision_bar_end_ts=end,decision_quote_ts=quote_ts if fresh_decision_quote else None)
            if intelligence:
                rs['exit_pending']=False
                if review['state']=='PROTECT' and pos_mode=='STRUCTURE_HOLD':
                    review.update(state='REVIEW',reason='STRUCTURE_AT_RISK',next_action='WAIT_CONFIRMATION')
                # Display the effective stop, including any early protection,
                # not the intermediate Runner calculation.
                protected=max(0.,position.net_per_unit(active,stop))
                max_net=max(0.,position.net_per_unit(active,entry+side*peak*risk))
                rs.update(protected_net_usd=position.dollars(active,protected),retention_actual_pct=round(min(1.,protected/max_net)*100,1) if max_net>0 else 0.)
                review['applied_stop']=stop
                review['stop_tightened']=side*(stop-old_stop)>tick*.5
                if review['state']=='PROTECT' and not review['stop_tightened']:
                    review.update(state='REVIEW',reason='STRUCTURE_AT_RISK',next_action='WAIT_CONFIRMATION')
            if side*(stop-old_stop)>tick*.5:
                active.update(stop_effective_ts=now,v1714_stop_change=dict(previous_stop=old_stop,new_stop=stop,decision_ts=now,bar_end_ts=end,quote_ts=quote_ts if fresh_decision_quote else None,reference_price=price))
                if active.get('action_alert'):
                    active['action_alert'].update(ts=now,detail_ua='Новий SL діє з поточного сканування, не з минулої свічки. Модельний прибуток не гарантований.')

    if pending:
        if now >= expires:
            return finish('LIMIT_EXPIRED', entry, expires)
        if quote_ok and quote_ts >= cursor and quote_ts > start:
            fill_quote = float(item.get('ask' if side == 1 else 'bid') or quote)
            if side * (fill_quote - entry) <= (-tick if active.get("alpha_limit_strict") else 0):
                fill(quote_ts)
                cursor = max(cursor, quote_ts)
                if side * (quote - stop) <= 0:
                    return finish('STOP', quote, quote_ts)
    elif quote_ok and quote_ts >= cursor and quote_ts > start:
        if side * (quote - stop) <= 0:
            if runner and adaptive:
                active['v1714_exit_evidence']=dict(source='QUOTE',quote=quote,quote_ts=quote_ts,applied_stop=stop,stop_effective_ts=active.get('stop_effective_ts'),processed_at_ts=now)
            if quote_ts > cursor and quality == 'OBSERVED_M1':
                quality = 'QUOTE_EXIT_UNOBSERVED_INTRABAR'
            return finish('BE_STOP' if active.get('be_armed') else 'STOP', quote, quote_ts)
        if runner and adaptive:
            retention=active.get('v1713_runner_state') or {}
            known=retention.get('asof_ts',0)
            if intelligence and pos_mode=='EARLY_PROTECTION':
                review=active.get('v1715_decision') or {}
                if review.get('confirmed_exit'):
                    review.update(state='REVIEW',reason='STRUCTURE_AT_RISK',next_action='WAIT_CONFIRMATION',confirmed_exit=False)
            if (not intelligence or pos_mode=='EARLY_PROTECTION') and (retention.get('exit_pending') or (intelligence and pos_mode=='EARLY_PROTECTION' and retention.get('impulse')=='EXHAUSTED' and peak>=1.5 and active.get('be_armed'))) and 0<=quote_ts-known<=120000:
                cursor=quote_ts
                if quote_ts>known and quality=='OBSERVED_M1':quality='QUOTE_EXIT_UNOBSERVED_INTRABAR'
                retention.update(exit_pending=False,exit_signal_ts=retention.get('impulse_signal_ts',known),exit_quote_ts=quote_ts)
                active['v1714_exit_evidence']=dict(source='IMPULSE_QUOTE',quote=quote,quote_ts=quote_ts,applied_stop=stop,stop_effective_ts=active.get('stop_effective_ts'),processed_at_ts=now)
                return finish('V1713_IMPULSE_EXHAUSTED',quote,quote_ts)
        if not runner and side * (quote - tp) >= 0:
            if quote_ts > cursor and quality == 'OBSERVED_M1':
                quality = 'QUOTE_EXIT_UNOBSERVED_INTRABAR'
            if active.get('idea_review_enabled') and tp1_enabled and not active.get('tp1_hit') and tp1_price is not None and side*(tp-tp1_price)>0:
                _trigger_tp1(quote_ts)
            return finish('TAKE_PROFIT', tp, quote_ts)
        if tp1_enabled and not active.get('tp1_hit') and tp1_price is not None:
            if side * (quote - tp1_price) >= 0:
                _trigger_tp1(quote_ts)
        if active.get('idea_review_enabled') and item.get('analysis_fresh') and quote_ts>cursor and now-start>=15*60000:
            wave=item.get('local_wave') or {}; m5=wave.get('m5') or {}; m15=wave.get('m15') or {}
            if wave.get('side')==-side and m5.get('side')==-side and m15.get('side')==-side and m5.get('efficiency',0)>=.65 and side*(quote-entry)/risk<.25:
                cursor=quote_ts
                if quality=='OBSERVED_M1': quality='QUOTE_EXIT_UNOBSERVED_INTRABAR'
                return finish('THESIS_DECAY',quote,quote_ts)
        if time_stop_enabled and not active.get('tp1_hit'):
            elapsed_min = (now - start) / 60000.0
            cur_r = side * (quote - entry) / risk if risk > 0 else 0.0
            if elapsed_min >= stale_exit_min and peak < 0.55 and -0.25 <= cur_r <= 0.45:
                return finish('STALE_EXIT', quote, quote_ts)
            if 30.0 <= elapsed_min < stale_exit_min and peak < 0.55 and cur_r <= 0.45:
                rem_min = max(1, int(round(stale_exit_min - elapsed_min)))
                active['time_stop_countdown_min'] = rem_min
                if elapsed_min >= stale_tighten_min and not active.get('action_alert'):
                    active['action_alert'] = {
                        'code': 'STALE_COUNTDOWN',
                        'level': 'warn',
                        'ts': quote_ts,
                        'title_ua': f'⏱ УВАГА: УГОДА БУДЕ ЗАКРИТА ЧЕРЕЗ ~{rem_min} ХВ (НЕМАЄ ІМПУЛЬСУ)',
                        'detail_ua': f'Позиція без розвитку {int(elapsed_min)} хв (Alpha-Decay Time-Stop). Готуйтесь до дострокового закриття.',
                    }

    if runner and adaptive and intelligence and not pending:
        if (active.get('v1715_decision') or {}).get('asof_ts')!=now:
            position.stale(active,now)
        elif not quote_ok and now!=cursor:
            position.stale(active,now)
        # Never display an executable EXIT after the fresh-quote opportunity passed.
        elif active['v1715_decision'].get('state')=='EXIT':
            active['v1715_decision'].update(state='REVIEW',reason='EXIT_AWAITING_QUOTE',next_action='WAIT_FRESH_QUOTE',confirmed_exit=False)
    active.update(
        stop=stop, peak_r=peak, processed_until_ts=cursor, quality=quality,
        current_price=quote if quote_ok else active.get('current_price', entry),
    )
    return None
