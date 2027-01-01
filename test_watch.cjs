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

const {recordHour}=require('./zenalgo_watch.cjs'),pending={};
for(const [at,pending_hour] of [[10,'INSIDE'],[25,'STOP'],[26,'STOP'],[26,'TARGET']]){
  recordHour(pending,{k,opened:1,at,pending_hour,age:3,price:88});
}
assert.deepEqual(pending.pendingHour[k],{opened:1,first:10,last:26,maxAge:3,maxGap:15,count:3,STOP:{at:25,price:88}});
assert.equal(pending.fastVerified,undefined);

const {surveyPlans}=require('./zenalgo_watch.cjs');
const priceStats={priceChecks:{A:{last:1990,exchange:1850}}};
const armed={K:[{armed:true,setup_id:'A',expires:9},{armed:true,setup_id:'B',expires:6}]};
surveyPlans(priceStats,armed,2000);
surveyPlans(priceStats,armed,4000);
priceStats.priceChecks.A={last:5900,exchange:3999};
surveyPlans(priceStats,armed,6000);
armed.K[0].retired=true;
surveyPlans(priceStats,armed,8000);
assert.deepEqual(priceStats.planSurvey.A,{checks:3,missing:2,maxGap:2000,last:6000});
assert.deepEqual(priceStats.planSurvey.B,{checks:2,missing:2,maxGap:2000,last:4000});

const {bookInvalidation}=require('./zenalgo_watch.cjs');
for(const side of [-1,1]){
  const events={},plan={setup_id:'Z',side,armed:true,trigger_bar:0,expires:120,invalidation:100};
  const ack={k,setup:'Z',check:'INVALIDATED',at:70000,age:20,book:[69980,69999,99,101]};
  for(const bad of [{setup:'Y'},{age:21},{at:72000,age:2020},{book:[69980,70001,99,101]},
                    {book:[69980,69999,101,99]},{book:[69980,69999,100+side,100+side]}]){
    bookInvalidation(events,plan,{...ack,...bad});
  }
  assert.deepEqual(events,{});
  bookInvalidation(events,plan,ack);
  assert.deepEqual(Object.values(events),[{k,status:'ZONE_INVALID',t:69980,x:100-side,src:'BBO',setup_id:'Z'}]);
}

const {collector}=require('./zenalgo_tape.cjs');
const tape4=collector([k],1000);
const tick4={i:'90071992547409939',t:3000,T:1,p:10,v:7};
for(const msg of [tick4,tick4,{...tick4,t:10001,i:'future'},{...tick4,i:'b',v:2,T:2}])
  tape4.ingest(k,msg,10000);
assert.equal(tape4.snapshot(59999).rows.length,0);
assert.deepEqual(tape4.snapshot(60000).rows,[{k,at:0,n:2,buy:7,sell:2,lastReceived:10000}]);
tape4.ingest(k,{...tick4,t:61000},62000);
assert.ok(tape4.snapshot(120000).rows.every(x=>x.conflict));
assert.equal(tape4.snapshot(1500000).rows.length,0);
console.log('Continuous MEXC minute isolation OK');

{
  const at=Date.now();
  const a={...zoneA,last_bar:Math.floor(at/60000)*60-120,created_at:(at-1500)/1000,
    updated_at:at/1000,watch_ready:true,entry_plan:{sl:90,tp:100}};
  const row={trigger_bar:a.last_bar,data_quality:{quality:'OK',decision_timestamp:a.updated_at}};
  const z=recorder({rows:{[k]:row},positions:{},scenarios:{[k]:{a}}});
  z.accept(k,88,at-100,'ticker');
  z.accept(k,92,at,'ticker');
  assert.deepEqual(Object.values(z.events).map(e=>e.status),['ZONE_TOUCH']);
  const c=require('./zenalgo_books.cjs').cache([k]);
  assert.equal(c.ingest(depth,t),true);
  assert.equal(c.ingest(depth,t+1),false);
  assert.equal(c.ingest({...depth,symbol:'BAD'},t+2),false);
  assert.equal(c.ingest({...depth,data:{...depth.data,cts:t+8}},t+7),false);
  assert.equal(c.rows[k].received,t);
}

{
  const c=collector([k],1000);
  for(const i of [' 42 ',42,'  '])c.ingest(k,{...tick4,i},10000);
  assert.equal(c.snapshot(60000).rows[0].n,1);
  const v=recorder({rows:{[k]:{}},positions:{}});
  const now=Date.now();
  for(const i of [' 42 ',42,'  ',{}])v.trade('perp',{...x,i,t:now});
  assert.equal(Object.values(v.tape)[0].n,1);
}

require('./test_core10_fast_continuity.cjs');

{
  const {archive}=require('./zenalgo_capture.cjs');
  const saved=process.env.MOON_PUBLIC_ARCHIVE;
  delete process.env.MOON_PUBLIC_ARCHIVE;
  require('node:assert/strict').equal(archive('deals')('data',1,'{}'),false);
  process.env.MOON_PUBLIC_ARCHIVE='1';
  const os=require('node:os'),fs=require('node:fs'),path=require('node:path');
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'moon-archive-'));
  const put=archive('deals',dir);
  const raw='{"i":9876543210987654321,"pad":"'+'a'.repeat(262144)+'"}';
  require('node:assert/strict').equal(put('data',123,raw),true);
  if(saved===undefined)delete process.env.MOON_PUBLIC_ARCHIVE;else process.env.MOON_PUBLIC_ARCHIVE=saved;
  process.once('beforeExit',()=>{
    const names=fs.readdirSync(dir);
    require('node:assert/strict').equal(names.length,1);
    require('node:assert/strict').deepEqual(JSON.parse(fs.readFileSync(path.join(dir,names[0]),'utf8')).slice(1),['deals',0,'data',123,raw]);
    fs.rmSync(dir,{recursive:true});
  });
}
