const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const src=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.__test={positionPnl,activePositionFor,pnlLabel,openPositionClass,set:(d,p,t)=>{latestData=d;livePrices=p;livePriceTs=t;}}; })();`);
const now=1796275604000; class FixedDate extends Date{static now(){return now}};
const ctx={document:{readyState:'loading',addEventListener(){},querySelector(){return null}},window:{},console,Date:FixedDate};vm.createContext(ctx);vm.runInContext(src,ctx);const t=ctx.__test;
const mk=(side,pnl=4.39)=>({symbol:'ORDI_USDT',side,entry:2.686,phase:'OPEN',pnl_usd:pnl,current_price:2.609,sizing:{position_usdt:158.474},exit_fee_rate:.0002,exit_slip_rate:.0001,spread_cost_rate:.000586});
const item={...mk(-1),status:'IN_TRADE',risk:.001,price:2.609};
const d=(a,age=1000)=>({updated_ts:now-age,health:{expected_interval_sec:120},cm_slot:{active:a,active_positions:[a]}});
let a=mk(-1),data=d(a);t.set(data,{},{});assert.equal(t.positionPnl(item).usd,4.39);assert.equal(t.positionPnl(item).tone,'profit');
for(const side of [1,-1]) for(const [pnl,tone] of [[1,'profit'],[-1,'loss'],[0,'neutral']]){a=mk(side,pnl);data=d(a);t.set(data,{},{});assert.equal(t.positionPnl({...item,side}).tone,tone);}
a=mk(-1);data=d(a);t.set(data,{ORDI_USDT:2.70},{ORDI_USDT:now});const loss=t.positionPnl(item);assert.equal(loss.tone,'loss');assert.equal(loss.source,'live');assert.match(t.pnlLabel(loss),/≈ -/);
t.set(data,{ORDI_USDT:2.70},{ORDI_USDT:now-61000});assert.equal(t.positionPnl(item).usd,4.39);
t.set(d(a,200000),{ORDI_USDT:2.70},{ORDI_USDT:now});assert.equal(t.positionPnl(item).source,'stale');assert.equal(t.positionPnl(item).usd,4.39);
t.set(data,{ORDI_USDT:2.70},{ORDI_USDT:now-2000});assert.equal(t.positionPnl(item).source,'snapshot');
t.set(data,{},{});assert.equal(t.positionPnl({...item,phase:'PENDING_LIMIT'}).usd,null);assert.equal(t.positionPnl({...item,entry:2.8}).usd,null);assert.equal(t.positionPnl({...item,status:'WATCH'}).usd,null);
assert(!fs.readFileSync('index.html','utf8').includes('id="ms-dual-slots"'));
console.log('v17.1.6.1: P&L sign for both directions, live tick, stale quote, pending, position identity, top strip removal passed');
