const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync('index.html','utf8'),css=fs.readFileSync('live_terminal.css','utf8');
const source=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.__test={renderHighlight,positionPnl,set:(data)=>{latestData=data;}}; })();`);
const classes=new Set(); const card={innerHTML:'',classList:{add:(...a)=>a.forEach(c=>classes.add(c)),remove:(...a)=>a.forEach(c=>classes.delete(c))}};
const now=1796288202898;class FixedDate extends Date{static now(){return now}};
const ctx={document:{readyState:'loading',addEventListener(){},querySelector(){return null},getElementById:id=>id==='ms-highlight'?card:null},window:{},Date:FixedDate,console};vm.createContext(ctx);vm.runInContext(source,ctx);const t=ctx.__test;
const item={symbol:'ORDI_USDT',label:'ORDI',short:'ORDI',status:'IN_TRADE',phase:'OPEN',side:-1,price:2.571,entry:2.686,stop:2.640,tp:2.538,tick:.001,rr:1.87,be_armed:true,quote_valid:true,v171_runner:true,v1715_decision:{state:'HOLD',reason:'STRUCTURE_INTACT'},v1713_runner_state:{protected_net_usd:2.39,retention_actual_pct:29},v1713_release_status:'EXECUTION_QUALITY',sizing:{position_usdt:158,effective_leverage:1.58,risk_usd:5,v168_net_tp_usd:8.41}};
for(const [pnl,tone] of [[6.62,'profit'],[-1.24,'loss'],[0,'neutral']]){
 t.set({updated_ts:now,cm_slot:{active_positions:[{...item,pnl_usd:pnl}]}});t.renderHighlight(item);assert(classes.has('ms-highlight-'+tone));assert.match(card.innerHTML,/atlas-pnl-panel/);assert.equal((card.innerHTML.match(/data-position-pnl=/g)||[]).length,1);assert.match(card.innerHTML,new RegExp('ms-pnl-'+tone));assert.match(card.innerHTML,/ЗАХИЩЕНО ЗА SL/);assert.match(card.innerHTML,/2\.39 USDT/);assert.match(card.innerHTML,/УТРИМУЄМО/);assert.match(card.innerHTML,/2\.686/);assert.match(card.innerHTML,/2\.640/);assert.match(card.innerHTML,/2\.538/);assert.match(card.innerHTML,/1\.87/);assert.match(card.innerHTML,/Якість виконання не підтверджено/);
}
t.renderHighlight({...item,status:'WATCH',phase:null});assert(!classes.has('ms-highlight-open'));assert.doesNotMatch(card.innerHTML,/atlas-pnl-panel/);
assert.match(html,/Ринкові сигнали/);for(const h of ['Актив','Ціна / 24г','Напрямок','Рішення бота'])assert(html.includes(h));
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);assert.equal(ids.length,new Set(ids).size);
for(const id of ['ms-daily-summary','ms-chart-panel','ms-chart','ms-trade-events','ms-sound-btn','ms-btc-pill','ms-updated','ms-rows','ms-history-modal'])assert(ids.includes(id),id);
assert.doesNotMatch(html,/TradingView|ms-chart-tv|ms-mode-tv/i);assert.doesNotMatch(html,/<aside class="atlas-sidebar"/);assert.match(html,/id="ms-daily-total-btn"/);
assert.match(html,/(?:17\.1\.6\.[2345678]-ui|17\.1\.8|17\.2\.0)/);assert.match(css,/#ms-chart-panel \{ grid-column:1\/-1/);assert.match(css,/\.ms-highlight-profit \.atlas-pnl-panel/);assert.match(css,/\.ms-highlight-loss \.atlas-pnl-panel/);
console.log('v17.1.6.4: Atlas layout, actual P&L, three tones, protected amount, original signals, history, and no duplicate IDs passed');
