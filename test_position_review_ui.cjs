const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const s=fs.readFileSync('multi_scanner.js','utf8');
const fn=s.slice(s.indexOf('  function positionReviewFields('),s.indexOf('  function renderSelectedPanel('));
const ctx={fmt:(x,n)=>x.toFixed(n),escapeHtml:x=>String(x).replace(/</g,'&lt;')};vm.createContext(ctx);vm.runInContext(fn,ctx);
const p={position_review:{schema:2,price:{exchange_at:100,status:'CRITICAL_STOP',stop_distance_pct:.10,net_r:-.85},missing:['TAPE_LOW_COUNT','OI_VOTE_MISSING']}};
const map=(r)=>Object.fromEntries(r);
let x=map(ctx.positionReviewFields(p,102));
assert.equal(x['Оцінка ціни · останній знімок'],'Критично: біля SL');
assert.equal(x['Відстань до чинного SL'],'0.10%');
assert.equal(x['Оцінка чистого R'],'-0.85 R');
assert.equal(x['Бракує підтвердження'],'мало угод у M1 · немає підтвердження Δ/OI');
x=map(ctx.positionReviewFields(p,191));assert.equal(x['Оцінка ціни · останній знімок'],'Дані несвіжі');assert.ok(!('Відстань до чинного SL' in x));
x=map(ctx.positionReviewFields(p,99));assert.equal(x['Оцінка ціни · останній знімок'],'Дані несвіжі');
p.position_review.price.status='PROTECTED_STOP_TOUCHED';
assert.equal(map(ctx.positionReviewFields(p,102))['Оцінка ціни · останній знімок'],'Котирування торкнулося захисного SL');
assert.equal(ctx.positionReviewFields({}).length,0);
p.position_review.price.status='CRITICAL_STOP';
assert.match(ctx.positionReviewBadge(p,102),/data-tone="risk"/);
assert.match(ctx.positionReviewBadge(p,102),/До SL 0.10%/);
assert.match(ctx.positionReviewBadge(p,191),/data-tone="unknown"/);
assert.doesNotMatch(ctx.positionReviewBadge(p,191),/До SL/);
assert.equal(ctx.positionReviewBadge({},102),'');
assert.match(ctx.positionReviewBadge(p,102,true),/Немає поточного підтвердженого BBO/);
assert.doesNotMatch(ctx.positionReviewBadge(p,102,true),/До SL/);
// Use the actual compact card valuation function with a deterministic WS clock.
const pnlCode=s.slice(s.indexOf('  function positionPnl('),s.indexOf('  function pnlLabel('));
const env={activePositionFor:i=>i,finiteNumber:x=>typeof x==='number'&&Number.isFinite(x)?x:null,
  posNum:x=>typeof x==='number'&&x>0?x:null,livePrices:{X:101},livePriceTs:{X:1200},isSnapshotStale:()=>false};
vm.createContext(env);vm.runInContext(pnlCode,env);
const item={symbol:'X',side:1,entry:100,current_price:100,sizing:{position_usdt:100},pnl_usd:1,
 owner_mark_quality:'BBO',owner_quote_exchange_ms:1300,owner_quote_received_ms:1400,opened_ts:1500};
assert.equal(env.positionPnl(item,{updated_ts:1000},1600).source,'snapshot');
env.livePriceTs.X=1500;assert.equal(env.positionPnl(item,{updated_ts:1000},1600).source,'snapshot');
env.livePriceTs.X=1550;assert.equal(env.positionPnl(item,{updated_ts:1000},1600).source,'live');
item.owner_mark_quality='UNKNOWN';assert.equal(env.positionPnl(item,{updated_ts:1000},1600).usd,null);
delete item.owner_mark_quality;env.livePriceTs.X=1200;assert.equal(env.positionPnl(item,{updated_ts:1000},1600).source,'live');
console.log('Position review UI: validated price, stale/future, missing evidence, protected stop, OFF');
