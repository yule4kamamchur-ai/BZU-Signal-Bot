const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const source=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.__test={eventSnapshot,collectTradeEvents,checkSlotAlerts}; })();`);
const ctx={document:{readyState:'loading',title:'Atlas',addEventListener(){},querySelector(){return null}},window:{},console};
vm.createContext(ctx);vm.runInContext(source,ctx);const t=ctx.__test;
const a=(symbol,id,side,opened,stop,extra={})=>({symbol,trade_id:id,side,opened_ts:opened,entry:100,stop,tick:.01,phase:'OPEN',...extra});
const mk=(ts,rows=[],closed=[],extra={})=>({updated_ts:ts,main_status:'OK',health:{status:'OK'},cm_slot:{active:rows[0],active_positions:rows},closed_history:closed,...extra});
const diff=(p,c)=>Array.from(t.collectTradeEvents(t.eventSnapshot(p),t.eventSnapshot(c)));
const p=a('ORDI_USDT','old',-1,100,105), q=a('SOL_USDT','new',1,210,95);
const start=mk(200,[p]);
assert.equal(diff(null,start).length,0);
assert.equal(diff(start,mk(210,[{...p,current_price:99,pnl_usd:1}])).length,0);
assert.equal(diff(start,mk(210,[{...p,action_alert:{ts:209,code:'V1713_ADAPTIVE_RETENTION',title_ua:'Runner'}}])).length,0);
let events=diff(start,mk(220,[{...p,stop:103},q]));
assert.equal(events.length,2);assert.equal(events.find(e=>e.kind==='action').detail,'105.00 → 103.00');assert.equal(events.find(e=>e.kind==='entry').symbol,'SOL_USDT');
assert.equal(diff(start,mk(220,[p,{...q,phase:'PENDING_LIMIT'}])).length,0);
assert.equal(diff(mk(210,[p,{...q,phase:'PENDING_LIMIT'}]),mk(220,[p,q]))[0].kind,'entry');
const closed={...p,closed_ts:215,net_usd:4.17,exit:103};
assert.equal(diff(start,mk(220,[])).length,0); // never infer close on disappearance
assert.equal(diff(start,mk(220,[],[closed]))[0].kind,'win');
assert.equal(diff(start,mk(220,[],[{...closed,net_usd:-3}]))[0].kind,'loss');
assert.equal(diff(start,mk(220,[],[{...closed,net_usd:0}]))[0].kind,'neutral');
assert.equal(diff(start,mk(220,[],[{...closed,net_usd:null}]))[0].detail,'P&L —');
assert.equal(diff(start,mk(220,[],[{...closed,closed_ts:190}]))[0].kind,'win'); // observed position, delayed processing
assert.equal(diff(mk(220,[],[closed]),mk(230,[],[closed])).length,0);
assert.equal(diff(mk(220,[],[]),mk(230,[],[closed])).length,0); // historical row
assert.equal(diff(start,mk(190,[{...p,stop:103}])).length,0);
assert.equal(diff(start,mk(220,[{...p,stop:103}],[],{main_status:'ERROR'})).length,0);
assert.equal(diff(start,mk(220,[{...p,stop:103}],[],{health:{status:'FAILED_CYCLE'}})).length,0);
const other={...q,closed_ts:219,net_usd:-1};events=diff(start,mk(220,[],[closed,other]));assert.equal(events.length,3);assert.deepEqual(events.map(e=>e.kind),['entry','win','loss']);
assert.equal(diff(start,mk(220,[],[],{cm_slot:{active:p,active_positions:[]}})).length,0);
assert.equal(diff(start,mk(220,[{...p,trade_id:'replacement',opened_ts:219}]))[0].kind,'entry');
const html=fs.readFileSync('index.html','utf8'),css=fs.readFileSync('live_terminal.css','utf8');assert.match(html,/id="ms-trade-events"[^>]+hidden/);assert.match(html,/(?:17\.1\.6\.[2345678]-ui|17\.1\.8|17\.2\.0)/);assert.match(css,/msTradeEventPulse 1\.5s ease-in-out 8/);assert.match(css,/prefers-reduced-motion:reduce/);
console.log('v17.1.6.3: snapshot identity, multi-position, stop changes, pending, confirmed history close, no replay, failed snapshots and neutral P&L passed');
