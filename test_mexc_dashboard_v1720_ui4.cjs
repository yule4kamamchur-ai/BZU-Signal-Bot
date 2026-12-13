const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.qa={renderChartFor,receiveKline,recoverKlines,syncKlineSubscription,wireChartFullscreen,feed:()=>klineFeed,base:()=>lastBars,select:(sym,tf)=>{selectedSymbol=sym;selectedTf=tf;},setData:d=>{latestData=d;},setSocket:s=>{ws=s;}};})();`);
let now=1796550527407;class Clock extends Date{static now(){return now;}}
const step=14400,t0=Math.floor(now/1000/step)*step, m15=Math.floor(now/900000)*900;
const classes=()=>({values:new Set(),toggle(s,on){on?this.values.add(s):this.values.delete(s)},contains(s){return this.values.has(s)}});
const els={},listeners={};const el=id=>els[id]||(els[id]={hidden:false,textContent:'',innerHTML:'',clientWidth:800,clientHeight:350,classList:classes(),attrs:{},setAttribute(k,v){this.attrs[k]=v},addEventListener(k,f){this[k]=f},focus(){}});
let created=0,removed=0,fit=0,drawn=[],markers=[],opts,lines=[],requests=[],pending=null,fail=false,response;
const series={setData:b=>{drawn=JSON.parse(JSON.stringify(b))},update:b=>{if(drawn.at(-1)?.time===b.time)drawn[drawn.length-1]=b;else drawn.push(b)},applyOptions(){},createPriceLine(o){const l={opts:o,applyOptions(o){this.opts=o}};lines.push(l);return l},removePriceLine(l){lines=lines.filter(x=>x!==l)}};
const lib={CandlestickSeries:{},createChart(_,o){created++;opts=o;return {addSeries:()=>series,remove(){removed++;lines=[]},timeScale:()=>({fitContent(){fit++}})}},createSeriesMarkers(_,m){markers=m;return {setMarkers(m){markers=m},detach(){markers=[]}}}};
const doc={readyState:'loading',querySelector(){return null},getElementById:el,body:{classList:classes()},addEventListener(k,f){listeners[k]=f}};
const ctx={document:doc,window:{LightweightCharts:lib},Date:Clock,Intl,console,AbortController,setTimeout,clearTimeout,fetch:async(url,o)=>{requests.push({url,signal:o.signal});if(fail)throw new Error('offline');if(pending)return new Promise(r=>{pending.resolve=r});return {ok:true,json:async()=>response}}};
vm.createContext(ctx);vm.runInContext(source,ctx);const q=ctx.qa;const sent=[];
const c=t=>({t,o:100,h:102,l:98,c:101});
const item={symbol:'UKOIL_USDT',label:'UKOIL',status:'IN_TRADE',phase:'OPEN',side:1,entry:100,stop:98,tp:105,tick:.01,price:101,quote_valid:true,quote_ts:now,opened_ts:(t0-1800)*1000,stop_effective_ts:(t0-1800)*1000,candles_15m:[c(m15-900)],chart_candles_1m:[]};
const other={...item,symbol:'LINK_USDT',label:'LINK'};
const data={main_profile:'V168_PROFIT_5_7',updated_ts:now,instruments:[item,other]};const original=JSON.stringify(data);
const rest=times=>({success:true,data:{time:times,open:times.map(()=>100),high:times.map(()=>102),low:times.map(()=>98),close:times.map(()=>101)}});
const msg=(t,interval='Hour4',symbol=item.symbol,p=101.5)=>({channel:'push.kline',symbol,ts:now,data:{symbol,interval,t,o:100,h:102,l:98,c:p}});
const flush=()=>new Promise(r=>setImmediate(r));
(async()=>{
 q.setData(data);q.setSocket({readyState:1,send(s){sent.push(JSON.parse(s))}});q.select(item.symbol,'15m');q.renderChartFor(item);assert.equal(requests.length,0);assert.equal(sent[0].param.interval,'Min15');
 response=rest(Array.from({length:101},(_,i)=>t0-(100-i)*step));q.select(item.symbol,'4h');q.renderChartFor(item);await flush();
 assert.equal(requests.length,1);assert.match(requests[0].url,/interval=Hour4/);assert.equal(sent.at(-1).param.interval,'Hour4');assert.equal(sent.at(-2).method,'unsub.kline');assert.equal(drawn.length,101);assert.equal(q.base().length,0);assert.equal(el('ms-chart-title').textContent,'UKOIL · H4');assert(markers.some(m=>m.time===t0-step));assert.match(el('ms-chart-note').textContent,/H4, лише графік MEXC/);assert.match(opts.timeScale.tickMarkFormatter(t0),/\d{2}\.\d{2}/);assert.equal(created-removed,1);
 for(let i=0;i<100;i++)q.renderChartFor(item);assert.equal(requests.length,1);assert.equal(sent.length,3);assert.equal(created-removed,1);
 assert(!q.receiveKline(msg(t0,'Min15')));assert(!q.receiveKline(msg(t0,'Hour4','LINK_USDT')));assert(!q.receiveKline(msg(t0+step)));assert(q.receiveKline(msg(t0)));assert.equal(drawn.at(-1).close,101.5);
 // Bounded H4 live history and no mutation of the scanner payload.
 for(let i=1;i<=300;i++){now+=step*1000;assert(q.receiveKline(msg(t0+i*step)));}assert.equal(q.feed().bars.size,240);assert.equal(drawn.length,240);assert.equal(JSON.stringify(data),original);
 // Unchanged feed state and network traffic on entering/exiting viewport fullscreen.
 q.wireChartFullscreen();const btn=el('ms-chart-fullscreen'),panel=el('ms-chart-panel');const counts=[requests.length,sent.length,created,removed,fit];
 for(let i=0;i<200;i++){await btn.click();assert(panel.classList.contains('atlas-chart-expanded'));await btn.click();assert(!panel.classList.contains('atlas-chart-expanded'));}assert.deepEqual([requests.length,sent.length,created,removed,fit],counts);
 await btn.click();listeners.keydown({key:'Escape',preventDefault(){}});assert(!panel.classList.contains('atlas-chart-expanded'));assert(!doc.body.classList.contains('atlas-chart-scroll-lock'));assert.equal(btn.attrs['aria-pressed'],'false');
 // Aborted response must not overwrite a newly selected asset or timeframe.
 pending={};const old=q.feed(),oldReq=q.recoverKlines(old,true);await flush();const resolve=pending.resolve;pending=null;response=rest([t0]);q.select(other.symbol,'15m');q.renderChartFor(other);await flush();const switched=JSON.stringify(drawn);assert(requests.find(x=>x.url.includes('Hour4')&&x.signal.aborted));resolve({ok:true,json:async()=>rest([t0])});await oldReq;assert.equal(JSON.stringify(drawn),switched);assert.notEqual(q.feed(),old);assert.equal(sent.at(-1).param.interval,'Min15');
 // UI4.1: browser REST is entirely blocked, but the existing scanner snapshot
 // contains 100 closed H4 candles. No direct REST call or secondary feed needed.
 const bucket=Math.floor(now/1000/step)*step;
 const snapshot=(price)=>Array.from({length:100},(_,i)=>({t:bucket-(100-i)*step,o:price,h:price+2,l:price-2,c:price+1}));
 const a={...item,chart_candles_4h:snapshot(100)},b={...other,chart_candles_4h:snapshot(200)};
 const closedHistory=[{symbol:a.symbol,v1713_policy:'V1713_ADAPTIVE_RETENTION',side:1,closed_ts:(bucket-2*step+60)*1000,exit:101,net_usd:5.1,reason:'TP'},{symbol:a.symbol,v1713_policy:'V1713_ADAPTIVE_RETENTION',side:-1,closed_ts:(bucket-step+60)*1000,exit:102,net_usd:-4.2,reason:'SL'}];
 q.setData({...data,instruments:[a,b],closed_history:closedHistory});fail=true;
 const beforeRequests=requests.length;
 q.select(a.symbol,'4h');q.renderChartFor(a);await flush();assert.equal(requests.length,beforeRequests);assert.equal(drawn.length,100);assert.equal(drawn[0].open,100);assert.match(el('ms-chart-note').textContent,/Історія H4: з бота/);
 const exits=markers.filter(m=>m.shape==='square');assert.equal(exits.length,2);assert(exits.every(m=>m.text===''));assert.equal(exits[0].color,'#22c55e');assert.equal(exits[1].color,'#ef4444');assert.equal(exits[0].position,'aboveBar');assert.equal(exits[1].position,'belowBar');assert(q.receiveKline(msg(bucket)));assert.equal(drawn.length,101);assert.equal(drawn.at(-1).close,101.5);
 q.select(b.symbol,'4h');q.renderChartFor(b);await flush();assert.equal(requests.length,beforeRequests);assert.equal(drawn.length,100);assert.equal(drawn[0].open,200);assert(!q.receiveKline(msg(bucket)));
 const refreshed={...b,chart_candles_4h:snapshot(201)};q.setData({...data,instruments:[a,refreshed]});q.renderChartFor(refreshed);assert.equal(drawn[0].open,201);
 // Simulate an old snapshot without H4 and a lone WS candle: never display it
 // as a complete 4-hour history, and do not send REST in a tight retry loop.
 q.setData(data);q.select(item.symbol,'4h');q.renderChartFor(item);await flush();const unavailableRequests=requests.length;
 assert(q.receiveKline(msg(bucket)));assert.equal(created-removed,0);assert.match(el('ms-chart-note').textContent,/H4/);
 for(let i=0;i<100;i++)q.renderChartFor(item);assert.equal(requests.length,unavailableRequests);
 console.log('UI4.1 H4: scanner-first history with offline browser REST, correct symbols, live update, snapshot refresh, lone-candle guard and bounded retry passed');
 console.log('UI4 H4: historical and live candles, markers, single subscription, bounded 240 bars, stale-response abort, 400 fullscreen actions passed');
})().catch(e=>{console.error(e);process.exitCode=1});
