const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.qa={renderLevelsChart,renderChartFor,receiveKline,recoverKlines,syncKlineSubscription,tickChartPrice,validMarketBar,chartGap,pollTradeEvents,loadScannerState,latest:()=>latestData,feed:()=>klineFeed,base:()=>lastBars,select:(sym,tf,mode='levels')=>{selectedSymbol=sym;selectedTf=tf;},setData:d=>{latestData=d;},setSocket:s=>{ws=s;},close:()=>{klineSubscription=null;},resetUi:()=>{checkSlotAlerts=d=>globalThis.alerts.push(d.updated_ts);renderAll=()=>{};refreshDecisionStatus=()=>{};}};})();`);
let now=1796292000000+15000;class Clock extends Date{static now(){return now;}}
const elements={}; const el=id=>elements[id]||(elements[id]={hidden:false,textContent:'',innerHTML:'',clientWidth:700,clientHeight:300});
let drawn=[],updates=0;const lines=[]; const series={setData:b=>{drawn=JSON.parse(JSON.stringify(b));},update:b=>{updates++;if(drawn.at(-1)?.time===b.time)drawn[drawn.length-1]=JSON.parse(JSON.stringify(b));else {assert(b.time>drawn.at(-1).time);drawn.push(JSON.parse(JSON.stringify(b)));}},createPriceLine:o=>{const l={opts:{...o},applyOptions(x){Object.assign(this.opts,x);}};lines.push(l);return l;}};
const chartLib={CandlestickSeries:{},createChart(){return {addSeries:()=>series,remove(){},timeScale:()=>({fitContent(){}})};},createSeriesMarkers(){}};
const profile='V168_PROFIT_5_7',t0=Math.floor(now/60000)*60;
const mkItem=(symbol,tf='1m',last=t0-60)=>({symbol,label:symbol,status:'WATCH',quote_valid:true,quote_ts:now,price:2.5,tick:.001,chart_candles_1m:[{t:last,o:2.5,h:2.6,l:2.4,c:2.5}],candles_5m:[{t:Math.floor(last/300)*300,o:2.5,h:2.6,l:2.4,c:2.5}],candles_15m:[{t:Math.floor(last/900)*900,o:2.5,h:2.6,l:2.4,c:2.5}]});
let item=mkItem('ORDI_USDT'),restData=null,restFails=false,resolveRest=null;let requests=[];
const ctx={document:{readyState:'loading',addEventListener(){},querySelector(){return null},getElementById:el},window:{LightweightCharts:chartLib},console,Date:Clock,Intl,AbortController,setTimeout,clearTimeout,fetch:async url=>{requests.push(url);if(restFails)throw new Error('offline');if(resolveRest)return new Promise(resolve=>{resolveRest.resolve=resolve;});return {ok:true,json:async()=>restData};}};
vm.createContext(ctx);vm.runInContext(src,ctx);const t=ctx.qa;const sent=[];const sock={readyState:1,send:x=>sent.push(JSON.parse(x))};
const bar=(time,tf='Min1',symbol='ORDI_USDT',c=2.52,ts=now)=>({channel:'push.kline',symbol,ts,data:{symbol,interval:tf,t:time,o:2.5,h:2.6,l:2.4,c}});
const rest=times=>({success:true,data:{time:times,open:times.map(()=>2.5),high:times.map(()=>2.6),low:times.map(()=>2.4),close:times.map(()=>2.51)}});
const flush=()=>new Promise(r=>setImmediate(r));
async function candles(){
 restData=rest([t0-60,t0]);t.setData({main_profile:profile,updated_ts:now,instruments:[item]});t.setSocket(sock);t.select(item.symbol,'1m');t.renderChartFor(item);await flush();
 assert.equal(sent[0].method,'sub.kline');assert.equal(sent[0].param.interval,'Min1');assert.equal(requests.length,0);assert.equal(drawn.length,1);await t.recoverKlines(t.feed(),true);assert.equal(drawn.length,2);assert.equal(drawn.at(-1).time,t0);assert.equal(t.base().length,1);assert.match(el('ms-chart-note').textContent,/REST: поточна свічка/);
 assert(t.receiveKline(bar(t0)));assert.equal(drawn.at(-1).close,2.52);const count=updates;assert(t.receiveKline(bar(t0,'Min1',item.symbol,2.53,now+1)));assert.equal(drawn.length,2);assert.equal(updates,count+1);assert.equal(drawn.at(-1).close,2.53);assert.match(el('ms-chart-note').textContent,/WS: поточна свічка/);
 assert.equal(t.receiveKline(bar(t0,'Min1',item.symbol,2.51,now-1)),false);assert.equal(drawn.at(-1).close,2.53);
 assert.equal(t.receiveKline(bar(t0-60)),false);assert.equal(t.receiveKline(bar(t0,'Min5')),false);assert.equal(t.receiveKline(bar(t0,'Min1','LTC_USDT')),false);assert.equal(t.receiveKline(bar(t0+60)),false);assert.equal(t.validMarketBar(t0,2,1,3,2,60),null);
 const before=JSON.stringify(drawn);t.tickChartPrice(item.symbol,9);assert.equal(JSON.stringify(drawn),before);assert.equal(item.chart_candles_1m[0].c,2.5);
 // Skip a minute: actual OHLC is displayed, the missing minute is not fabricated.
 now+=120000;restFails=true;assert(t.receiveKline(bar(t0+120)));await flush();assert(t.chartGap());assert(!drawn.some(b=>b.time===t0+60));assert.match(el('ms-chart-note').textContent,/Пропуск свічок/);
 restFails=false;restData=rest([t0,t0+60,t0+120]);await t.recoverKlines(t.feed(),true);assert(!t.chartGap());assert(drawn.some(b=>b.time===t0+60));assert.equal(drawn.at(-1).close,2.52);assert.equal(t.base().length,1);
 // Fresh scanner-confirmed candles replace provisional WS history; current bar survives.
 item={...item,chart_candles_1m:[...item.chart_candles_1m,{t:t0,o:2.5,h:2.6,l:2.4,c:2.49},{t:t0+60,o:2.5,h:2.6,l:2.4,c:2.48}]};t.setData({main_profile:profile,updated_ts:now,instruments:[item]});t.renderChartFor(item);assert.equal(drawn.find(b=>b.time===t0).close,2.49);assert.equal(drawn.at(-1).time,t0+120);assert.equal(drawn.at(-1).close,2.52);
 // Switching timeframe/symbol unsubscribes, rejects late packets, and limits subscriptions.
 const five=Math.floor(now/300000)*300;restData=rest([five]);t.select(item.symbol,'5m');t.renderChartFor(item);await flush();assert.deepEqual(sent.slice(-2).map(x=>x.method),['unsub.kline','sub.kline']);assert.equal(sent.at(-1).param.interval,'Min5');assert(!t.receiveKline(bar(t0+120)));assert(t.receiveKline(bar(five,'Min5')));assert.equal(drawn.at(-1).time,five);
 const fifteen=Math.floor(now/900000)*900;restData=rest([fifteen]);t.select(item.symbol,'15m');t.renderChartFor(item);await flush();assert.equal(sent.at(-1).param.interval,'Min15');assert(t.receiveKline(bar(fifteen,'Min15')));assert(!t.receiveKline(bar(five,'Min5')));assert.equal(drawn.at(-1).time,fifteen);
 const link=mkItem('LINK_USDT','1m',t0+60);restData=rest([t0+120]);t.setData({instruments:[link]});t.select(link.symbol,'1m');t.renderChartFor(link);await flush();assert.equal(sent.at(-1).param.symbol,'LINK_USDT');assert(!t.receiveKline(bar(t0+120)));assert(t.receiveKline(bar(t0+120,'Min1','LINK_USDT')));
 resolveRest={};const oldFeed=t.feed(),oldRequest=t.recoverKlines(oldFeed,true);await flush();assert(resolveRest.resolve);const oldResolve=resolveRest.resolve;resolveRest=null;restData=rest([t0+120]);t.select(item.symbol,'1m');t.setData({instruments:[item,link]});t.renderChartFor(item);await flush();const switched=JSON.stringify(drawn);oldResolve({ok:true,json:async()=>rest([t0+120])});await oldRequest;assert.equal(JSON.stringify(drawn),switched);assert.notEqual(t.feed(),oldFeed);t.select(link.symbol,'1m');t.renderChartFor(link);await flush();
 const subs=sent.length;t.syncKlineSubscription();assert.equal(sent.length,subs);t.close();t.syncKlineSubscription(true);await flush();assert.equal(sent.at(-1).method,'sub.kline');assert.equal(sent.at(-1).param.symbol,'LINK_USDT');
 t.select(null,'1m');t.syncKlineSubscription();assert.equal(sent.at(-1).method,'unsub.kline');assert(!t.receiveKline(bar(t0+120,'Min1','LINK_USDT')));
 for(const symbol of ['SUI_USDT','NEAR_USDT']){
   const next=mkItem(symbol,'1m',t0+60);restData=rest([t0+120]);t.setData({instruments:[next]});t.select(symbol,'1m');t.renderChartFor(next);await flush();assert.equal(sent.at(-1).param.symbol,symbol);assert.equal(sent.at(-1).param.interval,'Min1');assert(t.receiveKline(bar(t0+120,'Min1',symbol)));assert.equal(drawn.at(-1).close,2.52);assert(!t.receiveKline(bar(t0+120,'Min1','XPT_USDT')));
 }
 const retired=mkItem('ATOM_USDT','1m',t0+60);t.setData({instruments:[retired]});t.select(retired.symbol,'1m');t.syncKlineSubscription();assert.equal(t.feed(),null);assert.equal(sent.at(-1).method,'unsub.kline');assert(!t.receiveKline(bar(t0+120,'Min1','ATOM_USDT')));
 console.log('live MEXC OHLC, independent ticker, validation, gaps, reconnect and snapshot reconciliation passed');
}
async function polling(){
 let local=1000,remote=1000,revision=1000,failIndex=false,fullCount=0,alerts=[];let req=[];let clock=1796292000000;
 class D extends Date{static now(){return clock;}}
 const data=x=>({main_profile:profile,updated_ts:x,last_attempt_ts:x,instruments:[]});
 const i=x=>({...data(x),schema:1,revision:x,active:[],closed:[]});
 const c={document:{readyState:'loading',addEventListener(){},querySelector(){return {content:'https://raw.githubusercontent.com/test/bot/main/multi_scanner_state.json'}},getElementById(){return null}},window:{},Date:D,Intl,console,AbortController,setTimeout,clearTimeout,alerts,fetch:async url=>{req.push(url);if(url.includes('events.json')){if(failIndex)throw new Error('offline');return {ok:true,json:async()=>i(url.startsWith('https')?revision:local)};}fullCount++;return {ok:true,json:async()=>data(url.startsWith('https')?remote:local)};}};
 vm.createContext(c);vm.runInContext(src,c);const q=c.qa;q.resetUi();await q.loadScannerState();assert.equal(q.latest().updated_ts,1000);assert.equal(fullCount,2);assert.deepEqual(alerts,[1000]);
 for(let n=0;n<4;n++){clock+=3000;await q.pollTradeEvents();await flush();}assert.equal(fullCount,2);
 // Event index alone is not authoritative and must not create an alert.
 revision=2000;clock+=3000;await q.pollTradeEvents();await flush();assert.equal(q.latest().updated_ts,1000);assert.deepEqual(alerts,[1000]);assert.equal(fullCount,4);
 remote=2000;clock+=3000;await q.pollTradeEvents();await flush();assert.equal(q.latest().updated_ts,2000);assert.deepEqual(alerts,[1000,2000]);assert.equal(fullCount,6);
 clock+=3000;await q.pollTradeEvents();await flush();assert.equal(fullCount,6);revision=1000;clock+=3000;await q.pollTradeEvents();await flush();assert.equal(q.latest().updated_ts,2000);
 // Even with the event source unavailable, polling the full state recovers.
 failIndex=true;remote=3000;clock+=16000;await q.pollTradeEvents();await flush();assert.equal(q.latest().updated_ts,3000);assert.deepEqual(alerts,[1000,2000,3000]);assert.equal(fullCount,8);assert(req.every(u=>!u.includes('token')));
 console.log('3-second event revision polling, no false alerts, no rollback, retry and legacy fallback passed');
}
(async()=>{await candles();await polling();})().catch(e=>{console.error(e);process.exitCode=1;});
