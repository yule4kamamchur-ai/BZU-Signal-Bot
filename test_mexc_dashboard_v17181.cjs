const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.qa={renderLevelsChart,renderChartFor,receiveKline,recoverKlines,chartGap,loadScannerState,feed:()=>klineFeed,metrics:()=>deliveryMetrics,scale:autoscaleTradeLevels,select:(sym,tf)=>{selectedSymbol=sym;selectedTf=tf;chartMode='levels';},setData:d=>{latestData=d;},setSocket:s=>{ws=s;},resetUi:()=>{checkSlotAlerts=()=>{};renderAll=()=>{};refreshDecisionStatus=()=>{};}};})();`);
let now=1796292000000+15000;const t0=Math.floor(now/60000)*60;class Clock extends Date{static now(){return now;}}
const elements={};const el=id=>elements[id]||(elements[id]={hidden:false,textContent:'',innerHTML:'',clientWidth:900,clientHeight:350});
let created=0,removed=0,fit=0,drawn=[],options={},markers=[],lines=[];
const series={setData:b=>{drawn=JSON.parse(JSON.stringify(b))},update:b=>{if(drawn.at(-1)?.time===b.time)drawn[drawn.length-1]=b;else drawn.push(b)},createPriceLine:o=>{const l={opts:{...o},applyOptions(x){Object.assign(this.opts,x);}};lines.push(l);return l;},removePriceLine:l=>{lines=lines.filter(x=>x!==l);},applyOptions:o=>Object.assign(options,o)};
const lib={CandlestickSeries:{},createChart(){created++;return {addSeries:(_,o)=>{options=o;return series},remove(){removed++;lines=[];},timeScale:()=>({fitContent(){fit++;}})}},createSeriesMarkers(s,m){markers=m;return {setMarkers(m){markers=m},detach(){markers=[]}}}};
let requestUrls=[],response=null;
const ctx={document:{readyState:'loading',addEventListener(){},querySelector(){return null},getElementById:el},window:{LightweightCharts:lib},console,Date:Clock,Intl,AbortController,setTimeout,clearTimeout,fetch:async url=>{requestUrls.push(url);return {ok:true,json:async()=>response};}};
vm.createContext(ctx);vm.runInContext(src,ctx);const q=ctx.qa;
const c=t=>({t,o:100,h:101,l:99,c:100});
const item={symbol:'UKOIL_USDT',label:'UKOIL',status:'IN_TRADE',phase:'OPEN',side:1,entry:90.99,stop:90.14,tp:102.85,tick:.01,opened_ts:(t0-180)*1000,stop_effective_ts:(t0-180)*1000,quote_valid:true,quote_ts:now,analysis_fresh:true,price:100,chart_candles_1m:[c(t0-180),c(t0-120),c(t0-60)],candles_5m:[c(Math.floor((t0-300)/300)*300)]};
function setItem(i){q.setData({main_profile:'V168_PROFIT_5_7',updated_ts:now,last_attempt_ts:now,instruments:[i]});}
function rest(times){return {success:true,data:{time:times,open:times.map(()=>100),high:times.map(()=>101),low:times.map(()=>99),close:times.map(()=>100)}};}
(async()=>{
 setItem(item);q.select(item.symbol,'1m');q.renderLevelsChart(item);assert.equal(created,1);assert.equal(fit,1);assert.equal(lines.length,4);
 let scaled=q.scale(()=>({priceRange:{minValue:99,maxValue:101}}));assert.equal(scaled.priceRange.minValue,90.14);assert.equal(scaled.priceRange.maxValue,102.85);
 const next={...item,stop:95.5,chart_candles_1m:[...item.chart_candles_1m,c(t0)]};setItem(next);q.renderLevelsChart(next);assert.equal(created,1);assert.equal(removed,0);assert.equal(fit,1);assert.equal(lines.length,4);assert(!lines.some(x=>x.opts.price===90.14));assert(lines.some(x=>x.opts.price===95.5));
 const closed={...next,status:'WATCH',phase:null};setItem(closed);q.renderLevelsChart(closed);assert.equal(created,1);assert.equal(lines.length,1);scaled=q.scale(()=>({priceRange:{minValue:99,maxValue:101}}));assert.equal(scaled.priceRange.minValue,99);assert.equal(scaled.priceRange.maxValue,101);assert.equal(markers.length,0);
 // Snapshot internal gap: REST fills it without replacing confirmed rows.
 now+=60000;const gap={...item,chart_candles_1m:[c(t0-180),c(t0-60)]};setItem(gap);response=rest([t0-180,t0-120,t0-60,t0,t0+60]);q.setSocket({readyState:1,send(){}});q.renderChartFor(gap);await new Promise(r=>setImmediate(r));assert(!q.chartGap());assert(drawn.some(b=>b.time===t0-120));assert.equal(drawn.find(b=>b.time===t0-180).close,100);assert.equal(created,1);assert(requestUrls.some(u=>u.includes('/contract/kline/UKOIL_USDT')));
 // Switching timeframes creates one new chart and leaves the old markers/lines behind.
 response=rest([]);q.select(item.symbol,'5m');q.renderChartFor(item);await new Promise(r=>setImmediate(r));assert.equal(created,2);assert.equal(removed,1);assert.equal(fit,2);
 q.resetUi();now+=3000;response={main_profile:'V168_PROFIT_5_7',updated_ts:now,last_attempt_ts:now,instruments:[],dashboard_delivery:{state_ready_ts:now-11000,telegram_api_done_ts:now-9000}};await q.loadScannerState();assert.equal(q.metrics().readyAgeMs,11000);assert.equal(q.metrics().telegramDeltaMs,9000);
 console.log('Persistent chart, level autoscale, real gap repair, independent telemetry passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
