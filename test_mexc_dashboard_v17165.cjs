const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const source=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.__test={renderHighlight,eventSnapshot,collectTradeEvents,renderHistoryModal,set:d=>{latestData=d;},filter:k=>{historyOriginFilter=k;historyPeriodFilter='ALL';}};})();`);
const els={};const doc={title:'Atlas',readyState:'loading',addEventListener(){},querySelector(){return null},getElementById:id=>els[id]||(els[id]={innerHTML:'',classList:{add(){},remove(){}}})};
const ctx={document:doc,window:{},console};vm.createContext(ctx);vm.runInContext(source,ctx);const t=ctx.__test;
const opened=1796243280000,a={symbol:'ORDI_USDT',trade_id:'ORDI_USDT:-1:SMC:2.686',opened_ts:opened,phase:'OPEN',status:'IN_TRADE',side:-1,entry:2.686,stop:2.765,tick:.001};
const d={main_profile:'V168_PROFIT_5_7',main_status:'OK',updated_ts:opened+1000,health:{status:'OK'},cm_slot:{active_positions:[a]},closed_history:[],manual_control:{mode:'GITHUB_ISSUE_OWNER',repo:'owner/bot'}};t.set(d);
// A stale state can still advertise the old control; the UI must not expose it.
for(const mode of ['GITHUB_ISSUE_OWNER','DISABLED','UNAVAILABLE']){
 t.set({...d,manual_control:{mode,repo:'owner/bot',results:[{symbol:a.symbol,opened_ts:opened,status:'PENDING_QUOTE',issue:1}]}});
 t.renderHighlight({...a,label:'ORDI',price:2.6,pnl_usd:4.2});
 assert.match(els['ms-highlight'].innerHTML,/atlas-pnl-panel/);
 assert.match(els['ms-highlight'].innerHTML,/data-position-pnl=/);
 assert.doesNotMatch(els['ms-highlight'].innerHTML,/atlas-manual|issues\/new|Закрити вручну|Підтвердження в GitHub|Очікуємо свіжу ціну/);
}
const workflow=fs.readFileSync('.github/workflows/main.yml','utf8');
assert.doesNotMatch(workflow,/issues:|--manual-requests|mexc_manual_v17165\.py/);
assert.match(workflow,/workflow_dispatch:/);assert.match(workflow,/python mexc_multi_scanner\.py --notify/);
const h={...a,closed_ts:opened+2000,net_usd:4.2,net_r:1.,close_origin:'MANUAL',reason:'MANUAL_CLOSE',exit:2.6};const d2={...d,updated_ts:opened+3000,cm_slot:{active_positions:[]},closed_history:[h]};const ev=t.collectTradeEvents(t.eventSnapshot(d),t.eventSnapshot(d2));assert.equal(ev[0].title,'Закрито вручну');assert.equal(ev[0].kind,'win');assert.equal(t.collectTradeEvents(t.eventSnapshot(d2),t.eventSnapshot({...d2,updated_ts:opened+4000})).length,0);
t.set({...d2,closed_history:[h,{...h,reason:'STOP',close_origin:'BOT',net_usd:-2}]});t.filter('MANUAL');t.renderHistoryModal();assert.match(els['ms-origin-stats'].innerHTML,/ЗАКРИТО ВРУЧНУ/);assert.match(els['ms-origin-stats'].innerHTML,/ЗАКРИТО БОТОМ/);assert.match(els['ms-history-rows'].innerHTML,/Вручну/);assert.doesNotMatch(els['ms-history-rows'].innerHTML,/>Бот</);t.filter('BOT');t.renderHistoryModal();assert.match(els['ms-history-rows'].innerHTML,/>Бот</);
const html=fs.readFileSync('index.html','utf8'),css=fs.readFileSync('live_terminal.css','utf8');assert.match(html,/<h1 class="atlas-title">Atlas<\/h1>/);assert.match(html,/data-horigin="MANUAL"/);assert.match(css,/ms-event-pulse-action[^\n]+background:#ffb84e/);assert.match(css,/ms-row:is\([^\n]+background:color-mix/);console.log('v17.1.6.6: manual control removed, P&L, historical manual events, filters, statistics and strong colors passed');
