const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const css=fs.readFileSync('live_terminal.css','utf8'),html=fs.readFileSync('index.html','utf8');
const src=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.__qa={renderTable,patchPositionPnl,set:(d,p={},ts={})=>{latestData=d;livePrices=p;livePriceTs=ts;}};})();`);
function element(){const classes=new Set();return {classes,innerHTML:'',textContent:'',classList:{add:(...a)=>a.forEach(c=>classes.add(c)),remove:(...a)=>a.forEach(c=>classes.delete(c))},querySelectorAll(){return [];}};}
const elems={},row=element(),badges=[element(),element()];const now=Date.now();
const doc={readyState:'loading',addEventListener(){},getElementById:id=>elems[id]||(elems[id]=element()),querySelector:q=>q.startsWith('[data-symbol=')?row:null,querySelectorAll:q=>q.startsWith('[data-position-pnl=')?badges:[]};
const ctx={document:doc,window:{},console};vm.createContext(ctx);vm.runInContext(src,ctx);const t=ctx.__qa;
const item={symbol:'XPT_USDT',short:'XPT',label:'PLATINUM (XPT)',cluster_ua:'Метал',status:'IN_TRADE',phase:'OPEN',side:1,price:1368.18,entry:1367.69,stop:1362.79,tp:1391.87,tick:.01,rr:4.93,quote_valid:true,sizing:{position_usdt:494,effective_leverage:4.94,risk_usd:2.81,v168_net_tp_usd:7.67}};
const others=['APT','LINK','LTC','ORDI','SOL','UKOIL'].map(x=>({symbol:x+'_USDT',short:x,label:x,side:0,status:'WATCH',price:2,tick:.01,quote_valid:true}));
const data=(i,pnl)=>({updated_ts:now-500,health:{status:'OK',expected_interval_sec:120},instruments:[i,...others],metal_slot:{active_positions:[{...i,pnl_usd:pnl,current_price:i.price}]}});
for(const side of [1,-1]) for(const [pnl,tone] of [[2,'profit'],[-2,'loss'],[0,'neutral'],[null,'neutral']]){
 const i={...item,side}; const d=data(i,pnl);t.set(d);t.renderTable(d,false);
 const dir=side===1?'long':'short', text=side===1?'LONG':'SHORT';
 assert(elems['ms-highlight'].classes.has('ms-highlight-'+tone));
 for(const rendered of [elems['ms-highlight'].innerHTML,elems['ms-rows'].innerHTML]){assert.match(rendered,new RegExp('atlas-direction-'+dir+'[^>]*>[^<]*'+text));assert.match(rendered,new RegExp('ms-pnl-'+tone));}
 assert.match(elems['ms-rows'].innerHTML,new RegExp('ms-row-open ms-row-'+tone));
 assert.equal((elems['ms-rows'].innerHTML.match(/<tr role="row" class="ms-row/g)||[]).length,7);
}
// A post-snapshot quote changes P&L but not the trade's direction badge.
const d=data(item,-.39);t.set(d);t.renderTable(d,false);const orig=elems['ms-highlight'].innerHTML;
t.set(d,{XPT_USDT:1375},{XPT_USDT:now});t.patchPositionPnl(item);assert(elems['ms-highlight'].classes.has('ms-highlight-profit'));assert(row.classes.has('ms-row-profit'));assert(badges.every(b=>b.classes.has('ms-pnl-profit')));assert.equal(elems['ms-highlight'].innerHTML,orig);
for(const status of ['WATCH','READY']) {const i={...item,status};const d=data(i,3);t.set(d);t.renderTable(d,false);assert(!elems['ms-highlight'].classes.has('ms-highlight-open'));assert.doesNotMatch(elems['ms-highlight'].innerHTML,/atlas-direction-badge/);}
const pending={...item,phase:'PENDING_LIMIT'};const pd=data(pending,3);t.set(pd);t.renderTable(pd,false);assert.doesNotMatch(elems['ms-highlight'].innerHTML,/atlas-direction-badge|atlas-pnl-panel/);
assert.match(html,/(?:17\.1\.6\.[2345678]-ui|17\.1\.8|17\.2\.0)/);assert.match(css,/#ms-rows \.ms-row:nth-child\(6\)/);assert.match(css,/grid-template-areas:'asset price direction decision'/);assert.match(css,/\.atlas-direction-long \{ background:#087b48/);assert.match(css,/\.atlas-direction-short \{ background:#b92c43/);assert.match(css,/\.ms-highlight-open\.ms-highlight-loss/);assert.match(css,/\.ms-highlight-open\.ms-highlight-profit/);
console.log('v17.1.6.8: direction independent of P&L, all four combinations, neutral and unknown, live quote, pending, seven rows and group separator passed');
