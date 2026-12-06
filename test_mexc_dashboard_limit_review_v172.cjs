const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const source=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/, 'globalThis.__test={decisionView}; })();');
const ctx={document:{readyState:'loading',addEventListener(){},querySelector(){return null},getElementById(){return null}},window:{},console,Date,Intl};
vm.createContext(ctx);vm.runInContext(source,ctx);
const view=ctx.__test.decisionView;
const pending={status:'IN_TRADE',phase:'PENDING_LIMIT',side:1,entry:100,stop:98,tp:110,analysis_fresh:true,quote_valid:true};
for (const status of ['KEEP','WATCH_OPPOSING_MOVE','DATA_UNAVAILABLE','WAIT_STRUCTURE','CANCEL']) {
  assert.equal(view({...pending,limit_review:{status}}).reason,'Лімітна заявка ще не виконана');
}
assert.match(view({...pending,limit_review:{status:'KEEP'}},true).reason,/дані несвіжі/);
assert.equal(view({status:'WATCH',limit_review:{status:'CANCEL'}}).reason,view({status:'WATCH'}).reason);
assert.equal(view({...pending,phase:'OPEN',limit_review:{status:'CANCEL'}}).reason,'Позиція відкрита в PAPER');
assert.equal(view(pending).reason,'Лімітна заявка ще не виконана');
console.log('Restored LIMIT display: ordinary pending, stale, open and obsolete review fields ignored');
