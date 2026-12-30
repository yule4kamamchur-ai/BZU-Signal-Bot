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

const {gapTracker}=require('./zenalgo_watch.cjs');
const previous={positions:{K:{opened:1},Y:{opened:2}},watch:{stats:{lastVerified:{
  K:{opened:1,at:1000},Y:{opened:1,at:1000}}}}};
const tracker=gapTracker(previous);
tracker.receive('K',16000);tracker.receive('K',17000);tracker.receive('Y',20000);
assert.deepEqual(tracker.summary().handoffMs,[15000]);
assert.equal(tracker.summary().fullGapMs.max,15000);
assert.equal(tracker.summary().fullGapMs.n,2);
const zoneA={setup_id:'A',direction:1,zone:{lo:91,hi:93},expires_at:t/1000+120,invalidation_level:90};
const zoneB={...zoneA,setup_id:'B',invalidation_level:89};
const two=recorder({rows:{[k]:{}},positions:{},scenarios:{[k]:{a:zoneA,b:zoneB}}});
two.accept(k,92,t,'ticker');
assert.equal(Object.keys(two.events).length,2);
two.accept(k,89.5,t,'ticker');
assert.equal(Object.values(two.events).find(e=>e.status==='ZONE_INVALID').setup_id,'A');
console.log('MOON handoff and zone isolation OK');

const {decode:book}=require('./zenalgo_quote.cjs');
const depth={symbol:k,channel:'push.depth.full',data:{cts:t,bids:[[90,2]],asks:[[91,3]]}};
assert.equal(book(depth,k,t).bid1,90);
assert.equal(book(depth,'X',t),undefined);
assert.equal(book(depth,k,t+2001),undefined);
assert.equal(book(depth,k,t-1),undefined);
assert.equal(book({...depth,data:{...depth.data,asks:[[88,1]]}},k,t),undefined);
r.trade('perp',{...x,T:1});
assert.equal(Object.values(r.tape)[0].conflict,true);
assert.equal(r.stats.conflicts,1);
console.log('MOON executable BBO and conflicting IDs OK');

// Omitting a watch file during runner handoff must not erase a prior live gap.
const resumed=gapTracker({positions:previous.positions,observer_resume:previous.watch.stats.lastVerified});
resumed.receive('K',151000);resumed.receive('Y',151000);
assert.deepEqual(resumed.summary().handoffMs,[150000]);
assert.equal(resumed.summary().fullGapMs.n,1);
const latest=gapTracker({...previous,observer_resume:{K:{opened:1,at:300}}});
latest.receive('K',1800);
assert.deepEqual(latest.summary().handoffMs,[800]);
