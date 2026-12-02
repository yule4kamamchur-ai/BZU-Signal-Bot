// Execute the actual snapshot loader in a minimal sandbox, without a browser/network.
const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const source=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/,`globalThis.__test={loadScannerState,latest:()=>latestData,source:()=>snapshotSource,failed:()=>scannerFetchError}; checkSlotAlerts=()=>{}; renderAll=()=>{}; renderMeta=()=>{}; })();`);
const profile='V168_PROFIT_5_7';let pages={main_profile:profile,updated_ts:1000,instruments:[]},raw={main_profile:profile,updated_ts:2000,instruments:[]},failRaw=false,failPages=false;
const context={document:{readyState:'loading',addEventListener(){},querySelector(){return {content:'https://raw.githubusercontent.com/test/bot/main/multi_scanner_state.json'}},getElementById(){return null}},Date,AbortController,setTimeout,clearTimeout,console,fetch:async url=>{
 const isRaw=url.startsWith('https://raw.'); if(isRaw?failRaw:failPages)throw new Error('offline');
 return {ok:true,json:async()=>JSON.parse(JSON.stringify(isRaw?raw:pages))};
}};
vm.createContext(context);vm.runInContext(source,context);
(async()=>{
 const t=context.__test;await t.loadScannerState();assert.equal(t.latest().updated_ts,2000);assert.equal(t.source(),'GitHub state');
 raw={main_profile:profile,updated_ts:2000,last_attempt_ts:3000,health:{status:'FAILED_DATA'},instruments:[]};pages={main_profile:profile,updated_ts:2000,instruments:[]};await t.loadScannerState();assert.equal(t.latest().last_attempt_ts,3000);
 failRaw=true;pages={main_profile:profile,updated_ts:4000,instruments:[]};await t.loadScannerState();assert.equal(t.latest().updated_ts,4000);assert.equal(t.source(),'Pages / worker');assert.equal(t.failed(),false);
 pages={updated_ts:5000,instruments:[{status:'IN_TRADE'}]};await t.loadScannerState();assert.equal(t.latest().updated_ts,4000);assert.equal(t.failed(),true);
 failPages=true;await t.loadScannerState();assert.equal(t.latest().updated_ts,4000);assert.equal(t.failed(),true);
 console.log('5 dashboard snapshot regressions passed');
})().catch(e=>{console.error(e);process.exitCode=1});
