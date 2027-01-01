/* MOON · Live WebSocket MEXC Prices + Entry-Levels Chart */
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
  function isSnapshotStale(data) {
    if (!data) return true;
    const ts = Number(data.updated_ts || 0), interval = Number(data.health?.expected_interval_sec || 300);
    return !ts || Date.now() - ts > (interval + 60) * 1000 || scannerFetchError || ['FAILED_DATA','FAILED_CYCLE'].includes(data.health?.status);
  }

  let deliveryMetrics=null,eventSeen=null;
  function displayedSizing(item){
    const a=item.sizing;
    if(!a)return null;
    return {allocation:a.margin_usdt,notional:a.position_usdt.toFixed(2),effLev:a.leverage,
      riskUsd:a.risk_usdt.toFixed(2),profitUsd:a.reward_usdt.toFixed(2),netTarget:true};
  }
  function decisionView(item,stale){
    const d=latestData.zen.rows[item.symbol], open=item.status==='IN_TRADE', side=item.side;
    const [action,reason]=explain(d);
    return {direction:side?direction(side):'НЕ ВХОДИМО',directionSide:side,
      showLevels:open||item.status==='READY', actionable:open,
      label:stale?'Зріз застарів':!side?'НЕ ВХОДИМО':action,
      reason:stale?'Очікуємо свіжий аналіз':reason,
      cls:side>0?'ms-up':side<0?'ms-dn':'ms-flat'};
  }
  function relativeAlphaCell(item){return regimes[latestData.zen.rows[item.symbol].trend.regime]}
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
    if (base===null||act?.owner_mark_quality==='UNKNOWN') return {usd:null,tone:'neutral',source:'unavailable'};
    let usd=base, source='snapshot';
    const mark=posNum(act.current_price), quote=posNum(livePrices[item.symbol]);
    const ts=Number(livePriceTs[item.symbol]||0);
    const ownerMark=['BBO','ENTRY_BBO'].includes(act.owner_mark_quality);
    const floor=ownerMark?Math.max(Number(data?.updated_ts||0),Number(act.owner_quote_exchange_ms||0),
       Number(act.owner_quote_received_ms||0),Number(act.opened_ts||0)):Number(data?.updated_ts||0);
    const afterMark=ownerMark?ts>floor:ts>=floor;
    const qty=posNum(act.sizing?.position_usdt) && posNum(act.entry) ? Number(act.sizing.position_usdt)/Number(act.entry) : null;
    const pp=act.tp1_hit && posNum(act.tp1_fill_price) ? finiteNumber(act.partial_pct) : 0;
    const outRate=Number(act.exit_fee_rate??act.fee_rate??0)+Number(act.exit_slip_rate??act.slippage_rate??0)+Number(act.spread_cost_rate??0);
    // Preserve server mark (including settled funding/entry costs); update only the
    // remaining exposure at a fresh, post-snapshot ticker. Never use candidate risk.
    if (!isSnapshotStale(data) && mark && quote && qty && pp!==null && pp>=0 && pp<=1 && Number.isFinite(outRate) && outRate>=0 && afterMark && now-ts>=0 && now-ts<=60000) {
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
      card.innerHTML = '<div class="ms-empty">Очікуємо перший цикл MOON…</div>';
      return;
    }
    const price = posNum(livePrices[item.symbol]) ?? item.price;
    const sz = decision.showLevels ? displayedSizing(item) : null;
    const sideCls = item.side === 1 ? 'ms-side-long' : item.side === -1 ? 'ms-side-short' : 'ms-side-flat';

    const setup='',tp1Txt='';
    card.innerHTML = `
      ${openClass?'<div class="atlas-position-kicker">Відкрита угода</div>':''}
      <div class="ms-hl-title-row">
        <div>
          <h3 class="ms-hl-sym">${escapeHtml(item.label)} <span class="ms-hl-price" id="ms-hl-live-price">${fmtPrice(price, item.tick)} USDT</span></h3>
          <p class="ms-hl-sub"${openClass && item.setup_ua ? ` title="${escapeHtml(item.setup_ua)}"`:''}>${openClass?'':'MEXC'+' · '}${openClass?positionDirectionBadge(decision.direction,openClass):`<strong class="${sideCls}">${escapeHtml(decision.direction)}</strong>`}${openClass?'':setup}</p>
        </div>
        <div class="ms-hl-actions"><a class="ms-mexc-btn" href="${escapeHtml(item.mexc_url || 'https://www.mexc.com/futures/' + item.symbol)}" target="_blank" rel="noopener">MEXC ↗</a></div>
      </div>
      ${openClass ? `<div class="atlas-pnl-panel"><div><small>ПОТОЧНИЙ РЕЗУЛЬТАТ</small>${pnlBadge(item,pnl)}</div></div>` : ''}
      ${openClass ? (isSnapshotStale(latestData)||item.quote_valid===false?'<p class="ms-position-stale">Останній стан позиції · дані несвіжі</p>':'') : `<div class="ms-decision ${decision.actionable?'ms-decision-active':''}">
        <span class="ms-pill ${decision.cls}">${decision.label}</span>
        <strong>${escapeHtml(decision.reason)}</strong>
        ${decision.extra?`<small>${escapeHtml(decision.extra)}</small>`:''}
      </div>`}

      ${openClass?'<p class="ms-portfolio">'+({STOP:'Захист · початковий SL',BE_STOP:'BE · беззбиток',PROFIT_LOCK_STOP:'Profit Lock · захист прибутку'}[item.stop_reason])+'</p>':''}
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
        <div${sz.contractLev?` title="Контрактне плече: ${escapeHtml(String(sz.contractLev))}×"`: ''}><small>ПЛЕЧЕ${sz.allocation>0?' / '+Number(sz.allocation).toFixed(0)+' USDT':''}</small><strong>${sz.effLev!=null?sz.effLev+'×':'—'}</strong>${sz.marginUsd!=null?`<small>Маржа: ${sz.marginUsd} USDT · ${sz.contractLev?'контракт '+sz.contractLev+'×':''}</small>`:''}</div>
        <div><small>${sz.netTarget?'ПОЧ. РИЗИК З ВИТРАТАМИ':'ПОЧАТКОВИЙ РИЗИК'}</small><strong class="ms-dn">−${sz.riskUsd} USDT</strong></div>
        <div><small>${sz.netTarget?'ЧИСТИЙ ПОТЕНЦІАЛ TP':'ВАЛОВИЙ TP'}</small><strong class="ms-up">+${sz.profitUsd} USDT</strong></div>
      </div>` : ''}
    `;
  }
  function renderTable(data, updateChart) {
    const tbody = $('ms-rows');
    if (!tbody) return;
    const list = data.instruments || [];
    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="ms-empty">Дані MOON ще не згенеровані.</td></tr>';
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
              <small class="ms-asset-kind">${'MEXC'}</small>
            </div>
          </td>
          <td role="cell" class="ms-num ms-signal-price">
            <div data-live-price="${item.symbol}">${fmtPrice(price, item.tick)}</div>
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

  // Advisory quote receipt, never a fill or a trade decision.
  function positionReviewFields(pos,now=Date.now()/1000){
    const r=pos?.position_review,p=r?.price;
    if(r?.schema!==2||!p)return [];
    const status={NORMAL_PRICE:'Звичайний рух / відкат',WEAKENING_PRICE:'Ослаблення за ціною',
      HIGH_STOP_RISK:'Високий ризик SL',CRITICAL_STOP:'Критично: біля SL',STOP_TOUCHED:'Котирування торкнулося SL',
      PROTECTED:'Захисний SL активний',PROTECTED_STOP_NEAR:'Біля захисного SL',
      PROTECTED_STOP_TOUCHED:'Котирування торкнулося захисного SL',UNKNOWN:'Немає підтвердженої ціни'};
    const missing={QUOTE_MISSING:'немає BBO',QUOTE_INVALID:'некоректний BBO',QUOTE_PRE_ENTRY:'котирування до входу',
      QUOTE_STALE:'застарілий BBO',POSITION_GEOMETRY_UNKNOWN:'немає геометрії',
      STRUCTURE_DATA:'неповні дані структури',FAST_INDICATORS_NOT_REFRESHED:'індикатори ще з попереднього скану',THESIS_GEOMETRY_CONFLICT:'суперечність межі інвалідації',TAPE_LOW_COUNT:'мало угод у M1',
      TAPE_COVERAGE:'неповне покриття угод',TAPE_SOURCE_DISAGREEMENT:'розбіжність стрічки',
      TAPE_CONFLICT_ID:'конфлікт ID угод',TAPE_AMBIGUOUS:'невизначений Δ',
      TAPE_UNVERIFIED:'непідтверджена стрічка',TAPE_TIME:'стрічка не відповідає часу',
      OI_MISSING:'немає OI',OI_SNAPSHOT_MISMATCH:'OI не відповідає знімку ціни',OI_VOTE_MISSING:'немає підтвердження Δ/OI'};
    const validTime=Number.isFinite(p.exchange_at)&&Number.isFinite(now)&&now>=p.exchange_at;
    const age=validTime?now-p.exchange_at:null;
    const out=[['Оцінка ціни · останній знімок',age===null||age>90?'Дані несвіжі':(status[p.status]||status.UNKNOWN)]];
    if(age!==null)out.push(['Вік котирування',Math.floor(age)+' с']);
    if(age!==null&&age<=90&&p.status!=='UNKNOWN'){
      if(Number.isFinite(p.stop_distance_pct))out.push(['Відстань до чинного SL',p.stop_distance_pct.toFixed(2)+'%']);
      if(Number.isFinite(p.net_r))out.push(['Оцінка чистого R',p.net_r.toFixed(2)+' R']);
      if(p.zone_breached===true)out.push(['Зона входу','Ціна поза зоною · не доказ розвороту']);
    }
    if(r.missing?.length)out.push(['Бракує підтвердження',r.missing.map(x=>missing[x]||'невідоме джерело').join(' · ')]);
    return out;
  }

  function positionReviewBadge(pos,now=Date.now()/1000,missingOwner=false){
    if(missingOwner)return '<div class="moon-review-badge" data-tone="unknown"><strong>Немає поточного підтвердженого BBO</strong></div>';
    const rows=positionReviewFields(pos,now);
    if(!rows.length)return '';
    const values=Object.fromEntries(rows), label=rows[0][1], status=pos.position_review.price.status;
    const tone=label==='Дані несвіжі'||status==='UNKNOWN'?'unknown':
      ['CRITICAL_STOP','STOP_TOUCHED','HIGH_STOP_RISK'].includes(status)?'risk':
      ['WEAKENING_PRICE','PROTECTED_STOP_NEAR','PROTECTED_STOP_TOUCHED'].includes(status)?'warn':'normal';
    const detail=[values['Відстань до чинного SL']?'До SL '+values['Відстань до чинного SL']:null,
      values['Оцінка чистого R'],values['Вік котирування']?'Знімок '+values['Вік котирування']:null].filter(Boolean);
    const lack=values['Бракує підтвердження'];
    return '<div class="moon-review-badge" data-tone="'+tone+'"><strong>'+escapeHtml(label)+'</strong>'+
      (detail.length?'<small>'+escapeHtml(detail.join(' · '))+'</small>':'')+
      (lack?'<small>Джерела: '+escapeHtml(lack)+'</small>':'')+'</div>';
  }
  function refreshPositionReviewBadge(){
    const box=$('moon-position-review');
    if(!box)return;
    const html=positionReviewBadge(latestData?.zen?.positions?.[selectedSymbol],Date.now()/1000,Boolean(latestData?.zen?.fast_owner_management?.missing?.[selectedSymbol]));
    if(box.innerHTML!==html)box.innerHTML=html;
  }

  function renderSelectedPanel(chosen, decision, updateChart=true){
    const keep=$('details')?.open,keepSystems=$('systems')?.open;
    renderHighlight(chosen,decision);
    const row=latestData.zen.rows[chosen.symbol],e=row.engine;
    const pos=latestData.zen.positions[chosen.symbol],a=pos?.scenario||row.scenario;
    const missingOwner=Boolean(latestData.zen.fast_owner_management?.missing?.[chosen.symbol]);
    if(pos&&(pos.position_review?.schema===2||missingOwner))$('ms-highlight').insertAdjacentHTML('beforeend','<section id="moon-position-review" aria-label="Оцінка ризику позиції">'+positionReviewBadge(pos,Date.now()/1000,missingOwner)+'</section>');
    const regimesUA={TREND_UP:'Висхідний',TREND_DOWN:'Низхідний',RANGE:'Діапазон',TRANSITION:'Перехід',SQUEEZE:'Стиснення',EXPANSION:'Розширення',EXHAUSTION:'Виснаження',UNKNOWN:'Недостатньо даних'};
    const healthUA={STRONG:'Посилюється',VALID:'Чинна',WEAKENING:'Слабшає',AT_RISK:'Під ризиком',INVALIDATED:'Зруйнована',UNKNOWN:'Бракує даних'};
    const why={ABSORPTION:'зустрічне поглинання',REGIME_CHANGE:'зміна контексту',ZONE:'втрата зони',STRUCTURE:'структура проти',REGIME:'режим змінився',DIRECTION:'напрямок проти',DELTA:'потік проти',OI:'OI проти',DIVERGENCE:'дивергенція',OPPOSITE:'зустрічний сетап',TARGET:'ціна біля цілі',INVALIDATION:'порушено межу',MISSING:'неповні дані'};
    const stageUA={ZONE_IDENTIFIED:'Чекаємо ціну в зоні',ZONE_REACHED:'Чекаємо реакцію',REACTION_DETECTED:'Є реакція',CONFIRMATION_PENDING:'Чекаємо підтвердження',READY:'Перевірка умов',STRONG:'Посилене підтвердження',MANAGING:'Супровід'};
    if(row.market_state){
      const view=[['Ринок',regimesUA[row.market_state]]];
      if(a&&(!pos||pos.scenario)){
        const marks=a.confirmation_timestamps;
        view.push([a.strategy_id+' · '+a.signal_family+' · '+(a.direction>0?'LONG':'SHORT'),stageUA[a.current_state]||a.current_state],
          [a.zone.name,fmt(a.zone.lo)+(a.zone.hi!==a.zone.lo?' – '+fmt(a.zone.hi):'')],
          ['Дотик / реакція',(marks.touch?'так':'—')+' / '+(marks.reaction?'так':'—')]);
        if(!pos&&a.review_blocks){
          const names={SEQUENCE:'послідовність',TAPE:'потік угод',OI:'відкритий інтерес',ROUTE:'умови стратегії',PLAN:'геометрія або економіка',REGIME:'режим',READINESS:'готовність'};
          view.push(['Перевірка сетапу',a.review_blocks.length?a.review_blocks.map(k=>names[k]||k).join(' · '):'Готовий до перевірки ціни'],
            ['Межа інвалідації',fmt(a.invalidation_level)]);
        }
        if(!pos){
          const watcher=latestData.zen.watch?.stats;
          const survey=watcher?.planSurvey?.[a.setup_id];
          const checks=watcher?.priceChecks?.[a.setup_id];
          if(survey)view.push(['Минулий цикл · періоди зі свіжою ціною',(survey.checks-survey.missing)+' / '+survey.checks]);
          if(checks?.reasons?.FLOW_UNVERIFIED)view.push(['Перевірки без повної Δ14 та OI',String(checks.reasons.FLOW_UNVERIFIED)]);
        }
        if(a.intermediate?.reaction&&a.intermediate.close===a.last_bar)
          view.push(['Проміжна M1','Реакція між циклами']);
        if(a.fast_touch)view.push(['Швидкий дотик',new Date(a.fast_touch*1000).toLocaleTimeString('uk-UA',{timeZone:'Europe/Kyiv'})]);
        if(!pos&&a.pending_conditions.length)view.push(['Очікуємо',a.pending_conditions.slice(0,2).map(k=>({TAPE_UNKNOWN:'бракує угод',OI_UNKNOWN:'немає OI',zone_side:'ціна за межею зони'})[k]||latestData.zen.detectors?.labels?.[k]||k).join(' · ')]);
      }
      const five=pos?pos.signal?.execution_review?.five:a?.five;
      if(five&&five.setup===a?.setup_id){
        const label={volume:'Обсяг',delta:'Δ14',oi:'OI',basis:'Базис',stable:'USDC/USDT'};
        const stage={TOUCH:'Дотик',REACTION:'Реакція',FLOW:'Угоди M1',OI:'Відкритий інтерес',ROUTE:'Умови стратегії',
          PLAN:'Геометрія та витрати',REGIME:'Режим',READINESS:'Готовність',SEQUENCE:'Чинна послідовність',
          NATIVE:'Сигнал поточного циклу',DELTA14:'Підтверджена Δ14',SCORE:'Оцінка 50/8 за угодами',PRICE_REVIEW:'Перевірка ціни'};
        view.push(['Five Elements · '+five.family+(pos?' при вході':' · виміряно '+five.observed+'/5'),
          Object.entries(label).map(([k,v])=>v+' '+(five.factors[k]==null?'?':five.factors[k]?'✓':'×')).join(' · ')]);
        if(!pos)view.push([a.provisional?'Зону помічено до сигналу':'Наступна перевірка Five Elements',stage[five.next]||five.next]);
      }
      if(!pos){
        const causes={RECLAIM:'Потрібне повернення до межі',ZONE_OUTSIDE_IMPULSE:'Зона поза імпульсом M15',
          NO_PIVOT_PAIR:'Бракує пари екстремумів',INVALID_IMPULSE:'Некоректний імпульс',NO_FORWARD_TARGET:'Немає цілі за напрямком',
          INVALID_STOP:'Некоректний стоп',INVALID_TARGET:'Некоректна ціль'};
        for(const r of row.suite?.geometry_rejections||[]){
          view.push([r.system+' · '+r.family+' · '+(r.side>0?'LONG':'SHORT')+' · '+r.zone.name,
            (causes[r.cause]||r.reason)+(r.edge!=null?' '+fmt(r.edge):'')]);
        }
      }
      const tape=row.suite?.tape;
      if(tape?.via){
        const quality={AMBIGUOUS:'невизначений знак Δ',LOW_COUNT:'мало угод',COVERAGE:'неповний обсяг',CONFLICT_ID:'конфлікт ID',SOURCE_DISAGREEMENT:'розбіжність WS і REST'};
        view.push(['Стрічка '+tape.via,(tape.trades??0)+' угод · '+(tape.valid?'підтверджено':quality[tape.reason]||'без підтвердження')]);
        if(tape.continuous_minutes!=null)view.push(['Безперервна стрічка · внесок у 14 хв',tape.continuous_minutes+' хв'+
          (tape.recovered?.length?' · відновлено '+tape.recovered.length:'')]);
        if(tape.valid)view.push(['CVD за '+tape.minutes+' хв',fmt(tape.cvd,2)]);
      }
      const divs=row.suite?.modules?.Delta?.metrics?.research_v2?.cvd_divergence;
      if(divs&&(divs.regular||divs.hidden))view.push(['Дивергенція ціни й CVD',
        (divs.regular?'Звичайна':'Прихована')+' · '+((divs.regular||divs.hidden)>0?'LONG':'SHORT')]);
      const core=row.core;
      if(core){
        const real=core.basis==='DEALS_14_OI';
        view.push(['Перевірка 50/8 · '+(real?'Δ14 угод та OI':'свічкова оцінка'),
          'LONG '+core.scores['1']+' · SHORT '+core.scores['-1']]);
        const fallback={SHORT_CHAIN:'неповні 14 хвилин',NO_VOTE:'бракує голосу потоку або OI',NO_OI:'немає OI',
          STALE:'час стрічки не збігається',DATA:'проблема якості даних',NO_TAPE:'немає угод',
          LOW_COUNT:'мало угод',COVERAGE:'неповний обсяг',SOURCE_DISAGREEMENT:'розбіжність джерел',
          AMBIGUOUS:'невизначений знак',CONFLICT_ID:'конфлікт ID'};
        if(!real&&core.fallback_reason)view.push(['Чому використано оцінку',
          (fallback[core.fallback_reason]||'бракує даних')+' · '+Math.min(core.minutes,14)+'/14 хв']);
        if(core.measured)view.push(['Δ14 угод · перевірка напрямку',fmt(core.measured.total,2)+
          (core.measured.spot_proxy?' · спот оцінено за свічками':' · ф’ючерси')]);
        const blocked={DISTANCE:'Ціна виконання вже поза зоною входу',FLOW_PRESSURE:'Фактичний потік не підтверджує тиск',FLOW_DETECTOR:'Δ14 суперечить Detector',
          HANDOFF:'Зміна версії · тільки супровід',BBO_UNAVAILABLE:'Немає свіжої ціни купівлі та продажу',FLOW_READINESS:'Потік не підтвердив готовність',
          SEQUENCE_EXPIRED:'Послідовність застаріла',INVALIDATED:'Сценарій втратив чинність'};
        if(!pos&&blocked[row.reason])view.push(['Причина відмови',blocked[row.reason]]);
      }
      const proof=pos?.signal?.execution_review;
      if(proof)view.push(['Ціна перед входом',proof.age_ms+' мс · '+(proof.via==='REST'?'REST':'WebSocket')],
        ['Сигнал',proof.sequence?'Підтверджено послідовність':'Умови поточного циклу']);
      if(proof){
        const signal=pos.signal,delta=signal.entry_flow;
        view.push(['50/8 при вході',(proof.basis==='DEALS_14_OI'?'Δ14 та OI':'свічкова оцінка')+' · '+proof.score]);
        if(delta?.source==='DEALS')view.push(['Δ M1 при вході',fmt(delta.delta,2)+' · '+(delta.delta*pos.side>0?'за напрямком':'проти напрямку')]);
        if(proof.marks)view.push(['Від дотику до входу',Math.round(proof.at-proof.marks.touch)+' с']);
        if(proof.net_rr!=null)view.push(['Чистий RR / витрати при вході',fmt(proof.net_rr,2)+' / '+fmt(proof.cost_r,3)+' R']);
      }
      const flow=row.entry_flow;
      if(flow)view.push(['Δ M1 · '+(flow.source==='DEALS'?'угоди':'оцінка'),fmt(flow.delta,2)],['OI · оцінка за свічками',row.oi.valid?row.oi.tag:'Немає даних']);
      if(pos){
        const gaps=latestData.zen.watch?.stats?.fullGapMs;
        const watch=latestData.zen.watch?.stats;
        const coverage=watch?.coverage?.[chosen.symbol];
        if(coverage)view.push(['Без свіжої ціни · останній цикл',coverage.missing+' з '+coverage.checks+' перевірок']);
        const pending=watch?.pendingHour?.[chosen.symbol];
        if(pending&&pending.opened===pos.opened)view.push(['Звірка funding · лише спостереження',
          pending.count+' перевірок'+(pending.STOP?' · дотик SL':'')+(pending.TARGET?' · дотик TP':'')]);
        if(watch?.scanChecks)view.push(['Перевірки під час аналізу',String(watch.scanChecks)],
          ['Повторна перевірка · затримка до',(watch.maxReplayDelay/1000).toFixed(2)+' с']);
        const direct=watch?.unbufferedGapMs;
        if(direct)view.push(['Без відкладених перевірок · P95 / макс.',(direct.p95/1000).toFixed(2)+' / '+(direct.max/1000).toFixed(2)+' с']);
        if(gaps)view.push(['Із відтворенням · P95 / макс.',(gaps.p95/1000).toFixed(2)+' / '+(gaps.max/1000).toFixed(2)+' с']);
        view.push(['Стан гіпотези',healthUA[pos.health]||'Бракує даних'],['Підстава входу',[pos.signal?.system,pos.signal?.family,pos.entry_thesis?.entry_zone?.name].filter(Boolean).join(' · ')],
          ['Результат',fmt(pos.unrealized,3)+' USDT · '+fmt(pos.unrealized/pos.risk,2)+' R']);
        if(pos.health_reasons?.length)view.push(['Причини',pos.health_reasons.map(k=>why[k]||k).join(' · ')]);
      }else view.push(['Виконання',explain(row).filter(Boolean).join(' · ')]);
      $('ms-highlight').insertAdjacentHTML('beforeend','<section id="moon-thesis">'+fields(view)+'</section>');
    }
    if(e){
      const side=pos?.side||row.side||(e.long>=e.short?1:-1),x=e.sides[String(side)],a=x.evidence;
      const signal=latestData.zen.positions[chosen.symbol]?.signal||row;
      const family={PBV:'відкат',TV:'продовження',CV:'розворот'}[signal.family];
      const note=signal.system?signal.system+' · '+signal.family+' · '+family:'';
      const status=name=>x.choices.some(c=>c[0]===name)?'Є реакція':'Очікування';
      const table=[
        ['Напрямок оцінки',direction(side)],['Готовність',e.ready?'Умови узгоджено · '+e.tier:'Очікуємо'],
        ['Сесії',Object.keys(e.sessions).join(' + ')||'Між сесіями'],
        ['Market Regime',x.regime.allowed?'Ризик до '+amt(x.regime.risk)+' USDT':'Вхід заблоковано'],
        ['Five Elements',status('Five Elements')],['Спільна оцінка напрямку',Object.values(x.votes).filter(Boolean).length+' з 10 умов'],
        ['Avenger Flow',a.trend?status('Avenger Flow'):'Немає тренду за H4 / H1'],
        ['Sniper Entry',e.sessions.EU||e.sessions.US?status('Sniper Entry'):'Поза сесією Європи / США'],
        ['Breakout Expansion',e.flow.z==null?'Немає повного базису':status('Breakout Expansion')],
        ['Потік M1',e.flow.spot?'MEXC спот і ф’ючерс':'Лише ф’ючерс'],
        ['Δ14 M1 · оцінка за свічками',fmt(e.flow.cumulative,2)],
        ['Δ14 M1 · угоди',fmt(row.suite?.modules?.Delta?.metrics?.research_v2?.actual14,2)],
        ['OI за стрічкою',row.suite?.modules?.['Advanced Open Interest']?.metrics?.research_v2?.tag_by_tape||'Бракує даних'],['Відхилення базису',fmt(e.flow.z,2)],
        ['Композит VWAP',Object.keys(e.anchors).length+' з 6 · '+fmt(e.vein)],
        ['Інтервал OI',row.oi.bars+' хв'],['Джерело цілі',signal.target_source||'—'],
        ['Чистий RR',fmt(signal.net_rr,2)],['ABC',signal.abc?.map(v=>fmt(v)).join(' → ')||'—']];
      const audit=latestData.zen.flow_audit;
      if(audit&&row.suite?.windows){
        const labels={UNVERIFIED:'непідтверджене джерело',LOW_COUNT:'замало угод',AMBIGUOUS:'невизначений напрямок',COVERAGE:'розбіжність обсягу',INVALID:'неповні поля',
          SOURCE_DISAGREEMENT:'конфлікт джерел',CONFLICT_ID:'конфлікт ID',DUPLICATE:'дублікат',GAP:'прогалина',
          OI_MISSING:'бракує даних для OI',OI_UNCONFIRMED:'OI не підтвердив напрямок',DELTA_AGAINST:'дельта проти напрямку',
          NO_REACTION:'немає реакції',NO_TOUCH:'немає дотику',ROUTE_OR_SEQUENCE:'неповна послідовність',
          DATA_OR_SCENARIO:'бракує даних сетапу',REGIME:'режим',READINESS:'готовність',PLAN:'план',NO_TAPE:'немає стрічки',
          SLOTS:'обидва слоти зайняті',OCCUPIED:'позицію вже відкрито',EXECUTED:'виконано',USED:'сигнал використано',
          SIDE:'інший напрямок',RANK:'інший план',RISK_CAP:'ліміт ризику',MARGIN:'бракує маржі',SIZE:'обсяг',DRIFT:'ціна відійшла'};
        for(const w of Object.values(row.suite.windows)){
          const value=w.reason?labels[w.reason]||'невідомо':fmt(w.delta,3)+' · '+w.trades+' угод';
          table.push(['Дослідження Δ · '+w.minutes+' хв',value+(w.thin?' · хвилин із менш ніж 10 угодами — '+w.thin:'')]);
        }
        const recent=audit.recent.filter(item=>item.symbol===chosen.symbol).slice(-3).reverse();
        for(const item of recent){
          const at=new Date(1000*item.at).toLocaleTimeString('uk-UA',{timeZone:'Europe/Kyiv'});
          table.push([at+' '+item.system+' '+(item.side>0?'LONG':'SHORT'),labels[item.execution]||item.execution],
            ['Швидка перевірка',item.ready?'готово':item.reasons.map(key=>labels[key]||key).join(' · ')]);
        }
      }
      const funnel=latestData.zen.funnel_v3;
      if(funnel?.verified_since){
        for(const name of Object.keys(row.suite?.routes||{})){
          const summary=Object.entries(funnel.systems).filter(([key])=>key.startsWith(name+'/'))
            .reduce((tot,[,v])=>[tot[0]+(v.independent_plan||0),tot[1]+(v.common_plan||0),tot[2]+(v.watch_ready||0)],[0,0,0]);
          table.push([name+' · усі активи','плани '+summary[0]+' · після 50/8 '+summary[1]+' · до перевірки ціни '+summary[2]]);
        }
      }
      $('ms-highlight').insertAdjacentHTML('beforeend','<div class="bz-score"><b>LONG '+e.long+'/100</b><b>SHORT '+e.short+'/100</b><span>'+esc(note)+'</span></div>'+
        '<details id="systems" '+(keepSystems?'open':'')+'><summary>Системи · узгодженість умов</summary>'+fields(table)+(row.suite?.routes?'<div class="suite-route">'+Object.entries(row.suite.routes).map(([name,v])=>'<span>'+esc(name)+' · '+esc(v.long?'LONG '+v.long:v.short?'SHORT '+v.short:'очікування')+'</span>').join('')+'</div>':'')+'</details>');
    }
    $('ms-highlight').insertAdjacentHTML('beforeend','<details id="details" '+(keep?'open':'')+'><summary>Деталі ZenAlgo</summary>'+fields(indicators(latestData.zen.rows[chosen.symbol]))+'</details>');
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


  function renderMeta(data){
    const s=data.zen,age=Math.max(0,Math.floor(Date.now()/1000)-s.updated);
    $('ms-updated').textContent='Аналіз '+date(s.updated)+' Київ · Вік зрізу '+Math.floor(age/60)+' хв '+age%60+' с · цикл 2 хв · '+data.instruments.length+'/'+s.expected+(age>180?' · ⚠ аналіз затримано':age>=120?' · очікуємо зріз':' · через '+(120-age)+' с');
    $('ms-btc-pill').textContent=macroLabels[data.zen.rows[data.instruments[0].symbol].macro.tag]||'Змішаний ринок';
    $('wallet').textContent=amt(s.stats.balance);
    $('equity').textContent=amt(s.stats.equity);
    $('moon-net').textContent=(s.stats.pnl>0?'+':'')+amt(s.stats.pnl);
    $('moon-net').className=tone(s.stats.pnl);
    const clock=$('ms-updated');
    clock.classList.toggle('delayed',age>180);
    clock.dataset.analysisTs=String(s.updated);
    clock.title=snapshotSource?'Джерело аналізу · '+snapshotSource:'';
  }
  function renderChartFor(item){
    state=latestData.zen; selected=item.symbol;
    const d=state.rows[selected];
    selectors(d);
    if(window.BZU_STATIC){bars=d.chart; $('ms-chart-title').textContent=coin(selected)+' · H1 · знімок';paint(true);}
    else connect();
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
      
    }
    patchPositionPnl(item);
  }
  function fmtSigned(v, dec = 2) {
    const n = Number(v || 0);
    return `${n >= 0 ? '+' : ''}${n.toFixed(dec)}`;
  }

  // === Smart trade event notifications (v17.1.6.3) ===
  let soundEnabled = false;
  let audioCtx = null;
  const EVENT_DURATION_MS = 12000;
  const EVENT_CLASSES = ['entry','action','win','loss','neutral'].map(k=>'ms-event-pulse-'+k);
  const baseDocumentTitle = document.title || 'MOON';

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
    document.title=latest?'('+unread.length+') '+latest.symbol.replace(/_USDT$/,'')+' · '+baseDocumentTitle:baseDocumentTitle;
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
    PROFIT_LOCK_STOP:'Захист прибутку',MANUAL:'Вручну',MANUAL_CLOSE: 'Закрито вручну людиною',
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


  function getClosedHistoryRows(){return latestData?.closed_history||[]}
  const historyDayFormatter = new Intl.DateTimeFormat('en-CA', {
    timeZone:'Europe/Kyiv', year:'numeric', month:'2-digit', day:'2-digit'
  });
  const historyDayMs = 86400000;
  const historyPeriods = {TODAY:'Сьогодні', TWO_DAYS:'За 2 дні', WEEK:'Поточний тиждень', ALL:'Архів · уся історія'};
  // Display-only observation period. Never reset PAPER money, positions or learning.
  const assistantHistoryStart = Date.parse('2026-12-31T21:06:12+02:00');
  const assistantHistoryLabel = '31.12.2026 21:06:12';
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
    const main=latestData.main_profile==='ZENALGO';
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
      const main=latestData?.main_profile==='ZENALGO';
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
      const tick = r.tick;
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
      const setupTxt = r.setup_ua==='ZenAlgo'?'MOON':r.setup_ua||r.setup||'—';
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
    if (latestData?.main_profile !== 'ZENALGO' && !getClosedHistoryRows(false).length && !memoryFallbackLoaded) loadMemoryHistoryFallback();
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
    refreshPositionReviewBadge();
  }

  function renderAll(updateChart = false) {
    if (!latestData) return;
    renderHistorySummary();if(historyModalOpen)renderHistoryModal();
    renderMeta(latestData);
    lastDecisionStale = isSnapshotStale(latestData);
    renderTable(latestData, updateChart);
  }

  // Prefer the direct committed state, not two multi-hundred-KB downloads.
  // The small event index stays on a 3s cadence. Probe the standby regularly
  // and immediately on a failed/stale primary; only a full snapshot can alert.
  // A cycle is dated at scan start. Give the owner 25s to publish before
  // spending the shared API request. Raw/index polling continues throughout.
  const apiDue=()=>!latestData||Date.now()-Number(latestData.updated_ts)>=145000;
  const apiEnabled=Boolean(RAW_STATE_URL)&&location.hostname==='yule4kamamchur-ai.github.io';
  let nextApiProbe=0;
  let eventPollLoading=false,lastFullPoll=0,lastEventSuccess=0;
  const EVENT_URL='./multi_scanner_events.json';
  const RAW_EVENT_URL=/^https:\/\/raw\.githubusercontent\.com\//.test(RAW_STATE_URL)?RAW_STATE_URL.replace(/multi_scanner_state\.json(?=\?|$)/,'multi_scanner_events.json'):'';
  const stateSources=[...(RAW_EVENT_URL&&RAW_EVENT_URL!==RAW_STATE_URL?[{url:RAW_STATE_URL,eventUrl:RAW_EVENT_URL,label:'GitHub state'}]:[]),{url:STATE_URL,eventUrl:EVENT_URL,label:'Pages / worker'}];
  let preferredStateLabel=stateSources[0].label;
  const lastIndexProbe=new Map();
  const STANDBY_PROBE_MS=12000;
  // A later attempt can refresh status for the same analysis but cannot
  // replace a fresher completed scan with older balances or positions.
  const compareSnapshot=(a,b)=>Number(a?.updated_ts||0)-Number(b?.updated_ts||0)||snapshotClock(a)-snapshotClock(b);
  function orderedStateSources(preferred){
    return [...stateSources].sort((a,b)=>Number(b.label===preferred)-Number(a.label===preferred));
  }
  function validEventIndex(d){return d?.schema===1&&d.main_profile==='ZENALGO'&&Number.isSafeInteger(d.revision)&&d.revision>0&&d.revision===snapshotClock(d)&&Array.isArray(d.active)&&Array.isArray(d.closed);}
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
      if(changed||!latestData||fallback||(apiEnabled&&apiDue()&&Date.now()>=nextApiProbe)||(late&&Date.now()-lastFullPoll>=9000))await loadScannerState(source.label,changed?newest:null,!healthy||Boolean(late));
    }finally{eventPollLoading=false;}
  }

  async function loadScannerState(preferred=preferredStateLabel,target=null,checkStandby=false) {
    if (scanLoading) return;
    scanLoading = true;lastFullPoll=Date.now();
    const endpoints=orderedStateSources(preferred),previous=latestData;
    let success=0;const failures=[];
    async function poll({url,label,headers}) {
      const requestedAt=Date.now();
      const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),6000);
      try {
        const response=await fetch(`${url}${url.includes('?')?'&':'?'}t=${Math.floor(Date.now()/3000)}`,{cache:'no-store',headers,signal:controller.signal,credentials:'omit'});
        if(!response.ok)throw new Error(`HTTP ${response.status}`);
        const data=await response.json();
        if(data.main_profile!=='ZENALGO')throw new Error('Очікуємо дані MOON');
        if(!Array.isArray(data.instruments)||!Number.isFinite(snapshotClock(data))||!(Number(data.updated_ts)>0)||Number(data.zen?.updated)*1000!==data.updated_ts)throw new Error('Invalid snapshot');
        success++;
        // Monotonic state and notification delivery, including failure heartbeats.
        if(!latestData||compareSnapshot(data,latestData)>0){
          const receivedAt=Date.now(),ready=Number(data.dashboard_delivery?.state_ready_ts||0);
          deliveryMetrics={revision:snapshotClock(data),downloadMs:Math.max(0,receivedAt-requestedAt),readyAgeMs:ready>0&&receivedAt>=ready?receivedAt-ready:null,telegramDeltaMs:Number(data.dashboard_delivery?.telegram_api_done_ts)>0?receivedAt-Number(data.dashboard_delivery.telegram_api_done_ts):null,indexToStateMs:eventSeen?.revision===snapshotClock(data)?Math.max(0,receivedAt-eventSeen.at):null};
          for(const item of data.instruments){
            if((livePriceTs[item.symbol]||0)<data.updated_ts)delete livePrices[item.symbol];
          }
          latestData=data;snapshotSource=label;scannerFetchError=false;if(stateSources.some(s=>s.label===label))preferredStateLabel=label;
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
      // Raw and Pages can both be cached. Limit API fallback to one call per
      // 90s and share the cooldown across tabs on this origin.
      if(apiEnabled&&apiDue()){
        try{nextApiProbe=Math.max(nextApiProbe,Number(localStorage.getItem('bzu-next-api'))||0)}catch{}
        if(Date.now()>=nextApiProbe){
          nextApiProbe=Date.now()+90000;
          try{localStorage.setItem('bzu-next-api',String(nextApiProbe))}catch{}
          await poll({label:'GitHub API',headers:{Accept:'application/vnd.github.raw+json'},
            url:'https://api.github.com/repos/yule4kamamchur-ai/BZU-Signal-Bot/contents/multi_scanner_state.json?ref=zenalgo-state'});
        }
      }
      scannerFetchError=success===0;fetchDetails=failures.join('\n');
      if(latestData)refreshDecisionStatus();
      else{const el=$('ms-updated');if(el)el.textContent='⚠ MOON очікує дані MEXC';}
    }finally{scanLoading=false;}
  }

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


  function init(){
    $('ha-switch').onclick=()=>{
      useHA=!useHA;saveOptions();drawnState=null;$('ha-switch').setAttribute('aria-pressed',String(useHA));hover=null;paint(true);
    };
    wireSoundButton();wireNotificationCenter();wireHistoryModal();wireChartFullscreen();
    for(const [id,key] of [['1m','M1'],['5m','M5'],['15m','M15'],['4h','H4']]){
      $('ms-tf-'+id).onclick=()=>{
        if(window.BZU_STATIC)return;
        tf=key;saveOptions();
        for(const btn of document.querySelectorAll('[id^="ms-tf-"]'))btn.setAttribute('aria-pressed',btn.id==='ms-tf-'+id);
        if(state)connect();
      };
    }
    if(window.BZU_STATIC){latestData=window.BZU_STATIC;renderAll(true);return;}
    loadScannerState();setInterval(pollTradeEvents,3000);
    setInterval(refreshDecisionStatus,1000);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)pollTradeEvents()});
  }
// ZenAlgo chart adapter
'use strict';

const fmt = (x,d=6) => Number.isFinite(x) ? Number(x.toFixed(d)).toString() : '—';
const amt = x => Number.isFinite(x) ? x.toFixed(2) : '—';
const date = t => new Date(t*1000).toLocaleString('uk-UA',{timeZone:'Europe/Kyiv'});
const coin = k => k.split('_')[0];
const esc = text => String(text??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const tone = n => n>0?'up':n<0?'down':'';
const fields = pairs => '<dl>'+pairs.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl>';
const level = x => x ? fmt(x.price)+(x.state?' · '+x.state+' ×'+x.touch_count:' · '+x.name) : '—';
let selected, state, busy=false;

function indicators(d) {
  const {trend:t,flow:f,oi:o,channel:c,near:n,daily:a}=d;
  return [
    ['MA / AVG Squeeze',t.regime+' · '+t.squeeze],
    ['Crypto Trend',d.macro.tag],
    ['OI / Δ OI',fmt(o.oi,0)+' · '+oiText(o)],
    ['Δ14 H1 / PVSRA',fmt(f.cumulative,2)+' · '+f.vector],
    ['Spot / Perp · Δ', (f.spot_ratio==null?'Perp only':fmt(f.spot_ratio,4))+' · '+f.source],
    ['VWAP',level(n.vwap)],['Golden Vein',fmt(n.vein)],['nPOC',level(n.npoc)],
    ['Канал · LOC',fmt(c?.LOC)],['VAH / VAL',fmt(c?.VAH)+' / '+fmt(c?.VAL)],
    ['Ditch',c?.Ditch?.map(x=>fmt(x)).join(' – ')||'—'],
    ['Пробій',c?.breakout],['Daily Open',fmt(a.open)],
    ['Monday Range',a.monday.map(x=>fmt(x)).join(' – ')||'—'],['Daily Range',fmt(a.pct,1)+'%'],
    ['Зона / сигнал',[d.zone?.name,d.proof||d.reason].filter(Boolean).join(' · ')||'—']
  ];
}

const exits={STOP:'Стоп',TAKE_PROFIT:'Ціль',BE_STOP:'Беззбиток',PROFIT_LOCK_STOP:'Захист прибутку',MANUAL:'Вручну'};
const regimes={FULL_BEAR:'Сильний ведмежий',FULL_BULL:'Сильний бичачий',BULLISH:'Бичачий',BEARISH:'Ведмежий',NEUTRAL:'Боковик'};
const macroLabels={BTC_UP_ALT_UP:'BTC + альти ↑',BTC_DOWN_ALT_DOWN:'BTC + альти ↓',ALT_STRONG:'Альти сильніші',MIXED:'Ринок різноспрямований'};
const oiText=o=>o.oi_pct==null?'Перший зріз':(o.oi_pct>0?'+':'')+fmt(o.oi_pct,4)+'%';
const direction=side=>side===1?'LONG':side===-1?'SHORT':'НЕМАЄ НАПРЯМКУ';
function verdict(d,p){
  const side=p?.side??d.side;
  if(!side)return ['НЕМАЄ НАПРЯМКУ · очікуємо структуру / OI',explain(d)[1]];
  const [action,reason]=explain(d);
  const target=p?' · вхід '+fmt(p.entry):d.reason&&d.zone?' · '+fmt(d.zone.lo):'';
  return [direction(side)+' · '+action+target,reason];
}
function explain(d) {
  const reasons={ZONE_SIDE:d.side>0?'Чекаємо повернення вище нижньої межі зони':'Чекаємо повернення нижче верхньої межі зони',DATA_QUALITY:'Перевіряємо свіжість котирувань і свічок',READINESS:'Недостатня перевага одного напрямку',REGIME:'Ринок проти цього напрямку',
    OI_WARMUP:'Очікуємо суміжні зрізи OI',LOW_VOLUME:'Замалий обсяг M1',WARMUP:'Бракує закритих свічок',
    BASIS:'Завелика різниця між спотом і ф’ючерсом',STABLE:'Відхилення USDC/USDT',
    DISTANCE:'Ціна виконання вже поза зоною входу',DRIFT:'Ціна відійшла від сигналу',NET_RR:'Чистий RR нижче 1,20',NET_TP:'Ціль не покриває витрат',COST_R:'Витрати понад 0,20R',SIZE:'Обсяг поза лімітом ризику',SL:'Непридатний стоп',MARGIN:'Недостатня маржа',RISK_CAP:'Сукупний ризик перевищить 5 USDT',SLOTS:'Обидві позиції зайняті',USED:'Цей сигнал уже використано',STALE_SIGNAL:'Сигнал застарів',SIZE_OR_COST:'Ризик або витрати завеликі',NO_STRUCTURE:'Немає надійної цілі чи стопа'};
  if(d.status==='IN_TRADE') return ['У позиції','Бот супроводжує угоду'];
  if(d.status==='READY') return ['Готово до входу','Сигнал підтверджено'];
  if(d.reason) return ['Не входимо',reasons[d.reason]||'Умови входу не виконані'];
  const zone=reaction(d);if(zone)return [zone.text,''];
  if(d.status==='WAIT_CONFIRM') return ['Чекаємо підтвердження дельти й обсягу',''];
  return ['Не входимо',d.oi.oi_pct==null?'Чекаємо другий зріз відкритого інтересу':d.oi.tag==='NEUTRAL'?'Відкритий інтерес не підтверджує напрямок':'Тренд і напрямок сигналу не узгоджені'];
}

let useHA=false,realPriceLine=null;
let tf='M15', bars=[], liveKey='', socket, epoch=0, lastTick=0, lastMessage=0;
const times={M1:['Min1',60],M5:['Min5',300],M15:['Min15',900],H4:['Hour4',14400]};
const zoneNames={'D VWAP':'денного VWAP','W VWAP':'тижневого VWAP','M VWAP':'місячного VWAP',
  'Daily Open':'відкриття дня','Monday Range':'межі понеділка',VAH:'VAH',VAL:'VAL',
  LOC:'центру каналу',Ditch:'зони малого обсягу'};
function reaction(d){
  if(d.reason||!['WAIT_AREA','WAIT_CONFIRM'].includes(d.status))return null;
  let z=d.zone;
  if(!z){
    // Compatibility with snapshots written before WAIT_AREA included its nearest zone.
    const candidates=[d.near.vwap,d.near.npoc,{name:'Golden Vein',price:d.near.vein},
      {name:'Daily Open',price:d.daily.open},...['LOC','VAH','VAL'].map(name=>({name,price:d.channel?.[name]}))];
    const best=candidates.filter(x=>Number.isFinite(x?.price)).sort((a,b)=>Math.abs(a.price-d.price)-Math.abs(b.price-d.price))[0];
    if(!best)return null;
    z={lo:best.price,hi:best.price,name:best.name};
  }
  const name=zoneNames[z.name]||z.name;
  const price=d.price>z.hi?z.hi:d.price<z.lo?z.lo:d.side>0?z.hi:z.lo;
  const label=name+' '+fmt(price);
  let text;
  if(d.status==='WAIT_AREA')text='Чекаємо повернення до '+label;
  else if(z.fresh)text='Чекаємо реакції з дельтою й обсягом біля '+label;
  else if(d.channel?.breakout==='POTENTIAL'&&d.channel.side===d.side){
    return {price:d.chart.at(-1)[4],text:'Чекаємо закриття H1 '+(d.side>0?'вище ':'нижче ')+fmt(d.chart.at(-1)[4])};
  }else text='Чекаємо '+(d.side>0?'відскоку':'відбою')+' від '+label;
  return {price,text};
}
const layers=new Set(['base','trade']);
let period='D', profileIndex=0, vwapIndex=-1, zones=[],indicatorChoice='',visualRow=null,visualPosition=null,oscillators=[];
function levelSet(d,p){
  const lines=[],areas=[];
  function line(price,title,color){
    if(!Number.isFinite(price))return;
    const same=lines.find(l=>l[0]===price);
    if(same){same[1]+=' · '+title;same[2]=color;}
    else lines.push([price,title,color]);
  }
  function area(pair,title,color){
    if(!pair)return;
    const [lo,hi]=pair;
    areas.push({lo,hi,color,title});
    line(lo,title+' ↓',color);line(hi,title+' ↑',color);
  }
  const v=d.vwap;
  if(layers.has('base')){
    line(v.anchors.D,'VWAP','#ca9dff');
    line(d.daily.open,'Відкриття дня','#ffa650');
    d.daily.monday.forEach((x,i)=>line(x,i?'Верх Пн':'Низ Пн','#ffcb91'));
    line(v.history[vwapIndex]?.price,'Мин. VWAP','#eda9ff');
  }
  if(layers.has('vein')){
    for(const [k,x] of Object.entries(v.anchors))if(k!=='D'||!layers.has('base'))line(x,k+' VWAP','#c6a9ff');
    line(v.vein,'VWAP D/W/M','#ffce52');
    if(d.engine){
      for(const k of ['Q','S','Y'])if(d.engine.anchors[k])line(d.engine.anchors[k],k+' VWAP','#b6aaef');
      line(d.engine.vein,'Golden Vein','#ffe559');
    }else line(v.vein,'Golden Vein','#ffce52');
    v.bands.forEach((x,i)=>line(x,(i%2?'+':'−')+(1+Math.floor(i/2))+'σ','#eeb751'));
  }
  if(layers.has('profile')){
    const pr=d.profile[period],dev=pr.developing;
    for(const name of ['POC','VAH','VAL']){
      line(dev[name],period+' d'+name,'#84aaff');
      line(pr.prev?.[name],period+' prev '+name,'#b6cbfb');
    }
    for(const k of ['+DPOC','-DPOC'])line(dev[k],period+' '+k,k==='+DPOC'?'#53e9ab':'#ff90a0');
    area(dev.Ditch,period+' Ditch','#dba2ff');
    for(const x of d.profile.naked.filter(x=>x.unit===period).slice().reverse().slice(profileIndex*3,profileIndex*3+3)){
      line(x.price,period+' '+x.name,'#79c1ff');
    }
  }
  if(layers.has('range'))for(const [k,x] of Object.entries(d.profile.daily_range))line(x,k+'R','#85b8e4');
  if(layers.has('avg'))line(d.trend.avg,'AVG 100','#b5d5a2');
  if(layers.has('fvg'))(d.fvg||[]).forEach(([lo,hi,s],i)=>area([lo,hi],'FVG '+(i+1)+(s>0?' LONG':' SHORT'),s>0?'#43d4a6':'#ff7895'));
  if(layers.has('trade')){
    if(p){
      const lock={BE_STOP:'BE',PROFIT_LOCK_STOP:'Profit Lock'}[p.stop_reason];
      line(p.entry,'ВХІД'+(p.side?' '+direction(p.side):''),'#f0b429');
      line(p.sl,lock?'SL · '+lock:'SL','#e11d48');line(p.tp,'TP','#10b981');
    }else{
      const plan=chartPlan(d,null);
      if(plan){
        line(plan.entry,'План '+direction(plan.side),'#d4a72c');line(plan.sl,'План SL','#be123c');line(plan.tp,'План TP','#059669');
      }
      const zone=reaction(d);
      if(zone&&d.side)line(zone.price,direction(d.side)+' · Реакція','#ffdb48');
    }
  }
  const module=d.suite?.modules?.[indicatorChoice];
  if(module?.available){
    const m=module.metrics;
    if(indicatorChoice==='Avenger'){
      if(!layers.has('base'))line(d.vwap.anchors.D,'D VWAP','#ca9dff');
      if(!layers.has('avg'))line(d.trend.avg,'AVG 100','#b5d5a2');
    }
    if(indicatorChoice==='Golden Vein'){line(m.value,'Vein','#d9bc70');for(const [i,v] of m.bands.entries())line(v,(i%2?'+':'−')+(1+Math.floor(i/2))+'σ VWAP','#b9a46c');}
    if(indicatorChoice==='Multiverse')for(const [k,v] of Object.entries(m.anchors))line(v,k+' VWAP','#9b9ad0');
    if(indicatorChoice==='Levels'){
      for(const [k,v] of Object.entries(d.vwap.anchors))line(v,k+' VWAP','#9b9ad0');
      for(const old of d.vwap.history.filter(v=>v.touch_count===0).slice(-3))line(old.price,'VWAP · свіжий','#799eba');
    }
    if(indicatorChoice==='Control'||indicatorChoice==='Swing Volume Profile'){
      const pr=indicatorChoice==='Control'?m.levels?.[period]:m;
      for(const k of ['POC','VAH','VAL'])line(pr?.[k],k,'#7faccc');
    }
  }
  return {lines,areas};
}
function levels(d,p){return levelSet(d,p).lines;}
function chartPlan(d,p){
  if(p)return {...p,geometry:p.geometry||p.signal?.geometry,zone:p.zone||p.signal?.zone,system:p.system||p.signal?.system,family:p.family||p.signal?.family};
  if(d.scenario)return d.suite?.candidates?.find(c=>c.system===d.scenario.strategy_id&&c.family===d.scenario.signal_family&&c.side===d.scenario.direction)||null;
  if(d.status==='READY'&&Number.isFinite(d.price)&&Number.isFinite(d.sl)&&Number.isFinite(d.tp))return {...d,entry:d.price};
  return d.suite?.candidates?.[0]||null;
}
const paneMap={
  'Advanced RSI':['RSI hist','Advanced RSI','RSI MA'],Q:['Q centered hist','Q RSI','Q','Q EMA100'],Waves:['Wave MoneyFlow','Waves','Wave signal','MFI'],
  Mars:['Mars hist','Mars','Mars signal'],ADX:['ADX','+DI','-DI'],Squeeze:['Basis Z','Delta Z'],
  'Advanced Open Interest':['OI'],Bender:['Bender'],Ultimate:['Ultimate'],
  'Heavy Delta':['M5 proxy'],Delta:['M1 proxy14'],Detector:['Perp','Spot'],
  'Five Elements':['Volume Z','Delta Z','Open interest Z','Basis Z','USDC Z'],Engine:['LONG','SHORT'],'Coin X':['vs BTC'],Dominator:['Ранг'],
  'Crypto Trend':['Ширина'],Platinum:['Згода'],Zen:['Відхилення ATR'],MoniThor:['OI Z'],
  'Seasonality Match':['Сезонність']
};
const pins=new Set();
const prefKey='moon.chart.1';
function saveOptions(){
  try{localStorage.setItem(prefKey,JSON.stringify({tf,useHA,indicatorChoice,period,layers:[...layers],pins:[...pins]}));}catch{}
}
function restoreOptions(){
  try{
    const saved=JSON.parse(localStorage.getItem(prefKey));
    if(!saved)return;
    if(Object.hasOwn(times,saved.tf))tf=saved.tf;
    if(['D','W','M'].includes(saved.period))period=saved.period;
    useHA=saved.useHA===true;
    if(typeof saved.indicatorChoice==='string')indicatorChoice=saved.indicatorChoice;
    if(Array.isArray(saved.layers)){layers.clear();for(const k of saved.layers)layers.add(k);}
    for(const k of (saved.pins||[]).slice(0,2))if(Object.hasOwn(paneMap,k))pins.add(k);
    for(const b of document.querySelectorAll('[data-layer]'))b.setAttribute('aria-pressed',layers.has(b.dataset.layer));
    for(const b of document.querySelectorAll('[id^="ms-tf-"]'))b.setAttribute('aria-pressed',b.id==='ms-tf-'+tf.slice(1)+tf[0].toLowerCase());
    $('ha-switch').setAttribute('aria-pressed',String(useHA));$('period').value=period;
  }catch{}
}
function bucketData(rows,close=true){
  const step=times[tf][1],allowed=new Set(bars.map(b=>b[0])),out=new Map();
  for(const [stamp,value] of rows||[]){
    if(!Number.isFinite(stamp)||!Number.isFinite(value))continue;
    const time=Math.floor((stamp-(close?1:0))/step)*step;
    if(allowed.has(time))out.set(time,value);
  }
  return [...out].sort((a,b)=>a[0]-b[0]).map(([time,value])=>({time,value}));
}
// Display-only reconstruction from the exported closed M5 curves. Never use
// these values to make a trade or manufacture missing vendor indicator series.
function pairedOscillator(a,b,cutoff,step=300){
  const unique=seq=>{const out=new Map(),duplicates=new Set();for(const row of seq||[]){
    if(!Array.isArray(row)||!Number.isFinite(row[0])||row[0]>cutoff||!Number.isFinite(row[1]))continue;
    if(out.has(row[0]))duplicates.add(row[0]);else out.set(row[0],row[1]);
  }for(const t of duplicates)out.delete(t);return out;};
  const A=unique(a),B=unique(b),hist=[],crosses=[];
  let prev=null;
  for(const t of [...A.keys()].sort((x,y)=>x-y)){
    if(!B.has(t)){prev=null;continue;}
    const value=A.get(t),diff=value-B.get(t);
    hist.push([t,diff]);
    if(prev&&t-prev.t===step&&((prev.diff<=0&&diff>0)||(prev.diff>=0&&diff<0))){
      crosses.push({stamp:t,value,side:diff>0?1:-1});
    }
    prev={t,diff};
  }
  return {hist,crosses};
}
function displayPivots(rows,cutoff,step=900,n=3){
  const bars=(rows||[]).filter(b=>Array.isArray(b)&&b.slice(0,5).every(Number.isFinite)&&b[0]+step<=cutoff);
  const out=[];
  for(const high of [true,false]){
    let prior=null;
    for(let i=n;i<bars.length-n;i++){
      const chunk=bars.slice(i-n,i+n+1);
      if(chunk.some((b,j)=>j&&b[0]-chunk[j-1][0]!==step))continue;
      const v=bars[i][high?2:3],others=chunk.filter((_,j)=>j!==n).map(b=>b[high?2:3]);
      if(high?v>Math.max(...others):v<Math.min(...others)){
        // Same labeling convention as local closed-bar WICKS pivots; do
        // not claim the first truncated-tail comparison is a historical one.
        const tag=prior==null?(high?'H':'L'):((v>prior?'H':'L')+(high?'H':'L'));
        out.push({time:bars[i][0],price:v,tag,high,confirmed:bars[i+n][0]+step});
        prior=v;
      }
    }
  }
  return out.sort((a,b)=>a.time-b.time);
}
function oscPrimitive(item,band,marks,divs){
  const x=t=>chart.timeScale().timeToCoordinate(t),y=v=>item.priceToCoordinate(v);
  const bandView={zOrder:()=>'bottom',renderer:()=>({draw(target){
    if(!band)return;
    target.useMediaCoordinateSpace(({context:c,mediaSize:size})=>{
      const a=y(band[0]),b=y(band[1]);if(!Number.isFinite(a)||!Number.isFinite(b))return;
      c.save();c.fillStyle='#392c7b40';c.fillRect(0,Math.min(a,b),size.width,Math.abs(a-b));c.restore();
    });
  }})};
  const markView={zOrder:()=>'top',renderer:()=>({draw(target){
    target.useMediaCoordinateSpace(({context:c,mediaSize:size})=>{
      c.save();c.font='10px sans-serif';c.textAlign='center';
      for(const z of divs){
        const a=x(z.a),b=y(z.av),e=x(z.b),f=y(z.bv);
        if(![a,b,e,f].every(Number.isFinite)||e<0||a>size.width)continue;
        c.strokeStyle=z.side>0?'#51c8df':'#9b65f3';c.fillStyle=c.strokeStyle;
        c.lineWidth=1;c.setLineDash(z.hidden?[3,3]:[]);c.beginPath();c.moveTo(a,b);c.lineTo(e,f);c.stroke();c.setLineDash([]);
        if(e>=0&&e<=size.width)c.fillText(z.hidden?'H':'R',e,f+(z.side>0?12:-8));
      }
      for(const z of marks){
        const a=x(z.time),b=y(z.value);
        if(![a,b].every(Number.isFinite)||a<0||a>size.width)continue;
        const p=Math.max(6,Math.min(size.height-6,b+(z.side>0?8:-8)));
        c.fillStyle=z.color;c.beginPath();
        if(z.shape==='diamond'){c.moveTo(a,p-4);c.lineTo(a+4,p);c.lineTo(a,p+4);c.lineTo(a-4,p);c.closePath();}
        else if(z.shape==='triangle'){c.moveTo(a,p-4*z.side);c.lineTo(a+4,p+4*z.side);c.lineTo(a-4,p+4*z.side);c.closePath();}
        else c.arc(a,p,3,0,Math.PI*2);
        c.fill();
      }c.restore();
    });
  }})};
  return {paneViews:()=>[bandView,markView]};
}
function visualOscillators(curves,name,cutoff,divergences){
  const a=name==='Advanced RSI'?'Advanced RSI':name,b=name==='Advanced RSI'?'RSI MA':name==='Waves'?'Wave signal':'Mars signal';
  const info=pairedOscillator(curves[a],curves[b],cutoff);
  const marks=[];
  for(const z of info.crosses){
    // Local model thresholds only: docs illustrate names/symbols, not vendor
    // values. This is a plot annotation, not an executed signal.
    if(name==='Advanced RSI'&&(z.side>0?z.value>30:z.value<70))continue;
    if(name==='Waves'&&(z.side>0?z.value>-53:z.value<53))continue;
    const time=bucketData([[z.stamp,z.value]])[0]?.time;if(time==null)continue;
    const color=name==='Waves'?(z.side>0?'#f5d84d':'#e95ab7'):(z.side>0?'#4cc9e8':'#905bfa');
    if(marks.at(-1)?.time===time)marks.pop();
    marks.push({time,value:z.value,side:z.side,color,shape:name==='Advanced RSI'?'diamond':name==='Mars'?'triangle':'circle'});
  }
  const src=new Map((curves[a]||[]).filter(x=>x[0]<=cutoff&&Number.isFinite(x[1])));
  const divs=[];
  for(const x of divergences||[]){
    const [openA,,openB,,known,side,hidden]=x;
    if(!Number.isFinite(known)||known>cutoff||!src.has(openA+300)||!src.has(openB+300))continue;
    const rows=bucketData([[openA+300,src.get(openA+300)],[openB+300,src.get(openB+300)]]);
    if(rows.length===2)divs.push({a:rows[0].time,av:rows[0].value,b:rows[1].time,bv:rows[1].value,side,hidden});
  }
  return {...info,marks,divs};
}
const markerPanes=new Map();
let paneLayoutVersion=0;
function clearPanes(){
  paneLayoutVersion++;
  for(const plugin of markerPanes.values())plugin?.detach?.();
  markerPanes.clear();
  if(chart?.removeSeries)for(const x of oscillators.splice(0).reverse())chart.removeSeries(x);
}
function refreshOscillators(d){
  clearPanes();
  if(!chart?.removeSeries)return;
  const s=d.suite,curves={...s?.curves},samples=s?.visual?.samples||[];
  const cutoff=Math.min(state?.updated??Infinity,s?.chart_asof??Infinity);
  const visualModels=Object.fromEntries(['Advanced RSI','Mars','Waves'].map(name=>[name,visualOscillators(curves,name,cutoff,s?.visual?.divergences?.[name])]));
  curves['RSI hist']=visualModels['Advanced RSI'].hist;curves['Mars hist']=visualModels.Mars.hist;
  curves['Wave MoneyFlow']=(curves.Delta||[]).filter(x=>x[0]<=cutoff);
  // Q has only one local RSI model; center the existing series around 50
  // for display, never fabricate the original product's second RSI.
  for(const key of ['Q RSI','Q','Q EMA100'])curves[key]=(curves[key]||[])
    .filter(x=>x[0]<=cutoff&&Number.isFinite(x[1])).map(([t,v])=>[t,v-50]);
  curves['Q centered hist']=(curves['Q RSI']||[]).slice();
  const names=['LONG','SHORT','vs BTC','Ранг','Ширина','Згода','Відхилення ATR','OI Z','Сезонність','Perp','Spot'];
  names.forEach((key,i)=>{curves[key]=samples.map(x=>[x[0],x[i+1]])});
  const L=LightweightCharts;
  const active=new Set([...pins,indicatorChoice].filter(k=>Object.hasOwn(paneMap,k)));
  if(layers.has('volume'))active.add('Обсяг');
  if(layers.has('money'))active.add('Потік');
  if(layers.has('actual'))active.add('Фактична Δ');
  const labels=[],heights=[];let pane=0;
  for(const name of active){
    const keys=name==='Five Elements'&&!curves['Volume Z']?['Basis']:paneMap[name]||({'Обсяг':['M5 volume'],'Потік':['Delta'],'Фактична Δ':['Perp','CVD']})[name];
    let added=0,visibleBar=null;const values=[];
    for(const [i,key] of keys.entries()){
      const isSample=names.includes(key)||key==='OI'||key.endsWith(' Z');
      const series=curves[key]||[];
      const tail=['Five Elements','Squeeze'].includes(name)&&key.endsWith(' Z')?series.slice(1+series.findLastIndex(x=>x[1]==null)):series;
      const data=bucketData(tail,!isSample);
      if(!data.length)continue;
      if(!added++){pane++;heights.push(name===indicatorChoice?166:108);}
      visibleBar=Math.max(visibleBar??0,data.at(-1).time);
      const palette={'Advanced RSI':'#4cc9e8','RSI MA':'#9257fa','Mars':'#4cc9e8','Mars signal':'#9257fa','Waves':'#4cc9e8','Wave signal':'#9b65f3','RSI hist':'#4cc9e8','Mars hist':'#4cc9e8','Wave MoneyFlow':'#5bb6aa','Q centered hist':'#51c8df','MFI':'#d9b479','LONG':'#58d6ae','SHORT':'#ff839a'};
      const color=palette[key]||['#76ccdb','#e0b77a','#ee859b','#ab95ed','#77d8a2'][i];
      const hist=['M5 proxy','M5 volume','Delta','Perp','Spot','M1 proxy14','Згода','RSI hist','Mars hist','Wave MoneyFlow','Q centered hist'].includes(key);
      const label=({'Volume Z':'Обсяг Z','Delta Z':'Δ угод Z','Open interest Z':'OI Z','Basis Z':'Базис Z','USDC Z':'USDC Z','M5 proxy':'Δ оц. M5','M1 proxy14':'Δ14 оц. M1','M5 volume':'Обсяг M5','Delta':'Потік оц. M5','Wave signal':'Сигнал','Wave MoneyFlow':'MoneyFlow · оц. M5','RSI hist':'RSI − MA','Mars hist':'MA − сигнал','Q centered hist':'RSI − 50 · лок.','Ultimate':'Потік M5','Bender':'EMA потоку','Basis':'Базис %','Perp':'Δ Perp','Spot':'Δ Spot'})[key]||key;
      const opts={color,lineWidth:1,priceLineVisible:false,lastValueVisible:true,title:label,
        priceFormat:{type:'price',precision:Math.abs(data.at(-1).value)<1?4:2,minMove:Math.abs(data.at(-1).value)<1?.0001:.01},
        pointMarkersVisible:data.length<=3||key==='Spot',pointMarkersRadius:2};
      const item=chart.addSeries(hist&&key!=='Spot'?L.HistogramSeries:L.LineSeries,opts,pane);
      const points=hist?data.map((x,j)=>({...x,color:key==='M5 volume'?'#718ca7aa':
        ['RSI hist','Mars hist','Q centered hist'].includes(key)?(x.value>=0?'#4cc9e8':'#9257fa')+(j&&Math.abs(x.value)<Math.abs(data[j-1].value)?'60':'d0'):
        x.value>=0?'#52ba9bba':'#da7889ba'})):data;
      if(name==='Q'&&(key==='Q EMA100'||key==='Q RSI')){
        for(let j=1;j<points.length;j++){
          const falling=points[j].value<points[j-1].value;
          points[j].color=key==='Q EMA100'?(falling?'#ed8797':'#51cb9b'):(falling?'#fca85a':'#e8efff');
        }
      }
      item.setData(points);oscillators.push(item);
      if(name==='Q'&&key==='Q EMA100'&&L.createSeriesMarkers){
        const stamps=new Set(data.map(x=>x.time));
        const marks=bucketData(curves['Q crosses']||[]).filter(x=>stamps.has(x.time)).map(x=>({
          time:x.time,position:x.value>0?'belowBar':'aboveBar',color:x.value>0?'#5bbcff':'#bd97ff',
          shape:x.value>0?'arrowUp':'arrowDown',size:.6}));
        markerPanes.set(item,L.createSeriesMarkers(item,marks));
      }
      values.push(label+' '+fmt(data.at(-1).value,4));
      if(!i&&name==='Squeeze'){
        for(const price of [-4,-3,-2,0,2,3,4])item.createPriceLine({price,color:'#8398ac66',lineWidth:1,lineStyle:L.LineStyle.Dotted,axisLabelVisible:false});
      }
      if(name==='Q'&&key==='Q RSI'){
        for(const price of [-20,0,20])item.createPriceLine({price,color:'#8398ac88',lineWidth:1,lineStyle:L.LineStyle.Dotted,axisLabelVisible:false});
      }
      if((name==='Advanced RSI'&&key==='Advanced RSI')||(name==='Mars'&&key==='Mars')||(name==='Waves'&&key==='Waves')){
        const band=name==='Waves'?[-53,53]:[30,70];
        for(const price of [band[0],name==='Waves'?0:50,band[1]])item.createPriceLine({price,color:'#8398ac88',lineWidth:1,lineStyle:L.LineStyle.Dotted,axisLabelVisible:false});
        item.attachPrimitive?.(oscPrimitive(item,band,visualModels[name].marks,visualModels[name].divs));
      }
      if(name==='Engine'&&key==='LONG'){
        const threshold=state?.limits?.readiness;
        if(Number.isFinite(threshold))item.createPriceLine({price:threshold,color:'#b7c7df88',lineWidth:1,lineStyle:L.LineStyle.Dotted,axisLabelVisible:true,title:'READY'});
      }
      if(name==='Five Elements'&&i===0&&key.endsWith(' Z'))item.createPriceLine({price:0,color:'#a3b8da88',lineWidth:1,lineStyle:L.LineStyle.Dotted,axisLabelVisible:false});

    }
    labels.push(name+(visibleBar!=null?' · видимий бар '+date(visibleBar):'')+' · '+(values.join(' / ')||'бракує даних'));
  }
  const paneEl=$('pane-values');
  if(paneEl)paneEl.textContent=labels.join('   ·   ');
  $('ms-chart').style.setProperty('--panes',String(pane));
  $('ms-chart').style.setProperty('--pane-total',heights.reduce((a,b)=>a+b,0)+'px');
  // ResizeObserver may still be applying the new CSS height; assigning
  // pane proportions against the OLD height can shrink candles to a strip.
  // Wait two frames, and discard stale layout callbacks after rapid changes.
  const version=++paneLayoutVersion;
  const place=()=>{
    if(version!==paneLayoutVersion)return;
    const all=chart.panes?.()||[],total=$('ms-chart').clientHeight||0;
    if(all.length!==pane+1||!total)return;
    const sum=heights.reduce((a,b)=>a+b,0),factor=sum?Math.min(1,Math.max(60,total-320)/sum):1;
    for(let i=1;i<=pane;i++)all[i]?.setHeight?.(Math.max(50,Math.round(heights[i-1]*factor)));
  };
  if(typeof requestAnimationFrame==='function')requestAnimationFrame(()=>requestAnimationFrame(place));else place();
}
function refreshIndicatorContext(d){
  const target=$('indicator-context');
  if(!target||typeof document.createElement!=='function')return;
  target.replaceChildren();
  const name=indicatorChoice,module=d.suite?.modules?.[name],m=module?.metrics;
  if(!m)return;
  function table(title,headers,rows){
    if(!rows.length)return;
    const wrap=document.createElement('section');wrap.className='moon-chart-context-card';
    const label=document.createElement('strong');
    const stamp=['Engine','Five Elements'].includes(name)?d.suite?.visual?.samples?.at(-1)?.[0]:module?.asof;
    label.textContent=title+(Number.isFinite(stamp)?' · '+date(stamp):'');wrap.append(label);
    const t=document.createElement('table'),head=document.createElement('thead'),hr=document.createElement('tr');
    for(const x of headers){const th=document.createElement('th');th.textContent=x;hr.append(th);}head.append(hr);t.append(head);
    const body=document.createElement('tbody');
    for(const row of rows){const tr=document.createElement('tr');for(const cell of row){
      const td=document.createElement('td'),obj=cell&&typeof cell==='object'?cell:{text:cell};
      td.textContent=obj.text??'—';if(['up','down','unknown'].includes(obj.tone))td.className='moon-context-'+obj.tone;tr.append(td);
    }body.append(tr);}t.append(body);wrap.append(t);target.append(wrap);
  }
  const val=(v,places=2)=>({text:fmt(v,places),tone:Number.isFinite(v)?(v>0?'up':v<0?'down':''):'unknown'});
  const absolute=(v,places=2)=>({text:fmt(v,places),tone:Number.isFinite(v)?'':'unknown'});
  const status=v=>({text:v===true?'✓':v===false?'×':'—',tone:v===true?'up':v===false?'down':'unknown'});
  if(name==='Engine'){
    const e=d.engine||{},sc=d.scenario,threshold=state?.limits?.readiness;
    table('Engine · поточний зріз',['LONG','SHORT','READY · модель','PAPER'],[[
      {text:Number.isFinite(e.long)?fmt(e.long)+'%':'—',tone:'up'},
      {text:Number.isFinite(e.short)?fmt(e.short)+'%':'—',tone:'down'},
      {text:e.ready===true?'так':e.ready===false?'ні':'—',tone:e.ready===true?'up':'unknown'},d.status||'—']]);
    const l=e.sides?.['1']?.votes||{},r=e.sides?.['-1']?.votes||{};
    const votes=[...new Set([...Object.keys(l),...Object.keys(r)])],half=Math.ceil(votes.length/2);
    const vr=k=>k==null?['','','']:[k,status(l[k]),status(r[k])];
    table('Умови голосування'+(Number.isFinite(threshold)?' · поріг '+threshold+'%':''),['Модуль','L','S','Модуль','L','S'],
      votes.slice(0,half).map((k,i)=>[...vr(k),...vr(votes[i+half])]));
    if(sc)table('Фактичний стан сетапу',['Система','Сімейство','Етап','Готовність'],
      [[sc.strategy_id,sc.signal_family,sc.current_state,status(sc.watch_ready)]]);
  }else if(name==='Five Elements'){
    const keys=[['delta','Δ',m.delta],['volume','Обсяг',m.vol],['oi','OI',m.oi],['basis','Базис',m.basis],['stable','USDC',m.stable]];
    table('Five Elements · локальні дані',['Фактор','Значення','Z'],keys.map(([key,title,raw])=>[title,['volume','stable'].includes(key)?absolute(raw,4):val(raw,4),val(m.z?.[key],2)]));
    table('Покриття · не сигнал входу',['Числові фактори','Потік','PAPER'],[[
      Number.isFinite(m.research_v2?.coverage)?m.research_v2.coverage+'/5':'—',d.entry_flow?.source||'—',d.status||'—']]);
  }else if(name==='Waves'||name==='Mars'){
    const frames=m.research_v2?.frames||{};
    table(name+' · закриті таймфрейми',['TF',name==='Waves'?'Хвиля':'MA','Сигнал','Різниця'],
      ['M1','M5','M15','H1','H4','D1'].map(k=>{const f=frames[k]||{},a=name==='Waves'?f.wave:f.ma;
        return [k,val(a),val(f.signal),val(Number.isFinite(a)&&Number.isFinite(f.signal)?a-f.signal:null)];}));
  }else if(name==='Advanced RSI'){
    table('Advanced RSI · локальна M5',['RSI','MA','RSI − MA'],[[absolute(m.rsi),absolute(m.ma),val(m.hist)]]);
  }else if(name==='Avenger'){
    const price=d.price,avg=d.trend?.avg,vwap=d.vwap?.anchors?.D;
    const dist=v=>Number.isFinite(v)&&v>0&&Number.isFinite(price)?100*(price-v)/v:null;
    table('Avenger · дистанція від рівнів',['Рівень','Ціна','Відстань %'],
      [['AVG 100',absolute(avg,5),val(dist(avg))],['D VWAP',absolute(vwap,5),val(dist(vwap))]]);
  }else if(name==='Advanced Open Interest'){
    const tag={LONG_ENTER:'Long Enter',SHORT_ENTER:'Short Enter',LONG_CLOSE:'Long Close',SHORT_CLOSE:'Short Close',NEUTRAL:'Нейтрально'}[m.tag]||'—';
    table('OI · зміна між фактичними зрізами',['Ціна %','OI %','Стан'],
      [[val(m.price_pct),val(m.oi_pct),m.valid?tag:'—']]);
    table('Обсяг · свічкова оцінка',['Купівля','Продаж','Δ'],[[absolute(m.up,3),absolute(m.down,3),val(m.delta,3)]]);
  }else if(name==='Channel'){
    const ch=d.suite?.channel;
    if(ch)table('Channel · закриті M15',['LOC','VAH','VAL','Пробій'],[[absolute(ch.LOC,5),absolute(ch.VAH,5),absolute(ch.VAL,5),({POTENTIAL:'можливий',CONFIRMED:'підтверджено',INSIDE:'всередині',CANCEL:'скасовано'})[ch.breakout]||'—']]);
  }
}
function drawSuite(ctx,size){
  const d=visualRow,s=d?.suite;if(!s||!bars.length)return;
  const ts=chart.timeScale(),seconds=times[tf][1];
  // Convert the real timestamps to the bar coordinates in the current zoom.
  // Interpolate outside the loaded interval, then clip to the pane.
  const x=t=>{
    if(!Number.isFinite(t))return null;
    const bucket=Math.floor(t/seconds)*seconds;
    const direct=ts.timeToCoordinate?.(bucket);
    const spacing=ts.options?.().barSpacing||11;
    if(direct!=null)return direct+(t-bucket)/seconds*spacing;
    const first=bars[0][0],last=bars.at(-1)[0];
    if(t>=first&&t<last)return null;
    const ref=t<first?first:last;
    const base=ts.timeToCoordinate?.(ref);
    return base==null?null:base+(t-ref)/seconds*spacing;
  };
  const y=v=>Number.isFinite(v)?series.priceToCoordinate(v):null;
  const valid=(...a)=>a.every(Number.isFinite);
  function segment(t1,v1,t2,v2,color,dash=false){
    const a=x(t1),b=y(v1),c=x(t2),e=y(v2);if(!valid(a,b,c,e))return;
    if(Math.max(Math.abs(a),Math.abs(b),Math.abs(c),Math.abs(e))>10000)return;
    if((a<0&&c<0)||(a>size.width&&c>size.width)||(b<0&&e<0)||(b>size.height&&e>size.height))return;
    ctx.strokeStyle=color;ctx.lineWidth=.8;ctx.setLineDash(dash?[3,4]:[]);
    ctx.beginPath();ctx.moveTo(a,b);ctx.lineTo(c,e);ctx.stroke();ctx.setLineDash([]);
  }
  function box(t1,t2,lo,hi,color,caption,fillAlpha='16'){
    const a=x(t1),b=x(t2),c=y(lo),e=y(hi);if(!valid(a,b,c,e))return;
    const left=Math.max(0,Math.min(a,b)),right=Math.min(size.width,Math.max(a,b));
    const top=Math.max(0,Math.min(c,e)),bottom=Math.min(size.height,Math.max(c,e));
    if(right<=left||bottom<=top)return;
    ctx.fillStyle=color+fillAlpha;ctx.strokeStyle=color+'70';ctx.lineWidth=.8;
    ctx.fillRect(left,top,right-left,Math.max(1,bottom-top));ctx.strokeRect(left+.5,top+.5,right-left-1,Math.max(1,bottom-top)-1);
    if(caption&&right-left>45){ctx.fillStyle=color;ctx.font='10px sans-serif';ctx.fillText(caption,left+4,top+12);}
  }
  const last=bars.at(-1)[0],future=last+seconds*8;
  const recent=bars[Math.max(0,bars.length-40)][0];
  const chosen=chartPlan(d,visualPosition),m=s.modules[indicatorChoice];
  if(layers.has('trade')&&!visualPosition&&d.scenario){
    const a=d.scenario,z=a.zone;
    box(a.created_at,Math.min(future,a.expires_at),z.lo,z.hi,'#c5cbd6',a.strategy_id+' '+a.signal_family);
    segment(a.created_at,a.invalidation_level,Math.min(future,a.expires_at),a.invalidation_level,'#ed9b48',true);
  }
  if(layers.has('trade')&&chosen){
    const begin=visualPosition?.opened||(chosen.trigger_bar+60)||s.chart_asof;
    box(begin,future,chosen.entry,chosen.tp,'#10b981','TP','18');
    box(begin,future,chosen.entry,chosen.sl,'#e11d48','SL','18');
    segment(begin,chosen.entry,future,chosen.entry,'#f0b429',false);
  }
  if((layers.has('structure')||['Grid','ABC','Engine','Zen'].includes(indicatorChoice)||layers.has('trade'))&&chosen?.geometry){
    const g=chosen.geometry,pts=g.points||[];
    const shade='#80acd6';
    const marker=(price,start,text,color,dash=true)=>{
      if(!Number.isFinite(price)||!Number.isFinite(start))return;
      segment(start,price,future,price,color,dash);
      const yy=y(price),xx=x(future);
      if(valid(yy,xx)&&yy>=0&&yy<=size.height){ctx.fillStyle=color;ctx.font='10px sans-serif';ctx.fillText(text,Math.max(4,Math.min(size.width-92,xx-62)),yy-3);}
    };
    if(pts.length>=3&&indicatorChoice==='ABC'){
      const b=pts[2],ratios=[1,1.272,1.618],targets=g.targets||[];
      marker(b[1],b[0],'BASE 0.0',shade);
      // Extra Fibonacci ratios are visual reference only, projected from
      // already-selected X/A/B. They never enter the PAPER order plan.
      const delta=pts[1][1]-pts[0][1];
      if(Number.isFinite(delta)&&delta!==0){
        for(const ratio of [.146,.236,.382,.5,.618,.65,.786])marker(b[1]+delta*ratio,b[0],'ABC '+ratio,'#86a9c8');
        box(b[0],future,Math.min(b[1]+delta*.618,b[1]+delta*.65),Math.max(b[1]+delta*.618,b[1]+delta*.65),'#e8be60','Golden Pocket · довідк.','36');
      }
      targets.forEach((price,i)=>marker(price,b[0],'ABC '+(ratios[i]??'ціль'),'#75c6b7'));
      if(targets.length>=2&&targets.slice(0,2).every(Number.isFinite))box(b[0],future,Math.min(...targets.slice(0,2)),Math.max(...targets.slice(0,2)),'#58bca3','Цільова проєкція','24');
    }
    if(pts.length>=2&&indicatorChoice==='Grid'){
      const grid=g.grid||[],ratios=[.382,.5,.618],A=pts[1],X=pts[0];
      grid.forEach((price,i)=>marker(price,A[0],'Grid '+(ratios[i]??'рівень'),shade));
      const delta=A[1]-X[1];
      if(Number.isFinite(delta)&&delta!==0&&grid.length>=3&&Number.isFinite(grid[2])){
        const ref65=A[1]-delta*.65;
        marker(ref65,A[0],'Grid .65 · довідк.','#e8be60');
        box(A[0],future,Math.min(grid[2],ref65),Math.max(grid[2],ref65),'#e8be60','Golden Pocket · довідк.','36');
      }
    }
    for(let i=1;i<pts.length;i++)segment(pts[i-1][0],pts[i-1][1],pts[i][0],pts[i][1],shade);
    for(const [t,v,k] of pts){const a=x(t),b=y(v);if(valid(a,b)){ctx.fillStyle=shade;ctx.font='11px sans-serif';ctx.fillText(k,a+4,b-5);}}
    if(!['Grid','ABC'].includes(indicatorChoice)&&g.grid?.length>=2&&pts.length>=2){
      const pocket=g.grid.slice(1),pivotTime=pts[1][0];
      box(pivotTime,future,Math.min(...pocket),Math.max(...pocket),'#3b82f6','Зона відкату','2e');
    }

  }
  function ribbon(t0,t1,lo,hi,shade){
    const a=x(t0),b=x(t1),c=y(lo[0]),e=y(hi[0]),f=y(lo[1]),g=y(hi[1]);
    if(!valid(a,b,c,e,f,g)||a>=b)return;
    ctx.beginPath();ctx.moveTo(a,c);ctx.lineTo(a,e);ctx.lineTo(b,g);ctx.lineTo(b,f);
    ctx.closePath();ctx.fillStyle=shade;ctx.fill();
  }
  const visual=s.visual||{},envelope=visual.channel;
  if((layers.has('channel')||indicatorChoice==='Channel')&&s.channel&&envelope){
    const ch=s.channel,{start,end,step,fit_end,upper,lower}=envelope;
    const at=(value,t)=>value+ch.slope*(t-end)/step;
    // Freeze the measured portion. Show the two excluded decision bars as projection.
    for(const [a,b,projected] of [[start,fit_end,false],[fit_end,Math.min(future,end+step*10),true]]){
      const run=v=>[at(v,a),at(v,b)];
      ribbon(a,b,run(lower),run(upper),projected?'#8fb4dc0b':'#8fb4dc16');
      ribbon(a,b,run(ch.VAL),run(ch.VAH),'#6a99d420');
      if(ch.Ditch)ribbon(a,b,run(ch.Ditch[0]),run(ch.Ditch[1]),'#ac86dc35');
      for(const [v,color,label] of [[upper,'#adc6df','Верх'],[lower,'#adc6df','Низ'],[ch.LOC,'#86e1d4','LOC'],[ch.VAH,'#729cda','VAH'],[ch.VAL,'#729cda','VAL']]){
        segment(a,at(v,a),b,at(v,b),color,projected);
        if(projected&&valid(x(b),y(at(v,b)))){ctx.fillStyle=color;ctx.font='10px sans-serif';ctx.fillText(label,Math.min(size.width-36,x(b)+3),y(at(v,b))-2);}
      }
    }
    for(const [t,anchor] of [[start,ch.a],[envelope.second,ch.b]]){
      const a=x(t),b=y(anchor[1]);if(!valid(a,b))continue;
      ctx.fillStyle='#c4dbf1';ctx.beginPath();ctx.arc(a,b,2.4,0,2*Math.PI);ctx.fill();ctx.fillText(anchor[2],a+4,b-6);
    }
  }
  if(layers.has('channel')||['Channel','Grid'].includes(indicatorChoice)){
    const cutoff=Math.min(state.updated,s.chart_asof??state.updated);
    const pivots=displayPivots(visual.tail?.M15,cutoff).slice(-14);
    const anchors=new Set(envelope&&s.channel?[envelope.start,envelope.second]:[]);
    for(const p of pivots){
      if(anchors.has(p.time)&&indicatorChoice==='Channel')continue;
      const a=x(p.time),b=y(p.price);
      if(!valid(a,b)||a<0||a>size.width||b<0||b>size.height)continue;
      ctx.fillStyle=p.tag.startsWith('H')?'#72d5bb':'#ef94a7';
      ctx.font='10px sans-serif';ctx.fillText(p.tag,a+3,b+(p.high?-8:12));
    }
    if(envelope&&s.channel&&['POTENTIAL','CONFIRMED'].includes(s.channel.breakout)&&[1,-1].includes(s.channel.side)){
      const t=envelope.end,candle=(visual.tail?.M15||[]).find(b=>b[0]===t&&b[0]+900<=cutoff);
      if(candle){
        const side=s.channel.side,a=x(t),v=y(side>0?candle[2]:candle[3]);
        const b=v+(side>0?-10:10),confirmed=s.channel.breakout==='CONFIRMED';
        if(valid(a,b)&&a>=0&&a<=size.width&&b>=5&&b<=size.height-5){
          ctx.strokeStyle=ctx.fillStyle=side>0?'#51dbaf':'#f06b86';ctx.lineWidth=1.3;
          ctx.beginPath();ctx.moveTo(a,b-5*side);ctx.lineTo(a-5,b+5*side);ctx.lineTo(a+5,b+5*side);ctx.closePath();
          if(confirmed)ctx.fill();else{ctx.setLineDash([2,2]);ctx.stroke();ctx.setLineDash([]);}
          ctx.font='10px sans-serif';ctx.fillText(confirmed?'Пробій':'Можливий',a+7,b+(side>0?-3:9));
        }
      }
    }
  }
  for(const [a,va,b,vb,confirmed,side,hidden] of visual.divergences?.[indicatorChoice]||[]){
    if(confirmed>state.updated)continue;
    const color=side>0?'#64ceab':'#f38aa1';
    segment(a,va,b,vb,color,hidden);
    const q=x(b),r=y(vb);if(!valid(q,r))continue;
    ctx.beginPath();ctx.arc(q,r,2.3,0,2*Math.PI);ctx.fillStyle=color;ctx.fill();
    ctx.fillText(hidden?'H':'R',q+5,r-6);
  }
  // H1 values are known only at the hourly close. Never place one at
  // the opening minute of that hour on an intraday chart.
  const stamp=t=>Math.floor((t-1)/seconds)*seconds;
  const history=[...new Map((visual.anchors||[]).map(a=>[stamp(a[0]),a])).values()];
  function curve(col,color){
    for(let i=1;i<history.length;i++){
      const a=history[i-1],b=history[i];
      if(!valid(a[col],b[col]))continue;
      if(col===1&&Math.floor((a[0]-1)/86400)!==Math.floor((b[0]-1)/86400))continue;
      segment(stamp(a[0]),a[col],stamp(b[0]),b[col],color);
    }
  }
  if(layers.has('base')||['Levels','Avenger','Multiverse'].includes(indicatorChoice))curve(1,'#c8a9e4');
  if(layers.has('avg')||indicatorChoice==='Avenger')curve(4,'#b5d5a2');
  if(layers.has('vein')||['Multiverse','Golden Vein','Zen'].includes(indicatorChoice)){
    curve(2,'#a398cf');curve(3,'#9588ba');curve(5,'#ebc782');
    for(let i=1;i<history.length;i++){
      const a=history[i-1],b=history[i];if(!valid(a[5],b[5],a[6],b[6]))continue;
      ribbon(stamp(a[0]),stamp(b[0]),[a[5]-a[6],b[5]-b[6]],[a[5]+a[6],b[5]+b[6]],'#e4bf7016');
    }
  }
  if(indicatorChoice==='Doji'&&m?.metrics?.active){
    const t=s.chart_asof-300,bar=visual.tail?.M5?.find(v=>v[0]===t);
    if(bar&&valid(x(t),y(bar[2]))){ctx.fillStyle='#d8e6ff';ctx.fillText('◆ Doji',x(t),y(bar[2])-8);}
  }
  if(layers.has('fvg')||indicatorChoice==='Avenger')for(const z of visual.gaps||[])box(z.start,future,z.remaining_lo??z.lo,z.remaining_hi??z.hi,z.side>0?'#0ea5e9':'#a855f7','FVG'+(z.mitigation?' '+Math.round(100*z.mitigation)+'%':''));
  if(layers.has('blocks')||['Heavy Delta','Platinum'].includes(indicatorChoice))for(const z of visual.blocks||[])box(z.start,future,z.lo,z.hi,z.side>0?'#38bdf8':'#f43f5e','OB');
  if(layers.has('sessions')||indicatorChoice==='Sessions'){
    for(const [k,t] of Object.entries(s.session_bounds||{})){
      const v=d.engine?.sessions?.[k];
      const l=x(t[0]),r=x(t[1]);if(valid(l,r)){ctx.fillStyle='#91a5bd0c';ctx.fillRect(l,0,r-l,size.height);}
      if(v)box(t[0],t[1],v[0],v[4],{ASIA:'#85a9ed',EU:'#b9a4ec',US:'#f0be83'}[k],k);
    }
  }
  if(layers.has('distribution')||indicatorChoice==='Swing Volume Profile'){
    const bins=s.volume_profile||[],max=Math.max(1,...bins.map(v=>v[1]));
    const binStep=bins.length>1?Math.max(1,Math.abs((y(bins[1][0])||0)-(y(bins[0][0])||0))):4;
    for(let i=0;i<bins.length;i++){
      const [v,vol,delta]=bins[i],a=y(v);
      const next=i+1<bins.length?y(bins[i+1][0]):a-binStep;
      if(!valid(a,next))continue;
      const w=Math.min(size.width*.22,size.width*.22*vol/max);
      ctx.fillStyle=delta>=0?'#4a9b9c55':'#a35f7955';
      ctx.fillRect(size.width-w,a-binStep/2,w,Math.max(1,binStep-1));
    }
  }
  const snapCurve=raw=>{
    const m=new Map();
    for(const [t,v] of raw||[])if(Number.isFinite(t)&&Number.isFinite(v))m.set(Math.floor((t-1)/seconds)*seconds,v);
    return [...m].sort((a,b)=>a[0]-b[0]);
  };
  if(indicatorChoice==='Haze'&&m?.available&&s.curves){
    const ca=snapCurve(s.curves['Haze Cloud A']),cb=snapCurve(s.curves['Haze Cloud B']),offset=(m.metrics.shift||0)*300;
    const n=Math.min(ca.length,cb.length);
    for(let i=1;i<n;i++){
      const a=x(ca[i-1][0]+offset),b=x(ca[i][0]+offset),y1=y(ca[i-1][1]),y2=y(ca[i][1]),y3=y(cb[i][1]),y4=y(cb[i-1][1]);
      if(valid(a,b,y1,y2,y3,y4)&&b>=0&&a<=size.width){
        ctx.fillStyle=ca[i][1]>=cb[i][1]?'#53bda021':'#cc819321';
        ctx.beginPath();ctx.moveTo(a,y1);ctx.lineTo(b,y2);ctx.lineTo(b,y3);ctx.lineTo(a,y4);ctx.closePath();ctx.fill();
      }
    }
    for(const [name,color] of [['Haze Con','#76d2bc'],['Haze Mean','#d9b479']]){
      const c=snapCurve(s.curves[name]);for(let i=1;i<c.length;i++)segment(c[i-1][0],c[i-1][1],c[i][0],c[i][1],color);
    }
  }
  if(indicatorChoice==='Heavy Delta'&&s.curves){
    for(const [name,color] of Object.entries({MA13:'#65dbbd',MA21:'#64b6f0',EMA50:'#e9bf6f',EMA200:'#ef86a1'})){
      const c=snapCurve(s.curves['Heavy '+name]);
      for(let i=1;i<c.length;i++)segment(c[i-1][0],c[i-1][1],c[i][0],c[i][1],color);
    }
  }
  if(indicatorChoice==='Avenger'&&s.curves){
    for(const [name,color] of [['Avenger швидка','#76d2bc'],['Avenger повільна','#d9b479']]){
      const c=snapCurve(s.curves[name]);for(let i=1;i<c.length;i++)segment(c[i-1][0],c[i-1][1],c[i][0],c[i][1],color);
    }
  }
  if(['Boxer','Ranger'].includes(indicatorChoice)&&m?.available){
    for(const [key,v] of Object.entries(m.metrics))if(Array.isArray(v)&&v.length===3)box(recent,future,v[0],v[2],'#8f9dcf',key+' · VWAP');
  }
}
function fillZones(){
  const view={zOrder:()=>'bottom',renderer:()=>({
    draw(target){
      target.useMediaCoordinateSpace(({context:ctx,mediaSize:size})=>{
        ctx.save();
        for(const {lo,hi,color} of zones){
          const a=series.priceToCoordinate(lo),b=series.priceToCoordinate(hi);
          if(a==null||b==null)continue;
          ctx.fillStyle=color+'24';
          ctx.fillRect(0,Math.min(a,b),size.width,Math.max(1,Math.abs(a-b)));
        }
        drawSuite(ctx,size);
        ctx.restore();
      });
    }
  })};
  return {paneViews:()=>[view]};
}
function selectors(d){
  const profile=d.profile.naked.filter(x=>x.unit===period&&x.name==='nPOC').reverse();
  $('period').hidden=!layers.has('profile')&&indicatorChoice!=='Control';
  $('historical').hidden=!layers.has('profile')||!profile.length;
  $('historical').innerHTML=profile.map((x,i)=>'<option value="'+i+'">nPOC/VA · '+date(x.start).split(',')[0]+'</option>').join('');
  profileIndex=Math.min(profileIndex,Math.max(0,profile.length-1));
  $('historical').value=String(profileIndex);
  $('pastVwap').hidden=!layers.has('base');
  $('pastVwap').innerHTML='<option value="-1">Історія VWAP</option>'+d.vwap.history.map((x,i)=>'<option value="'+i+'">VWAP '+fmt(x.price)+'</option>').reverse().join('');
  $('pastVwap').value=String(vwapIndex);
  const selector=$('indicator-select');
  if(selector){
    selector.innerHTML='<option value="">Індикатор…</option>'+Object.keys(d.suite?.modules||{}).map(x=>'<option>'+x+'</option>').join('');
    selector.value=indicatorChoice;
    const pin=$('pin-pane');
    if(pin){
      pin.disabled=!Object.hasOwn(paneMap,indicatorChoice)||(pins.size>=2&&!pins.has(indicatorChoice));
      pin.textContent=pins.has(indicatorChoice)?'Відкріпити':'Закріпити';
      pin.setAttribute('aria-pressed',pins.has(indicatorChoice));
    }
  }
}
function redrawLayers(){
  saveOptions();drawnState=null;
  if(state){selectors(state.rows[selected]);paint(false,true);if(chart)chart.priceScale('right').applyOptions({autoScale:true});}
}
const kyiv=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const kyivDay=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',day:'2-digit',month:'2-digit'});
let paintedMarkerState,paintedTrade,paintedBar,paintedIndicator,markers,chart,series,drawnKey,drawnState,priceLines=[],rangeLevels=[],lastBar,hover,hasHistory=false;
const candle=([time,open,high,low,close])=>({time,open,high,low,close});
function info(b){
  const display=x=>fmt(x,Math.min(10,(useHA?2:0)+Math.ceil(-Math.log10(state?.rows?.[selected]?.quote?.tick||.0001))));
  if(b)$('ohlc').textContent=(useHA?'HA · ':'')+date(b.time)+' Київ · O '+display(b.open)+' H '+display(b.high)+' L '+display(b.low)+' C '+display(b.close);
}
function home(){
  if(!chart)return;
  chart.priceScale('right').applyOptions({autoScale:true});
  chart.timeScale().applyOptions({barSpacing:Math.max(5,Math.min(15,$('ms-chart').clientWidth/95)),rightOffset:12});
  chart.timeScale().scrollToPosition(12,false);
}
function mount(){
  const L=LightweightCharts;
  $('ms-chart').textContent='';
  chart=L.createChart($('ms-chart'),{
    autoSize:true,layout:{background:{type:L.ColorType.Solid,color:'#090b10'},textColor:'#abb5ce',fontSize:12},
    grid:{vertLines:{color:'#171f2d'},horzLines:{color:'#202938'}},
    rightPriceScale:{minimumWidth:85,alignLabels:true,scaleMargins:{top:.15,bottom:.14},borderColor:'#343b52'},
    timeScale:{timeVisible:true,secondsVisible:false,rightOffset:12,barSpacing:11,borderColor:'#343b52',
      tickMarkFormatter:(t,type)=>type<=2?kyivDay.format(t*1000):kyiv.format(t*1000)},
    localization:{locale:'uk-UA',timeFormatter:t=>date(t)+' Київ'},
    crosshair:{mode:L.CrosshairMode.Normal},
    handleScale:{axisPressedMouseMove:{time:true,price:true},axisDoubleClickReset:true,mouseWheel:true,pinch:true},
    handleScroll:{mouseWheel:true,pressedMouseMove:true,horzTouchDrag:true,vertTouchDrag:true}
  });
  series=chart.addSeries(L.CandlestickSeries,{
    upColor:'#20ce9e',downColor:'#f05778',wickUpColor:'#20ce9e',wickDownColor:'#f05778',borderVisible:false,
    lastValueVisible:true,priceLineVisible:true,priceLineWidth:1,priceLineColor:'#e2e8f0',
    priceLineStyle:L.LineStyle.Dashed,priceLineSource:L.PriceLineSource.LastBar,
    autoscaleInfoProvider:base=>{
      const original=base();
      if(!original?.priceRange)return original;
      const r=original.priceRange;
      return {...original,priceRange:{minValue:Math.min(r.minValue,...rangeLevels),maxValue:Math.max(r.maxValue,...rangeLevels)}};
    }
  });
  series.attachPrimitive(fillZones());
  chart.subscribeCrosshairMove(e=>{
    hover=e.seriesData.get(series);
    info(hover||lastBar);
  });
}
function paint(history=false,overlayOnly=false){
  if(!state||!bars.length)return;
  if(typeof LightweightCharts==='undefined'){
    $('ms-chart').textContent='Не вдалося завантажити TradingView Lightweight Charts';
    return;
  }
  if(!chart)mount();
  const d=state.rows[selected],key=selected+tf;
  const changed=key!==drawnKey;
  const refresh=changed||state!==drawnState;
  if(refresh){
    const tick=d.quote?.tick||.0001;
    series.applyOptions({priceFormat:{type:'price',minMove:tick,precision:Math.max(0,Math.ceil(-Math.log10(tick)))}});
    const p=state.positions[selected]||null;
    const {lines:list,areas}=levelSet(d,p);
    visualRow=d;visualPosition=p;
    // Only scale to actual visible candles and active trade geometry. Distant
    // reference levels should not flatten all candles.
    zones=areas.filter(a=>!a.title.startsWith('FVG '));
    const rangePlan=p||(d.status==='READY'?chartPlan(d,null):null);
    rangeLevels=rangePlan&&layers.has('trade')?[rangePlan.entry,rangePlan.sl,rangePlan.tp].filter(Number.isFinite):[];
    const note=$('setup-caption');
    const candidate=chartPlan(d,p);
    if(note)note.textContent=layers.has('trade')&&candidate?[
      state.positions[selected]?'Активна угода':d.status==='READY'?'Підтверджений план':'Кандидат · вхід не виконано',
      candidate.system||candidate.signal?.system||'',direction(candidate.side),
      candidate.family||candidate.signal?.family||'', 'Вхід '+fmt(candidate.entry),
      'SL '+fmt(candidate.sl),'TP '+fmt(candidate.tp),candidate.net_rr!=null?'RR '+fmt(candidate.net_rr,2):'',
      'Ризик '+amt(candidate.risk_usdt??candidate.risk)+' USDT',candidate.reward_usdt!=null?'План +'+fmt(candidate.reward_usdt,2)+' USDT':'',!p&&d.reason?explain(d)[1]:''].filter(Boolean).join(' · '):'';
    const cap=$('indicator-caption'),m=d.suite?.modules?.[indicatorChoice];
    if(cap){
      const ch=d.suite?.channel,showChannel=layers.has('channel')||indicatorChoice==='Channel';
      const caption=m?[indicatorChoice,m.partial?'часткова модель':'адаптація',m.role,
        !m.available?'бракує даних':m.side?direction(m.side):'нейтрально']:[];
      if(showChannel)caption.push(ch&&d.suite?.visual?.channel?
        'M15 · межі за тінями · VA 70% · LOC '+fmt(ch.LOC)+' · пунктир від кінця вибірки · '+({INSIDE:'у зоні',CONFIRMED:'пробій підтверджено',CANCEL:'пробій скасовано',POTENTIAL:'можливий пробій'}[ch.breakout]||''):
        'M15 · немає підтвердженої пари опор');
      if(['Grid','ABC'].includes(indicatorChoice))caption.push(candidate?.geometry?'Fibonacci · довідкова розмітка, не SL/TP':'немає підтвердженої геометрії');
      if(indicatorChoice==='Channel'&&d.suite?.channel?.Ditch)caption.push('Ditch '+d.suite.channel.Ditch.map(x=>fmt(x)).join('–'));
      if(indicatorChoice==='Channel')caption.push('△ можливий / ▲ підтверджений · HH/HL/LH/LL · біни обсягу каналу недоступні');
      if(indicatorChoice==='Haze')caption.push('хмара +30 M5');
      if(indicatorChoice==='Golden Vein')caption.push('композит за H1 · ±1σ');
      if(indicatorChoice==='Doji'){
        const ok=m?.metrics?.research_v2?.confirmed;
        caption.push(!m?.metrics?.active?'немає активного Doji M5':ok?'Doji M5 · розворот Δ підтверджено':ok===false?'Doji M5 · без розвороту Δ':'Doji M5 · бракує угод');
      }
      if(indicatorChoice==='Q')caption.push('одна локальна модель RSI − 50 · EMA 100 · друга модель оригіналу недоступна');
      if(indicatorChoice==='Heavy Delta'){
        const names=['MA13','MA21','EMA50','EMA200'].filter(key=>d.suite.curves?.['Heavy '+key]?.length);
        if(names.length)caption.push('M5 · '+names.join(' / '));
      }
      if(indicatorChoice==='Detector'){
        const v=m?.metrics?.research_v2?.volume;
        for(const [key,title] of [['perp','Ф’ючерси'],['spot','Спот'],['total','Разом']]){
          if(v?.[key])caption.push(title+' M1 · купівля '+fmt(v[key][0],3)+' · продаж '+fmt(v[key][1],3));
        }
        if(!v?.total)caption.push('немає повної пари');
      }
      if(indicatorChoice==='Advanced RSI')caption.push('ромби перетину в зонах 30/70 · R/H · гістограма RSI−MA');
      if(indicatorChoice==='Mars')caption.push('MA−сигнал · трикутники перетину · R/H');
      if(indicatorChoice==='Waves')caption.push('крайні зони ±53 · MoneyFlow оцінка M5');
      if(indicatorChoice==='Waves'&&m?.metrics?.mfi_change!=null)caption.push('Зміна MFI '+fmt(m.metrics.mfi_change,2));
      if(indicatorChoice==='Squeeze'&&m)caption.push('Базис Z і Δ угод Z · на час рішення',
        m.metrics.z_pair?.cross===1?'Базис перетнув Δ вгору':m.metrics.z_pair?.cross===-1?'Базис перетнув Δ вниз':
        m.metrics.z_pair?.spread==null?'немає повної пари':'різниця Z '+fmt(m.metrics.z_pair.spread,2));
      if(indicatorChoice==='Dominator'&&m?.metrics.research_v2){
        const r=m.metrics.research_v2;
        caption.push('До BTC за 24 год '+(r.rolling24_relative==null?'—':fmt(r.rolling24_relative,2)+' в.п.')+
          ' · від відкриття UTC до закриття H1 '+(r.session_pct==null?'—':fmt(r.session_pct,2)+'%')+' · ринкова частка невідома');
      }
      if(indicatorChoice==='Ultimate'&&m?.metrics.mtf){
        caption.push('Оцінка '+Object.entries(m.metrics.mtf).map(([k,v])=>k+' '+fmt(v,2)).join(' / '));
        const frames=Object.entries(m.metrics.research_v2||{});
        if(frames.length)caption.push('Угоди Δ/обсяг '+frames.map(([k,v])=>k+' '+
          (v.insufficient_retention?'потрібно '+v.required_m1+' M1':v.actual_ratio==null?'—':fmt(v.actual_ratio,3))).join(' / '));
      }
      if(indicatorChoice==='Five Elements'&&d.engine)caption.push('LONG '+d.engine.long+'% · SHORT '+d.engine.short+'%');
      if(indicatorChoice==='Control')caption.push('Попередній період '+period);
      if(['ADX','Mars','Waves','Advanced RSI','Q','Ultimate','Bender','Haze','Avenger'].includes(indicatorChoice))caption.push('закриті M5');
      if(['Heavy Delta','Bender','Ultimate','Delta'].includes(indicatorChoice))caption.push('свічкова оцінка');
      if(indicatorChoice==='Detector'&&d.suite?.tape?.spot_delta==null)caption.push('спот недоступний');
      if(m?.metrics?.research_v2?.score!=null)caption.push('оцінка '+fmt(m.metrics.research_v2.score,3));
      if(layers.has('base')||layers.has('vein')||layers.has('avg'))caption.push('VWAP / AVG за H1');
      if(useHA)caption.push('HA лише для свічок');
      cap.textContent=caption.join(' · ');
    }
    refreshIndicatorContext(d);
    priceLines.forEach(l=>series.removePriceLine(l));
    priceLines=list.map(([price,title,color])=>{
      const isTrade=/^(ВХІД|SL|TP|План )/.test(title||'');
      return series.createPriceLine({
        price,title,color,axisLabelVisible:true,axisLabelColor:color,axisLabelTextColor:'#101321',
        lineVisible:!isTrade&&!((d.suite?.visual?.anchors?.length||0)>1&&/^(VWAP$|AVG 100|Golden Vein|Vein$|[DWM] VWAP)/.test(title))&&!title.startsWith('FVG '),lineWidth:1,lineStyle:LightweightCharts.LineStyle.Dotted
      });
    });
    drawnState=state;drawnKey=key;

  }
  if(changed){hover=null;hasHistory=false;}
  let shown=bars.map(candle);
  if(useHA){
    let prior;
    shown=shown.map(b=>{
      const open=prior?(prior.open+prior.close)/2:(b.open+b.close)/2;
      return prior={time:b.time,open,close:(b.open+b.high+b.low+b.close)/4,high:Math.max(open,b.high),low:Math.min(open,b.low)};
    });
  }
  lastBar=shown.at(-1);
  series.applyOptions({priceLineVisible:!useHA,lastValueVisible:!useHA});
  if(useHA){
    const opts={price:bars.at(-1)[4],title:'Ринок',color:'#ffe27d',axisLabelVisible:true,lineWidth:1,lineStyle:LightweightCharts.LineStyle.Dotted};
    if(realPriceLine)realPriceLine.applyOptions(opts);else realPriceLine=series.createPriceLine(opts);
  }else if(realPriceLine){series.removePriceLine(realPriceLine);realPriceLine=null;}
  series.applyOptions({priceLineColor:'#e2e8f0',priceLineStyle:LightweightCharts.LineStyle.Dashed});
  // Replacing historical data while an oscillator still owns old time points can
  // transiently leave candle indexes out of sync with the shared time scale.
  if(changed||history===true){
    clearPanes();
    series.setData(shown);
  }else if(!overlayOnly)series.update(lastBar);
  if(refresh||history===true||paintedBar!==lastBar.time)refreshOscillators(d);
  if(changed||(!hasHistory&&bars.length>1))home();
  if(LightweightCharts.createSeriesMarkers&&(changed||history||paintedMarkerState!==state||paintedTrade!==layers.has('trade')||paintedBar!==lastBar.time||paintedIndicator!==indicatorChoice)){
    paintedMarkerState=state;paintedTrade=layers.has('trade');paintedBar=lastBar.time;paintedIndicator=indicatorChoice;
    const p=state.positions[selected];
    const setup=!p?chartPlan(d,null):null;
    if(!markers)markers=LightweightCharts.createSeriesMarkers(series,[]);
    const marker=p||setup,at=p?.opened||(setup?.trigger_bar+60);
    const t=marker&&bars.findLast(b=>b[0]<=at&&at<b[0]+times[tf][1]);
    const marks=t&&layers.has('trade')?[{time:t[0],position:marker.side>0?'belowBar':'aboveBar',
      shape:p&&indicatorChoice==='Engine'?'square':marker.side>0?'arrowUp':'arrowDown',color:marker.side>0?'#4dcba5':'#eb788a',
      text:direction(marker.side)+' '+(p?.signal?.family||setup?.family||'')+(p?'':' · план')}]:[];
    if(layers.has('trade'))for(const item of state.exits||[]){
      if(item.symbol!==selected)continue;
      for(const [stamp,label] of [[item.opened,direction(item.side)+' '+(item.family||'')],[item.closed,'× '+amt(item.net)]]){
        const row=bars.findLast(b=>b[0]<=stamp&&stamp<b[0]+times[tf][1]);
        if(row)marks.push({time:row[0],text:label,position:stamp===item.closed?'aboveBar':'belowBar',shape:stamp===item.closed?'circle':'square',color:item.net>=0?'#20ce9e':'#f05778'});
      }
    }
    markers.setMarkers(marks.sort((a,b)=>a.time-b.time));
  }
  hasHistory=bars.length>1;
  info(hover||lastBar);
}

function quote(value){
  livePrices[selected]=value;livePriceTs[selected]=Date.now();
  patchLivePriceDom(selected,value);
}
function mergeBars(data){
  const byTime=new Map(data.filter(b=>Array.isArray(b)&&b.length>=5&&b.slice(0,5).every(Number.isFinite)&&
      b[3]>0&&b[3]<=Math.min(b[1],b[4])&&Math.max(b[1],b[4])<=b[2]).map(b=>[b[0],b]));
  for(const b of bars)if(!byTime.has(b[0]))byTime.set(b[0],b);
  bars=[...byTime.values()].sort((a,b)=>a[0]-b[0]).slice(-400);
  if(bars.length)paint(true);
}
const POLL=2000, restCache=new Map();
let pollTimer,restController,cooldown=0,unreachable=0,source='',lastWs=0,received=[],restHost="contract",restInfo="",wsInfo="";
function feedStatus(){
  const now=Date.now(),feedEl=$('feed');
  if(feedEl)feedEl.hidden=true;
  const fresh=lastTick&&now-lastTick<=POLL&&lastMessage&&now-lastMessage<=POLL;
  // Nonvisual signal for the deployed feed health check.
  const probe=$('freshness');
  if(probe.dataset){
    probe.dataset.live=fresh?'1':'0';
    probe.dataset.source=lastTick?source:'';
  }
  const gaps=received.slice(1).map((x,i)=>x-received[i]);
  $('freshness').title='Оновлень: '+received.length+' · найбільша пауза: '+Math.max(0,...gaps)+' мс · '+wsInfo+' · '+restInfo;
}
function connect(force=false){
  const key=selected+tf;
  if(!force&&key===liveKey){
    const b=bars.at(-1),stamp=state.updated,d=state.rows[selected];
    // Older REST history must never become a live quote. Apply only a newer
    // snapshot inside the same candle, without advancing the LIVE clock.
    if(b&&stamp*1000>lastTick&&b[0]<=stamp&&stamp<b[0]+times[tf][1]){
      b[4]=d.price;b[2]=Math.max(b[2],d.price);b[3]=Math.min(b[3],d.price);
    }
    const recent=d.suite?.visual?.tail?.[tf];
    if(recent?.length)mergeBars(recent);else paint();
    return;
  }
  const id=++epoch,symbol=selected,[interval,step]=times[tf];
  if(socket)socket.close();
  if(pollTimer)clearTimeout(pollTimer);
  restController?.abort();
  if(liveKey!==key){
    lastMessage=0;bars=[];lastTick=lastWs=0;received=[];restInfo=wsInfo="";
    chart?.clearCrosshairPosition?.();clearPanes();visualRow=visualPosition=drawnKey=drawnState=null;zones=[];rangeLevels=[];
    markers?.setMarkers([]);priceLines.forEach(l=>series.removePriceLine(l));priceLines=[];
    if(realPriceLine){series.removePriceLine(realPriceLine);realPriceLine=null;}
    for(const id of ['pane-values','indicator-caption','setup-caption','indicator-context'])if($(id))$(id).textContent='';
    if(series)series.setData([]);$('ohlc').textContent='Завантажуємо свічки…';
  }
  liveKey=key;
  $('ms-chart-title').textContent=coin(symbol)+' / USDT · '+tf+' · Київ';
  feedStatus();
  const active=()=>id===epoch;
  const current=t=>t<=Date.now()/1000+2&&t+step>Date.now()/1000;
  function accept(bar,via,stamp){
    if(!active()||!bar.every(Number.isFinite)||!current(bar[0])||bar[0]<(bars.at(-1)?.[0]||0))return;
    const now=Date.now();
    if(via==='WS'&&stamp)wsInfo='WS затримка '+(now-stamp)+' мс';
    if(stamp&&(stamp<lastMessage||now-stamp>POLL||stamp>now+POLL))return;
    if(stamp)lastMessage=stamp;
    if(!bars.length||bar[0]>bars.at(-1)[0])bars.push(bar);else bars[bars.length-1]=bar;
    const shifted=bars.length>400;if(shifted)bars.shift();
    if(via==='WS')lastWs=now;
    lastTick=now;source=via;
    received.push(now);if(received.length>60)received.shift();
    quote(bar[4]);feedStatus();requestAnimationFrame(()=>{if(active())paint(shifted);});
  }
  function schedule(delay){
    if(!active())return;
    if(pollTimer)clearTimeout(pollTimer);
    pollTimer=setTimeout(poll,Math.max(1,delay));
  }
  async function poll(){
    if(!active())return;
    const start=Date.now(),old=restCache.get(key);
    const wait=Math.max(lastWs+1150,cooldown,(old?.start||0)+POLL)-start;
    if(wait>0){schedule(wait);return;}
    const end=Math.floor(start/1000);
    const url='https://'+restHost+'.mexc.com/api/v1/contract/kline/'+symbol+'?interval='+interval+'&start='+(end-step)+'&end='+end;
    const controller=restController=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),1800);
    restCache.set(key,{start});
    try{
      const r=await fetch(url,{signal:controller.signal,cache:'no-store'});
      unreachable=0;
      restInfo='REST '+restHost+' '+r.status+' · '+(Date.now()-start)+' мс';
      if(r.status===429){cooldown=Date.now()+Math.max(60,Number(r.headers.get('Retry-After'))||0)*1000;return;}
      if(!r.ok)throw Error('HTTP '+r.status);
      const payload=await r.json();
      if(Number(payload.code)===429){cooldown=Date.now()+60000;return;}
      if(!active()||lastWs>=start)return;
      const d=payload.data;
      const bar=['time','open','high','low','close'].map(k=>Number(d[k].at(-1)));
      if(!current(bar[0]))throw Error('поза інтервалом');
      restCache.set(key,{start,bar});
      accept(bar,'REST',start);
    }catch(err){
      if(active()){
        restInfo='REST '+restHost+' '+err.message;
        restHost=restHost==='contract'?'api':'contract';
        // A browser may not have cross-origin access to either public endpoint.
        // Do not hammer both hosts. WS and versioned PAPER snapshots stay active.
        if(err.name==='TypeError'&&++unreachable>=2){
          cooldown=Date.now()+60000;
          unreachable=0;
          restInfo='Прямий REST недоступний · повтор через хвилину';
          feedStatus();
        }
      }
    }finally{
      clearTimeout(timeout);
      schedule(start+POLL-Date.now());
    }
  }
  const cached=restCache.get(key);
  if(cached?.bar&&Date.now()-cached.start<POLL)accept(cached.bar,'REST',cached.start);
  const tail=state.rows[symbol]?.suite?.visual?.tail?.[tf]||[];
  if(tail.length)mergeBars(tail);
  fetch('./'+symbol+'.json',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(!active())return;
    mergeBars([...data[tf].map(row=>row.map(Number)),...bars]);
  }).catch(()=>{});
  schedule(1150);
  function open(){
    if(!active())return;
    let ws;
    try{ws=socket=new WebSocket('wss://contract.mexc.com/edge');}
    catch{schedule(1);setTimeout(open,6000);return;}
    ws.onopen=()=>{
      if(!active())return ws.close();
      ws.send(JSON.stringify({method:'sub.kline',param:{symbol,interval},gzip:false}));
      ws.send(JSON.stringify({method:'sub.deal',param:{symbol,compress:false},gzip:false}));
      ws.send(JSON.stringify({method:'sub.ticker',param:{symbol},gzip:false}));
    };
    ws.onmessage=e=>{
      if(!active()||socket!==ws)return;
      let m;try{m=JSON.parse(e.data);}catch{return;}
      const d=m.data;
      if(!d||(m.symbol||d.symbol)!==symbol)return;
      const ts=Number(m.ts||d.timestamp||0),stamp=ts&&ts<1e12?ts*1000:ts;
      if(m.channel==='push.kline'&&d.interval===interval){
        const bar=[d.t,d.o,d.h,d.l,d.c].map(Number);
        if(bar[0]>=1e12)bar[0]=Math.floor(bar[0]/1000);
        accept(bar,'WS',stamp);
      }else if(m.channel==='push.ticker'||m.channel==='push.deal'){
        // Ticks continue between full kline packets. Never invent an opening price.
        const ticker=m.channel==='push.ticker';
        const ticks=ticker?[d]:Array.isArray(d)?d.slice().sort((a,b)=>a.t-b.t):[d];
        for(const tick of ticks){
          const b=bars.at(-1),x=Number(ticker?tick.lastPrice:tick.p);
          const at=ticker?stamp:Number(tick.t||stamp);
          if(b&&x>0&&at>=b[0]*1000&&at<(b[0]+step)*1000)
            accept([b[0],b[1],Math.max(x,b[2]),Math.min(x,b[3]),x],'WS',at);
        }
      }
    };
    const ping=setInterval(()=>{
      if(!active()||socket!==ws||ws.readyState===3){globalThis.clearInterval?.(ping);return;}
      if(ws.readyState===1)ws.send(JSON.stringify({method:'ping'}));
    },15000);
    ws.onclose=()=>{globalThis.clearInterval?.(ping);if(active()&&socket===ws){lastWs=0;schedule(1);setTimeout(open,4000);}};
    ws.onerror=()=>{if(active()&&socket===ws)ws.close();};
  }
  open();
}

function wireLayers(){
  restoreOptions();
  $('pin-pane').onclick=()=>{
    if(pins.has(indicatorChoice))pins.delete(indicatorChoice);
    else if(Object.hasOwn(paneMap,indicatorChoice)&&pins.size<2)pins.add(indicatorChoice);
    redrawLayers();
  };
  $('clear-panes').onclick=()=>{pins.clear();indicatorChoice='';for(const k of ['volume','money','actual']){
    layers.delete(k);document.querySelector('[data-layer="'+k+'"]').setAttribute('aria-pressed','false');
  }redrawLayers();};

  $('layers').onclick=e=>{
    const k=e.target.dataset.layer;
    if(!k)return;
    if(layers.has(k))layers.delete(k);else layers.add(k);
    e.target.setAttribute('aria-pressed',layers.has(k));
    redrawLayers();
  };
  $('period').onchange=e=>{period=e.target.value;profileIndex=0;redrawLayers();};
  $('historical').onchange=e=>{profileIndex=Number(e.target.value);redrawLayers();};
  $('pastVwap').onchange=e=>{vwapIndex=Number(e.target.value);redrawLayers();};
  setInterval(feedStatus,200);

  $('home').onclick=home;
  if($('indicator-select'))$('indicator-select').onchange=e=>{indicatorChoice=e.target.value;redrawLayers();};
  setInterval(()=>{if(socket?.readyState===1)socket.send('{"method":"ping"}');},12000);
}

  wireLayers();init();
})();
