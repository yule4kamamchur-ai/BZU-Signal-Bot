const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const source=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.qa={loadScannerState,pollTradeEvents,latest:()=>latestData,preferred:()=>preferredStateLabel,resetUi:()=>{checkSlotAlerts=d=>globalThis.alerts.push(d.updated_ts);renderAll=()=>{};refreshDecisionStatus=()=>{};}};})();`);
let now=1796810400000, raw=now-2000, pages=raw, rawIndex=raw,pagesIndex=raw;
let failedRawState=false,failedRawIndex=false,failedPagesIndex=false;
const requests=[],alerts=[];
class Clock extends Date {static now(){return now;}}
const snapshot=t=>({main_profile:'V168_PROFIT_5_7',updated_ts:t,last_attempt_ts:t,health:{status:'OK',expected_interval_sec:120},instruments:[]});
const index=t=>({...snapshot(t),schema:1,revision:t,active:[],closed:[]});
const ctx={document:{readyState:'loading',addEventListener(){},querySelector(s){return s.includes('bzu-state-source')?{content:'https://raw.githubusercontent.com/test/bot/main/multi_scanner_state.json'}:null;},getElementById(){return null}},window:{},Date:Clock,Intl,console,AbortController,setTimeout,clearTimeout,alerts,fetch:async(url,opts)=>{const isRaw=url.startsWith('https://'),event=url.includes('events.json');requests.push({isRaw,event,url,credentials:opts.credentials});if((isRaw&&event&&failedRawIndex)||(!isRaw&&event&&failedPagesIndex)||(isRaw&&!event&&failedRawState))throw new Error('offline');return {ok:true,json:async()=>event?index(isRaw?rawIndex:pagesIndex):snapshot(isRaw?raw:pages)};}};
vm.createContext(ctx);vm.runInContext(source,ctx);const q=ctx.qa;q.resetUi();
const full=()=>requests.filter(x=>!x.event).length;
const backupEvents=()=>requests.filter(x=>x.event&&!x.isRaw).length;
const tick=async(ms=3000)=>{now+=ms;await q.pollTradeEvents();};
(async()=>{
 await q.loadScannerState();assert.equal(full(),1);assert.equal(q.latest().updated_ts,raw);assert.deepEqual(alerts,[raw]);
 // Healthy raw: 10 primary index polls, only 3 standby index polls, and
 // one periodic full fetch (not two). No duplicate alerts for same revision.
 for(let i=0;i<10;i++)await tick();assert.equal(full(),2);assert.equal(backupEvents(),3);assert.equal(alerts.length,1);
 // A new index ahead of the actual snapshot does not create a trade/alert.
 rawIndex=now+1000;await tick();assert.equal(full(),4);assert.equal(alerts.length,1);
 raw=rawIndex;await tick();assert.equal(full(),5);assert.deepEqual(alerts,[1796810398000,raw]);
 // A primary state failure triggers the standby state immediately.
 rawIndex=now+1000;pages=rawIndex;pagesIndex=pages;failedRawState=true;await tick();assert.equal(full(),7);assert.equal(q.latest().updated_ts,pages);assert.equal(q.preferred(),'Pages / worker');
 // Now Pages is preferred. Raw may still have fresher data; standby probe
 // must eventually switch sources, without waiting for the next full poll.
 failedRawState=false;raw=now+1000;rawIndex=raw;const n=full();await tick(12000);assert.equal(full(),n+1);assert.equal(q.latest().updated_ts,raw);assert.equal(q.preferred(),'GitHub state');
 // If both event indices are unavailable, an unchanged primary state still
 // causes the full standby fetch on fallback. The newer state wins.
 failedRawIndex=failedPagesIndex=true;pages=now+1000;const old=full();await tick(16000);assert.equal(full(),old+2);assert.equal(q.latest().updated_ts,pages);
 // Older responses cannot roll back the dashboard or resend alerts.
 const latest=q.latest().updated_ts, count=alerts.length;pages=latest-3000;raw=latest-6000;await tick(16000);assert.equal(q.latest().updated_ts,latest);assert.equal(alerts.length,count);
 assert(requests.every(x=>x.credentials==='omit'&&!x.url.includes('token')));
 console.log('PASS: healthy single full-state download, standby throttling, index-only nonexecution, source failover, stale/fallback, monotonic alerts');
})().catch(e=>{console.error(e);process.exitCode=1;});
