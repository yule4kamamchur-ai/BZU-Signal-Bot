/* Atlas · Live WebSocket MEXC Prices + Entry-Levels Chart */
(function () {
  'use strict';

  const STATE_URL = './multi_scanner_state.json';
  // Injected only into the GitHub Pages artifact. Worker stays same-origin.
  const RAW_STATE_URL = document.querySelector('meta[name="bzu-state-source"]')?.content || '';
  let snapshotSource = '';
  let fetchDetails = '';
  const snapshotClock = d => Math.max(Number(d?.updated_ts || 0), Number(d?.last_attempt_ts || 0));
  const MEXC_WS_URL = 'wss://contract.mexc.com/edge';
  const SYMBOLS = ['SOL_USDT', 'LINK_USDT', 'LTC_USDT', 'APT_USDT', 'ORDI_USDT', 'SUI_USDT', 'NEAR_USDT', 'BTC_USDT'];
  let latestData = null;
  let scannerFetchError = false;
  let scanLoading = false;
  let selectedSymbol = null;
  let selectedTf = '15m';
  let livePrices = {};
  let livePriceTs = {};
  let liveChanges = {};
  let chart = null;
  let candleSeries = null;
  let priceLines = [];
  let lastBars = [];
  let chartQuoteLine = null;
  let ws = null;
  let wsPingTimer = null;

  const $ = (id) => document.getElementById(id);

  function formatLeverage(v) { const n=Number(v); return Number.isInteger(n)?String(n):n.toFixed(2); }
  function posNum(v) {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(v);
    return Number.isFinite(n) && n > 0 ? n : null;
  }

  function fmtPrice(v, tick) {
    const num = posNum(v);
    if (num === null) return '—';
    let dec = 2;
    if (tick && tick > 0 && tick < 1) {
      dec = Math.min(6, Math.max(0, Math.round(-Math.log10(tick))));
    } else if (num < 1) {
      dec = 4;
    } else if (num < 20) {
      dec = 3;
    }
    return num.toFixed(dec);
  }

  const escapeHtml = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const dirText = (n) => n === 1 ? 'LONG ↑' : n === -1 ? 'SHORT ↓' : 'нейтрально';
  const rejectUa = {
    GEOMETRY_OR_EXECUTION:'непридатна геометрія / ціна', INVALID_STRUCTURE:'некоректний SL', DISTANT_INVALIDATION:'надто далекий SL', NEAR_LIQUIDITY:'близька ліквідність / RR', WIDE_SPREAD:'широкий спред', CHASE_DISTANCE:'ціна вже відійшла', OPPOSITE_IMPULSE:'зустрічний імпульс', DELAYED_DATA_GAP:'пропуск M1 після тригера', INVALIDATED_AFTER_TRIGGER:'структуру зламано після тригера', DELAYED_WAVE_SPENT:'хвиля вже пройдена', LOW_EVIDENCE_SCORE:'недостатньо доказів', NO_LOCAL_SHIFT_EVIDENCE:'немає локальної зміни структури', CURRENT_WAVE_OPPOSES:'поточна хвиля проти', M1_NO_M5_CONTEXT:'M1 без контексту M5', M1_WEAK_REVERSAL:'слабкий розворот M1', SIGNAL_CONSUMED:'сигнал використано', SIGNAL_BEFORE_LAST_EXIT:'тригер до останнього виходу', PORTFOLIO_BUDGET:'спільний бюджет вичерпано', CYCLE_AFTER_CLOSE:'новий цикл після закриття', CLUSTER_BUSY:'слот зайнято'
  };
  function directionPanel(item) {
    const d=item.direction_diagnostics;
    if (!d) return '';
    const w=item.local_wave || {}, rel=item.relative_strength || {};
    const rows=[1,-1].map(side=>{
      const x=d[String(side)] || {}; const m5=(x.windows_checked||[]).filter(y=>y.tf==='M5').length;
      const codes=[...(x.rejections||[]),...(item.side===side?(item.rejection_codes||[]):[])];
      const reasons=[...new Set(codes)].map(k=>rejectUa[k]||k).join(' · ');
      const last=(x.windows_checked||[]).find(y=>y.tf==='M5'&&y.offset===0);
      const evidence=last&&Number.isFinite(last.body_atr)?` · тіло ${last.body_atr.toFixed(2)} ATR · RVOL ${last.rvol??'—'}`:'';
      return `<div class="ms-dir-row"><strong class="${side===1?'ms-up':'ms-dn'}">${dirText(side)}</strong><span>M5 ${m5}/2 · кандидатів ${Number(x.detected||0)} · пройшли ${Number(x.ready||0)}${evidence}</span><small>${escapeHtml(reasons || (x.detected?'Геометрію перевірено':'Немає підтвердженого тригера'))}</small></div>`;
    }).join('');
    const relText=rel.available ? ` · vs BTC ${Number(rel.relative_atr).toFixed(2)} ATR (${dirText(rel.side)})` : '';
    const trigger=item.trigger_tf ? ` · тригер ${escapeHtml(item.trigger_tf)}${item.trigger_offset===1?' (попередня)':''}${Number.isFinite(item.signal_age_sec)&&item.status!=='IN_TRADE'?' · '+Math.round(item.signal_age_sec)+' с':''}` : '';
    return `<div class="ms-direction-panel"><small>АНАЛІЗ ОБОХ НАПРЯМКІВ · НЕ ЙМОВІРНІСТЬ</small><p>${escapeHtml(item.regime||'')} · ${escapeHtml(item.market_state?.phase||'')} / ${escapeHtml(item.market_state?.volatility||'')} · M5 ${dirText(w.m5?.side)} · M15 ${dirText(w.m15?.side)}${escapeHtml(relText)}${trigger}</p>${rows}</div>`;
  }

  function arrow(bias) {
    if (bias === 1) return '<span class="ms-up">↑</span>';
    if (bias === -1) return '<span class="ms-dn">↓</span>';
    return '<span class="ms-flat">↔</span>';
  }

  function getRiskInputs() {
    const dep = Math.max(10, Math.min(100, parseFloat($('ms-deposit')?.value || '100') || 100));
    const riskUsd = Math.max(0.5, Math.min(5, parseFloat($('ms-risk')?.value || '5') || 5));
    const maxLev = Math.max(1, Math.min(5, Math.floor(parseFloat($('ms-lev')?.value || '5') || 5)));
    return { dep, riskUsd, maxLev };
  }

  function calcSizing(entry, stop, tp) {
    const e = posNum(entry), s = posNum(stop), t = posNum(tp);
    if (!e || !s || !t) return null;
    const { dep, riskUsd, maxLev } = getRiskInputs();
    const slPct = Math.abs(e - s) / e;
    const tpPct = Math.abs(t - e) / e;
    if (!Number.isFinite(slPct) || slPct <= 0) return null;
    const targetRisk = riskUsd;
    const maxNotional = dep * maxLev;
    const notional = Math.min(maxNotional, targetRisk / slPct);
    const effLev = notional / dep;
    return {
      notional: notional.toFixed(0),
      effLev: formatLeverage(effLev),
      riskUsd: (notional * slPct).toFixed(2),
      profitUsd: (notional * tpPct).toFixed(2),
      slPct: (slPct * 100).toFixed(2),
      tpPct: (tpPct * 100).toFixed(2),
    };
  }

  function displayedSizing(item) {
    if ((item.status === 'IN_TRADE' || item.status === 'READY') && item.sizing) {
      const a=item.sizing;
      const nominal=Number(a.position_usdt);
      const currentBase=Number(latestData?.main_policy?.position_margin_usdt ?? latestData?.portfolio?.position_margin_usdt);
      const oldBase=Number(a.deposit_usdt);
      const allocation=item.main_profile==='V168_PROFIT_5_7'&&Number.isFinite(currentBase)&&currentBase>0?Math.min(currentBase,oldBase):oldBase;
      const actualEff=Number.isFinite(allocation)&&allocation>0&&Number.isFinite(nominal)&&nominal>0?nominal/allocation:Number(a.effective_leverage);
      return {allocation,oldAllocation:oldBase,notional:Number(a.position_usdt || 0).toFixed(2),marginUsd:a.v168_margin_usd!=null?Number(a.v168_margin_usd).toFixed(2):null,effLev:Number.isFinite(actualEff)&&actualEff>0?formatLeverage(actualEff):null,riskUsd:Number(a.portfolio_reserved_risk_usd ?? a.risk_usd ?? 0).toFixed(2),profitUsd:Number(a.v168_net_tp_usd ?? a.target_profit_usd ?? 0).toFixed(2),netTarget:a.v168_net_tp_usd!=null,contractLev:a.v168_leverage!=null?formatLeverage(a.v168_leverage):null,slPct:Number(a.sl_pct || 0).toFixed(2),tpPct:Number(a.tp_pct || 0).toFixed(2)};
    }
    return calcSizing(item.entry,item.stop,item.tp);
  }

  function statusClass(status) {
    if (status === 'IN_TRADE') return 'ms-pill-intrade';
    if (status === 'READY') return 'ms-pill-ready';
    if (status === 'WATCH') return 'ms-pill-watch';
    return 'ms-pill-wait';
  }

  // Presentation only: the server status, not the score, determines the displayed action.
  function isSnapshotStale(data) {
    if (!data) return true;
    const ts = Number(data.updated_ts || 0), interval = Number(data.health?.expected_interval_sec || 300);
    return !ts || Date.now() - ts > (interval + 60) * 1000 || scannerFetchError || ['FAILED_DATA','FAILED_CYCLE'].includes(data.health?.status);
  }

  const routeLabels1683={LOCAL_M5_BOS:'Локальний BOS M5',LOCAL_M1_IGNITION:'Ранній рух M1',LOCAL_M5_CONTINUATION:'Продовження M5',ST_M15_CONTROL:'M1 3–6',ST_M1_SHORT_PULLBACK:'M1 1–2',ST_M5_STRUCTURE:'Структура M5',EARLY_TREND_M1:'Початок тренду',ST_LIMIT_RETEST:'LIMIT-ретест',RETEST_12:'Retest 12',MEMORY_RETEST:'Memory Retest',LIQUIDITY_SWEEP:'Sweep',SMC_ORDER_BLOCK:'Order block',SMC_FVG:'FVG',SMC_ACCUMULATION:'Накопичення / розподіл',SMC_SWEEP_MSS:'Sweep / MSS'};
  const routeReasons1683={NO_LOCAL_BREAK:'немає нового локального пробою',LOCAL_BREAK_FAILED:'пробій не втримався',LOCAL_M5_OPPOSING:'локальна M5 структура проти M1',SMC_COUNTER_LOCAL_WAIT_REACTION:'контртрендова зона — потрібна реакція',SMC_NO_LIVE_ZONE:'немає актуальної зони',SMC_WAIT_RETEST:'очікуємо ретест',SMC_NO_STRUCTURAL_TARGET:'немає структурної цілі',NO_PATTERN:'немає патерну',DATA_UNAVAILABLE:'дані недоступні',DRAIN_ONLY:'лише супровід',DETECTED:'знайдено',GEOMETRY_OK:'геометрія підтверджена',READY:'підтверджено',SHADOW:'перевірка Shadow',ELIGIBLE:'допущено',SELECTED:'обрано',STALE_TRIGGER:'застарілий тригер',CONSUMED:'сигнал використано',DATA_GAP_AFTER_TRIGGER:'розрив даних',INVALIDATED:'злам структури',OPPOSITE_IMPULSE:'зустрічний імпульс',TREND_OR_REGIME_CHANGED:'зміна режиму',RETEST_NOT_REACHABLE:'ціна ретесту недоступна',CHASE_OR_REVERSED:'ціна відійшла',MOVE_SPENT:'рух пройшов',ENTRY_INVALID:'некоректний вхід',STOP_OR_SPREAD:'SL або спред',NEAR_LIQUIDITY_OR_COST:'близька ціль або витрати',ST_NO_M1_PULLBACK:'немає класичного відкату',ST_LATE_OR_REVERSED:'рух пройшов / розворот',ST_DATA_UNAVAILABLE:'дані недоступні',ST_STOP_OR_SPREAD:'SL або спред'};
  const simpleReasons = {
    LOCAL_BREAK_FAILED:'Локальний пробій не втримався',LOCAL_M5_OPPOSING:'M1 не зламав зустрічну структуру M5',SMC_COUNTER_LOCAL_WAIT_REACTION:'Контртрендова зона — очікуємо реакцію',NO_LOCAL_BREAK:'Немає нового локального пробою',
    SMC_NO_LIVE_ZONE:'Немає актуальної структурної зони',SMC_WAIT_RETEST:'Очікуємо ретест',SMC_NO_STRUCTURAL_TARGET:'Немає структурної цілі',V1688_NEGATIVE_POLICY:'Накопичена негативна статистика цієї політики',V1688_UNGROUNDED_TARGET:'Немає підтвердженої зони або структурної проєкції TP',V1688_INVALID_STRUCTURAL_PILOT:'Некоректна структурна конструкція',V168_FORECAST_UNCERTAIN:'Недостатньо підстав для PAPER-входу',V168_NEGATIVE_EVIDENCE:'Негативна історія сумісних входів',INVALIDATED:'Структуру зламано',CHASE_OR_REVERSED:'Ціна відійшла від точки входу',STOP_OR_SPREAD:'Непридатний SL або спред',DATA_GAP_AFTER_TRIGGER:'Розрив даних після сигналу',
    V172_MAX_POSITIONS:'Зайнято єдину торгову позицію',V168_ACTIVE_RISK_BUSY:'Інший актив уже в угоді або очікує LIMIT',V173_SIDE_HEAT_CAP:'Ліміт одного напрямку: уже відкрито 2 позиції в цей бік',V172_PORTFOLIO_RISK:'Вичерпано загальний бюджет ризику',V168_NOT_SELECTED:'Інша можливість має пріоритет',V175_NEGATIVE_SCORE:'Рейтинг Geometry + ATR + Trend + BTC нижче 0',V175_BTC_TIER1_MARKET_VETO:'BTC тиск (Рівень 1): заборонено контр-трендовий MARKET',V175_BTC_TIER2_SHOCK_VETO:'BTC шок (Рівень 2): заборонено контр-трендовий вхід',V175_SCORE_UNAVAILABLE:'Недостатньо свіжих даних для розрахунку рейтингу',V168_NO_CONFIRMED_ROUTE:'Очікуємо структурний вхід',
    V1718_DNA_DATA_UNAVAILABLE:'Недостатньо даних Asset-DNA',V1718_SPREAD_TOO_WIDE:'Завеликий спред',V17181_NO_ENTRY_ZONE:'Немає актуальної LIMIT-зони',V17181_NO_H1_ANCHOR:'Немає підтвердженої H1-опори',V17181_H1_STOP_OUTSIDE_BAND:'Структурний SL поза ATR-коридором',
    V171_NET_TP_LT_8:'Чистий TP нижче еталону (8 USDT при ризику 5 / 24 USDT при ризику 15)',V171_FULL_RISK_UNAVAILABLE:'Недоступний еталонний обсяг ризику (4,50 / 13,50 USDT)',V171_H1_STRUCTURE_UNAVAILABLE:'Недостатньо свіжої H1-структури',V171_NO_DISPLACED_STRUCTURE:'Немає зони входу / H1 SL',V171_NEGATIVE_EXACT_POLICY:'Негативна статистика нової політики',V1711_PRIOR_ROUTE_WEAK:'Слабка статистика — Shadow',V1711_IGNITION_NEEDS_LOCAL_STRUCTURE:'Імпульс M1 без підтримки локальної структури M5',V1711_FLAT_WITHOUT_BREAK:'Флет без локального розширення або sweep',V1711_LOCAL_OPPOSING:'Сильний зустрічний локальний рух',V168_RISK_LT_4_40:'Старе правило мінімального ризику (історія)',V168_NET_TP_LT_7:'Чистий потенціал нижче еталону (7 / 21 USDT)',V168_ACTIVE_RISK_BUSY:'Ризик зайнятий',V168_PRIOR_UNCERTAIN_OR_NONPOSITIVE:'Немає позитивної оцінки — Shadow',V168_STOP_TOO_TIGHT:'SL менше структурного мінімуму активу',V168_TARGET_R_RANGE:'Ціль поза 1,8R / непідтверджена дальня ціль',V168_MARGIN:'Недостатньо маржі',V168_SYMBOL_BUSY:'Актив уже зайнятий',V168_ROUTE_REVALIDATION:'Маршрут не підтверджено',V168_PROFILE_UNAVAILABLE:'Профіль 5/7 не оновлено',V168_RISK_OVER_5:'Старий ліміт ризику 5 USDT',V172_RISK_OVER_15:'Ризик перевищує 15 USDT',V172_SYMBOL_RETIRED:'Актив в архіві',ST_NO_M1_PULLBACK:'Немає мікровідкату M1',ST_FLAT_REGIME:'Флет',ST_STOP_OR_SPREAD:'SL або спред',ST_DATA_UNAVAILABLE:'Недостатньо даних',ST_CONSUMED:'Сигнал використано',ST_INVALIDATED:'Структуру зламано',ST_LATE_OR_REVERSED:'Рух уже пройшов або розвернувся',
    MISSING_CONTRACT_SPEC:'Немає параметрів контракту MEXC', BELOW_MIN_RISK_BUDGET:'Недостатньо вільного ризику', BELOW_MIN_ALLOCATED_RISK:'Надто малий фактичний ризик', BELOW_MIN_NOTIONAL:'Номінал менше 5 USDT', BELOW_MIN_CONTRACTS:'Менше мінімуму контрактів', INVALID_INPUT_OR_BUDGET:'Некоректні дані для розміру позиції', BUDGET_ROUNDING_ERROR:'Перевищення бюджету після округлення',
    PORTFOLIO_BUDGET:'Вичерпано бюджет ризику', CLUSTER_BUSY:'Торговий слот зайнятий',
    CYCLE_AFTER_CLOSE:'Чекаємо наступний цикл', SIGNAL_CONSUMED:'Сигнал уже використано',
    SIGNAL_BEFORE_LAST_EXIT:'Сигнал виник до закриття угоди', RESEARCH_ONLY:'Лише експериментальний сценарій',
    MISSING_TICK:'Немає даних про крок ціни', NEAR_LIQUIDITY:'Тейк надто близько',
    CHASE_DISTANCE:'Ціна вже відійшла від входу', OPPOSITE_IMPULSE:'Зустрічний імпульс',
    INVALIDATED_AFTER_TRIGGER:'Сценарій втратив актуальність', DELAYED_WAVE_SPENT:'Рух уже відбувся',
    DELAYED_DATA_GAP:'Бракує даних після сигналу', WIDE_SPREAD:'Завеликий спред',
    DISTANT_INVALIDATION:'Стоп надто далеко', INVALID_STRUCTURE:'Некоректні рівні входу',
    CURRENT_WAVE_OPPOSES:'Ринок рухається проти сценарію', NO_LOCAL_SHIFT_EVIDENCE:'Зміна напрямку не підтверджена',
    M1_NO_M5_CONTEXT:'Ранній сигнал ще не підтверджений', M1_WEAK_REVERSAL:'Слабкий сигнал розвороту',
    LOW_EVIDENCE_SCORE:'Недостатньо ознак для входу', GEOMETRY_OR_EXECUTION:'Непридатні умови входу',
  };
  function _findReversalRisk(obj) {
    if (!obj || obj.phase === 'PENDING_LIMIT') return null;
    if (obj.v177_reversal_risk != null && Number.isFinite(Number(obj.v177_reversal_risk))) return Number(obj.v177_reversal_risk);
    const sym = obj.symbol;
    if (!sym || typeof latestData !== 'object' || !latestData) return null;
    const cands = [
      latestData.cm_slot?.active,
      ...(Array.isArray(latestData.cm_slot?.active_positions) ? latestData.cm_slot.active_positions : []),
      ...(Array.isArray(latestData.parallel_v164?.accounts?.V168_PROFIT_5_7?.open_positions) ? latestData.parallel_v164.accounts.V168_PROFIT_5_7.open_positions : []),
    ];
    for (const c of cands) {
      if (c && c.symbol === sym && c.phase !== 'PENDING_LIMIT' && c.v177_reversal_risk != null && Number.isFinite(Number(c.v177_reversal_risk))) {
        return Number(c.v177_reversal_risk);
      }
    }
    return null;
  }
  function reversalRiskHtml(obj) {
    const raw = _findReversalRisk(obj);
    if (raw == null) return '';
    const pct = Math.max(0, Math.min(100, Math.round(raw)));
    const col = pct >= 65 ? '#dc2626' : pct >= 35 ? '#d97706' : '#16a34a';
    return `<span style="color:${col};font-weight:600">Ризик розвороту: ${pct}%</span>`;
  }
  function twoStepLimitText(obj) {
    if (!obj || !obj.v177_two_step_limit || obj.phase !== 'PENDING_LIMIT') return '';
    const tick = obj.tick || 0.01;
    const dist = posNum(obj.v177_distal_entry);
    const prox = posNum(obj.v177_prox_entry);
    if (obj.v177_limit_stage === 'PROX') {
      return `КРОК 2/2: PROX ${fmtPrice(prox !== null ? prox : obj.entry, tick)}`;
    }
    if (dist !== null && prox !== null) {
      return `КРОК 1/2: DISTAL ${fmtPrice(dist, tick)} → PROX ${fmtPrice(prox, tick)}`;
    }
    return `КРОК 1/2: DISTAL ${fmtPrice(obj.entry, tick)}`;
  }
  function decisionView(item, stale = false) {
    item = item || {};
    const status = item.status, side = Number(item.side || 0), wave = Number(item.observed_wave_side || item.wave_side || 0);
    const sideLabel = side === 1 ? 'LONG' : side === -1 ? 'SHORT' : '';
    const marketLabel = wave === -1 ? 'Спад ↓' : wave === 1 ? 'Ріст ↑' : 'Нейтрально';
    const fresh = !stale && item.analysis_fresh !== false && item.quote_valid !== false && !/ДАНІ НЕСВІЖІ/i.test(item.status_ua || '');
    const usableLevels = posNum(item.entry) !== null && posNum(item.stop) !== null && posNum(item.tp) !== null;
    if (status === 'IN_TRADE') {
      const pending = item.phase === 'PENDING_LIMIT';
      const twoStep = pending ? twoStepLimitText(item) : '';
      return {label:pending?'ЛІМІТКА ОЧІКУЄ':'В УГОДІ',cls:pending?'ms-pill-watch':'ms-pill-intrade',
        direction:sideLabel||'—',directionSide:side,actionable:true,showLevels:usableLevels,
        reason:!fresh?(pending?'Заявка в журналі · дані несвіжі':'Позиція в журналі · дані несвіжі'):pending?(twoStep || 'Лімітна заявка ще не виконана'):'Позиція відкрита в PAPER',
        extra:item.grandfathered_5_7?'Позиція попередньої політики — супровід без збільшення ризику':(pending && twoStep ? 'Один ордер: спершу DISTAL, при відскоку від PROX — одна перестановка' : '')};
    }
    if (!fresh) return {label:'ДАНІ НЕСВІЖІ',cls:'ms-pill-wait',direction:'—',directionSide:0,actionable:false,showLevels:false,reason:'Чекаємо актуальний аналіз',extra:''};
    if (status === 'READY' && usableLevels && sideLabel && item.valid !== false && !item.research_variant) {
      const limit = item.order_type === 'LIMIT';
      return {label:limit?'ЛІМІТКА ГОТОВА':'ВХІД ГОТОВИЙ',cls:'ms-pill-ready',direction:sideLabel,directionSide:side,actionable:true,showLevels:true,
        reason:limit?'Підтверджена лімітна ціна':'Підтверджений ринковий сигнал',extra:''};
    }
    const cancellation=item.limit_cancelled;
    if(cancellation?.reason==='LIMIT_PRICE_MOVED_AWAY' || cancellation?.reason==='LIMIT_REPLACED_BY_MARKET'||cancellation?.reason==='LIMIT_ALLOCATION_CAP'){
      const replacement=cancellation.replacement_symbol?` (${String(cancellation.replacement_symbol).replace('_USDT','')})`:'';
      return {label:'LIMIT СКАСОВАНО',cls:'ms-pill-watch',direction:marketLabel,directionSide:0,actionable:false,showLevels:false,
        reason:cancellation.reason==='LIMIT_ALLOCATION_CAP'?'Заявка перевищує новий ліміт маржі':cancellation.reason==='LIMIT_PRICE_MOVED_AWAY'?'Ціна відійшла від рівня входу':'Вищий рейтинг підтвердженого MARKET'+replacement,extra:''};
    }
    const codes = new Set(item.rejection_codes || []);
    for (const k of String(item.geometry_reason || '').split(',')) if(k) codes.add(k.trim());
    const serverLabel = String(item.status_ua || '');
    if (/СЛОТ ЗАЙНЯТО|ЗАЙНЯТО В КЛАСТЕРІ/i.test(serverLabel)) codes.add('CLUSTER_BUSY');
    if (/ЛІМІТ ПОРТФЕЛЯ/i.test(serverLabel)) codes.add('PORTFOLIO_BUDGET');
    if (/НОВИЙ ЦИКЛ ПІСЛЯ ВИХОДУ/i.test(serverLabel)) codes.add('CYCLE_AFTER_CLOSE');
    if (/СИГНАЛ ВЖЕ ВИКОРИСТАНО/i.test(serverLabel)) codes.add('SIGNAL_CONSUMED');
    if (/ЛИШЕ SHADOW/i.test(serverLabel) || item.research_variant) codes.add('RESEARCH_ONLY');
    if (/НЕМАЄ TICK/i.test(serverLabel)) codes.add('MISSING_TICK');
    const rr = item.rr != null && Number.isFinite(Number(item.rr)) ? Number(item.rr) : null;
    const minRr = posNum(item.min_rr);
    const rrReason = rr !== null && minRr !== null ? `Малий потенціал: R:R ${rr.toFixed(2).replace('.', ',')} / ${minRr.toFixed(2).replace('.', ',')}` : 'Тейк надто близько';
    const ordered = Object.keys(simpleReasons).filter(k=>codes.has(k));
    const specific = ordered.filter(k=>k!=='GEOMETRY_OR_EXECUTION');
    const reasons = (specific.length?specific:ordered).map(k=>k==='NEAR_LIQUIDITY'?rrReason:simpleReasons[k]);
    const candidate = !!(item.setup || item.family || item.candidate_count || sideLabel || reasons.length || status==='READY');
    return {label:candidate?'НЕ ВХОДИМО':'ЧЕКАЄМО',cls:candidate?'ms-pill-watch':'ms-pill-wait',
      direction:sideLabel?`${sideLabel} · ідея`:marketLabel,directionSide:0,actionable:false,showLevels:false,
      reason:reasons[0] || (candidate?'Умови входу не виконано':'Немає підтвердженого входу'),
      extra:[...reasons.slice(1,3),...(item.v168_best_potential?.net_tp_usd!=null?[`TP ${Number(item.v168_best_potential.tp).toPrecision(6)} · ${Number(item.v168_best_potential.net_tp_usd).toFixed(2)} USDT · SL ${Number(item.v168_best_potential.planned_loss_usd).toFixed(2)} USDT${item.v168_best_potential.money_basis==='LEGACY_100_RISK_5'?' (еталон ризику 5 USDT)':''}`]:[])].join(' · ')};
  }

  function clusterClass(cluster) {
    if (cluster === 'ENERGY') return 'ms-cl-energy';
    if (cluster === 'METALS') return 'ms-cl-metals';
    return 'ms-cl-crypto';
  }

  function destroyLwc() {
    if (chart) {
      try { chartMarkers?.detach?.(); chart.remove(); } catch (_) {}
      chartMarkers=null;chartScaleLevels=[];chartTick=null;
      chart = null;
      candleSeries = null;
      priceLines = [];
      lastBars = [];
      chartQuoteLine = null;
      chartFeedKey = "";chartDisplayLast=0;chartNoteBase="";chartQuoteText="";
    }
  }

  // V1713 dashboard: no synthetic future candle, targets are zones not orders.
  const runnerStates1713={DATA_INSUFFICIENT:'Недостатньо свіжих M5',STRONG:'Сильний імпульс',CONTINUATION:'Продовження тренду',WEAKENING:'Ослаблення імпульсу',REVERSAL_RISK:'Ознаки розвороту',EXHAUSTED:'Завершення імпульсу підтверджено'};
  const runnerRelease1713={RELEASED:'Ризиковий бюджет звільнено',STOP_NOT_NET_PROTECTED:'Стоп ще не покриває витрати',STALE_QUOTE_OR_BARS:'Очікуємо актуальну ціну / свічки',FUNDING_UNCERTAIN:'Funding не підтверджено',EXECUTION_QUALITY:'Якість виконання не підтверджено',STOP_NOT_EFFECTIVE:'Стоп ще не діє'};
  // Position decision: explain the action without repeating Entry/SL/TP or a control price.
  const positionAction1715={HOLD:'УТРИМУЄМО',REVIEW:'СПОСТЕРІГАЄМО',PROTECT:'ЗАХИЩАЄМО ПРИБУТОК',EXIT:'ЗАКРИВАЄМО'};
  const positionReason1715={STRUCTURE_INTACT:'Структура не дає підтвердженої причини для виходу.',OBSERVATION_WINDOW:'Після входу ще немає достатньо закритих свічок для підтвердження розвороту.',NORMAL_PULLBACK:'Звичайний відкат: основна структура не зламана.',ZONE_REACTION:'Є підтверджена реакція від структурної зони в напрямку позиції.',CONSOLIDATION:'Консолідація без підтвердженого розвороту.',MOMENTUM_WEAK:'Рух ослаб, але злам структури не підтверджено.',TIME_WITHOUT_PROGRESS:'Рух довго не оновлює сприятливі екстремуми. Сам час не є причиною виходу.',STRUCTURE_AT_RISK:'Є ознаки протилежного руху, але для виходу ще недостатньо підтверджень.',EARLY_STRUCTURAL_LOCK:'Знайдено структурний рівень для раннього захисту прибутку.',LOCAL_STRUCTURAL_LOCK:'Ослаблення імпульсу: знайдено структурний рівень захисту чистого прибутку.',V172_1R_REVERSAL_NET_BE:'Після 1R+ підтверджено розворот та згасання імпульсу: стоп перенесено в чистий BE (+0.025R).',LOCAL_REVERSAL_CONFIRMED:'Підтверджений локальний розворот M5/M15.',THESIS_INVALIDATED:'Підтверджено втрату торгової ідеї.',DATA_INSUFFICIENT:'Недостатньо актуальних закритих свічок або котирувань для нового рішення.',EXIT_AWAITING_QUOTE:'Для виконання виходу потрібна нова актуальна котирувальна ціна.',EV_RESEARCH_HOLD:'Дослідницька модель оцінює потенціал утримання.'};
  function positionDecision1715(item,r){
    const d=item.v1715_decision;
    if(!d)return '';
    const state=['HOLD','REVIEW','PROTECT','EXIT'].includes(d.state)?d.state:'REVIEW';
    return `<div class="ms-position-decision ms-position-${state.toLowerCase()}" title="${escapeHtml(positionReason1715[d.reason]||'Перевіряємо структуру.')}"><small>РІШЕННЯ БОТА</small><strong>${escapeHtml(positionAction1715[state])}</strong></div>`;
  }
  function runnerInfo1713(item) {
    const r=item.v1713_runner_state;if(!item.v171_runner||item.phase==='PENDING_LIMIT')return '';if(!r)return item.v1715_decision?positionDecision1715(item,{}):'';
    const z=r.next_target;
    const range=z?`${fmtPrice(z.low,item.tick)}${z.high!==z.low?' – '+fmtPrice(z.high,item.tick):''}`:'';
    const weak=['WEAKENING','REVERSAL_RISK','EXHAUSTED'].includes(r.impulse);
    const target=!r.initial_target_reached?'Початковий орієнтир':z&&!z.projected?range:'Не підтверджена';
    const targetNote=!r.initial_target_reached?'Перший орієнтир ще попереду':z?.projected?`Лише за продовження руху: ${range}. Розрахунковий діапазон, не TP.`:z?(weak?'Структурна зона, якщо тренд відновиться':'Структурна зона · не фіксований TP'):'Очікуємо нову структурну зону';
    const usd=x=>x==null?'—':Number(x).toFixed(2)+' USDT';
    const cls=weak?'ms-dn':r.impulse==='DATA_INSUFFICIENT'?'ms-flat':'ms-up';
    const protection=r.retention_shortfall?'Ціна вже відкотилася; повний захист недоступний':r.retention_target_pct?'Ціль захисту '+r.retention_target_pct+'%':'Початковий захист';
    const protectedHtml=`<div class="ms-sizing-bar ms-runner-grid ms-runner-protected"><div><small>ЗАХИЩЕНО ЗА SL</small><strong>${usd(r.protected_net_usd)} · ${Number(r.retention_actual_pct||0).toFixed(0)}%</strong><small>${escapeHtml(protection)}</small></div></div>`;
    const release=`<p class="ms-portfolio">${escapeHtml(runnerRelease1713[item.v1713_release_status]||'Ризиковий бюджет: перевірка')}</p>`;
    const _rr=reversalRiskHtml(item);
    if(item.v1715_decision)return `<div class="ms-position-meta">${positionDecision1715(item,r)}${_rr?`<div style="margin-top:4px">${_rr}</div>`:""}${protectedHtml}</div>${release}`;
    return `<div class="ms-sizing-bar ms-runner-grid"><div><small>ІМПУЛЬС</small><strong class="${cls}">${escapeHtml(runnerStates1713[r.impulse]||'—')}</strong>${r.exit_pending?'<small>Очікуємо свіжу ціну для виходу</small>':''}</div><div><small>НАСТУПНА ЦІЛЬ</small><strong>${escapeHtml(target)}</strong><small>${escapeHtml(targetNote)}</small>${r.initial_target_reached?'<small>Перший орієнтир досягнуто ✓</small>':''}</div></div>${protectedHtml}${release}`;
  }
  // V17.1.7: display-only market feed. The scanner's closed candles and
  // committed trade state are never changed by these browser-side updates.
  const KLINE_TF = {'1m':['Min1',60], '5m':['Min5',300], '15m':['Min15',900], '4h':['Hour4',14400]};
  const snapshotChartBars = (item,tf) => (tf==='1m'?item?.chart_candles_1m:tf==='5m'?item?.candles_5m:tf==='15m'?item?.candles_15m:tf==='4h'?item?.chart_candles_4h:null)||[];
  // H4 uses the existing scanner snapshot first; direct REST is a fallback for old snapshots.
  const H4_BACKFILL_BARS=100, H4_RETRY_MS=60000;
  const h4AxisFormatter=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',day:'2-digit',month:'2-digit',hour:'2-digit'});
  const h4FullFormatter=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'});
  function h4SnapshotBars(feed){
    const item=latestData?.instruments?.find(x=>x.symbol===feed?.symbol);
    const bars=snapshotChartBars(item,'4h'),last=bars.at(-1);
    return last&&validMarketBar(last.t,last.o,last.h,last.l,last.c,14400)&&Number(last.t)+14400<=Date.now()/1000?bars:[];
  }
  function chartTimeLabel(t,full=false){
    if(selectedTf!=='4h')return kyivChartTime(Number(t)*1000,full);
    const date=new Date(Number(t)*1000);
    return full?h4FullFormatter.format(date):h4AxisFormatter.format(date).replace(',', '');
  }
  let klineFeed = null, klineSubscription = null, chartFeedKey = '', chartDisplayLast = 0;
  let chartNoteBase = '', chartQuoteText = '', wsLastMessage = 0;
  let chartMarkers = null, chartScaleLevels = [], chartTick = null;
  let deliveryMetrics=null, eventSeen=null;
  function autoscaleTradeLevels(original){
    const base=original();if(!base?.priceRange||!chartScaleLevels.length)return base;
    return {...base,priceRange:{minValue:Math.min(base.priceRange.minValue,...chartScaleLevels),maxValue:Math.max(base.priceRange.maxValue,...chartScaleLevels)}};
  }
  const feedKey = (symbol,tf) => `${symbol}:${tf}`;
  function validMarketBar(t,o,h,l,c,step,now=Date.now()) {
    const [time,open,high,low,close]=[t,o,h,l,c].map(Number);
    if(![time,open,high,low,close].every(Number.isFinite)||time<=0||time%step!==0||time>Math.floor(now/1000/step)*step||low<=0||low>Math.min(open,close)||high<Math.max(open,close))return null;
    return {time,open,high,low,close};
  }
  function currentFeed() {
    return klineFeed?.key===feedKey(selectedSymbol,selectedTf)?klineFeed:null;
  }
  function mergedChartBars(base,feed=currentFeed()) {
    const byTime=new Map();const first=base[0]?.time||0;
    if(feed)for(const {bar} of feed.bars.values())if(bar.time>=first||(feed.interval==='Hour4'&&base.length<2))byTime.set(bar.time,bar);
    for(const bar of base)byTime.set(bar.time,bar);
    const sorted=[...byTime.values()].sort((a,b)=>a.time-b.time);
    return feed?.interval==='Hour4'?sorted.slice(-240):sorted;
  }
  function chartGap(feed=currentFeed()) {
    if(!feed)return false;
    const bars=mergedChartBars(lastBars,feed);
    return bars.some((b,i)=>i>0&&b.time-bars[i-1].time>feed.step);
  }
  function refreshChartNote() {
    const note=$('ms-chart-note');if(!note||note.hidden||!chartNoteBase)return;
    const f=currentFeed();let extra='';
    if(f){
      const now=Date.now();
      const forming=chartDisplayLast===Math.floor(now/1000/f.step)*f.step;
      if(f.interval==='Hour4'&&h4SnapshotBars(f).length>=2){
        const history=h4SnapshotBars(f),last=Number(history.at(-1).t);
        const stale=now/1000-last-14400>14400;
        extra=' · Історія H4: з бота ('+history.length+' св.)'+(stale?' · останні доступні дані':'')+(f.lastWs&&now-f.lastWs<=30000&&ws?.readyState===1?' · WS: свічки':' · очікуємо живі свічки');
      }
      else if(f.interval==='Hour4'&&!f.historyLoaded)extra=f.loading?' · Завантажуємо історію H4':f.recoveryFailed?' · MEXC недоступний, повторимо':' · Очікуємо історію H4';
      else if(f.gap) extra=f.loading?' · Пропуск свічок: відновлюємо MEXC':f.recoveryFailed?' · Пропуск свічок: MEXC недоступний, повторимо':' · Пропуск свічок: очікуємо дані MEXC';
      else if(f.lastWs&&now-f.lastWs<=30000&&ws?.readyState===1)extra=forming?' · WS: поточна свічка формується':' · WS: свічки';
      else if(f.lastRest&&now-f.lastRest<=30000)extra=forming?' · REST: поточна свічка (знімок)':' · REST: свічки';
      else extra=' · Живі свічки: очікуємо MEXC';
    }
    const text=chartNoteBase+chartQuoteText+extra;if(note.textContent!==text)note.textContent=text;
  }
  function refreshLiveChart(feed,bar=null) {
    if(feed!==currentFeed())return;
    if(!candleSeries||chartFeedKey!==feed.key){
      const item=latestData?.instruments?.find(x=>x.symbol===feed.symbol);
      if(item&&feed.bars.size&&!(feed.interval==='Hour4'&&mergedChartBars(h4SnapshotBars(feed).map(b=>({time:Number(b.t)})),feed).length<2)){renderLevelsChart(item);}
      else refreshChartNote();
      return;
    }
    const end=lastBars.at(-1)?.time||0;
    const previous=chartDisplayLast;
    // Once per new H4 bucket, rebuild from the bounded map so the series
    // cannot grow beyond its cap and marker/date labels advance correctly.
    if(feed.interval==='Hour4'&&bar&&bar.time>previous){
      const item=latestData?.instruments?.find(x=>x.symbol===feed.symbol);
      if(item){renderLevelsChart(item);return;}
    }
    if(bar&&bar.time<=end){refreshChartNote();return;}
    if(bar&&bar.time>=chartDisplayLast&&typeof candleSeries.update==='function'){
      candleSeries.update(bar);chartDisplayLast=bar.time;
    }else{
      const bars=mergedChartBars(lastBars,feed);
      candleSeries.setData(bars);chartDisplayLast=bars.at(-1)?.time||0;
    }
    if(feed.interval!=='Hour4'||!bar||bar.time!==previous)feed.gap=chartGap(feed);
    refreshChartNote();
  }
  function storeLiveBar(feed,bar,source,received=Date.now()){
    const old=feed.bars.get(bar.time);
    if(old&&old.received>received)return false;
    feed.bars.set(bar.time,{bar,source,received});
    if(feed.bars.size>240){const times=[...feed.bars.keys()].sort((a,b)=>a-b);for(const t of times.slice(0,-240))feed.bars.delete(t);}
    return true;
  }
  async function recoverKlines(feed=currentFeed(),force=false){
    if(!feed||feed!==currentFeed()||typeof fetch!=='function'||feed.loading)return;
    // The scanner already publishes closed H4 history. Never request it again
    // from the browser, even for scheduled market gaps (e.g. oil weekends).
    if(feed.interval==='Hour4'&&h4SnapshotBars(feed).length>=2){feed.historyLoaded=true;return;}
    const now=Date.now();if(!force&&now-feed.lastRequest<(feed.interval==='Hour4'?H4_RETRY_MS:15000))return;
    feed.lastRequest=now;feed.loading=true;
    const controller=new AbortController();feed.controller=controller;const timer=setTimeout(()=>controller.abort(),6000);
    try{
      const end=Math.floor(now/1000);
      const item=latestData?.instruments?.find(x=>x.symbol===feed.symbol);
      const snapshotBars=snapshotChartBars(item,selectedTf);
      const combined=chartFeedKey===feed.key?mergedChartBars(lastBars,feed):[];
      const gapAt=combined.findIndex((b,i)=>i>0&&b.time-combined[i-1].time>feed.step);
      let from=gapAt>0?combined[gapAt-1].time+feed.step:(chartFeedKey===feed.key?lastBars.at(-1)?.time:Number(snapshotBars?.at(-1)?.t));
      if(from>=10000000000)from/=1000;
      const h4=feed.interval==='Hour4', initialH4=h4&&!feed.historyLoaded;
      if(initialH4)from=end-feed.step*H4_BACKFILL_BARS;
      else if(h4&&gapAt<0)from=combined.at(-1)?.time||end-feed.step*H4_BACKFILL_BARS;
      if(!from)from=end-feed.step*100;
      const start=Math.max(end-feed.step*240,Math.min(from,end-feed.step*3));
      const url=`https://api.mexc.com/api/v1/contract/kline/${encodeURIComponent(feed.symbol)}?interval=${feed.interval}&start=${start}&end=${end}`;
      const resp=await fetch(url,{cache:'no-store',credentials:'omit',signal:controller.signal});
      if(!resp.ok)throw new Error('HTTP '+resp.status);
      const payload=await resp.json(),d=payload?.data;
      if(payload.success===false||!Array.isArray(d?.time))throw new Error('Invalid MEXC candles');
      if(feed!==currentFeed()||(feed.interval==='Hour4'&&h4SnapshotBars(feed).length>=2))return;
      let valid=0;
      for(let i=0;i<d.time.length;i++){
        let t=Number(d.time[i]);if(t>=10000000000)t/=1000;
        const bar=validMarketBar(t,d.open?.[i],d.high?.[i],d.low?.[i],d.close?.[i],feed.step,now);
        if(!bar)continue;valid++;
        const old=feed.bars.get(bar.time);
        // Do not overwrite a WS update delivered while REST was in flight.
        if(old&&(old.received>=now||(old.source==='WS'&&bar.time===Math.floor(now/1000/feed.step)*feed.step&&now-old.received<30000)))continue;
        storeLiveBar(feed,bar,'REST',now);
      }
      if(!valid)throw new Error('No valid candles');
      feed.lastRest=Date.now();feed.recoveryFailed=false;
      if(h4){
        feed.historyLoaded=[...feed.bars.values()].filter(x=>x.bar.time+feed.step<=now/1000).length>1;
        // Refresh level/entry markers after backfill; fit only after the first history response.
        if(item){const hadChart=chartFeedKey===feed.key;renderLevelsChart(latestData?.instruments?.find(x=>x.symbol===feed.symbol)||item);if(initialH4&&hadChart)chart?.timeScale().fitContent();}
        else refreshLiveChart(feed);
      }else refreshLiveChart(feed);
    }catch(_){feed.recoveryFailed=true;/* scanner history remains visible; no synthetic data */}
    finally{clearTimeout(timer);feed.loading=false;feed.controller=null;if(feed===currentFeed())refreshChartNote();}
  }
  function syncKlineSubscription(force=false){
    const wanted=(SYMBOLS.includes(selectedSymbol)||(latestData?.instruments||[]).some(r=>r.symbol===selectedSymbol&&r.status==='IN_TRADE'))&&KLINE_TF[selectedTf];
    const key=wanted?feedKey(selectedSymbol,selectedTf):'';
    if(klineSubscription&&(klineSubscription.key!==key||force)){
      if(ws?.readyState===1&&!force)ws.send(JSON.stringify({method:'unsub.kline',param:{symbol:klineSubscription.symbol}}));
      klineSubscription=null;
    }
    if(!wanted){klineFeed?.controller?.abort();klineFeed=null;return;}
    if(!klineFeed||klineFeed.key!==key){
      klineFeed?.controller?.abort();
      klineFeed={key,symbol:selectedSymbol,interval:wanted[0],step:wanted[1],bars:new Map(),lastWs:0,lastRest:0,lastRequest:0,loading:false,gap:false};
    }
    if(ws?.readyState===1&&!klineSubscription){
      ws.send(JSON.stringify({method:'sub.kline',param:{symbol:klineFeed.symbol,interval:klineFeed.interval},gzip:false}));
      klineSubscription={key,symbol:klineFeed.symbol};
      if(force)recoverKlines(klineFeed,force);
    }
    const item=latestData?.instruments?.find(x=>x.symbol===selectedSymbol);
    if(selectedTf==='4h'){
      if(h4SnapshotBars(klineFeed).length>=2){klineFeed.historyLoaded=true;klineFeed.controller?.abort();}
      else if(!klineFeed.historyLoaded)recoverKlines(klineFeed);
      return;
    }
    const bars=snapshotChartBars(item,selectedTf);
    let end=Number(bars?.at(-1)?.t||0);if(end>1e10)end/=1000;
    if(!end||Date.now()/1000-end>2*klineFeed.step+120)recoverKlines(klineFeed);
  }
  function receiveKline(msg){
    const feed=currentFeed(),d=msg?.data;if(!feed||!d||msg.channel!=='push.kline')return false;
    if((msg.symbol||d.symbol)!==feed.symbol||(d.symbol&&d.symbol!==feed.symbol)||d.interval!==feed.interval)return false;
    const bar=validMarketBar(d.t,d.o,d.h,d.l,d.c,feed.step);if(!bar)return false;
    const end=lastBars.at(-1)?.time||0;
    // A scanner-confirmed bar is authoritative for that snapshot.
    if(bar.time<=end)return false;
    const old=feed.bars.get(bar.time),rawTs=Number(msg.ts||0);
    const ts=rawTs>0?(rawTs<10000000000?rawTs*1000:rawTs):0;
    if(old?.serverTs&&ts&&ts<old.serverTs)return false;
    storeLiveBar(feed,bar,'WS');if(ts)feed.bars.get(bar.time).serverTs=ts;
    feed.lastWs=Date.now();refreshLiveChart(feed,bar);
    if(feed.gap)recoverKlines(feed);
    return true;
  }

  function renderLevelsChart(item) {
    const bzuBox = $('ms-chart');
    const legend = $('ms-chart-legend');
    if (!bzuBox) return;
    bzuBox.hidden = false;
    if (legend) legend.hidden = false;

    if (typeof window.LightweightCharts === 'undefined') { bzuBox.textContent = 'Графік рівнів недоступний: бібліотека не завантажилась. Оновіть сторінку, щоб повторити завантаження.'; if (legend) legend.hidden=true; return; }
    // Never substitute another timeframe or graft a live ticker onto a closed candle.
    const raw = snapshotChartBars(item,selectedTf);
    const bars = raw
      .map((b) => ({
        time: Number(b.t),
        open: Number(b.o),
        high: Number(b.h),
        low: Number(b.l),
        close: Number(b.c),
      }))
      .filter((b) => selectedTf==='4h' ? Boolean(validMarketBar(b.time,b.open,b.high,b.low,b.close,14400)) && b.time+14400<=Date.now()/1000 : Number.isFinite(b.time) && b.open > 0 && b.high >= b.low);
    if(selectedTf==='4h')bars.sort((a,b)=>a.time-b.time);

    const feed=currentFeed();
    const displayBars=mergedChartBars(bars,feed);
    if (!displayBars.length || (selectedTf==='4h'&&displayBars.length<2)) {
      destroyLwc();bzuBox.innerHTML = selectedTf==='4h'
        ? '<div class="ms-empty">Історія H4 ще недоступна. Очікуємо дані бота…</div>'
        : '<div class="ms-empty">Очікуємо підтверджені свічки цього таймфрейму після наступного циклу…</div>';
      const note = $('ms-chart-note');
      if (note) {
        note.hidden = selectedTf!=='4h';
        if(selectedTf==='4h'){chartNoteBase='Київ · H4, лише графік MEXC.';refreshChartNote();}
      }
      if(legend)legend.hidden=true;
      return;
    }
    const tick = item.tick || 0.01;
    const key=feedKey(item.symbol,selectedTf);
    const changedKey=chartFeedKey!==key;
    const reuse=Boolean(chart&&candleSeries&&chartFeedKey.endsWith(':'+selectedTf)&&(chartTick===tick||typeof candleSeries.applyOptions==='function')&&typeof candleSeries.removePriceLine==='function'&&(!chartMarkers||typeof chartMarkers.setMarkers==='function'||typeof chartMarkers.detach==='function'));
    if(!reuse){destroyLwc();bzuBox.innerHTML='';}
    else {
      for(const line of priceLines)candleSeries.removePriceLine(line);priceLines=[];
      if(chartQuoteLine){candleSeries.removePriceLine(chartQuoteLine);chartQuoteLine=null;}
    }
    lastBars = bars;chartTick=tick;

    const dec = tick > 0 && tick < 1 ? Math.min(6, Math.max(0, Math.round(-Math.log10(tick)))) : 2;
    const width = Math.max(280, bzuBox.clientWidth || 480);

    if(!reuse){chart = window.LightweightCharts.createChart(bzuBox, {
      width,
      height: Math.max(260, bzuBox.clientHeight || 350),
      autoSize: true,
      layout: { background: { color: '#0d111a' }, textColor: '#94a3b8' },
      grid: {
        vertLines: { color: 'rgba(148, 163, 184, 0.06)' },
        horzLines: { color: 'rgba(148, 163, 184, 0.06)' },
      },
      rightPriceScale: { autoScale: true, borderColor: 'rgba(148, 163, 184, 0.16)', scaleMargins: { top: 0.12, bottom: 0.12 } },
      localization: { timeFormatter: t => chartTimeLabel(t,true) },
      timeScale: { borderColor: 'rgba(148, 163, 184, 0.16)', timeVisible: true, secondsVisible: false, tickMarkFormatter: t => chartTimeLabel(t) },
    });

    const opts = {
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#22c55e',
      borderDownColor: '#ef4444',
      wickUpColor: '#22c55e',
      wickDownColor: '#ef4444',
      priceFormat: { type: 'price', precision: dec, minMove: tick },
      autoscaleInfoProvider:autoscaleTradeLevels,
    };
    candleSeries = (typeof chart.addSeries === 'function' && window.LightweightCharts.CandlestickSeries)
      ? chart.addSeries(window.LightweightCharts.CandlestickSeries, opts)
      : chart.addCandlestickSeries(opts);
    }
    if(reuse&&changedKey&&typeof candleSeries.applyOptions==='function')candleSeries.applyOptions({priceFormat:{type:'price',precision:dec,minMove:tick}});
    candleSeries.setData(displayBars);
    chartFeedKey=feedKey(item.symbol,selectedTf);chartDisplayLast=displayBars.at(-1)?.time||0;if(feed)feed.gap=chartGap(feed);

    // Draw thin, clean 1px lines ONLY when real positive entry/SL/TP exist (never 0.00!)
    const showLevels = decisionView(item, isSnapshotStale(latestData)).showLevels;
    const entryP = showLevels ? posNum(item.entry) : null;
    const stopP = showLevels ? posNum(item.stop) : null;
    const runnerState = item.v171_runner && item.v1713_runner_state;
    const tpP = showLevels ? posNum(item.tp) : null;
    const beP = showLevels ? posNum(item.be_trigger) : null;
    chartScaleLevels=[entryP,stopP,tpP,beP].filter(v=>v!==null);
    if (legend) legend.hidden = !showLevels;
    const targetLegend = $('ms-legend-tp');
    if(targetLegend) targetLegend.textContent = item.v171_runner ? (runnerState?.initial_target_reached ? (runnerState.next_target&&!runnerState.next_target.projected?'● Орієнтир досягнуто · структурна зона':'● Орієнтир досягнуто') : '● Орієнтир Runner') : '● TP';

    if (entryP !== null) {
      priceLines.push(candleSeries.createPriceLine({
        price: entryP, color: 'rgba(249, 115, 22, 0.55)', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '',
      }));
    }
    if (stopP !== null) {
      priceLines.push(candleSeries.createPriceLine({
        price: stopP, color: 'rgba(239, 68, 68, 0.55)', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '',
      }));
    }
    const tp1P = showLevels && (item.tp1_enabled || item.tp1_hit) ? posNum(item.tp1) : null;
    const tp1Legend = $('ms-legend-tp1');
    if (tp1Legend) {
      tp1Legend.hidden = tp1P === null;
      tp1Legend.textContent = `● TP1 (${Math.round(100*Number(item.partial_pct ?? .5))}%)`;
    }
    if (tp1P !== null) {
      chartScaleLevels.push(tp1P);
      priceLines.push(candleSeries.createPriceLine({price:tp1P,color:'rgba(56,189,248,0.65)',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:''}));
    }
    if (tpP !== null) {
      priceLines.push(candleSeries.createPriceLine({
        price: tpP, color: runnerState?.initial_target_reached ? 'rgba(148,163,184,0.45)' : 'rgba(34, 197, 94, 0.55)', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: runnerState?.initial_target_reached ? 'Досягнуто' : '',
      }));
    }
    if (showLevels && runnerState?.initial_target_reached && runnerState.next_target && !runnerState.next_target.projected) {
      const z=runnerState.next_target;
      for (const p of [...new Set([Number(z.low),Number(z.high)])]) if (Number.isFinite(p) && p>0) {chartScaleLevels.push(p);priceLines.push(candleSeries.createPriceLine({price:p,color:'rgba(34,197,94,0.8)',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:'Наступна ціль'}));}
    }
    if (beP !== null) {
      priceLines.push(candleSeries.createPriceLine({
        price: beP, color: 'rgba(234, 179, 8, 0.45)', lineWidth: 1, lineStyle: 3, axisLabelVisible: true, title: '',
      }));
    }
    // Entry marker refers to the containing bar, with the exact execution time in its label.
    const opened = Number(item.opened_ts || 0);
    const step = KLINE_TF[selectedTf][1];
    const markerBars=selectedTf==='4h'?displayBars:bars;
    if (typeof window.LightweightCharts.createSeriesMarkers === 'function') {
      const markers=[];const isLong=Number(item.side)===1;
      const add=(ms,position,color,shape,text,size=0.7)=>{const time=Math.floor(Number(ms)/1000/step)*step;if(markerBars.some(b=>b.time===time))markers.push({time,position,color,shape,size,text});};
      if(item.status==='IN_TRADE'&&item.phase!=='PENDING_LIMIT'&&opened>0){
        add(opened,isLong?'belowBar':'aboveBar','#f97316',isLong?'arrowUp':'arrowDown','',0.55);
        if(item.v171_runner&&Number(item.stop_effective_ts)>opened)add(item.stop_effective_ts,isLong?'belowBar':'aboveBar','#f59e0b','circle','SL активовано');
        if(runnerState?.initial_target_known_ts)add(runnerState.initial_target_known_ts-1,isLong?'aboveBar':'belowBar','#22c55e','circle','Орієнтир ✓');
        if(!item.v1715_decision&&runnerState?.impulse==='EXHAUSTED')add((runnerState.impulse_signal_ts||runnerState.asof_ts)-1,isLong?'aboveBar':'belowBar','#ef4444','circle','Імпульс завершено');
      }
      const closed=(latestData?.closed_history||[]).filter(h=>h.symbol===item.symbol&&h.v1713_policy&&Number(h.opened_ts)>=assistantHistoryStart&&Number(h.closed_ts)>=Number(h.opened_ts)).sort((a,b)=>b.closed_ts-a.closed_ts).slice(0,3);
      for(const h of closed){add(h.v1714_exit_evidence?.bar_start_ts??h.closed_ts,Number(h.side)===1?'aboveBar':'belowBar',Number(h.net_usd)>=0?'#22c55e':'#ef4444','square','');}
      markers.sort((a,b)=>a.time-b.time);
      if(chartMarkers?.setMarkers)chartMarkers.setMarkers(markers);
      else {chartMarkers?.detach?.();chartMarkers=markers.length?window.LightweightCharts.createSeriesMarkers(candleSeries,markers):null;}
    }
    const wsTs = Number(livePriceTs[item.symbol] || 0);
    const restTs = Number(item.quote_ts || 0);
    const fresh = ts => ts > 0 && Date.now() - ts >= 0 && Date.now() - ts <= 60000;
    if (fresh(wsTs) && posNum(livePrices[item.symbol]) !== null) setChartQuote(livePrices[item.symbol], 'WS');
    else if (item.quote_valid && fresh(restTs) && posNum(item.price) !== null) setChartQuote(item.price, 'REST');
    const note = $('ms-chart-note');
    if (note) {
      note.hidden = false;
      const lastEnd = bars.length ? (bars[bars.length-1].time + step) * 1000 : 0;
      let msg = 'Київ · аналіз: закриті свічки до '+kyivChartTime(lastEnd,true)+'.';
      if(selectedTf==='4h'){
        const closedBar=displayBars.findLast(b=>b.time+step<=Date.now()/1000);
        msg='Київ · H4, лише графік MEXC. '+(closedBar?'Закриті свічки до '+chartTimeLabel(closedBar.time+step,true)+'.':'Очікуємо закриту свічку H4.');
      }
      if (item.status === 'IN_TRADE' && item.phase !== 'PENDING_LIMIT' && opened > 0) {
        msg += ' Вхід '+kyivChartTime(opened,true)+'. SL діє з '+kyivChartTime(Number(item.stop_effective_ts || opened),true)+'. Лінія не є історією стопа.';
      }
      chartNoteBase=msg;chartQuoteText=chartQuoteLine ? ' Сіра лінія — поточна ціна ('+(fresh(wsTs)&&posNum(livePrices[item.symbol])!==null?'WS':'REST')+').' : '';refreshChartNote();
    }
    if(typeof candleSeries.applyOptions==='function')candleSeries.applyOptions({autoscaleInfoProvider:autoscaleTradeLevels});
    if(!reuse||changedKey)chart.timeScale().fitContent();
    if(feed?.gap)recoverKlines(feed);
  }

  function kyivChartTime(ms, seconds = false) {
    if (!Number.isFinite(ms) || ms <= 0) return '—';
    return new Intl.DateTimeFormat('uk-UA', {timeZone:'Europe/Kyiv',hour:'2-digit',minute:'2-digit',...(seconds?{second:'2-digit'}:{})}).format(new Date(ms));
  }

  function setChartQuote(price, title) {
    if (!candleSeries || posNum(price) === null) return;
    const opts={price:Number(price), color:'#94a3b8', lineWidth:1, lineStyle:3, axisLabelVisible:true, title:''};
    if (chartQuoteLine) chartQuoteLine.applyOptions(opts);
    else chartQuoteLine=candleSeries.createPriceLine(opts);
  }

  function tickChartPrice(sym, price) {
    if (!candleSeries || sym !== selectedSymbol) return;
    setChartQuote(price, 'WS');
    chartQuoteText=' Сіра лінія — поточна ціна (WS).';refreshChartNote();
  }

  function renderChartFor(item) {
    const titleEl = $('ms-chart-title');
    if (titleEl && item) {
      titleEl.textContent = `${item.label} · ${selectedTf==='4h'?'H4':selectedTf.toUpperCase()}`;
    }
    if (!item) return;
    syncKlineSubscription();
    renderLevelsChart(item);
  }

  function openPositionClass(item){
    if(item?.status!=='IN_TRADE'||item.phase==='PENDING_LIMIT')return '';
    return Number(item.side)===1?'long':Number(item.side)===-1?'short':'';
  }
  // v17.1.6.1: one shared, display-only P&L for both position and signal row.
  const finiteNumber = v => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null;
  function activePositionFor(item, data=latestData) {
    if (!openPositionClass(item)) return null;
    const slots=[data?.oil_slot,data?.cm_slot,data?.metal_slot];
    const active=slots.flatMap(slot=>[...(slot?.active_positions||[]),slot?.active]).find(a=>
      a && a.symbol===item.symbol && a.phase!=='PENDING_LIMIT' && Number(a.side)===Number(item.side) && Number(a.entry)===Number(item.entry));
    return active || null;
  }
  function positionPnl(item, data=latestData, now=Date.now()) {
    const act=activePositionFor(item,data);
    const base=finiteNumber(act?.pnl_usd);
    if (base===null) return {usd:null,tone:'neutral',source:'unavailable'};
    let usd=base, source='snapshot';
    const mark=posNum(act.current_price), quote=posNum(livePrices[item.symbol]);
    const ts=Number(livePriceTs[item.symbol]||0);
    const qty=posNum(act.sizing?.position_usdt) && posNum(act.entry) ? Number(act.sizing.position_usdt)/Number(act.entry) : null;
    const pp=act.tp1_hit && posNum(act.tp1_fill_price) ? finiteNumber(act.partial_pct) : 0;
    const outRate=Number(act.exit_fee_rate??act.fee_rate??0)+Number(act.exit_slip_rate??act.slippage_rate??0)+Number(act.spread_cost_rate??0);
    // Preserve server mark (including settled funding/entry costs); update only the
    // remaining exposure at a fresh, post-snapshot ticker. Never use candidate risk.
    if (!isSnapshotStale(data) && mark && quote && qty && pp!==null && pp>=0 && pp<=1 && Number.isFinite(outRate) && outRate>=0 && ts>=Number(data?.updated_ts||0) && now-ts>=0 && now-ts<=60000) {
      usd=base+qty*(1-pp)*(Number(act.side)-outRate)*(quote-mark);
      source='live';
    }
    const cents=Math.round(usd*100)/100;
    return {usd:cents,tone:cents>0?'profit':cents<0?'loss':'neutral',source:isSnapshotStale(data)?'stale':source};
  }
  function pnlLabel(pnl) {return 'В УГОДІ · '+(pnl.usd===null?'P&L —':(pnl.source==='live'?'≈ ':'')+fmtSigned(pnl.usd)+' USDT');}
  function pnlTitle(pnl) {return pnl.source==='live'?'Поточна модельна оцінка за WS, з витратами останнього скану':pnl.source==='stale'?'Останній доступний P&L; аналіз застарів':pnl.source==='snapshot'?'Модельний чистий P&L за останнім сканом':'Немає підтвердженої оцінки P&L';}
  function pnlBadge(item,pnl) {return `<span class="ms-pill ms-trade-pnl ms-pnl-${pnl.tone}" data-position-pnl="${escapeHtml(item.symbol)}" title="${escapeHtml(pnlTitle(pnl))}">${escapeHtml(pnlLabel(pnl))}</span>`;}
  function patchPositionPnl(item) {
    if (!openPositionClass(item)) return;
    const pnl=positionPnl(item), tones=['profit','loss','neutral'];
    const row=document.querySelector(`[data-symbol="${item.symbol}"]`);
    if(row){row.classList.remove(...tones.map(t=>'ms-row-'+t));row.classList.add('ms-row-'+pnl.tone);}
    const card=$('ms-highlight');
    if(card && item.symbol===selectedSymbol){card.classList.remove(...tones.map(t=>'ms-highlight-'+t));card.classList.add('ms-highlight-'+pnl.tone);}
    document.querySelectorAll(`[data-position-pnl="${item.symbol}"]`).forEach(el=>{
      el.classList.remove(...tones.map(t=>'ms-pnl-'+t));el.classList.add('ms-pnl-'+pnl.tone);
      const tab=el.closest?.('.atlas-position-tab');
      if(tab)tab.dataset.tone=pnl.tone;
      const text=tab?tabPnlLabel(pnl):pnlLabel(pnl);
      if(el.textContent!==text)el.textContent=text;
      const title=pnlTitle(pnl);if(el.title!==title)el.title=title;
    });
  }
  // Hide duplicated stop-update notifications, never unrelated risk warnings.
  function hideRunnerBanner(item) {
    const a=item?.action_alert;
    return Boolean(item?.v171_runner && a && a.level==='success' &&
      ['V171_PROFIT_LOCK_RUNNER','V1713_ADAPTIVE_RETENTION','V1715_POSITION_INTELLIGENCE'].includes(a.code));
  }
  // Direction is independent of current P&L. Only confirmed open positions
  // receive a solid direction badge; unconfirmed ideas retain their labels.
  function positionDirectionBadge(direction, openClass) {
    if (!['long','short'].includes(openClass)) return escapeHtml(direction);
    return `<span class="atlas-direction-badge atlas-direction-${openClass}">${openClass==='long'?'↗':'↘'} ${escapeHtml(direction)}</span>`;
  }
  function renderHighlight(item, decision = decisionView(item, isSnapshotStale(latestData))) {
    const card = $('ms-highlight');
    if (!card) return;
    card.classList?.remove('ms-highlight-open','ms-highlight-long','ms-highlight-short','ms-highlight-profit','ms-highlight-loss','ms-highlight-neutral');
    const openClass=openPositionClass(item);
    const pnl=openClass?positionPnl(item):null;
    if(openClass)card.classList?.add('ms-highlight-open','ms-highlight-'+pnl.tone);
    if (!item) {
      card.innerHTML = '<div class="ms-empty">Очікуємо перший цикл Atlas…</div>';
      return;
    }
    const price = posNum(livePrices[item.symbol]) ?? item.price;
    const sz = decision.showLevels ? displayedSizing(item) : null;
    const sideCls = item.side === 1 ? 'ms-side-long' : item.side === -1 ? 'ms-side-short' : 'ms-side-flat';
    function buildActionBannerHtml(obj) {
      if (!obj) return '';
      const alert = obj.action_alert;
      if (alert && alert.title_ua && !hideRunnerBanner(obj)) {
        const cls = alert.level === 'success' ? 'ms-alert-success' : 'ms-alert-warn';
        return `<div class="ms-action-banner ms-hl-action-banner ${cls}">${alert.title_ua}${alert.detail_ua ? `<small>${alert.detail_ua}</small>` : ''}</div>`;
      }
      if (obj.tp1_hit) {
        return `<div class="ms-action-banner ms-hl-action-banner ms-alert-success">⚡ УВАГА: ФІКСУЄМО ${Math.round(100*Number(obj.partial_pct ?? .5))}% (TP1) · СТОП ${fmtPrice(obj.stop, obj.tick)}<small>Решта ${100-Math.round(100*Number(obj.partial_pct ?? .5))}% іде як Runner до TP ${fmtPrice(obj.tp, obj.tick)}.</small></div>`;
      }
      if (obj.stale_tightened) {
        const rem = obj.time_stop_countdown_min ? ` · закриття через ~${obj.time_stop_countdown_min} хв` : '';
        return `<div class="ms-action-banner ms-hl-action-banner ms-alert-warn">⏱ УВАГА: СТОП ПЕРЕНЕСЕНО (ТАЙМ-СТОП)${rem}<small>Угода без імпульсу (Alpha Decay). Новий стоп: ${fmtPrice(obj.stop, obj.tick)}.</small></div>`;
      }
      if (obj.time_stop_countdown_min) {
        return `<div class="ms-action-banner ms-hl-action-banner ms-alert-warn">⏱ УВАГА: УГОДА БУДЕ ЗАКРИТА ЧЕРЕЗ ~${obj.time_stop_countdown_min} ХВ (НЕМАЄ ІМПУЛЬСУ)<small>Alpha-Decay Time-Stop: якщо ціна не дасть розвитку, закриваємо достроково.</small></div>`;
      }
      if (obj.funding_regime === 'CROWDED_WITH_US' && obj.tp1_enabled) {
        return `<div class="ms-action-banner ms-hl-action-banner ms-alert-warn">⚠ ПЕРЕГРІТИЙ FUNDING (${Number(obj.funding_pct || 0).toFixed(3)}%) · ДОСТРОКОВА ФІКСАЦІЯ TP1 (+${Number(obj.tp1_r || 0.85).toFixed(2)} R)<small>Ризик знижено (×0.75). При досягненні TP1 фіксуємо 50% і переводимо в Б/У.</small></div>`;
      }
      return '';
    }
    const hlBannerHtml = item.status === 'IN_TRADE' || item.funding_regime === 'CROWDED_WITH_US' ? buildActionBannerHtml(item) : '';
    const tp1Txt = item.tp1 && (item.tp1_enabled || item.tp1_hit) ? `TP1 (${Math.round(100*Number(item.partial_pct || .5))}%): ${fmtPrice(item.tp1, item.tick)}` : '';
    const setup = decision.actionable && item.setup_ua ? ` · ${escapeHtml(item.setup_ua)}` : '';
    card.innerHTML = `
      ${openClass?'<div class="atlas-position-kicker">Відкрита угода</div>':''}
      <div class="ms-hl-title-row">
        <div>
          <h3 class="ms-hl-sym">${escapeHtml(item.label)} <span class="ms-hl-price" id="ms-hl-live-price">${fmtPrice(price, item.tick)} USDT</span></h3>
          <p class="ms-hl-sub"${openClass && item.setup_ua ? ` title="${escapeHtml(item.setup_ua)}"`:''}>${openClass?'':escapeHtml(item.cluster_ua || '')+' · '}${openClass?positionDirectionBadge(decision.direction,openClass):`<strong class="${decision.actionable?sideCls:'ms-flat'}">${escapeHtml(decision.direction)}</strong>`}${openClass?'':setup}</p>
        </div>
        <div class="ms-hl-actions"><a class="ms-mexc-btn" href="${escapeHtml(item.mexc_url || 'https://www.mexc.com/futures/' + item.symbol)}" target="_blank" rel="noopener">MEXC ↗</a></div>
      </div>
      ${openClass ? `<div class="atlas-pnl-panel"><div><small>ПОТОЧНИЙ РЕЗУЛЬТАТ</small>${pnlBadge(item,pnl)}</div></div>` : ''}
      ${openClass ? (isSnapshotStale(latestData)||item.quote_valid===false?'<p class="ms-position-stale">Останній стан позиції · дані несвіжі</p>':'') : `<div class="ms-decision ${decision.actionable?'ms-decision-active':''}">
        <span class="ms-pill ${decision.cls}">${decision.label}</span>
        <strong>${escapeHtml(decision.reason)}</strong>
        ${decision.extra?`<small>${escapeHtml(decision.extra)}</small>`:''}
      </div>`}
      ${openClass && item.grandfathered_5_7 ? '<p class="ms-position-stale">Позиція попереднього розміру. Нові входи обмежені поточною маржею.</p>' : ''}
      ${decision.actionable ? hlBannerHtml : ''}
      ${openClass && item.v171_runner && !item.be_armed && Number(item.profit_lock_trigger_price)>0 ? `<p class="ms-portfolio">Profit Lock: +${Number(item.profit_lock_trigger_r??1.5).toFixed(2)}R при ${fmtPrice(item.profit_lock_trigger_price,item.tick)} · досягнуто ${Number(item.profit_lock_peak_r||0).toFixed(2)}R</p>`:''}
      ${openClass && item.phase !== 'PENDING_LIMIT' && reversalRiskHtml(item) ? `<p class="ms-portfolio" style="margin-top:2px">${reversalRiskHtml(item)}</p>` : ''}
      ${decision.showLevels && !isSnapshotStale(latestData) ? runnerInfo1713(item) : ''}
      ${decision.showLevels ? `
      <div class="ms-hl-levels">
        <div class="ms-lvl"><small>ВХІД</small><strong>${fmtPrice(item.entry, item.tick)}</strong></div>
        <div class="ms-lvl"><small>СТОП-ЛОСС${Number(item.v168_locked_profit_usd)>0 ? ' (ПРИБУТОК)' : item.be_armed ? ' (ПЕРЕНЕСЕНО)' : item.stale_tightened ? ' (ТАЙМ-СТОП)' : ''}</small><strong class="${item.be_armed ? 'ms-up' : 'ms-dn'}">${fmtPrice(item.stop, item.tick)}</strong></div>
        <div class="ms-lvl"><small>${item.v171_runner ? (item.v1713_runner_state?.initial_target_reached ? 'ПЕРШИЙ ОРІЄНТИР ✓' : 'ПЕРШИЙ ОРІЄНТИР') : tp1Txt ? 'TP2 · ' + tp1Txt : 'ТЕЙК-ПРОФІТ'}</small><strong class="ms-up">${fmtPrice(item.tp, item.tick)}</strong></div>
        <div class="ms-lvl ms-rr"><small>R:R</small><strong>${item.rr != null && Number.isFinite(Number(item.rr)) ? Number(item.rr).toFixed(2) : '—'}</strong></div>
      </div>` : ''}
      ${sz ? `
      <div class="ms-sizing-bar">
        <div${sz.marginUsd!=null?` title="Маржа ${escapeHtml(sz.marginUsd)} USDT"`:''}><small>ПОЗИЦІЯ</small><strong>${sz.notional} USDT</strong></div>
        <div${sz.contractLev?` title="Контрактне плече: ${escapeHtml(String(sz.contractLev))}×"`: ''}><small>ЕФ. ПЛЕЧЕ${sz.allocation>0?' / '+Number(sz.allocation).toFixed(0)+' USDT':''}</small><strong>${sz.effLev!=null?sz.effLev+'×':'—'}</strong>${sz.marginUsd!=null?`<small>Маржа: ${sz.marginUsd} USDT · ${sz.contractLev?'контракт '+sz.contractLev+'×':''}</small>`:''}</div>
        <div><small>${sz.netTarget?'ПОЧ. РИЗИК З ВИТРАТАМИ':'ПОЧАТКОВИЙ РИЗИК'}</small><strong class="ms-dn">−${sz.riskUsd} USDT</strong></div>
        <div><small>${sz.netTarget?'ЧИСТИЙ ПОТЕНЦІАЛ TP':'ВАЛОВИЙ TP'}</small><strong class="ms-up">+${sz.profitUsd} USDT</strong></div>
      </div>` : ''}
    `;
  }

  function relativeAlphaCell(item) {
    const ra = item && item.relative_alpha;
    if (!ra || !ra.available) return '<span class="ms-alpha-badge ms-alpha-none">—</span>';
    const label = ra.label || 'NEUTRAL';
    const map = {
      LEADER: ['Лідер ↑', 'ms-alpha-leader'],
      LAGGARD: ['Аутсайдер ↓', 'ms-alpha-laggard'],
      INDEPENDENT: ['Незалежний', 'ms-alpha-indep'],
      NEUTRAL: ['Нейтральний', 'ms-alpha-neutral'],
    };
    const [txt, cls] = map[label] || ['Нейтральний', 'ms-alpha-neutral'];
    const fmtPct = (v) => (typeof v === 'number' && Number.isFinite(v) ? `${v >= 0 ? '+' : ''}${v.toFixed(2)}%` : '—');
    const tipParts = [
      `1h: ${fmtPct(ra.alpha_1h_pct)}`,
      `4h: ${fmtPct(ra.alpha_4h_pct)}`,
      `24h: ${fmtPct(ra.alpha_24h_pct)}`,
      `res: ${fmtPct(ra.pullback_resilience_pct)}`,
      `corr: ${typeof ra.corr_btc === 'number' ? ra.corr_btc.toFixed(2) : '—'}`,
      `β: ${typeof ra.beta === 'number' ? ra.beta.toFixed(2) : '—'}`,
    ];
    return `<span class="ms-alpha-badge ${cls}" title="${escapeHtml(tipParts.join(' · '))}">${txt}</span>`;
  }

  function renderTable(data, updateChart) {
    const tbody = $('ms-rows');
    if (!tbody) return;
    const list = data.instruments || [];
    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="ms-empty">Дані Atlas ще не згенеровані.</td></tr>';
      renderPositionTabs(data);
      return;
    }

    const topSym = list.find(i=>openPositionClass(i))?.symbol || data.top_pick?.symbol || list[0].symbol;
    if (!selectedSymbol || !list.some((x) => x.symbol === selectedSymbol)) {
      selectedSymbol = topSym;
    }

    const stale = isSnapshotStale(data);
    const decisions = new Map(list.map(item=>[item.symbol, decisionView(item, stale)]));
    const summary = $('ms-signal-summary');
    if (summary) {
      const ready = list.filter(i=>i.status==='READY' && decisions.get(i.symbol).actionable).length;
      const open = list.filter(i=>i.status==='IN_TRADE' && i.phase!=='PENDING_LIMIT').length;
      const pending = list.filter(i=>i.status==='IN_TRADE' && i.phase==='PENDING_LIMIT').length;
      summary.textContent = `${ready?'Готових входів: '+ready:'Готових входів немає'} · В угоді: ${open}${pending?' · Ліміток: '+pending:''}`;
    }
    tbody.innerHTML = list.map((item) => {
      const price = posNum(livePrices[item.symbol]) ?? item.price;
      const chg = liveChanges[item.symbol] !== undefined ? liveChanges[item.symbol] : Number(item.change_24h_pct || 0);
      const chgCls = chg > 0 ? 'ms-up' : chg < 0 ? 'ms-dn' : 'ms-flat';
      const activeCls = item.symbol === selectedSymbol ? 'ms-row-selected' : '';
      const openClass=openPositionClass(item);
      const pnl=openClass?positionPnl(item,data):null;
      const tradeCls=openClass?'ms-row-open ms-row-'+pnl.tone:'';
      const decision = decisions.get(item.symbol);
      return `
        <tr role="row" class="ms-row ${activeCls} ${tradeCls}" data-symbol="${escapeHtml(item.symbol)}" tabindex="0" aria-selected="${item.symbol === selectedSymbol}">
          <td role="cell" class="ms-signal-asset">
            <div class="ms-sym-cell">
              <strong${item.opportunity_rank&&item.v168_best_potential?` title="Місце у рейтингу можливостей: ${Number(item.opportunity_rank)} (не прогноз прибутку)"`:``}>${escapeHtml(item.short)}</strong>
              <small class="ms-asset-kind">${escapeHtml(item.cluster_ua || '')}</small>
            </div>
          </td>
          <td role="cell" class="ms-num ms-signal-price">
            <div data-live-price="${item.symbol}">${fmtPrice(price, item.tick)}</div>
            <small class="${chgCls}" data-live-chg="${item.symbol}">${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%</small>
          </td>
          <td role="cell" class="ms-direction-cell ${decision.directionSide===1?'ms-up':decision.directionSide===-1?'ms-dn':'ms-flat'}">${openClass?positionDirectionBadge(decision.direction,openClass):escapeHtml(decision.direction)}</td>
          <td role="cell" class="ms-alpha-cell">${relativeAlphaCell(item)}</td>
          <td role="cell" class="ms-decision-cell">${openClass?`${pnlBadge(item,pnl)}${stale||item.quote_valid===false?'<small>Дані несвіжі</small>':''}`:`<span class="ms-pill ${decision.cls}">${decision.label}</span><small>${escapeHtml(decision.reason)}</small>`}</td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('tr.ms-row').forEach((tr) => {
      const choose = () => selectAsset(tr.getAttribute('data-symbol'));
      tr.addEventListener('click', choose);
      tr.addEventListener('keydown', e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose();}});
    });

    renderPositionTabs(data);
    const chosen = list.find((x) => x.symbol === selectedSymbol) || list[0];
    renderSelectedPanel(chosen,decisions.get(chosen.symbol),updateChart);
    if(tradeNotices.length)paintTradePulses();
  }

  function renderSelectedPanel(chosen, decision, updateChart=true){
    renderHighlight(chosen,decision);
    const debug = $('ms-signal-debug');
    if (debug) debug.innerHTML = `<p class="ms-portfolio">${escapeHtml(chosen.label)} · внутрішній бал ${escapeHtml(chosen.score ?? '—')}/100 (не ймовірність)</p><p class="ms-portfolio">${escapeHtml(chosen.reason_ua || '')}</p>${directionPanel(chosen)}`;
    if (updateChart) renderChartFor(chosen);
  }

  function selectAsset(symbol){
    const chosen=latestData?.instruments?.find(x=>x.symbol===symbol);
    if(!chosen||selectedSymbol===symbol)return;
    selectedSymbol=symbol;
    for(const row of document.querySelectorAll('#ms-rows .ms-row')){
      const yes=row.dataset.symbol===symbol;row.classList.toggle('ms-row-selected',yes);row.setAttribute('aria-selected',String(yes));
    }
    for(const button of document.querySelectorAll('#ms-position-tabs [data-asset]'))button.setAttribute('aria-pressed',String(button.dataset.asset===symbol));
    renderSelectedPanel(chosen,decisionView(chosen,isSnapshotStale(latestData)));
    if(tradeNotices.length)paintTradePulses();
  }

  function tabPnlLabel(pnl){return pnl.usd===null?'P&L —':(pnl.source==='live'?'≈ ':'')+fmtSigned(pnl.usd)+' USDT';}
  // Only filled positions; LIMIT orders remain in the original signal table.
  // Keep existing buttons/focus when membership is unchanged; no per-tab requests.
  let positionTabsKey=null;
  function renderPositionTabs(data){
    const tabs=$('ms-position-tabs');if(!tabs)return;
    const active=(data.instruments||[]).filter(i=>openPositionClass(i));
    const bySymbol=new Map(active.map(i=>[i.symbol,i]));
    const key=JSON.stringify(active.map(i=>[i.symbol,i.short||i.symbol]));
    if(key!==positionTabsKey){
      tabs.innerHTML=active.map(i=>{
        const pnl=positionPnl(i,data);
        return `<button type="button" class="atlas-position-tab" data-asset="${escapeHtml(i.symbol)}" data-tone="${pnl.tone}" aria-pressed="${i.symbol===selectedSymbol}"><strong class="atlas-tab-name">${escapeHtml(i.short||i.symbol.replace('_USDT',''))}</strong><span class="atlas-tab-pnl ms-pnl-${pnl.tone}" data-position-pnl="${escapeHtml(i.symbol)}" title="${escapeHtml(pnlTitle(pnl))}">${escapeHtml(tabPnlLabel(pnl))}</span></button>`;
      }).join('');
      for(const button of tabs.querySelectorAll('[data-asset]'))button.addEventListener('click',()=>selectAsset(button.dataset.asset));
      positionTabsKey=key;
    }
    for(const button of tabs.querySelectorAll('[data-asset]')){
      const item=bySymbol.get(button.dataset.asset),pnl=positionPnl(item,data),val=button.querySelector('.atlas-tab-pnl');
      button.dataset.tone=pnl.tone;button.setAttribute('aria-pressed',String(item.symbol===selectedSymbol));
      val.className='atlas-tab-pnl ms-pnl-'+pnl.tone;val.textContent=tabPnlLabel(pnl);val.title=pnlTitle(pnl);
    }
    tabs.hidden=!active.length;
  }

  function renderMeta(data) {
    const btcEl = $('ms-btc-pill');
    if (btcEl && data.btc_macro) {
      const b = data.btc_macro;
      const cls = b.side === 1 ? 'ms-up' : b.side === -1 ? 'ms-dn' : 'ms-flat';
      const p = posNum(livePrices.BTC_USDT) ?? b.price;
      btcEl.innerHTML = `BTC Макро: <strong class="${cls}">${b.label_ua}</strong> · ${p ? Number(p).toLocaleString('en-US', { maximumFractionDigits: 0 }) + ' USDT' : '—'}`;
    }
    const bannerEl = $('ms-btc-pressure-banner');
    if (bannerEl) {
      const pInfo = data.parallel_v164?.accounts?.V168_PROFIT_5_7?.v175_pressure || data.btc_macro?.pressure;
      const lvl = Number(pInfo?.level || 0);
      const st = String(pInfo?.status || 'CALM');
      if (pInfo && (lvl >= 1 && st !== 'NORMALIZED')) {
        const parts = [
          pInfo.ret_15m != null ? `15хв: ${pInfo.ret_15m > 0 ? '+' : ''}${pInfo.ret_15m}%` : '',
          pInfo.ret_1h != null ? `1г: ${pInfo.ret_1h > 0 ? '+' : ''}${pInfo.ret_1h}%` : '',
          pInfo.ret_4h != null ? `4г: ${pInfo.ret_4h > 0 ? '+' : ''}${pInfo.ret_4h}%` : '',
          pInfo.z_15m != null ? `Z15: ${pInfo.z_15m > 0 ? '+' : ''}${pInfo.z_15m}σ` : '',
          pInfo.vwap_dist_pct != null ? `VWAP: ${pInfo.vwap_dist_pct > 0 ? '+' : ''}${pInfo.vwap_dist_pct}%` : '',
        ].filter(Boolean).join(' · ');
        const pSide = Number(pInfo?.pressure_side || 0);
        const dirTag = pSide > 0 ? ' · ↑ Вверх' : (pSide < 0 ? ' · ↓ Вниз' : '');
        const baseLbl = pInfo.label_ua || (lvl >= 2 ? 'Рівень 2 — Сильний шок' : 'Рівень 1 — Помірний тиск');
        bannerEl.className = pSide > 0 ? 'ms-btc-banner is-alert-up' : 'ms-btc-banner is-alert-down';
        bannerEl.innerHTML = `<div class="ms-btc-banner-main"><strong>Увага: BTC виходить за межі звичайного шуму</strong><span class="ms-btc-banner-badge">${escapeHtml(baseLbl + dirTag)}</span></div><div class="ms-btc-banner-metrics">${escapeHtml(parts)}</div>`;
        bannerEl.hidden = false;
      } else if (pInfo && st === 'NORMALIZED') {
        bannerEl.className = 'ms-btc-banner is-normalized';
        bannerEl.innerHTML = `<div class="ms-btc-banner-main"><span class="ms-btc-banner-badge">рух нормалізовано - знято жорстке вето BTC</span></div>`;
        bannerEl.hidden = false;
      } else {
        bannerEl.hidden = true;
      }
    }
    const updEl = $('ms-updated');
    if (updEl) {
      const liveTag = ws && ws.readyState === 1 ? ' · WS: ціни'+(currentFeed()?.lastWs&&Date.now()-currentFeed().lastWs<=30000?' + свічки':'') : '';
      const health = data.health || {};
      const age = data.updated_ts ? Math.max(0, Math.floor((Date.now()-Number(data.updated_ts))/1000)) : null;
      const interval = Number(health.expected_interval_sec || 300);
      const stale = age === null || age > interval + 60 || scannerFetchError || ['FAILED_DATA','FAILED_CYCLE'].includes(health.status);
      const ageTag = age === null ? 'немає даних' : `${Math.floor(age/60)} хв ${age%60} с тому`;
      const sourceTag = snapshotSource ? ` · ${snapshotSource}` : '';
      const attempt = data.last_attempt_ts && data.last_attempt_ts > data.updated_ts ? ` · спроба ${new Date(data.last_attempt_ts).toLocaleTimeString('uk-UA',{timeZone:'Europe/Kyiv'})}` : '';
      const denied = health.status === 'FAILED_DATA' && (health.access_denied || (data.errors || []).some(e => /HTTP Error (401|403|451)/.test(e)));
      const statusLabel = denied ? '⚠ MEXC: ВІДМОВА API' : health.status === 'FAILED_DATA' ? '⚠ MEXC: НЕМАЄ ДАНИХ' : stale ? '⚠ ЗАСТАРІЛИЙ АНАЛІЗ' : health.status === 'DEGRADED' ? '⚠ ЧАСТКОВІ ДАНІ' : 'Аналіз';
      const perf = health.timings && Number.isFinite(health.timings.scan_s) ? ` · аналіз ${health.timings.scan_s.toFixed(1)} с` : '';
      updEl.textContent = `${statusLabel}: ${data.updated_kyiv || '—'} Київ · ${ageTag} · цикл ${interval/60} хв${perf}${health.errors ? ' · помилок '+health.errors : ''}${Number.isInteger(health.fresh_quotes) ? ' · REST '+health.fresh_quotes+'/'+(health.expected_assets||health.assets||9) : ''}${scannerFetchError ? ' · помилка завантаження' : ''}${attempt}${sourceTag}${liveTag}`;
      updEl.classList.toggle('ms-dn',stale);
      const delivery=deliveryMetrics?.revision===snapshotClock(data)?deliveryMetrics:null;
      const storage=data.system_storage?.archive_health;
      updEl.title = [delivery?`Завантаження стану: ${(delivery.downloadMs/1000).toFixed(2)} с; від готовності стану: ${delivery.readyAgeMs===null?'—':(delivery.readyAgeMs/1000).toFixed(2)+' с'}; від індексу подій: ${delivery.indexToStateMs===null?'—':(delivery.indexToStateMs/1000).toFixed(2)+' с'}; від відповіді Telegram API: ${delivery.telegramDeltaMs===null?'—':(delivery.telegramDeltaMs/1000).toFixed(2)+' с'} (за годинником пристрою)`:'',storage?.status==='INCOMPLETE'?`Архів історії неповний: ${storage.missing.length} відсутніх, ${storage.invalid.length} некоректних пакетів`:'',(data.errors || []).join('\n'),health.last_error, health.api_base ? `REST: ${health.api_base}` : '', health.fanout_skipped ? 'Запити зупинені після двох відмов API' : '', health.run_id ? `GitHub run: ${health.run_id}` : '', health.recovered?.length ? `Відновлено: ${health.recovered.join(', ')}` : '', health.derived?.length ? `Агреговано: ${health.derived.join(', ')}` : '',fetchDetails].filter(Boolean).join('\n');

    }
  }

  function patchLivePriceDom(sym, price, chgPct) {
    if (!latestData) return;
    const item = (latestData.instruments || []).find((x) => x.symbol === sym);
    if (sym === 'BTC_USDT') {
      renderMeta(latestData);
      return;
    }
    if (!item) return;
    const cell = document.querySelector(`[data-live-price="${sym}"]`);
    if (cell) {
      const prevTxt = cell.textContent;
      const nextTxt = fmtPrice(price, item.tick);
      if (prevTxt !== nextTxt) {
        const prevVal = parseFloat(prevTxt);
        cell.textContent = nextTxt;
        if (Number.isFinite(prevVal)) {
          const cls = price > prevVal ? 'ms-flash-up' : 'ms-flash-dn';
          cell.classList.remove('ms-flash-up', 'ms-flash-dn');
          void cell.offsetWidth;
          cell.classList.add(cls);
        }
      }
    }
    if (chgPct !== undefined) {
      const chgEl = document.querySelector(`[data-live-chg="${sym}"]`);
      if (chgEl) {
        chgEl.textContent = `${chgPct >= 0 ? '+' : ''}${chgPct.toFixed(2)}%`;
        chgEl.className = chgPct > 0 ? 'ms-up' : chgPct < 0 ? 'ms-dn' : 'ms-flat';
      }
    }
    if (sym === selectedSymbol) {
      const hl = $('ms-hl-live-price');
      if (hl) hl.textContent = `${fmtPrice(price, item.tick)} USDT`;
      tickChartPrice(sym, price);
    }
    patchPositionPnl(item);
  }

  function connectMexcWebSocket() {
    if (typeof window.WebSocket === 'undefined') return;
    try {
      if(ws&&(ws.readyState===0||ws.readyState===1))return;
      const socket=new WebSocket(MEXC_WS_URL);ws=socket;
      ws.onopen = () => {
        if(ws!==socket)return;
        wsLastMessage=Date.now();
        [...new Set([...SYMBOLS,...(latestData?.instruments||[]).filter(r=>r.status==='IN_TRADE').map(r=>r.symbol)])].forEach((sym) => {
          ws.send(JSON.stringify({ method: 'sub.ticker', param: { symbol: sym }, gzip:false }));
        });
        syncKlineSubscription(true);
        if (latestData) renderMeta(latestData);
        if (wsPingTimer) clearInterval(wsPingTimer);
        wsPingTimer = setInterval(() => {
          if (ws!==socket||socket.readyState!==1)return;
          if(Date.now()-wsLastMessage>45000){socket.close();return;}
          socket.send(JSON.stringify({ method: 'ping' }));
        }, 15000);
      };
      ws.onmessage = (ev) => {
        try {
          if(ws!==socket)return;
          const msg = JSON.parse(ev.data);wsLastMessage=Date.now();
          if(msg.channel==='push.kline'){receiveKline(msg);return;}
          if (msg.channel === 'push.ticker' && msg.data && msg.symbol) {
            const p = posNum(msg.data.lastPrice);
            if (p !== null) {
              livePrices[msg.symbol] = p;
              livePriceTs[msg.symbol] = Date.now();
              const rate = Number(msg.data.riseFallRate);
              if (Number.isFinite(rate)) liveChanges[msg.symbol] = rate * 100;
              patchLivePriceDom(msg.symbol, p, Number.isFinite(rate) ? rate * 100 : undefined);
            }
          }
        } catch (_) {}
      };
      ws.onclose = () => {
        if(ws!==socket)return;
        if (wsPingTimer) clearInterval(wsPingTimer);
        klineSubscription=null;refreshChartNote();
        if(latestData)renderMeta(latestData);
        setTimeout(connectMexcWebSocket, 5000);
      };
      ws.onerror = () => {try {socket.close();} catch (_) {}};
    } catch (_) {setTimeout(connectMexcWebSocket,5000);}
  }


  function fmtSigned(v, dec = 2) {
    const n = Number(v || 0);
    return `${n >= 0 ? '+' : ''}${n.toFixed(dec)}`;
  }

  function _renderSlotActionBanner(alertEl, act) {
    if (!alertEl) return;
    if (!act) { alertEl.hidden = true; alertEl.innerHTML = ''; return; }
    const tick = act.tick || 0.01;
    let title = '', detail = '', level = 'warn';
    if (act.action_alert && act.action_alert.title_ua) {
      title = act.action_alert.title_ua;
      detail = act.action_alert.detail_ua || '';
      level = act.action_alert.level === 'success' ? 'success' : 'warn';
    } else if (act.tp1_hit) {
      title = `⚡ УВАГА: ФІКСУЄМО ${Math.round(100*Number(act.partial_pct ?? .5))}% (TP1) · СТОП ${fmtPrice(act.stop, tick)}`;
      detail = `Решта ${100-Math.round(100*Number(act.partial_pct ?? .5))}% іде як Runner до TP ${fmtPrice(act.tp, tick)}.`;
      level = 'success';
    } else if (act.stale_tightened) {
      const rem = act.time_stop_countdown_min ? ` · закриття через ~${act.time_stop_countdown_min} хв` : '';
      title = `⏱ УВАГА: СТОП ПЕРЕНЕСЕНО (ТАЙМ-СТОП)${rem}`;
      detail = `Немає імпульсу (Alpha Decay). Стоп підтягнуто до ${fmtPrice(act.stop, tick)}.`;
      level = 'warn';
    } else if (act.time_stop_countdown_min) {
      title = `⏱ УВАГА: УГОДА БУДЕ ЗАКРИТА ЧЕРЕЗ ~${act.time_stop_countdown_min} ХВ (НЕМАЄ ІМПУЛЬСУ)`;
      detail = 'Alpha-Decay Time-Stop: дострокове закриття при відсутності розвитку.';
      level = 'warn';
    } else if (act.funding_regime === 'CROWDED_WITH_US' && act.tp1_enabled) {
      title = `⚠ ПЕРЕГРІТИЙ FUNDING · ДОСТРОКОВА ФІКСАЦІЯ TP1 (+${Number(act.tp1_r || 0.85).toFixed(2)} R)`;
      detail = 'Ризик знижено (×0.75) · фіксуємо 50% раніше та переводимо в Б/У.';
      level = 'warn';
    }
    if (!title) { alertEl.hidden = true; alertEl.innerHTML = ''; return; }
    alertEl.hidden = false;
    alertEl.className = `ms-action-banner ${level === 'success' ? 'ms-alert-success' : 'ms-alert-warn'}`;
    alertEl.innerHTML = `${title}${detail ? `<small>${detail}</small>` : ''}`;
  }

  function _renderSlotCard(cardId, badgeId, titleId, subId, alertId, slotObj, emptyTitle, emptySub) {
    const card = $(cardId), badge = $(badgeId), title = $(titleId), sub = $(subId), alertEl = $(alertId);
    if (!card || !badge || !title || !sub) return;
    card.classList.remove('ms-slot-pos', 'ms-slot-neg', 'ms-slot-free');
    const act = slotObj && slotObj.active;
    if (act && posNum(act.entry)) {
      const side = Number(act.side || 1);
      const sideTxt = side === 1 ? 'LONG' : 'SHORT';
      const tick = act.tick || 0.01;
      if (act.phase === 'PENDING_LIMIT') {
        const twoStep = twoStepLimitText(act);
        badge.textContent = twoStep ? (act.v177_limit_stage === 'PROX' ? 'ЛІМІТКА · КРОК 2/2' : 'ЛІМІТКА · КРОК 1/2') : (act.maker_pullback ? 'MAKER ЛІМІТКА (FEE EST.)' : 'ЛІМІТКА ОЧІКУЄ');
        title.textContent = twoStep ? `${act.label} · ${sideTxt} · ${twoStep}` : `${act.label} · ${sideTxt} @ ${fmtPrice(act.entry, tick)} USDT`;
        sub.textContent = `SL ${fmtPrice(act.stop, tick)}${act.tp1_enabled && act.tp1 ? ' · TP1 ' + fmtPrice(act.tp1, tick) : ''} · TP ${fmtPrice(act.tp, tick)} · до ${act.expires_ts && act.placed_ts ? Math.round((act.expires_ts-act.placed_ts)/60000) : act.maker_pullback ? '15' : '8'} хв`;
        _renderSlotActionBanner(alertEl, act);
        return;
      }
      const entry = Number(act.entry);
      const stop = posNum(act.stop);
      const tp = posNum(act.tp);
      const risk = posNum(act.risk) || (stop ? Math.abs(entry - stop) : 0);
      const curP = posNum(livePrices[act.symbol]) || posNum(act.current_price) || entry;
      const inRate=Number(act.entry_fee_rate ?? act.fee_rate ?? 0)+Number(act.entry_slip_rate ?? act.slippage_rate ?? 0);
      const outRate=Number(act.exit_fee_rate ?? act.fee_rate ?? 0)+Number(act.exit_slip_rate ?? act.slippage_rate ?? 0)+Number(act.spread_cost_rate || 0);
      const fraction=act.tp1_hit && posNum(act.tp1_fill_price) ? Number(act.partial_pct || .5) : 0;
      const exitWeight=fraction*Number(act.tp1_fill_price || curP)+(1-fraction)*curP;
      const cost = risk > 0 ? (inRate*entry+outRate*exitWeight)/risk + Number(act.funding_r || 0) : 0;
      let pnlR = Number(act.pnl_r || 0);
      if (risk > 0) {
        if (act.tp1_hit && posNum(act.tp1_fill_price)) {
          const pp = Number(act.partial_pct || 0.5);
          const g1 = side * (Number(act.tp1_fill_price) - entry) / risk;
          const g2 = side * (curP - entry) / risk;
          pnlR = pp * g1 + (1 - pp) * g2 - cost;
        } else {
          pnlR = side * (curP - entry) / risk - cost;
        }
      }
      const riskUsd = Number((act.sizing && act.sizing.risk_usd) || 3);
      const pnlUsd = pnlR * riskUsd;
      card.classList.add(pnlUsd >= 0 ? 'ms-slot-pos' : 'ms-slot-neg');
      badge.textContent = `${act.tp1_hit ? `TP1 ${Math.round(100*Number(act.partial_pct ?? .5))}% ✓ · ` : 'В УГОДІ · '}${fmtSigned(pnlR)} R (${fmtSigned(pnlUsd)} USDT)`;
      title.textContent = `${act.label} · ${sideTxt} @ ${fmtPrice(entry, tick)} USDT`;
      sub.textContent = `Ціна ${fmtPrice(curP, tick)} · SL ${fmtPrice(stop, tick)}${act.tp1_enabled && act.tp1 && !act.tp1_hit ? ' · TP1 ' + fmtPrice(act.tp1, tick) : ''} · ${act.v171_runner?'Орієнтир':'TP'} ${fmtPrice(tp, tick)}${act.v171_runner ? ' · Runner (без фіксованого TP)' : act.tp1_hit ? ` · Runner ${100-Math.round(100*Number(act.partial_pct ?? .5))}%` : act.stale_tightened ? ' · Тайм-стоп SL' : act.trail_reason ? ' · Структурний SL' : act.be_armed ? ' · Б/У' : ''}`;
      const rrHtml = reversalRiskHtml(act);
      if (rrHtml) sub.innerHTML = `${sub.textContent} · ${rrHtml}`;
      _renderSlotActionBanner(alertEl, act);
    } else {
      card.classList.add('ms-slot-free');
      badge.textContent = 'ВІЛЬНО';
      title.textContent = emptyTitle;
      sub.textContent = emptySub;
      _renderSlotActionBanner(alertEl, null);
    }
  }

  // Research uses server snapshots, not individual price ticks.
  function renderResearch() {
    const geom=latestData?.geometry_research, geomEl=$('ms-geometry-research');
    if(geomEl) geomEl.textContent=geom?.mode==='SHADOW_MATCHED_STATIC_EX_FUNDING'?`SHADOW геометрія M1/M5 · пар ${geom.complete_observed_pairs} · відкритих моделей ${geom.pending} · ${Object.entries(geom.variants||{}).map(([k,v])=>k+' '+fmtSigned(v.net_r)+'R').join(' · ')} · без funding; не PnL рахунку`:geom?.mode==='ERROR'?'SHADOW геометрія: помилка оновлення':'SHADOW геометрія: очікуємо дані';
    const trend=latestData?.h1_trend, trendSummary=$('ms-h1-summary'), trendRows=$('ms-h1-rows');
    if(trendSummary) {
      if(trend?.mode==='PAPER_SEPARATE_ACCOUNT') {
        trendSummary.textContent=`H1 DONCHIAN · ОКРЕМИЙ PAPER-депозит ${Number(trend.initial_deposit).toFixed(2)} USDT (НЕ додається до M1/M5) · баланс із PnL ${Number(trend.equity_usdt).toFixed(2)} · закритий PnL ${fmtSigned(trend.realised_usdt)} · відкриті ${trend.open_count} · угод ${trend.trades} · WR ${trend.win_rate==null?'—':(100*trend.win_rate).toFixed(1)+'%'} · PF ${trend.pf==null?'—':Number(trend.pf).toFixed(2)} · просадка за сканами ${Number(trend.scan_mdd_usdt).toFixed(2)} · резерв ${Number(trend.reserved_usdt).toFixed(2)}/${Number(trend.risk_budget_usdt).toFixed(2)} USDT`;
      } else trendSummary.textContent=trend?.mode==='ERROR'?'H1: помилка оновлення; попередня пам’ять збережена':'H1: очікуємо перший скан v16.0';
    }
    if(trendRows) {
      trendRows.textContent='';
      for(const a of (trend?.assets||[])) {
        const el=document.createElement('p'); el.className='ms-portfolio';
        const labels={NO_BREAKOUT:'немає пробою',DATA_UNAVAILABLE:'дані недоступні',STALE_H1_BREAKOUT:'прострочений H1',PRICE_TOO_FAR:'ціна відійшла',BREAKOUT_NO_LONGER_VALID:'повернення за канал',ALREADY_EVALUATED:'подію оброблено',OPEN:'відкрита',OPEN_STALE:'відкрита · котировка несвіжа',CLOSED:'закрита',WIDE_SPREAD:'широкий спред',INVALID_INPUT_OR_BUDGET:'немає бюджету / некоректні дані',BELOW_MIN_RISK_BUDGET:'недостатній залишок ризику',BELOW_MIN_ALLOCATED_RISK:'занадто мала позиція',BELOW_MIN_NOTIONAL:'номінал менше 5 USDT',BELOW_MIN_CONTRACTS:'менше мінімуму контрактів',MISSING_CONTRACT_SPEC:'немає кроку кількості контрактів',RESEARCH_DRAIN_ONLY:'лише супровід старих позицій'};
        el.textContent=`${a.symbol} · ${labels[a.status]||a.status}${a.side?' · '+(a.side===1?'LONG':'SHORT'):''}${a.entry!=null?' · вхід '+a.entry+' · SL '+a.stop+' · TP: без стелі · PnL '+fmtSigned(a.net_usd)+' USDT · '+(a.quality||'')+' · '+(a.funding_status||''):''}${a.atr_h1!=null?' · ATR H1 '+Number(a.atr_h1).toPrecision(4):''}`;
        trendRows.appendChild(el);
      }
    }
    const researchEl=$('ms-research-portfolios');
    if(researchEl && !latestData?.portfolio_research) researchEl.textContent='Дослідницькі портфелі: очікуємо перший скан v16.0';
    else if(researchEl) {
      researchEl.textContent='';
      const books=latestData?.portfolio_research||{};
      for(const [key,label] of [['CLOSE_PRIOR','H1 CLOSE · попередній ATR'],['MIXED_PEAK_RANGE','H1 + M15 · спільний бюджет (лише завершення старих угод)'],['RANGE_ONLY','M15 RANGE · контроль'],['ADAPTIVE_H1','H1 ADAPTIVE · експеримент'],['EARLY_H1_M5','H1 / ранній M5 · експеримент'],['ADAPTIVE_RANGE','M15 ADAPTIVE EXIT · експеримент'],['H1_QUALITY','H1 · якість пробою'],['H1_HA','H1 · Heikin-Ashi'],['H1_ADAPTIVE_CHANNEL','H1 · адаптивний канал'],['H1_FLEX_PURE','H1 · тільки гнучкий бюджет'],['H1_FLEX_CAPITAL','H1 · бюджет + кореляція'],['H1_OIL_CONTEXT','H1 · нафтовий експеримент'],['H1_COMBINED','H1 · комбінований експеримент']]) {
        const z=books[key], el=document.createElement('p');el.className='ms-portfolio';
        el.textContent=z?.mode==='PAPER_SEPARATE_ACCOUNT'?`${label} · ОКРЕМИЙ PAPER ${Number(z.initial_deposit).toFixed(2)} USDT · equity ${Number(z.equity_usdt).toFixed(2)} · закрито ${z.trades} · PnL ${fmtSigned(z.realised_usdt)} · PF ${z.pf==null?'—':Number(z.pf).toFixed(2)} · MDD (скани) ${Number(z.scan_mdd_usdt).toFixed(2)} · резерв ${Number(z.reserved_usdt).toFixed(2)}/${Number(z.risk_budget_usdt).toFixed(2)} · відкрито ${z.open_count}`:`${label} · ${z?.mode==='ERROR'?'помилка; попередній журнал збережено':'очікуємо перший скан'}`;
        if(z?.v168_retirement) el.textContent+=z.v168_retirement==='ARCHIVED'?' · АРХІВ (нових входів немає)':' · ТІЛЬКИ СУПРОВІД';
        researchEl.appendChild(el);
        if(z?.v168_retirement==='ARCHIVED') continue;
        for(const a of (key.startsWith('H1_') ? [] : (z?.assets||[]))) {
          const line=document.createElement('p');line.className='ms-portfolio';
          line.textContent=`${a.symbol} · ${a.strategy||a.candidate_strategy||'—'} · ${a.status}${a.side?' · '+(a.side===1?'LONG':'SHORT'):''}${a.entry!=null?' · вхід '+a.entry+' · SL '+a.stop+' · TP '+(a.tp==null?'без стелі':a.tp)+' · PnL '+fmtSigned(a.net_usd)+' USDT':''}`;
          researchEl.appendChild(line);
        }
      }
    }
    const legacyEl=$('ms-legacy-drain'), legacy=latestData?.legacy_paper;
    if(legacyEl) {legacyEl.textContent='';if(legacy){const p=document.createElement('p');p.className='ms-portfolio';p.textContent=`Legacy · лише супровід · нових входів немає · ${Object.values(legacy.slots||{}).filter(x=>x.active).length} відкр.`;legacyEl.appendChild(p);for(const slot of Object.values(legacy.slots||{})){const a=slot.active;if(!a)continue;const p=document.createElement('p');p.className='ms-portfolio';p.textContent=`${a.symbol} · ${a.side===1?'LONG':'SHORT'} · вхід ${a.entry} · SL ${a.stop} · TP ${a.tp} · PnL ${fmtSigned(a.pnl_usd)} USDT`;legacyEl.appendChild(p);}const p2=document.createElement('p');p2.className='ms-portfolio';p2.textContent=`Окремий журнал: ${(legacy.closed_history_count??(legacy.closed_history||[]).length)} останніх закритих угод; повна історія збережена в пам’яті.`;legacyEl.appendChild(p2);}}
    const v164=$('ms-v164-accounts'), v164Data=latestData?.parallel_v164;
    if (v164) {
      v164.textContent='';
      if (!v164Data?.accounts) v164.textContent=v164Data?.mode==='ERROR'?'Помилка PAPER-портфелів; основний бот працює окремо':'Очікуємо перший скан v16.8.8';
      else for (const [name, z] of Object.entries(v164Data.accounts)) {
        const el=document.createElement('p');el.className='ms-portfolio';
        el.textContent=z.mode==='PAPER_SEPARATE_ACCOUNT'?`${name}${name===latestData?.main_profile?' (основний)':''} · equity ${Number(z.equity_usdt).toFixed(2)} USDT · закрито ${z.trades} · PnL ${fmtSigned(z.realised_usdt)} · WR ${z.wr_pct==null?'—':Number(z.wr_pct).toFixed(1)+'%'} · PF ${z.pf==null?'—':Number(z.pf).toFixed(2)} · MDD ${Number(z.scan_mdd_usdt).toFixed(2)} · відкрито ${z.open_count}`:`${name} · помилка; попередній журнал збережено`;
        if(z.risk_policy==='EQUITY_CAPPED') el.textContent+=` · ризик ${z.risk_pct}% (${Number(z.reserved_usdt).toFixed(2)}/${Number(z.risk_budget_usdt).toFixed(2)} USDT)${z.over_cap?' · новий ризик недоступний':''}`;
        if(z.risk_policy==='V168_SINGLE_RISK'||z.risk_policy==='V172_MULTI_POSITION') el.textContent+=` · плановий ризик ${Number(z.reserved_usdt).toFixed(2)}/${Number(z.risk_budget_usdt).toFixed(2)} USDT · маржа+резерв витрат ${Number(z.margin_used_usdt).toFixed(2)} · Shadow ${z.shadow_open} відкр. / ${z.shadow_closed} закр.${z.shadow_quota?' · квота '+z.shadow_quota.per_event+'/епізод, '+z.shadow_quota.per_symbol+'/актив · адмін. скасовано '+z.shadow_quota.admin_cancelled_total:''}`;
        if((z.st166 || z.v167 || z.v168) && z.weekly_closed_usdt!=null) el.textContent+=` · PnL 7 днів${z.weekly_full?'':' (неповні)'} ${fmtSigned(z.weekly_closed_usdt)} USDT`;
        v164.appendChild(el);
        if(z.st166) {const detail=document.createElement('p');detail.className='ms-portfolio';
          const labels={ST_DATA_UNAVAILABLE:'несвіжі/неповні дані',ST_FLAT_REGIME:'флет',ST_FLAT_AT_TRIGGER:'флет на тригері',ST_NO_M1_PULLBACK:'немає мікровідкату',ST_CONSUMED:'сигнал використано',ST_INVALIDATED:'структуру зламано',ST_LATE_OR_REVERSED:'рух уже пройшов / розворот',ST_STOP_OR_SPREAD:'SL або спред',ST_TARGET_INVALID:'некоректний TP',ST_NET_RR_TOO_LOW:'низький чистий R/R',READY:'сигнал M1',PORTFOLIO_BUDGET:'бюджет зайнятий',CLUSTER_BUSY:'слот зайнятий',CYCLE_AFTER_CLOSE:'цикл після виходу'};
          detail.textContent=Object.entries(z.st166).map(([sym,d])=>`${sym.replace('_USDT','')}: ${d.disposition==='IN_TRADE'?'в угоді':labels[d.execution_reason]||labels[d.reason]||d.reason||'—'}${d.selected==='LEGACY'?' (чинний сетап)':''}`).join(' · ');v164.appendChild(detail);}
        if(z.v167) {const detail=document.createElement('p');detail.className='ms-portfolio';detail.textContent=Object.entries(z.v167).map(([sym,d])=>`${sym.replace('_USDT','')}: ${d.disposition==='IN_TRADE'?'в угоді '+(d.route||''):'кандидатів '+(d.candidates||0)}${d.expected?.expected_usd!=null?' · E$ '+fmtSigned(d.expected.expected_usd):''}`).join(' · ');v164.appendChild(detail);}
        if(z.v168) {
          if(z.research24_validation){const g=document.createElement('p');g.className='ms-portfolio';g.textContent=`R24 · кандидатів на незалежну перевірку ${z.research24_validation.review_ready_routes}/24 · PF > ${z.research24_validation.min_pf_strict}, n ≥ ${z.research24_validation.min_n} · лише Shadow`;v164.appendChild(g);}
          const reasons={V1688_NEGATIVE_POLICY:'негативна статистика політики',V1688_UNGROUNDED_TARGET:'немає структурної цілі',V1688_INVALID_STRUCTURAL_PILOT:'некоректна структура',V168_FORECAST_UNCERTAIN:'прогноз непереконливий — Shadow',V168_NEGATIVE_EVIDENCE:'негативна історія',SMC_NO_STRUCTURAL_TARGET:'немає структурної цілі',V168_STOP_LT_1PCT:'старий поріг SL 1% (історія)',V171_NET_TP_LT_8:'Чистий TP нижче еталону (8 USDT при ризику 5 / 24 USDT при ризику 15)',V171_FULL_RISK_UNAVAILABLE:'Недоступний еталонний обсяг ризику (4,50 / 13,50 USDT)',V171_H1_STRUCTURE_UNAVAILABLE:'Недостатньо свіжої H1-структури',V171_NO_DISPLACED_STRUCTURE:'Немає зони входу / H1 SL',V171_NEGATIVE_EXACT_POLICY:'Негативна статистика нової політики',V1711_PRIOR_ROUTE_WEAK:'Слабка статистика — Shadow',V1711_IGNITION_NEEDS_LOCAL_STRUCTURE:'Імпульс M1 без підтримки локальної структури M5',V1711_FLAT_WITHOUT_BREAK:'Флет без локального розширення або sweep',V1711_LOCAL_OPPOSING:'Сильний зустрічний локальний рух',V168_RISK_LT_4_40:'старе правило мінімального ризику (історія)',V168_STOP_TOO_TIGHT:'SL менше мінімуму активу / 2 тіків',V168_INVALID_STOP_SPEC:'некоректні параметри SL',V168_NET_TP_LT_7:'чиста ціль менше 7$',V168_ACTIVE_RISK_BUSY:'один незахищений ризик зайнятий',V168_PRIOR_UNCERTAIN_OR_NONPOSITIVE:'недостатньо сумісних даних або E$ ≤ 0 — Shadow',V168_TARGET_R_RANGE:'структурна ціль поза 1,8R / непідтверджена дальня ціль',V168_ROUTE_REVALIDATION:'маршрут не підтверджено',V168_SYMBOL_BUSY:'актив зайнятий',V168_MARGIN:'недостатньо вільної маржі',V168_RISK_OVER_5:'старий ліміт ризику 5$',V172_RISK_OVER_15:'плановий ризик понад 15$',V172_SYMBOL_RETIRED:'актив в архіві',V168_INVALID_GEOMETRY:'некоректна геометрія',V168_INVALID_COST:'некоректна оцінка витрат',V168_CONTRACT_LEVERAGE:'некоректне плече контракту',BELOW_MIN_CONTRACTS:'менше мінімуму контрактів',BELOW_MIN_ALLOCATED_RISK:'менше технічного мінімуму ризику',BELOW_MIN_NOTIONAL:'недостатній номінал',MISSING_CONTRACT_SPEC:'немає специфікації контракту'};
          const detail=document.createElement('p');detail.className='ms-portfolio';
          detail.textContent=Object.entries(z.v168).map(([sym,d])=>`${sym.replace('_USDT','')}: ${d.disposition==='IN_TRADE'||d.disposition==='PENDING_LIMIT'?d.disposition+' '+(d.route||''):(d.rejections||[]).map(x=>reasons[x]||x).join(', ')||d.st_reason||'очікуємо'}${d.expected?.expected_usd!=null?' · E$ '+fmtSigned(d.expected.expected_usd):''}`).join(' · ');v164.appendChild(detail);
          // Only a compact target summary per asset. Estimates are not calibrated win probabilities.
          for(const [sym,d] of Object.entries(z.v168)) {
            if(d.entry_routes && Object.keys(d.entry_routes).length) {
              const routes=document.createElement('p');routes.className='ms-portfolio';const lc=d.local_structure;routes.textContent=`${sym.replace('_USDT','')} · `+(lc?`M5: ${lc.side===1?'LONG':lc.side===-1?'SHORT':'нейтрально'} / ST M15: ${lc.st_side===1?'LONG':lc.st_side===-1?'SHORT':'—'} · `:'')+Object.entries(d.entry_routes).map(([r,v])=>`${routeLabels1683[r]||r}: ${routeReasons1683[v]||reasons[v]||v}`).join(' · ');v164.appendChild(routes);
            }
            const opts=(d.target_options||[]).filter(o=>Number.isFinite(o.rr)&&!o.research_only);
            if(d.research24){const r=document.createElement('p');r.className='ms-portfolio';r.textContent=`${sym.replace('_USDT','')} · R24 Shadow: ${Object.values(d.research24).filter(v=>v==='SHADOW'||v==='DETECTED_RESEARCH'||v==='GEOMETRY_OK').length}/24 · брак даних ${Object.values(d.research24).filter(v=>v==='DATA_UNAVAILABLE').length}`;v164.appendChild(r);}
            if(d.smc_zones?.length){const q=document.createElement('p');q.className='ms-portfolio';q.textContent=`${sym.replace('_USDT','')} · структурні зони: `+d.smc_zones.slice(0,4).map(v=>`${v.kind} ${v.side===1?'попит':'пропозиція'} ${Number(v.low).toPrecision(6)}–${Number(v.high).toPrecision(6)}`).join(' · ');v164.appendChild(q);}
            if(!opts.length&&!d.best_target_option) continue;
            const best=d.best_target_option||[...opts].sort((a,b)=>Number(Boolean(b.eligible))-Number(Boolean(a.eligible))||Number(Boolean(b.money_ok))-Number(Boolean(a.money_ok))||((b.decision_rank?.[0]??-1)-(a.decision_rank?.[0]??-1))||((b.decision_rank?.[1]??b.expected_usd??-Infinity)-(a.decision_rank?.[1]??a.expected_usd??-Infinity))||a.rr-b.rr)[0];
            const line=document.createElement('p');line.className='ms-portfolio';
            line.textContent=`${sym.replace('_USDT','')} · ${d.target_option_count??opts.length} вар. TP · ${best.route||'—'} ${best.rr.toFixed(2)}R (${best.band||'—'}) · SL ${Number(best.stop_pct).toFixed(2)}% · проміжних зон ${best.barriers??0}${best.net_tp_usd!=null?' · чистий TP '+Number(best.net_tp_usd).toFixed(2)+'$'+(best.money_basis==='LEGACY_100_RISK_5'?' (еталон 5$)':''):''}${best.expected_usd!=null?' · E$ '+fmtSigned(best.expected_usd):''} · оцінка досягнення TP ${best.p_target==null?'ще немає даних':(100*best.p_target).toFixed(0)+'% (модельна)'}${best.reason?' · '+(reasons[best.reason]||best.reason):''}${best.planned_loss_usd!=null?' · SL $'+Number(best.planned_loss_usd).toFixed(2):''}${best.structural_pilot?' · PAPER дослідження (невалідований прогноз)'+(best.structural_pilot.conditioned?' · локальні аналоги '+best.structural_pilot.conditioned.tp+'/'+best.structural_pilot.conditioned.n:''):''}${best.paper_analogue?' · PAPER аналоги '+best.paper_analogue.hits+'/'+best.paper_analogue.n+' · '+best.paper_analogue.horizon_min+' хв':''}${best.horizons?.['1080']&&Number.isFinite(best.forecast_p_tp)?' · 18h: '+(100*best.forecast_p_tp).toFixed(0)+'% (n='+best.horizons['1080'].n+', cal='+best.calibration_n+')':''}`;v164.appendChild(line);
          }
        }
        for(const pos of (z.open_positions||[])) {const a=document.createElement('p');a.className='ms-portfolio';a.textContent=`${pos.symbol} · ${pos.side===1?'LONG':'SHORT'} · ${pos.phase||''} · вхід ${pos.entry} · SL ${pos.stop} · TP ${pos.tp} · PnL ${fmtSigned(pos.pnl_usd)}${pos.v167_expected?.structural_pilot?' · PAPER дослідження':''}${pos.net_tp_usd!=null?' · плановий чистий TP '+Number(pos.net_tp_usd).toFixed(2)+'$ · ризик '+Number(pos.planned_loss_usd).toFixed(2)+'$':''}`;v164.appendChild(a);}
      }
    }
    const v164Latency=$('ms-v164-latency');
    if(v164Latency && v164Data?.latency) {
      const l=v164Data.latency,flows=Object.values(v164Data.flow||{});
      const covered=flows.filter(x=>x.trade_imbalance!=null).length;
      v164Latency.textContent=`GitHub · ціль ${l.expected_sec} с · медіана ${l.median_sec==null?'—':Number(l.median_sec).toFixed(0)} с · P95 ${l.p95_sec==null?'—':Number(l.p95_sec).toFixed(0)} с · >180 с: ${l.over_180_sec} · останні угоди MEXC ${covered}/${flows.length} · знімків ${v164Data.samples||0}`;
    }
    const opp=$('ms-opportunity'), intel=latestData?.opportunity_intelligence;
    if(opp) opp.textContent=intel ? `SHADOW · спостережень ${intel.observations} · відкритих моделей ${intel.pending} · завершених ${intel.resolved} · придатних ${intel.usable_labels} ${intel.shadow_quota?' · квота '+intel.shadow_quota.per_event+'/епізод, '+intel.shadow_quota.per_symbol+'/актив · адмін. скасовано '+intel.shadow_quota.admin_cancelled_total:''} · НЕ фактичні угоди · навчання Active: ${intel.active_learning==='PAPER_ONLY'?'лише PAPER':'—'}` : 'Evidence Engine: очікуємо v15.5';
    const compact = $('ms-research-summary');
    if (compact) {
      const books = latestData?.portfolio_research || {};
      const describe = (label, book) => book?.mode === 'PAPER_SEPARATE_ACCOUNT'
        ? `${label}: ${Number(book.open_count || 0)} відкр. · PnL ${fmtSigned(book.realised_usdt)} USDT`
        : `${label}: ${book?.mode === 'ERROR' ? 'помилка' : 'очікуємо'}`;
      compact.textContent = [describe('H1 Peak', trend), describe('H1 Close', books.CLOSE_PRIOR), describe('H1/M15', books.MIXED_PEAK_RANGE)].join(' | ');
    }
  }

  function renderDualSlotsAndDaily(includeResearch = true) {
    const oilSlot = (latestData && latestData.oil_slot) || {};
    const cmSlot = (latestData && latestData.cm_slot) || {};
    const metalSlot = latestData?.metal_slot || {};
    const metalCard=$('ms-slot-metal'); if(metalCard) metalCard.hidden=!latestData?.metal_slot;

    _renderSlotCard(
      'ms-slot-oil', 'ms-slot-oil-badge', 'ms-slot-oil-title', 'ms-slot-oil-sub', 'ms-slot-oil-alert',
      oilSlot,
      'Немає відкритої угоди по нафті',
      'Очікуємо сигнал на нафті'
    );
    _renderSlotCard(
      'ms-slot-cm', 'ms-slot-cm-badge', 'ms-slot-cm-title', 'ms-slot-cm-sub', 'ms-slot-cm-alert',
      cmSlot,
      'Немає відкритої угоди по крипті',
      'Очікуємо сигнал на крипті'
    );

    _renderSlotCard('ms-slot-metal','ms-slot-metal-badge','ms-slot-metal-title','ms-slot-metal-sub','ms-slot-metal-alert',metalSlot,
      'Немає відкритої угоди по металу','Очікуємо сигнал на металі');
    for(const [key,slot] of [['oil',oilSlot],['cm',cmSlot],['metal',metalSlot]]) {
      if(slot.active_positions?.length>1) {const el=$('ms-slot-'+key+'-sub');if(el) el.textContent=slot.active_positions.map(a=>`${a.short||a.symbol} ${a.side===1?'LONG':'SHORT'} · ${a.phase==='PENDING_LIMIT'?(a.v177_two_step_limit?(a.v177_limit_stage==='PROX'?'LIMIT 2/2':'LIMIT 1/2'):'LIMIT'):fmtSigned(a.pnl_usd)+' USDT'}`).join(' · ');}
    }
    if (includeResearch) renderResearch();
    const port=$('ms-portfolio'), budget=latestData?.portfolio;
    if(port) {
      port.textContent=budget ? `Ризик портфеля: ${budget.used_risk_usd==null?'—':Number(budget.used_risk_usd).toFixed(2)} / ${Number(budget.risk_usd).toFixed(2)} USDT · Номінал: ${budget.used_notional_usd==null?'—':Number(budget.used_notional_usd).toFixed(2)} / ${Number(budget.notional_usd).toFixed(2)} USDT${budget.status==='OK'?'':' · Бюджет перевищено, нові позиції обмежено'}` : 'Очікуємо актуальний портфель 5/7';
      if(latestData?.main_profile==='V168_PROFIT_5_7') {
        const z=latestData.main_summary||{};
        port.textContent=latestData.main_status==='OK'?`V168_PROFIT_5_7 · капітал ${fmtPrice(z.equity_usdt,.01)} USDT · PnL усього фінансового обліку ${fmtSigned(z.realised_usdt)} USDT · ризик ${Number(budget.used_risk_usd).toFixed(2)}/${Number(budget.risk_usd).toFixed(2)} USDT · номінал ${Number(budget.used_notional_usd).toFixed(2)}/${Number(budget.notional_usd).toFixed(2)} USDT · маржа + резерв ${Number(budget.margin_used_usdt).toFixed(2)} USDT${budget.status==='OVER_CAP'?' · новий ризик недоступний':''}`:'V168_PROFIT_5_7 · очікуємо актуальний цикл; нових сигналів немає';
      }
      if(budget?.risk_policy==='EQUITY_CAPPED') port.textContent+=` · база ризику ${Number(budget.deposit_usdt).toFixed(2)} USDT (поточний капітал, без збільшення початкового ліміту)`;
      port.classList.toggle('ms-dn',['LEGACY_EXCEEDS_BUDGET','OVER_CAP','ERROR'].includes(budget?.status));
    }
    renderHistorySummary();
    renderQuarantineSummary();
    if (historyModalOpen) renderHistoryModal();
    if (quarantineModalOpen) renderQuarantineModal();
  }


  // === Smart trade event notifications (v17.1.6.3) ===
  let soundEnabled = false;
  let audioCtx = null;
  const EVENT_DURATION_MS = 12000;
  const EVENT_CLASSES = ['entry','action','win','loss','neutral'].map(k=>'ms-event-pulse-'+k);
  const baseDocumentTitle = document.title || 'Atlas';
  const baseFavicon = document.querySelector('link[rel="icon"]')?.getAttribute?.('href') || '';
  let faviconKind = '';
  let previousEventSnapshot = null;
  let tradeNotices = [];
  const NOTICE_LIMIT=80;
  const NOTICE_READ_KEY='atlas_notice_read_v1';
  let readNoticeIds=new Set();
  let hasServerJournal=false;
  let lastJournalSignature=null;
  let audioNextAt=0;
  let audioNodes=new Set();
  let noticeSerial = 0;
  let noticeTimer = null;
  let noticeSignature = '';

  // Snapshot-only event detection. Never infer execution from a WS price or
  // disappearance of a position. Use trade identity, not slot or symbol alone.
  function eventTradeKey(a) {
    if (!a?.symbol || !posNum(a.opened_ts)) return null;
    return JSON.stringify([a.symbol,a.trade_id||[a.side,a.entry,a.placed_ts||null],Number(a.opened_ts)]);
  }
  function eventSnapshot(data) {
    const ts=posNum(data?.updated_ts);
    if(!ts || (data.main_status && data.main_status!=='OK') || ['FAILED_DATA','FAILED_CYCLE'].includes(data.health?.status))return null;
    const active=new Map(), closed=new Map();
    const slots=[data.oil_slot,data.cm_slot,data.metal_slot];
    for(const slot of slots){
      // An explicit list is authoritative, including an empty one.
      const rows=Array.isArray(slot?.active_positions)?slot.active_positions:[slot?.active];
      for(const a of rows){
        if(!a || a.phase==='PENDING_LIMIT')continue;
        const key=eventTradeKey(a);if(!key)continue;
        active.set(key,{symbol:a.symbol,side:Number(a.side),tick:a.tick,opened:Number(a.opened_ts),entry:posNum(a.entry),stop:posNum(a.stop),stopTs:posNum(a.stop_effective_ts),alertTs:posNum(a.action_alert?.ts),alertCode:a.action_alert?.code,alertTitle:a.action_alert?.title_ua});
      }
    }
    // Compact state publishes the authoritative primary portfolio history.
    const history=Array.isArray(data.closed_history)?data.closed_history:slots.flatMap(x=>[...(x?.history||[]),x?.last_closed]);
    for(const h of history){
      const trade=eventTradeKey(h), when=posNum(h?.closed_ts);if(!trade||!when)continue;
      const key=JSON.stringify([trade,when]);
      closed.set(key,{trade,symbol:h.symbol,side:Number(h.side),opened:Number(h.opened_ts),when,usd:finiteNumber(h.net_usd),entry:posNum(h.entry),exit:posNum(h.exit),reason:h.reason_ua,manual:h.close_origin==='MANUAL'||h.reason==='MANUAL_CLOSE',manualActor:h.manual_actor||''});
    }
    return {ts,active,closed};
  }
  function collectTradeEvents(previous,current){
    if(!previous||!current||current.ts<=previous.ts)return [];
    const result=[];
    const label=a=>String(a.symbol).replace(/_USDT$/,'');
    const side=a=>a.side===1?'LONG':a.side===-1?'SHORT':'';
    const entry=(a,when)=>({symbol:a.symbol,kind:'entry',when,title:'Відкрито угоду',detail:side(a)+(a.entry?' · '+fmtPrice(a.entry,a.tick):''),short:label(a)+' · Вхід'});
    for(const [key,a] of current.active){
      const old=previous.active.get(key);
      if(!old){
        // Actual newly observed filled position (may be discovered after a delayed scan).
        // A history record already closed for this identity is not a fresh open.
        if(!Array.from(previous.closed.values()).some(h=>h.trade===key))result.push(entry(a,a.opened));
        continue;
      }
      if(old.stop!==null && a.stop!==null && old.stop!==a.stop){
        const price=fmtPrice(old.stop,a.tick)+' → '+fmtPrice(a.stop,a.tick);
        result.push({symbol:a.symbol,kind:'action',when:a.stopTs||current.ts,title:'Стоп перенесено',detail:price,short:label(a)+' · SL '+fmtPrice(a.stop,a.tick)});
      } else if(a.alertTs && a.alertTs>Number(old.alertTs||0) && a.alertTs>previous.ts && a.alertTitle && !['V171_PROFIT_LOCK_RUNNER','V1713_ADAPTIVE_RETENTION','V1715_POSITION_INTELLIGENCE'].includes(a.alertCode)){
        // Preserve other genuine action alerts; a repeated Runner banner is not a stop move.
        result.push({symbol:a.symbol,kind:'action',when:a.alertTs,title:a.alertTitle,detail:'',short:label(a)+' · Дія'});
      }
    }
    for(const [key,h] of current.closed){
      if(previous.closed.has(key))continue;
      // A late-recorded close of a previously observed position is still real.
      // Old history newly included in a larger export is not an event.
      if(h.when<=previous.ts&&!previous.active.has(h.trade))continue;
      if(h.opened>previous.ts&&!previous.active.has(h.trade)&&!current.active.has(h.trade))result.push(entry(h,h.opened));
      const kind=h.usd===null||h.usd===0?'neutral':h.usd>0?'win':'loss';
      const pnl=h.usd===null?'P&L —':fmtSigned(h.usd)+' USDT';
      result.push({symbol:h.symbol,kind,when:h.when,title:h.manual?'Закрито вручну людиною':'Угоду закрито',detail:pnl+(h.manual&&h.manualActor?' · '+h.manualActor:''),short:label(h)+' · '+pnl});
    }
    return result.sort((a,b)=>a.when-b.when);
  }

  function ensureAudio() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    try {
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
      return audioCtx;
    } catch (_) { return null; }
  }

  function playNotes(notes) {
    if (!soundEnabled) return;
    const ctx = ensureAudio();
    if (!ctx) return;
    // Schedule entire signals serially on the existing shared audio clock.
    const now = Math.max(ctx.currentTime+0.025,audioNextAt);
    if(now-ctx.currentTime>20)return; // avoid a historical notification storm
    audioNextAt=now+Math.max(...notes.map(n=>n[1]+n[2]))+0.15;
    notes.forEach(([freq, delay, dur]) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(freq, now + delay);
      gain.gain.setValueAtTime(0.001, now + delay);
      gain.gain.exponentialRampToValueAtTime(0.18, now + delay + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, now + delay + dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      audioNodes.add(osc);
      osc.onended=()=>{audioNodes.delete(osc);try{osc.disconnect();gain.disconnect();}catch(_){}};
      osc.start(now + delay);
      osc.stop(now + delay + dur + 0.02);
    });
  }

  function playSound(kind) {
    if (kind === 'entry') {
      playNotes([[523.25, 0.0, 0.16], [659.25, 0.14, 0.16], [783.99, 0.28, 0.28]]);
    } else if (kind === 'win') {
      playNotes([[783.99, 0.0, 0.16], [1046.5, 0.16, 0.34]]);
    } else if (kind === 'loss') {
      playNotes([[329.63, 0.0, 0.18], [261.63, 0.18, 0.30]]);
    } else if (kind === 'neutral') {
      playNotes([[523.25,0,0.20]]);
    } else if (kind === 'action') {
      playNotes([[659.25, 0.0, 0.14], [880.0, 0.14, 0.16], [987.77, 0.30, 0.24]]);
    }
  }

  function paintEventPulse(el,notice,now){
    if(!el)return;
    const id=notice?String(notice.id)+':'+String(notice.started):'';
    if((el.dataset.eventNotice||'')===id)return;
    el.classList.remove(...EVENT_CLASSES);
    delete el.dataset.eventNotice;
    el.style.removeProperty('--event-delay');
    if(notice){
      el.dataset.eventNotice=id;
      // A rerender or selection change must not restart the 12-second window.
      el.style.setProperty('--event-delay',`${-Math.max(0,now-notice.started)}ms`);
      el.classList.add('ms-event-pulse-'+notice.kind);
    }
  }
  function paintTradePulses(now=Date.now()){
    const bySymbol=new Map();
    for(const n of tradeNotices)if(n.pulseUntil>now)bySymbol.set(n.symbol,n);
    document.querySelectorAll('#ms-rows .ms-row').forEach(row=>paintEventPulse(row,bySymbol.get(row.dataset.symbol),now));
    document.querySelectorAll('#ms-position-tabs [data-asset]').forEach(tab=>paintEventPulse(tab,bySymbol.get(tab.dataset.asset),now));
    const card=$('ms-highlight'), n=bySymbol.get(selectedSymbol);
    paintEventPulse(card,n,now);
    paintEventPulse(card?.querySelector('.ms-runner-protected > div'),n?.kind==='action'?n:null,now);
  }
  const noticeTime=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
  function loadNoticeReads(){
    try{
      const saved=JSON.parse(localStorage.getItem(NOTICE_READ_KEY)||'[]');
      if(Array.isArray(saved))readNoticeIds=new Set(saved.filter(x=>typeof x==='string').slice(-NOTICE_LIMIT*2));
    }catch(_){/* Private mode or blocked storage: current session still works. */}
  }
  function saveNoticeReads(){
    // Keep recent read IDs only; neither browser storage nor DOM grows forever.
    readNoticeIds=new Set(Array.from(readNoticeIds).slice(-NOTICE_LIMIT*2));
    try{localStorage.setItem(NOTICE_READ_KEY,JSON.stringify(Array.from(readNoticeIds)));}catch(_){}
  }
  function markNoticeRead(id){
    const n=tradeNotices.find(x=>x.id===id);
    if(!n||!n.unread)return;
    n.unread=false;readNoticeIds.add(id);saveNoticeReads();refreshTradeEvents();
  }
  function markAllNoticesRead(){
    for(const n of tradeNotices){n.unread=false;readNoticeIds.add(n.id);}
    saveNoticeReads();refreshTradeEvents();
  }
  function openNotice(id){
    const n=tradeNotices.find(x=>x.id===id);if(!n)return;
    if(latestData?.instruments?.some(x=>x.symbol===n.symbol))selectAsset(n.symbol);
    else openHistoryModal(n.symbol==='XPT_USDT'?'METAL':'ALL');
    markNoticeRead(id);
  }
  function refreshTradeEvents(){
    const now=Date.now();
    const visible=tradeNotices.slice(-NOTICE_LIMIT);
    const region=$('ms-trade-events');
    const signature=visible.map(n=>n.id).join(',');
    if(region&&signature!==noticeSignature){
      const scroll=region.scrollTop||0;
      const focused=document.activeElement?.dataset?.noticeId;
      const fragment=document.createDocumentFragment();
      for(const n of [...visible].reverse()){
        const el=document.createElement('button');el.type='button';el.className='ms-trade-event ms-trade-event-'+n.kind;
        el.dataset.noticeId=n.id;el.dataset.symbol=n.symbol;el.dataset.unread=String(n.unread);
        const line=document.createElement('div');line.className='atlas-notice-line';
        const text=document.createElement('strong');text.textContent=n.symbol.replace(/_USDT$/,'')+' · '+n.title;
        const time=document.createElement('time');time.textContent=noticeTime.format(n.when);time.dateTime=new Date(n.when).toISOString();
        line.append(text,time);
        const detail=document.createElement('span');detail.className='atlas-notice-detail';detail.textContent=n.detail||'Переглянути актив';
        el.append(line,detail);el.title=(n.unread?'Непрочитане · ':'')+'Перейти до активу';
        el.addEventListener('click',()=>openNotice(n.id));fragment.appendChild(el);
      }
      region.replaceChildren(fragment);region.scrollTop=scroll;
      if(focused)Array.from(region.children).find(x=>x.dataset.noticeId===focused)?.focus({preventScroll:true});
      noticeSignature=signature;
    }
    if(region){
      region.hidden=visible.length===0;
      // Read/unread changes are attribute updates, not a list rebuild.
      const unreadById=new Map(visible.map(n=>[n.id,n.unread]));
      for(const el of region.children){
        const unread=String(unreadById.get(el.dataset.noticeId));
        if(el.dataset.unread!==unread){
          el.dataset.unread=unread;
          el.title=(unread==='true'?'Непрочитане · ':'')+'Перейти до активу';
        }
      }
    }
    const empty=$('ms-notice-empty');if(empty)empty.hidden=visible.length>0;
    paintTradePulses(now);
    const unread=visible.filter(n=>n.unread), latest=unread[unread.length-1];
    const count=$('ms-notice-count');if(count){const val=String(unread.length);if(count.textContent!==val)count.textContent=val;count.hidden=!unread.length;}
    const readAll=$('ms-notice-read-all');if(readAll)readAll.disabled=!unread.length;
    const tabKind=latest?.kind||'';
    if(tabKind!==faviconKind){
      faviconKind=tabKind;
      const icon=document.querySelector('link[rel="icon"]');
      if(icon?.setAttribute&&baseFavicon){
        const hue=({entry:'#22c55e',win:'#22c55e',action:'#ff9f0a',loss:'#ef4444',neutral:'#94a3b8'})[tabKind];
        icon.setAttribute('href',hue?'data:image/svg+xml,'+encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="16" fill="${hue}"/><path d="M32 12L49 49H41L36 38H28L23 49H15Z" fill="white"/><circle cx="51" cy="13" r="7" fill="#fff"/></svg>`):baseFavicon);
      }
    }
    const tabMark=({entry:'🟢',win:'🟢',action:'🟠',loss:'🔴',neutral:'⚪'})[tabKind]||'';
    document.title=latest?`${tabMark} (${unread.length}) ${latest.symbol.replace(/_USDT$/,'')} | Atlas`:baseDocumentTitle;
    if(noticeTimer!==null)clearTimeout(noticeTimer);
    const deadlines=tradeNotices.map(n=>n.pulseUntil).filter(t=>t>now);
    noticeTimer=deadlines.length?setTimeout(refreshTradeEvents,Math.max(1,Math.min(...deadlines)-now)):null;
  }
  function wireNotificationCenter(){
    loadNoticeReads();
    $('ms-notice-read-all')?.addEventListener('click',markAllNoticesRead);
    window.addEventListener?.('storage',e=>{
      if(e.key!==NOTICE_READ_KEY)return;
      loadNoticeReads();for(const n of tradeNotices)n.unread=!readNoticeIds.has(n.id);
      refreshTradeEvents();
    });
  }
  function syncNotificationJournal(data){
    const j=data?.notification_center;
    if(j?.schema!==1||!Array.isArray(j.events))return false;
    const valid=j.events.slice(-NOTICE_LIMIT).filter(e=>e&&typeof e.id==='string'&&typeof e.symbol==='string'&&typeof e.title==='string'&&typeof e.detail==='string'&&Number.isFinite(e.when)&&e.when>=assistantHistoryStart&&e.when<8640000000000000&&['entry','action','win','loss','neutral'].includes(e.kind));
    const unique=[...new Map(valid.map(e=>[e.id,e])).values()];
    const signature=unique.map(e=>e.id).join(',');
    if(hasServerJournal&&signature===lastJournalSignature)return true;
    const wasLive=hasServerJournal;
    const previous=new Map(tradeNotices.map(n=>[n.id,n]));
    const now=Date.now(),fresh=[];
    tradeNotices=unique.map(e=>{
      const old=previous.get(e.id);
      // First page load shows the retained history without replaying old sounds.
      const newlyArrived=wasLive&&!old;
      if(newlyArrived&&!readNoticeIds.has(e.id))fresh.push(e);
      return {...e,unread:!readNoticeIds.has(e.id),started:old?.started??now,pulseUntil:old?.pulseUntil??(newlyArrived?now+EVENT_DURATION_MS:0)};
    });
    hasServerJournal=true;lastJournalSignature=signature;
    for(const e of fresh){try{playSound(e.kind);}catch(_){}}
    refreshTradeEvents();return true;
  }
  function checkSlotAlerts(data) {
    // The authoritative journal also survives page reloads and closed tabs.
    if(syncNotificationJournal(data)||hasServerJournal)return;
    // Compatibility with an old snapshot during the first deployment cycle.
    const snapshot=eventSnapshot(data);
    if(!snapshot||previousEventSnapshot&&snapshot.ts<=previousEventSnapshot.ts)return;
    const events=collectTradeEvents(previousEventSnapshot,snapshot).filter(e=>Number(e.when)>=assistantHistoryStart);
    if(previousEventSnapshot){
      const closedTrades=new Set(Array.from(snapshot.closed.values(),h=>h.trade));
      for(const [key,a] of previousEventSnapshot.active){
        if(!snapshot.active.has(key)&&!closedTrades.has(key)&&snapshot.active.size<64)snapshot.active.set(key,a);
      }
    }
    previousEventSnapshot=snapshot;
    if(!events.length)return;
    const now=Date.now();
    for(const e of events){
      const id='local:'+JSON.stringify([e.symbol,e.kind,e.when,e.title,e.detail]);
      if(tradeNotices.some(n=>n.id===id))continue;
      tradeNotices.push({...e,id,started:now,pulseUntil:now+EVENT_DURATION_MS,unread:!readNoticeIds.has(id)});
      try{playSound(e.kind);}catch(_){}
    }
    tradeNotices=tradeNotices.slice(-NOTICE_LIMIT);
    refreshTradeEvents();
  }

  // === Interactive Trade History Modal ===
  let historyModalOpen = false;
  let quarantineModalOpen = false;
  let historySlotFilter = 'ALL';
  let historyOriginFilter = 'ALL';
  let historyPeriodFilter = 'TODAY';

  const REASON_UA_MAP = {
    MANUAL_CLOSE: 'Закрито вручну людиною',
    TAKE_PROFIT: 'Тейк-профіт (TP)',
    TP1_RUNNER_TP: 'TP1 (50%) + Runner TP',
    TP1_BE_STOP: 'TP1 (50%) + Б/У залишку',
    BE_STOP: 'Беззбиток / Структурний трейлінг',
    STOP: 'Стоп-лосс',
    STALE_EXIT: 'Дострокове закриття (Тайм-стоп)',
    TIME_EXIT: 'Закриття за часом (18 год)',
  };

  let fallbackMemoryHistory = [];
  let memoryFallbackLoaded = false;

  async function loadMemoryHistoryFallback() {
    if (memoryFallbackLoaded) return;
    memoryFallbackLoaded = true;
    const memUrls = ['./multi_scanner_memory.json'];
    if (/^https:\/\/raw\.githubusercontent\.com\//.test(RAW_STATE_URL)) {
      memUrls.push(RAW_STATE_URL.replace(/multi_scanner_state\.json$/, 'multi_scanner_memory.json'));
    }
    for (const u of memUrls) {
      try {
        const resp = await fetch(`${u}${u.includes('?') ? '&' : '?'}t=${Math.floor(Date.now() / 15000)}`, { cache: 'no-store', credentials: 'omit' });
        if (!resp.ok) continue;
        const mem = await resp.json();
        const oilH = (mem.oil_history || []).map((h) => ({ ...h, slot: h.slot || 'OIL' }));
        const cmH = (mem.cm_history || []).map((h) => ({ ...h, slot: h.slot || 'CRYPTO_METAL' }));
        const metalH=(mem.metal_history||[]).map(h=>({...h,slot:"METAL"}));
        const merged = [...oilH, ...cmH,...metalH].sort((a, b) => Number(b.closed_ts || 0) - Number(a.closed_ts || 0));
        if (merged.length) {
          fallbackMemoryHistory = merged;
          renderHistorySummary();
          renderQuarantineSummary();
          if (historyModalOpen) renderHistoryModal();
          if (quarantineModalOpen) renderQuarantineModal();
          return;
        }
      } catch (_) {}
    }
  }

  function getClosedHistoryRows(loadFallback = true) {
    // Empty primary history is authoritative; never fall back to legacy.
    if (latestData?.main_profile === 'V168_PROFIT_5_7') return latestData.closed_history || [];
    if (latestData && Array.isArray(latestData.closed_history) && latestData.closed_history.length) {
      return latestData.closed_history;
    }
    const oilH = (latestData?.oil_slot?.history || []).map((h) => ({ ...h, slot: h.slot || 'OIL' }));
    const cmH = (latestData?.cm_slot?.history || []).map((h) => ({ ...h, slot: h.slot || 'CRYPTO_METAL' }));
    const metalH=(latestData?.metal_slot?.history||[]).map(h=>({...h,slot:"METAL"}));
    const combined = [...oilH, ...cmH,...metalH].sort((a, b) => Number(b.closed_ts || 0) - Number(a.closed_ts || 0));
    if (combined.length) return combined;
    if (loadFallback && !memoryFallbackLoaded) loadMemoryHistoryFallback();
    return fallbackMemoryHistory;
  }

  // Calendar-day ordinals, not rolling 24h/48h intervals: Kyiv DST and year boundaries are safe.
  const historyDayFormatter = new Intl.DateTimeFormat('en-CA', {
    timeZone:'Europe/Kyiv', year:'numeric', month:'2-digit', day:'2-digit'
  });
  const historyDayMs = 86400000;
  const historyPeriods = {TODAY:'Сьогодні', TWO_DAYS:'За 2 дні', WEEK:'Поточний тиждень', ALL:'Архів · уся історія'};
  // Display-only observation period. Never reset PAPER money, positions or learning.
  const assistantHistoryStart = Date.parse('2026-12-20T06:28:40.411+02:00');
  const assistantHistoryLabel = '20.12.2026 06:28:40';
  function historyDay(ts) {
    const value=Number(ts);
    if (!Number.isFinite(value) || value<=0 || value>=8640000000000000) return null;
    const parts=historyDayFormatter.formatToParts(new Date(value));
    const get=k=>Number(parts.find(p=>p.type===k)?.value);
    return Date.UTC(get('year'),get('month')-1,get('day'))/historyDayMs;
  }
  function historyBounds(period, now=Date.now()) {
    const end=historyDay(now);
    if (period==='ALL') return {start:-Infinity,end:Infinity};
    if (end===null) return {start:Infinity,end:-Infinity};
    const weekday=new Date(end*historyDayMs).getUTCDay();
    const start=period==='WEEK'?end-(weekday+6)%7:period==='TWO_DAYS'?end-1:end;
    return {start,end};
  }
  function historyRowDay(row) {
    const day=historyDay(row.closed_ts);
    if (day!==null) return day;
    // Legacy rows without a timestamp are only dated when the year is explicit.
    const match=/^(\d{2})\.(\d{2})\.(\d{4})(?:\s|$)/.exec(String(row.closed_kyiv||''));
    if (!match) return null;
    const [,d,m,y]=match.map(Number), stamp=Date.UTC(y,m-1,d), check=new Date(stamp);
    return check.getUTCFullYear()===y&&check.getUTCMonth()===m-1&&check.getUTCDate()===d?stamp/historyDayMs:null;
  }
  function filterHistoryPeriod(rows, period, now=Date.now()) {
    if (period==='ALL') return rows;
    const {start,end}=historyBounds(period,now);
    return rows.filter(r=>{const day=historyRowDay(r);return day!==null&&day>=start&&day<=end;});
  }
  function filterVisibleHistory(rows, period, now=Date.now()) {
    const dated = filterHistoryPeriod(rows,period,now);
    if (period==='ALL' || now<assistantHistoryStart) return dated;
    // Keep closures of pre-period positions in the explicit archive, not new-cohort PnL.
    return dated.filter(r=>{
      const opened=Number(r.opened_ts), closed=Number(r.closed_ts);
      return Number.isFinite(opened)&&Number.isFinite(closed)&&opened>=assistantHistoryStart&&closed>=opened&&closed<=now;
    });
  }
  function historyDateLabel(day) {
    const date=new Date(day*historyDayMs);
    return `${String(date.getUTCDate()).padStart(2,'0')}.${String(date.getUTCMonth()+1).padStart(2,'0')}.${date.getUTCFullYear()}`;
  }
  function historyRangeLabel(period,now=Date.now()) {
    if (period==='ALL') return 'Усі доступні записи';
    const {start,end}=historyBounds(period,now);
    if (!Number.isFinite(start)||!Number.isFinite(end)) return '—';
    const assistantDay=historyDay(assistantHistoryStart);
    if(now>=assistantHistoryStart&&start<=assistantDay&&assistantDay<=end) return `з ${assistantHistoryLabel}${end===assistantDay?'':' – '+historyDateLabel(end)}`;
    return start===end?historyDateLabel(end):`${historyDateLabel(start)} – ${historyDateLabel(end)}`;
  }
  function historyTotals(rows) {
    const out={trades:0,wins:0,losses:0,net_r:0,net_usd:0};
    for(const r of rows){
      const usd=Number(r.net_usd)||0, netR=Number(r.net_r)||0;
      out.trades++; if(usd>0)out.wins++;else if(usd<0)out.losses++;
      out.net_usd+=usd;out.net_r+=netR;
    }
    return out;
  }
  function renderHistorySummary(now=Date.now()) {
    if(!latestData)return;
    // No memory download on the regular render path. Main history is authoritative.
    const rows=getClosedHistoryRows(false);
    const main=latestData.main_profile==='V168_PROFIT_5_7';
    const incomplete=main&&(Number(latestData.main_summary?.trades)>rows.length||rows.length>=120);
    for(const [period,id] of [['TODAY','ms-day-total'],['TWO_DAYS','ms-day-two'],['WEEK','ms-day-week']]){
      const el=$(id), sub=$(id+'-sub'); if(!el&&!sub)continue;
      const periodRows=filterVisibleHistory(rows,period,now);
      let a=historyTotals(periodRows);
      const manualCount=periodRows.filter(r=>r.close_origin==='MANUAL'||r.reason==='MANUAL_CLOSE').length;
      // Preserve the historical daily aggregate for old legacy snapshots only.
      if(!main&&period==='TODAY'&&now<assistantHistoryStart){
        const daily=['oil_slot','cm_slot','metal_slot'].map(k=>latestData[k]?.daily_all||latestData[k]?.daily).filter(Boolean);
        const today=historyBounds('TODAY',now).end;
        if(daily.length&&daily.every(d=>!d.day||d.day===new Date(today*historyDayMs).toISOString().slice(0,10))){
          a={trades:0,wins:0,losses:0,net_r:0,net_usd:0};
          for(const d of daily)for(const k of Object.keys(a))a[k]+=Number(d[k])||0;
        }
      }
      if(el){el.textContent=`${a.trades} уг. · ${fmtSigned(a.net_usd)} USDT`;el.className=a.net_usd>0?'ms-up':a.net_usd<0?'ms-dn':'';}
      if(sub)sub.textContent=`${historyRangeLabel(period,now)} · ${a.wins} + / ${a.losses} − · ${fmtSigned(a.net_r)} R${manualCount?` · вручну людиною: ${manualCount}`:''}${incomplete?' · доступні записи':''}`;
    }
  }

  function renderHistoryModal(now=Date.now()) {
    const tbody = $('ms-history-rows');
    const kpis = $('ms-history-kpis');
    if (!tbody || !kpis) return;
    let rows = getClosedHistoryRows();
    const sub=$('ms-history-subtitle');
    if(sub){
      const main=latestData?.main_profile==='V168_PROFIT_5_7';
      const incomplete=main&&(Number(latestData.main_summary?.trades)>rows.length||rows.length>=120);
      sub.textContent=`${historyPeriods[historyPeriodFilter]||historyPeriods.TODAY} · ${historyRangeLabel(historyPeriodFilter,now)} · Київ${main?' · поточна PAPER-сесія':''}${historyPeriodFilter!=='ALL'&&now>=assistantHistoryStart?' · лише нові входи після початку відліку':''}${incomplete?' · показано доступні записи':''}`;
    }
    const assets=$('ms-asset-stats');
    if(assets){
      const archiveView=historyPeriodFilter==='ALL'||now<assistantHistoryStart;
      if(assets.parentElement)assets.parentElement.hidden=!archiveView;
      const stats=archiveView?(latestData?.main_summary?.asset_stats||{}):{};
      assets.innerHTML=Object.entries(stats).map(([sym,a])=>`<div class="ms-hkpi"><small>${escapeHtml(sym.replace('_USDT',''))}${a.active?'':' · Архів'}</small><strong class="${a.net_usd>0?'ms-up':a.net_usd<0?'ms-dn':''}">${fmtSigned(Number(a.net_usd)||0)} USDT</strong><small>${a.trades} уг. · WR ${a.wr_pct==null?'—':Number(a.wr_pct).toFixed(1)+'%'} · PF ${a.pf==null?'—':Number(a.pf).toFixed(2)}</small></div>`).join('');
      if(Object.values(stats).some(a=>!a.complete))assets.insertAdjacentHTML('beforeend','<small>Частина старих архівних результатів не розподілена за активами.</small>');
    }
    if (historySlotFilter !== 'ALL') {
      rows = rows.filter((r) => (r.symbol==='UKOIL_USDT'?'OIL':r.symbol==='XPT_USDT'?'METAL':'CRYPTO') === historySlotFilter);
    }
    rows = filterVisibleHistory(rows,historyPeriodFilter,now);

    const origin=r=>(r.close_origin==='MANUAL'||r.reason==='MANUAL_CLOSE')?'MANUAL':'BOT';
    const originStats=$('ms-origin-stats');
    if(originStats){
      const all=historySlotFilter==='ALL'&&historyPeriodFilter==='ALL'&&latestData?.close_origin_stats;
      originStats.innerHTML=['MANUAL','BOT'].map(k=>{
        const rr=rows.filter(r=>origin(r)===k), a=all?.[k]||{trades:rr.length,wins:rr.filter(r=>Number(r.net_usd)>0).length,net_usd:rr.reduce((v,r)=>v+Number(r.net_usd||0),0)};
        return `<div class="ms-hkpi"><small>${k==='MANUAL'?'ЗАКРИТО ВРУЧНУ ЛЮДИНОЮ':'ЗАКРИТО БОТОМ'}${all?' · увесь облік':''}</small><strong>${Number(a.trades)||0} уг. · ${fmtSigned(Number(a.net_usd)||0)} USDT</strong></div>`;
      }).join('');
    }
    if(historyOriginFilter!=='ALL')rows=rows.filter(r=>origin(r)===historyOriginFilter);
    const total = rows.length;
    const wins = rows.filter((r) => Number(r.net_usd || 0) > 0).length;
    const losses = rows.filter((r) => Number(r.net_usd || 0) < 0).length;
    const wr = total > 0 ? Math.round((wins / total) * 100)+'%' : '—';
    const sumR = rows.reduce((acc, r) => acc + Number(r.net_r || 0), 0);
    const sumU = rows.reduce((acc, r) => acc + Number(r.net_usd || 0), 0);
    const uCls = sumU > 0 ? 'ms-up' : sumU < 0 ? 'ms-dn' : '';

    kpis.innerHTML = `
      <div class="ms-hkpi"><small>ЗАКРИТО УГОД</small><strong>${total} (${wins}W / ${losses}L)</strong></div>
      <div class="ms-hkpi"><small>ВІНРЕЙТ (ПО USDT)</small><strong>${wr}</strong></div>
      <div class="ms-hkpi"><small>ЧИСТИЙ R</small><strong>${fmtSigned(sumR)} R</strong></div>
      <div class="ms-hkpi"><small>РЕАЛЬНИЙ ПІДСУМОК (USDT)</small><strong class="${uCls}">${fmtSigned(sumU)} USDT</strong></div>
    `;

    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="ms-empty">Немає закритих угод за вибраний період.</td></tr>';
      return;
    }

    tbody.innerHTML = rows.map((r) => {
      const tick = r.symbol && (r.symbol.includes('OIL') || r.symbol.includes('XPT')) ? 0.01 : 0.001;
      const usd = Number(r.net_usd || 0);
      const nr = Number(r.net_r || 0);
      const resCls = usd > 0 ? 'ms-up' : usd < 0 ? 'ms-dn' : '';
      const reasonCode = String(r.reason || '');
      const reasonTxt = r.reason_ua || REASON_UA_MAP[reasonCode] || reasonCode || '—';
      const isManualOrigin = origin(r) === 'MANUAL';
      const pillCls = (reasonCode === 'TAKE_PROFIT' || reasonCode === 'TP1_RUNNER_TP' || usd > 0)
        ? 'ms-reason-win'
        : (reasonCode === 'STALE_EXIT' || reasonCode === 'BE_STOP' || reasonCode === 'TP1_BE_STOP' || reasonCode === 'TIME_EXIT' || (isManualOrigin && usd === 0))
          ? 'ms-reason-warn'
          : 'ms-reason-loss';
      const sideCls = Number(r.side || 1) === 1 ? 'ms-up' : 'ms-dn';
      const setupTxt = r.setup_ua || r.setup || '—';
      const ev=r.v1714_exit_evidence;
      const stopAudit=r.stop_effective_ts&&r.final_stop!=null?`<small>SL ${fmtPrice(r.final_stop,tick)} · з ${escapeHtml(kyivChartTime(Number(r.stop_effective_ts),true))}</small>`:'';
      const touchAudit=ev?.source==='M1_OHLC'||ev?.source==='M1_CLOSE'?`<small>M1 ${escapeHtml(kyivChartTime(Number(ev.bar_start_ts),true))} · ${ev.source==='M1_CLOSE'?'закриття '+fmtPrice(ev.close,tick):'мін. '+fmtPrice(ev.low,tick)+' / макс. '+fmtPrice(ev.high,tick)}</small>`:ev?.quote_ts?`<small>Котирування ${fmtPrice(ev.quote,tick)} · ${escapeHtml(kyivChartTime(Number(ev.quote_ts),true))}</small>`:'';
      const processedAudit=ev?.processed_at_ts?`<small>Оброблено ${escapeHtml(kyivChartTime(Number(ev.processed_at_ts),true))}</small>`:'';
      return `
        <tr>
          <td><strong>${r.closed_kyiv || '—'}</strong>${r.opened_kyiv ? `<small>відкр. ${r.opened_kyiv}</small>` : ''}</td>
          <td><strong>${r.label || r.symbol}</strong> · <span class="${sideCls}">${r.side_ua || (r.side === 1 ? 'LONG ↑' : 'SHORT ↓')}</span><small>${setupTxt}${r.tp1_hit ? ` · ⚡ TP1 ${Math.round(100*Number(r.partial_pct ?? .5))}%` : ''}</small></td>
          <td class="ms-num">${fmtPrice(r.entry, tick)} → ${fmtPrice(r.exit, tick)}</td>
          <td class="ms-num ${resCls}"><strong>${fmtSigned(usd)} USDT</strong><small>${fmtSigned(nr)} R</small></td>
          <td><span class="ms-reason-pill ${pillCls}">${escapeHtml(reasonTxt)}</span><small class="ms-close-origin">${isManualOrigin ? 'Закрито вручну людиною' + (r.manual_actor ? ' (' + escapeHtml(r.manual_actor) + ')' : '') : 'Закрито ботом'}</small>${stopAudit}${touchAudit}${processedAudit}</td>
        </tr>
      `;
    }).join('');
  }

  function openHistoryModal(slotFilter = 'ALL', periodFilter = 'TODAY') {
    const modal = $('ms-history-modal');
    if (!modal) return;
    historySlotFilter = slotFilter || 'ALL';
    historyPeriodFilter = Object.hasOwn(historyPeriods,periodFilter)?periodFilter:'TODAY';
    historyOriginFilter = 'ALL';
    historyModalOpen = true;
    modal.hidden = false;
    modal.setAttribute('aria-hidden', 'false');
    document.querySelectorAll('[data-hslot]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-hslot') === historySlotFilter ? 'true' : 'false');
    });
    document.querySelectorAll('[data-hperiod]').forEach(b=>b.setAttribute('aria-pressed',String(b.getAttribute('data-hperiod')===historyPeriodFilter)));
    document.querySelectorAll('[data-horigin]').forEach(b=>b.setAttribute('aria-pressed',String(b.getAttribute('data-horigin')===historyOriginFilter)));
    if (latestData?.main_profile !== 'V168_PROFIT_5_7' && !getClosedHistoryRows(false).length && !memoryFallbackLoaded) loadMemoryHistoryFallback();
    renderHistoryModal();
  }

  function closeHistoryModal() {
    const modal = $('ms-history-modal');
    if (!modal) return;
    historyModalOpen = false;
    modal.hidden = true;
    modal.setAttribute('aria-hidden', 'true');
  }

  function wireHistoryModal() {
    const modal = $('ms-history-modal');
    if (!modal) return;
    document.querySelectorAll('.ms-daily-clickable').forEach((el) => {
      const open = () => openHistoryModal(el.getAttribute('data-slot-filter') || 'ALL', el.getAttribute('data-history-period') || 'TODAY');
      el.addEventListener('click', open);
      el.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
    });
    const closeBtn = $('ms-history-close');
    if (closeBtn) closeBtn.addEventListener('click', closeHistoryModal);
    modal.addEventListener('click', (e) => { if (e.target === modal) closeHistoryModal(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && historyModalOpen) closeHistoryModal(); });
    document.querySelectorAll('[data-hslot]').forEach((btn) => {
      btn.addEventListener('click', () => {
        historySlotFilter = btn.getAttribute('data-hslot') || 'ALL';
        document.querySelectorAll('[data-hslot]').forEach((b) => b.setAttribute('aria-pressed', b === btn ? 'true' : 'false'));
        renderHistoryModal();
      });
    });
    document.querySelectorAll('[data-horigin]').forEach(btn=>{btn.addEventListener('click',()=>{historyOriginFilter=btn.getAttribute('data-horigin')||'ALL';document.querySelectorAll('[data-horigin]').forEach(b=>b.setAttribute('aria-pressed',b===btn?'true':'false'));renderHistoryModal();});});
    document.querySelectorAll('[data-hperiod]').forEach((btn) => {
      btn.addEventListener('click', () => {
        historyPeriodFilter = btn.getAttribute('data-hperiod') || 'TODAY';
        document.querySelectorAll('[data-hperiod]').forEach((b) => b.setAttribute('aria-pressed', b === btn ? 'true' : 'false'));
        renderHistoryModal();
      });
    });
  }


  const QUARANTINE_SETUP_INFO = {
    SMC_SWEEP_MSS: { group: 'Smart Money', desc: 'Зняття стопів (ліквідності) за рівнем + злам структури (MSS) і ретест.' },
    LIQUIDITY_SWEEP: { group: 'Smart Money', desc: 'Швидкий прокол рівня ліквідності з поверненням ціни назад у діапазон.' },
    SMC_ORDER_BLOCK: { group: 'Smart Money', desc: 'Вхід від зони останньої протилежної свічки перед сильним імпульсом (ордер-блок).' },
    SMC_FVG: { group: 'Smart Money', desc: 'Відпрацювання цінового імбалансу / розриву (Fair Value Gap).' },
    SMC_ACCUMULATION: { group: 'Smart Money', desc: 'Вихід із вузької зони накопичення позиції.' },
    ST_M15_CONTROL: { group: 'SuperTrend / Рівні', desc: 'Класичний вхід за трендом SuperTrend M15 на відкаті M1.' },
    ST_M1_SHORT_PULLBACK: { group: 'SuperTrend / Рівні', desc: 'Швидкий вхід на короткому M1-відкаті за основним трендом.' },
    ST_M5_STRUCTURE: { group: 'SuperTrend / Рівні', desc: 'Структурний вхід на M5 у бік SuperTrend.' },
    ST_LIMIT_RETEST: { group: 'SuperTrend / Рівні', desc: 'Лімітний підбір на ретесті лінії SuperTrend.' },
    EARLY_TREND_M1: { group: 'SuperTrend / Рівні', desc: 'Ранній вхід на зародженні нового тренду SuperTrend на M1.' },
    RETEST_12: { group: 'SuperTrend / Рівні', desc: 'Ретест пробитого рівня структури.' },
    MEMORY_RETEST: { group: 'SuperTrend / Рівні', desc: 'Повторний ретест важливого рівня з історії сканера.' },
    LOCAL_M5_BOS: { group: 'Локальна структура', desc: 'Локальний злам структури (Break of Structure) на 5-хвилинці.' },
    LOCAL_M5_CONTINUATION: { group: 'Локальна структура', desc: 'Продовження локального руху на M5 після паузи.' },
    LOCAL_M1_IGNITION: { group: 'Локальна структура', desc: 'Різкий локальний імпульс на M1 (без підтвердження по MARKET не заходить).' },
    R24_PULLBACK_CONTINUATION: { group: 'Трендові (R24)', desc: 'Відкат до середньої ціни в напрямку тренду H1.' },
    R24_FRESH_BASE_CONTINUATION: { group: 'Трендові (R24)', desc: 'Вихід із свіжої вузької проторговки (бази) за трендом H1.' },
    R24_MOMENTUM_NO_PULLBACK_CONTINUATION: { group: 'Трендові (R24)', desc: 'Сильний безвідкатний імпульс за трендом.' },
    R24_TREND_IGNITION: { group: 'Трендові (R24)', desc: 'Різкий старт нового руху зі стиснутого діапазону.' }
  };

  function renderQuarantineSummary() {
    const el = $('ms-quarantine-count');
    const sub = $('ms-quarantine-sub');
    if (!el && !sub) return;
    const qm = latestData && latestData.quarantine_monitor;
    if (!qm || typeof qm !== 'object') {
      if (el) { el.textContent = 'Очікуємо дані'; el.className = ''; }
      if (sub) sub.textContent = "З'явиться після наступного скану";
      return;
    }
    const active = Number(qm.active_count || 0);
    const total = Number(qm.total_count || 0);
    const quar = Number(qm.quarantined_count || 0);
    const prob = Number(qm.probation_count || 0);
    if (el) {
      el.textContent = `Активних: ${active}/${total} · Карантин: ${quar}`;
      el.className = quar > 0 ? 'ms-dn' : 'ms-up';
    }
    const events = Array.isArray(qm.events) ? qm.events : [];
    const latest = events[0];
    if (sub) {
      if (latest) {
        const dir = latest.event === 'EXIT_QUARANTINE' ? 'вийшов з карантину' : 'пішов у карантин';
        const qList = Array.isArray(qm.quarantined_routes) && qm.quarantined_routes.length ? ` · Зараз: ${qm.quarantined_routes.join(', ')}` : '';
        sub.textContent = `${latest.kyiv || ''} · ${latest.route || ''} ${dir}${qList}`;
      } else if (prob > 0) {
        sub.textContent = `На випробуванні: ${prob} · у карантині: 0`;
      } else {
        sub.textContent = `Усі ${total} сетапів активні · карантин порожній`;
      }
    }
  }

  function renderQuarantineModal() {
    const kpis = $('ms-quarantine-kpis');
    const evBody = $('ms-quarantine-events');
    const rtBody = $('ms-quarantine-routes');
    if (!kpis || !evBody || !rtBody) return;
    const qm = latestData && latestData.quarantine_monitor;
    if (!qm || typeof qm !== 'object') {
      kpis.innerHTML = '';
      evBody.innerHTML = '<tr><td colspan="4" class="ms-empty">Очікуємо дані після наступного скану.</td></tr>';
      rtBody.innerHTML = '<tr><td colspan="4" class="ms-empty">Очікуємо дані сетапів.</td></tr>';
      return;
    }
    const active = Number(qm.active_count || 0);
    const total = Number(qm.total_count || 0);
    const quar = Number(qm.quarantined_count || 0);
    const prob = Number(qm.probation_count || 0);
    const sub = $('ms-quarantine-subtitle');
    if (sub) {
      sub.textContent = `Активних сетапів: ${active} з ${total} · В карантині: ${quar} · Оновлено: ${qm.updated_kyiv || '—'} (Київ)`;
    }
    kpis.innerHTML = [
      { label: 'Активні сетапи', value: `${active} / ${total}`, cls: active > 0 ? 'ms-up' : '' },
      { label: 'В карантині (Shadow)', value: `${quar}`, cls: quar > 0 ? 'ms-dn' : 'ms-up' },
      { label: 'На випробуванні', value: `${prob}`, cls: '' },
      { label: 'Подій в журналі', value: `${Array.isArray(qm.events) ? qm.events.length : 0}`, cls: '' }
    ].map((k) => `<div class="ms-hkpi"><small>${escapeHtml(k.label)}</small><strong class="${k.cls}">${escapeHtml(k.value)}</strong></div>`).join('');

    const events = Array.isArray(qm.events) ? qm.events : [];
    if (!events.length) {
      evBody.innerHTML = '<tr><td colspan="4" class="ms-empty">Переходів у карантин або виходів із карантину ще не зафіксовано.</td></tr>';
    } else {
      evBody.innerHTML = events.map((ev) => {
        const isExit = ev.event === 'EXIT_QUARANTINE';
        const badgeCls = isExit ? 'is-exit' : 'is-enter';
        const badgeText = ev.event_ua || (isExit ? 'Вийшов з карантину' : 'Пішов у карантин');
        return `<tr>
          <td>${escapeHtml(ev.kyiv || '—')}</td>
          <td><strong>${escapeHtml(ev.route || '—')}</strong></td>
          <td><span class="ms-q-badge ${badgeCls}">${escapeHtml(badgeText)}</span></td>
          <td>${escapeHtml(ev.detail_ua || '—')}</td>
        </tr>`;
      }).join('');
    }

    const routes = Array.isArray(qm.routes) ? qm.routes : [];
    if (!routes.length) {
      rtBody.innerHTML = '<tr><td colspan="4" class="ms-empty">Немає даних про сетапи.</td></tr>';
    } else {
      const order = { SHADOW_QUARANTINE: 0, PROBATION_STRICT: 1, PROBATION_REHABILITATED: 2, ACTIVE: 3 };
      const sorted = routes.slice().sort((a, b) => (order[a.health] ?? 9) - (order[b.health] ?? 9) || String(a.route).localeCompare(String(b.route)));
      rtBody.innerHTML = sorted.map((r) => {
        const cls = r.in_quarantine ? 'is-quarantine' : (r.on_probation ? 'is-probation' : 'is-active');
        const label = r.in_quarantine ? 'В карантині' : (r.health === 'PROBATION_REHABILITATED' ? 'Реабілітований' : (r.on_probation ? 'На випробуванні' : 'Активний'));
        const info = QUARANTINE_SETUP_INFO[r.route] || { group: '', desc: '' };
        const rawReason = String(r.reason_ua || '—');
        const calSplit = rawReason.split('· Калібровка:');
        const detailTxt = calSplit[0].trim() || '—';
        const calibTxt = calSplit[1] ? calSplit[1].trim() : '';
        const calibHtml = calibTxt
          ? `<span class="ms-q-badge is-calib">Відкалібровано</span><small class="ms-q-desc">${escapeHtml(calibTxt)}</small>`
          : `<span class="ms-q-badge is-base">Базовий</span>`;
        return `<tr>
          <td><strong>${escapeHtml(r.route || '—')}</strong>${r.preferred ? ' <small class="muted">★</small>' : ''}${info.group ? `<span class="ms-q-group">${escapeHtml(info.group)}</span>` : ''}${info.desc ? `<small class="ms-q-desc">${escapeHtml(info.desc)}</small>` : ''}</td>
          <td><span class="ms-q-badge ${cls}">${escapeHtml(label)}</span></td>
          <td>${calibHtml}</td>
          <td>${escapeHtml(detailTxt)}</td>
        </tr>`;
      }).join('');
    }
  }

  function openQuarantineModal() {
    const modal = $('ms-quarantine-modal');
    if (!modal) return;
    quarantineModalOpen = true;
    modal.hidden = false;
    modal.setAttribute('aria-hidden', 'false');
    renderQuarantineModal();
  }

  function closeQuarantineModal() {
    const modal = $('ms-quarantine-modal');
    if (!modal) return;
    quarantineModalOpen = false;
    modal.hidden = true;
    modal.setAttribute('aria-hidden', 'true');
  }

  function wireQuarantineModal() {
    const modal = $('ms-quarantine-modal');
    if (!modal) return;
    const btn = $('ms-quarantine-btn');
    if (btn) {
      btn.addEventListener('click', openQuarantineModal);
      btn.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openQuarantineModal(); } });
    }
    const closeBtn = $('ms-quarantine-close');
    if (closeBtn) closeBtn.addEventListener('click', closeQuarantineModal);
    modal.addEventListener('click', (e) => { if (e.target === modal) closeQuarantineModal(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && quarantineModalOpen) closeQuarantineModal(); });
  }

  function wireSoundButton() {
    const btn = $('ms-sound-btn');
    if (!btn) return;
    try {
      soundEnabled = localStorage.getItem('bzu_multi_sound') === '1';
    } catch (_) {}
    const syncBtn = () => {
      btn.setAttribute('aria-pressed', soundEnabled ? 'true' : 'false');
      btn.textContent = soundEnabled ? '🔔 Звук: увімк.' : '🔕 Звук: вимк.';
    };
    syncBtn();
    btn.addEventListener('click', () => {
      soundEnabled = !soundEnabled;
      try { localStorage.setItem('bzu_multi_sound', soundEnabled ? '1' : '0'); } catch (_) {}
      syncBtn();
      if (soundEnabled) {
        ensureAudio();
        playSound('entry');
      } else {
        for(const osc of audioNodes){try{osc.stop();}catch(_){}}
        audioNextAt=0;
      }
    });
  }

  let lastDecisionStale = null;
  function refreshDecisionStatus() {
    if (!latestData) return;
    renderMeta(latestData);
    const stale = isSnapshotStale(latestData);
    if (lastDecisionStale !== stale) { lastDecisionStale = stale; renderTable(latestData, true); }
    else (latestData.instruments||[]).filter(i=>openPositionClass(i)).forEach(patchPositionPnl);
  }

  function renderAll(updateChart = false) {
    if (!latestData) return;
    renderDualSlotsAndDaily();
    renderMeta(latestData);
    lastDecisionStale = isSnapshotStale(latestData);
    renderTable(latestData, updateChart);
  }

  // Prefer the direct committed state, not two multi-hundred-KB downloads.
  // The small event index stays on a 3s cadence. Probe the standby regularly
  // and immediately on a failed/stale primary; only a full snapshot can alert.
  let eventPollLoading=false,lastFullPoll=0,lastEventSuccess=0;
  const EVENT_URL='./multi_scanner_events.json';
  const RAW_EVENT_URL=/^https:\/\/raw\.githubusercontent\.com\//.test(RAW_STATE_URL)?RAW_STATE_URL.replace(/multi_scanner_state\.json(?=\?|$)/,'multi_scanner_events.json'):'';
  const stateSources=[...(RAW_EVENT_URL&&RAW_EVENT_URL!==RAW_STATE_URL?[{url:RAW_STATE_URL,eventUrl:RAW_EVENT_URL,label:'GitHub state'}]:[]),{url:STATE_URL,eventUrl:EVENT_URL,label:'Pages / worker'}];
  let preferredStateLabel=stateSources[0].label;
  const lastIndexProbe=new Map();
  const STANDBY_PROBE_MS=12000;
  const compareSnapshot=(a,b)=>snapshotClock(a)-snapshotClock(b)||Number(a?.updated_ts||0)-Number(b?.updated_ts||0);
  function orderedStateSources(preferred){
    return [...stateSources].sort((a,b)=>Number(b.label===preferred)-Number(a.label===preferred));
  }
  function validEventIndex(d){return d?.schema===1&&d.main_profile==='V168_PROFIT_5_7'&&Number.isSafeInteger(d.revision)&&d.revision>0&&d.revision===snapshotClock(d)&&Array.isArray(d.active)&&Array.isArray(d.closed);}
  async function fetchEventIndex(source){
    lastIndexProbe.set(source.label,Date.now());
    const c=new AbortController(),timer=setTimeout(()=>c.abort(),2500);
    try{
      const url=source.eventUrl;
      const r=await fetch(`${url}${url.includes('?')?'&':'?'}t=${Math.floor(Date.now()/3000)}`,{cache:'no-store',credentials:'omit',signal:c.signal});
      if(!r.ok)return null;
      const d=await r.json();if(!validEventIndex(d))return null;
      lastEventSuccess=Date.now();return d;
    }catch(_){return null;}finally{clearTimeout(timer);}
  }
  async function pollTradeEvents(){
    if(eventPollLoading)return;eventPollLoading=true;
    try{
      const [primary,standby]=orderedStateSources(preferredStateLabel);
      let newest=await fetchEventIndex(primary),source=primary;
      // A fresh primary revision should never wait for the standby timeout.
      if(standby&&(!newest||compareSnapshot(newest,latestData)<=0)&&(!newest||compareSnapshot(newest,latestData)<0||Date.now()-(lastIndexProbe.get(standby.label)||0)>=STANDBY_PROBE_MS)){
        const other=await fetchEventIndex(standby);
        if(other&&(!newest||compareSnapshot(other,newest)>0)){newest=other;source=standby;}
      }
      const changed=newest&&compareSnapshot(newest,latestData)>0;
      const healthy=Date.now()-lastEventSuccess<10000;
      const fallback=Date.now()-lastFullPoll>=(healthy?30000:15000);
      if(changed){
        preferredStateLabel=source.label;
        if(!eventSeen||eventSeen.revision<newest.revision)eventSeen={revision:newest.revision,at:Date.now()};
      }
      // An index is only a hint. Never render a trade from this compact file.
      const late=latestData&&Date.now()-Number(latestData.updated_ts||0)>=Number(latestData.health?.expected_interval_sec||300)*1000;
      if(changed||!latestData||fallback)await loadScannerState(source.label,changed?newest:null,!healthy||Boolean(late));
    }finally{eventPollLoading=false;}
  }

  async function loadScannerState(preferred=preferredStateLabel,target=null,checkStandby=false) {
    if (scanLoading) return;
    scanLoading = true;lastFullPoll=Date.now();
    const endpoints=orderedStateSources(preferred),previous=latestData;
    let success=0;const failures=[];
    async function poll({url,label}) {
      const requestedAt=Date.now();
      const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),6000);
      try {
        const response=await fetch(`${url}${url.includes('?')?'&':'?'}t=${Math.floor(Date.now()/3000)}`,{cache:'no-store',signal:controller.signal,credentials:'omit'});
        if(!response.ok)throw new Error(`HTTP ${response.status}`);
        const data=await response.json();
        if(data.main_profile!=='V168_PROFIT_5_7')throw new Error('Очікуємо перший скан основного профілю 5/7');
        if(!Array.isArray(data.instruments)||!Number.isFinite(snapshotClock(data))||snapshotClock(data)<=0)throw new Error('Invalid snapshot');
        success++;
        // Monotonic state and notification delivery, including failure heartbeats.
        if(!latestData||compareSnapshot(data,latestData)>0){
          const receivedAt=Date.now(),ready=Number(data.dashboard_delivery?.state_ready_ts||0);
          deliveryMetrics={revision:snapshotClock(data),downloadMs:Math.max(0,receivedAt-requestedAt),readyAgeMs:ready>0&&receivedAt>=ready?receivedAt-ready:null,telegramDeltaMs:Number(data.dashboard_delivery?.telegram_api_done_ts)>0?receivedAt-Number(data.dashboard_delivery.telegram_api_done_ts):null,indexToStateMs:eventSeen?.revision===snapshotClock(data)?Math.max(0,receivedAt-eventSeen.at):null};
          latestData=data;snapshotSource=label;scannerFetchError=false;preferredStateLabel=label;
          checkSlotAlerts(latestData);renderAll(true);
        }
        return data;
      }catch(e){failures.push(`${label}: ${e.name==='AbortError'?'timeout':e.message}`);return null;}
      finally{clearTimeout(timer);}
    }
    try {
      const first=await poll(endpoints[0]);
      const stale=first&&(!Number(first.updated_ts)||Date.now()-Number(first.updated_ts)>(Number(first.health?.expected_interval_sec||300)+60)*1000||['FAILED_DATA','FAILED_CYCLE'].includes(first.health?.status));
      if(endpoints[1]&&(!first||stale||(target&&compareSnapshot(first,target)<0)||(previous&&compareSnapshot(first,previous)<0)||(checkStandby&&compareSnapshot(first,previous)<=0)))await poll(endpoints[1]);
      scannerFetchError=success===0;fetchDetails=failures.join('\n');
      if(latestData)refreshDecisionStatus();
      else{const el=$('ms-updated');if(el)el.textContent='⚠ Немає зліпка MEXC — перевірте worker / GitHub Actions';}
    }finally{scanLoading=false;}
  }

  function wireBannerClick() {
    const metalCard=$('ms-slot-metal'); if(metalCard) metalCard.addEventListener('click',()=>{metalCard.classList.remove('ms-slot-blink-entry','ms-slot-blink-win','ms-slot-blink-loss','ms-slot-blink-action');selectedSymbol='XPT_USDT';renderAll(true);$('multi-scanner-section')?.scrollIntoView({behavior:'smooth',block:'start'});});
    const oilCard = $('ms-slot-oil');
    if (oilCard) {
      oilCard.addEventListener('click', () => {
        oilCard.classList.remove('ms-slot-blink-entry', 'ms-slot-blink-win', 'ms-slot-blink-loss', 'ms-slot-blink-action');
        selectedSymbol = 'UKOIL_USDT';
        renderAll(true);
        const sec = $('multi-scanner-section');
        if (sec) sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }
    const cmCard = $('ms-slot-cm');
    if (cmCard) {
      cmCard.addEventListener('click', () => {
        cmCard.classList.remove('ms-slot-blink-entry', 'ms-slot-blink-win', 'ms-slot-blink-loss', 'ms-slot-blink-action');
        const act = latestData && latestData.cm_slot && latestData.cm_slot.active;
        if (act && act.symbol) {
          selectedSymbol = act.symbol;
          renderAll(true);
        }
        const sec = $('multi-scanner-section');
        if (sec) sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }
  }

  // Fullscreen changes the geometry of the existing chart only. autoSize handles resizing.
  function wireChartFullscreen(){
    const panel=$('ms-chart-panel'),btn=$('ms-chart-fullscreen'),label=$('ms-chart-fullscreen-label');
    if(!panel||!btn)return;
    let fallback=false,busy=false;
    const active=()=>document.fullscreenElement===panel||fallback;
    const paint=()=>{
      const on=active(),text=on?'Згорнути графік':'Розгорнути графік на повний екран';
      btn.setAttribute('aria-pressed',String(on));btn.setAttribute('aria-label',text);btn.title=text;
      if(label)label.textContent=on?'Згорнути':'Повний екран';
    };
    const setFallback=on=>{fallback=on;panel.classList.toggle('atlas-chart-expanded',on);document.body.classList.toggle('atlas-chart-scroll-lock',on);paint();};
    btn.addEventListener('click',async()=>{
      if(busy)return;
      if(fallback){setFallback(false);return;}
      busy=true;
      try{
        if(document.fullscreenElement===panel){await document.exitFullscreen();}
        else if(typeof panel.requestFullscreen==='function'&&document.fullscreenEnabled!==false){
          try{await panel.requestFullscreen();if(document.fullscreenElement!==panel)setFallback(true);}catch(_){setFallback(true);}
        }else setFallback(true);
      }catch(_){/* Browser may already have exited fullscreen. */}
      finally{busy=false;paint();}
    });
    document.addEventListener('fullscreenchange',paint);
    document.addEventListener('keydown',e=>{if(e.key==='Escape'&&fallback){e.preventDefault();setFallback(false);btn.focus();}});
    paint();
  }

  function init() {
    const jump = $('ms-research-jump');
    if (jump) jump.addEventListener('click', () => { const details = $('ms-research-details'); if (details) details.open = true; });
    wireBannerClick();
    wireSoundButton();
    wireNotificationCenter();
    wireHistoryModal();
    wireQuarantineModal();
    if (!$('multi-scanner-section')) return;
    ['ms-deposit', 'ms-risk', 'ms-lev'].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener('input', () => renderAll(true));
    });

    wireChartFullscreen();
    const tfButtons = ['1m','5m','15m','4h'].map(tf => [tf,$('ms-tf-'+tf)]);
    tfButtons.forEach(([tf,btn])=>{
      if (!btn) return;
      btn.addEventListener('click',()=>{
        if(selectedTf===tf)return;
        selectedTf=tf;
        tfButtons.forEach(([other,el])=>{if(el) el.setAttribute('aria-pressed',String(tf===other));});
        const item=latestData?.instruments?.find(x=>x.symbol===selectedSymbol);
        if(item)renderChartFor(item);
      });
    });

    loadScannerState();
    connectMexcWebSocket();
    setInterval(pollTradeEvents, 3000);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden){pollTradeEvents();syncKlineSubscription();recoverKlines();}});
    setInterval(()=>{const f=currentFeed();if(f&&((f.interval==='Hour4'&&!f.historyLoaded)||f.gap||!f.lastWs||Date.now()-f.lastWs>30000))recoverKlines(f);refreshChartNote();},15000);
    setInterval(refreshDecisionStatus, 5000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();