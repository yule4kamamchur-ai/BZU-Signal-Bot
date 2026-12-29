const assert=require('node:assert/strict'),{recorder,spotTrades}=require('./zenalgo_watch.cjs');
const k='SOL_USDT',r=recorder({rows:{[k]:{}},positions:{[k]:{side:1,sl:90,tp:115,opened:1}}});
let t=Date.now();
const x={k,t,p:89,i:'1',v:6,T:2};
r.trade('perp',x);r.trade('perp',x);
assert.equal(r.stats.duplicate,1);assert.equal(Object.values(r.tape)[0].sell,6);
assert.equal(Object.values(r.events)[0].status,'STOP_TOUCH');
r.accept(k,116,t-3000,'ticker');assert.equal(Object.values(r.events).length,1);
assert.throws(()=>spotTrades(Buffer.from([10,50,1])));
const observeZone=recorder({rows:{[k]:{scenario:{zone:{lo:90,hi:95},setup_id:'Z',strategy_id:'Starter',direction:1,expires_at:t/1000+10}}},positions:{}});
observeZone.accept(k,92,t,'ticker');
assert.equal(Object.values(observeZone.events)[0].setup_id,'Z');
assert.equal(Object.values(observeZone.events)[0].status,'ZONE_TOUCH');
console.log('Observer OK');

const pct=require('./zenalgo_watch.cjs').percentiles;
require('node:assert/strict').deepEqual(pct([1,5,2,9]),{n:4,p50:2,p95:9,p99:9,max:9});
require('node:assert/strict').equal(pct([]),null);
