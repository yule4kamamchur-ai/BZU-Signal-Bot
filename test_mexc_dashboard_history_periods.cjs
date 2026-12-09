// Calendar filters and history-card/modal consistency, no network or trading engine.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements={}; const el=id=>elements[id]||(elements[id]={textContent:'',innerHTML:'',className:'',hidden:true,attrs:{},setAttribute(k,v){this.attrs[k]=v;},addEventListener(){}});
const button=(attr,value)=>({...el(attr+value),getAttribute(k){return k===attr?value:null;}});
const buttons={'[data-hslot]':['ALL','CRYPTO','OIL','METAL'].map(v=>button('data-hslot',v)),'[data-hperiod]':['TODAY','TWO_DAYS','WEEK','ALL'].map(v=>button('data-hperiod',v)),'[data-horigin]':['ALL','MANUAL','BOT'].map(v=>button('data-horigin',v))};
let fetchCalls=0;
const document={readyState:'loading',addEventListener(){},querySelector(){return null;},querySelectorAll(q){return buttons[q]||[];},getElementById:el};
const ctx={document,console,fetch:async()=>{fetchCalls++;throw Error('must not fetch main history');}};
const code=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.qa={filterVisibleHistory,historyDay,historyBounds,historyRangeLabel,filterHistoryPeriod,historyTotals,renderHistorySummary,renderHistoryModal,openHistoryModal,getClosedHistoryRows,set:d=>{latestData=d;},filters:(p,s='ALL',o='ALL')=>{historyPeriodFilter=p;historySlotFilter=s;historyOriginFilter=o;}};})();`);
vm.createContext(ctx);vm.runInContext(code,ctx);const t=ctx.qa;
const ts=x=>Date.parse(x);const row=(iso,usd=1,rest={})=>({closed_ts:ts(iso),symbol:'SOL_USDT',label:'SOL',net_usd:usd,net_r:usd/10,...rest});
let n=0;const test=(name,fn)=>{fn();n++;console.log('PASS',name);};
test('Kyiv midnight, prior year, previous and future day',()=>{
 const now=ts('2026-12-08T20:08:00Z'); const h=[row('2026-12-07T21:59:59Z'),row('2026-12-07T22:00:00Z'),row('2026-12-08T21:59:59Z'),row('2026-12-08T22:00:00Z'),row('2025-12-08T12:00:00Z')];
 assert.equal(t.filterHistoryPeriod(h,'TODAY',now).length,2);assert.equal(t.filterHistoryPeriod(h,'TWO_DAYS',now).length,3);assert.equal(t.filterHistoryPeriod(h,'ALL',now).length,5);
});
test('Monday week boundary, Sunday yesterday belongs to two days only',()=>{
 const now=ts('2026-12-06T22:00:01Z');const h=[row('2026-12-06T21:59:59Z'),row('2026-12-06T22:00:00Z')];
 assert.equal(t.filterHistoryPeriod(h,'WEEK',now).length,1);assert.equal(t.filterHistoryPeriod(h,'TWO_DAYS',now).length,2);assert.equal(t.historyRangeLabel('WEEK',now),'07.12.2026');
});
test('year boundary and week label',()=>{
 const now=ts('2027-01-01T09:00:00Z');const h=[row('2026-12-27T22:00:00Z'),row('2026-12-31T18:00:00Z'),row('2027-01-01T06:00:00Z'),row('2026-12-27T21:59:59Z')];
 assert.equal(t.filterHistoryPeriod(h,'WEEK',now).length,3);assert.equal(t.filterHistoryPeriod(h,'TWO_DAYS',now).length,2);assert.equal(t.historyRangeLabel('WEEK',now),'28.12.2026 – 01.01.2027');
});
test('summer time midnight and DST transition',()=>{
 const now=ts('2026-03-29T21:05:00Z');const h=[row('2026-03-28T22:00:00Z'),row('2026-03-29T20:59:59Z'),row('2026-03-29T21:00:00Z')];
 assert.equal(t.filterHistoryPeriod(h,'TODAY',now).length,1);assert.equal(t.filterHistoryPeriod(h,'TWO_DAYS',now).length,3);assert.equal(t.filterHistoryPeriod(h,'WEEK',now).length,1);
});
test('ambiguous old dates excluded, explicit year accepted',()=>{
 const now=ts('2026-12-08T18:00:00Z');const h=[{closed_kyiv:'08.12 08:10'},{closed_kyiv:'08.12.2026 08:10'},{closed_kyiv:'08.12.2025 08:10'},{closed_ts:'invalid',closed_kyiv:'31.02.2026 00:00'}];
 assert.equal(t.filterHistoryPeriod(h,'TODAY',now).length,1);assert.equal(t.filterHistoryPeriod(h,'ALL',now).length,4);
});
test('actual uploaded main history totals and cards',()=>{
 // Fixed fixture from the 2026-12-08 22:08 Kyiv snapshot; never depends on live account data.
 const d={"main_profile":"V168_PROFIT_5_7","updated_ts":1796760530785,"closed_history":[{"symbol":"LTC_USDT","closed_ts":1796753280000,"closed_kyiv":"08.12 20:08","net_usd":3.15,"net_r":0.4497},{"symbol":"ORDI_USDT","closed_ts":1796751000000,"closed_kyiv":"08.12 19:30","net_usd":4.95,"net_r":0.4412},{"symbol":"APT_USDT","closed_ts":1796741458551,"closed_kyiv":"08.12 16:50","net_usd":-3.42,"net_r":-0.3255},{"symbol":"LTC_USDT","closed_ts":1796714400000,"closed_kyiv":"08.12 09:20","net_usd":3.71,"net_r":0.2857},{"symbol":"SUI_USDT","closed_ts":1796713283833,"closed_kyiv":"08.12 09:01","net_usd":4.56,"net_r":0.4434},{"symbol":"SOL_USDT","closed_ts":1796709692921,"closed_kyiv":"08.12 08:01","net_usd":10.95,"net_r":0.7872},{"symbol":"ORDI_USDT","closed_ts":1796709692921,"closed_kyiv":"08.12 08:01","net_usd":-3.46,"net_r":-0.4851},{"symbol":"LTC_USDT","closed_ts":1796697360000,"closed_kyiv":"08.12 04:36","net_usd":-10.31,"net_r":-1.0474},{"symbol":"SOL_USDT","closed_ts":1796653920000,"closed_kyiv":"07.12 16:32","net_usd":-9.91,"net_r":-1.0456},{"symbol":"LINK_USDT","closed_ts":1796648319922,"closed_kyiv":"07.12 14:58","net_usd":-12.71,"net_r":-1.0392},{"symbol":"ORDI_USDT","closed_ts":1796634240000,"closed_kyiv":"07.12 11:04","net_usd":-7.01,"net_r":-1.1066}]};t.set(d);t.renderHistorySummary(d.updated_ts);
 assert.match(el('ms-day-total').textContent,/8 уг\. · \+10\.13 USDT/);assert.match(el('ms-day-total-sub').textContent,/5 \+ \/ 3 −/);
 assert.match(el('ms-day-two').textContent,/11 уг\. · -19\.50 USDT/);assert.match(el('ms-day-week').textContent,/11 уг\. · -19\.50 USDT/);
 for(const [period,count] of [['TODAY',8],['TWO_DAYS',11],['WEEK',11]]){t.filters(period);t.renderHistoryModal(d.updated_ts);assert.match(el('ms-history-kpis').innerHTML,new RegExp(`>${count} \\(`));assert.equal((el('ms-history-rows').innerHTML.match(/<tr>/g)||[]).length,count);}
});
test('modal slot and origin filters compose with period',()=>{
 const now=ts('2026-12-08T18:00:00Z');t.set({main_profile:'V168_PROFIT_5_7',closed_history:[row('2026-12-08T09:00:00Z',4,{close_origin:'MANUAL'}),row('2026-12-08T10:00:00Z',-2),row('2026-12-07T10:00:00Z',3,{symbol:'XPT_USDT',close_origin:'MANUAL'})]});
 t.filters('TODAY','CRYPTO','MANUAL');t.renderHistoryModal(now);assert.match(el('ms-history-kpis').innerHTML,/>1 \(1W \/ 0L\)/);assert.match(el('ms-history-kpis').innerHTML,/\+4\.00 USDT/);
 t.filters('WEEK','METAL','MANUAL');t.renderHistoryModal(now);assert.match(el('ms-history-kpis').innerHTML,/\+3\.00 USDT/);
});
test('empty current account never downloads or mixes legacy history',()=>{
 t.set({main_profile:'V168_PROFIT_5_7',closed_history:[],legacy_paper:{closed_history:[row('2026-12-08T10:00:00Z',99)]}});t.renderHistorySummary(ts('2026-12-08T18:00:00Z'));t.openHistoryModal('ALL','TWO_DAYS');
 assert.equal(fetchCalls,0);assert.match(el('ms-day-two').textContent,/0 уг/);assert.match(el('ms-history-rows').innerHTML,/Немає закритих угод/);assert.equal(buttons['[data-hperiod]'][1].attrs['aria-pressed'],'true');assert.equal(buttons['[data-horigin]'][0].attrs['aria-pressed'],'true');
});
test('assistant cutoff: previous entries, missing timestamps and future closures excluded, archive intact',()=>{
 const start=ts('2026-12-09T14:45:43Z'), now=ts('2026-12-09T15:00:00Z');
 const mk=(o,c,u)=>row(c,u,{opened_ts:ts(o)});
 const old=mk('2026-12-09T14:00:00Z','2026-12-09T14:44:00Z',-9);
 const carried=mk('2026-12-09T14:44:00Z','2026-12-09T14:49:00Z',-7);
 const new1=mk('2026-12-09T14:45:43Z','2026-12-09T14:51:00Z',4);
 const new2=mk('2026-12-09T14:52:00Z','2026-12-09T14:58:00Z',-1);
 const unknown=row('2026-12-09T14:55:00Z',5);
 const future=mk('2026-12-09T14:55:00Z','2026-12-09T15:02:00Z',10);
 const rows=[old,carried,new1,new2,unknown,future];
 for(const period of ['TODAY','TWO_DAYS','WEEK']) {const f=t.filterVisibleHistory(rows,period,now);assert.equal(f.length,2);assert.equal(t.historyTotals(f).net_usd,3);}
 assert.equal(t.filterVisibleHistory(rows,'ALL',now).length,6);
 t.set({main_profile:'V168_PROFIT_5_7',closed_history:rows});t.renderHistorySummary(now);
 for(const id of ['ms-day-total','ms-day-two','ms-day-week']) {assert.match(el(id).textContent,/2 уг\. · \+3\.00 USDT/);assert.match(el(id+'-sub').textContent,/09.12.2026 16:45:43/);}
 t.filters('TODAY');t.renderHistoryModal(now);assert.match(el('ms-history-kpis').innerHTML,/>2 \(1W \/ 1L\)/);assert.match(el('ms-history-subtitle').textContent,/лише нові входи/);
 t.filters('ALL');t.renderHistoryModal(now);assert.match(el('ms-history-kpis').innerHTML,/>6 \(/);
});
console.log(`${n} history-period tests passed`);
