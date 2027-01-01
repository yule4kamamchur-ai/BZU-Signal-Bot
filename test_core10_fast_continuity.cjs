'use strict';
const assert=require('node:assert/strict');
const {directGapSeed,surveyDirect}=require('./zenalgo_watch.cjs');
const {hotBookTick}=require('./zenalgo_bridge.cjs');
const st={updated:100,positions:{A:{opened:1},B:{opened:2}},
  observer_resume_direct:{A:{opened:1,at:91000},B:{opened:3,at:92000}},
  observer_resume_observed:{A:{opened:1,at:99000}},
  watch:{parent:90,stats:{lastVerified:{A:{opened:1,at:98000}},
      lastDirect:{A:{opened:1,at:90000},B:{opened:2,at:110001}},
      lastObserved:{A:{opened:1,at:99500}}}}};
assert.deepEqual(directGapSeed(st,'lastDirect',100000),{A:{opened:1,at:91000}});
assert.deepEqual(directGapSeed(st,'lastObserved',100000),{A:{opened:1,at:99500}});
assert.deepEqual(directGapSeed({...st,observer_resume_direct:{},watch:{stats:{lastVerified:st.watch.stats.lastVerified}}},'lastDirect',100000),{});

for(const [opened,at,valid] of [[50,49999,false],[50,50000,false],[50,50001,true],[0,50001,false],[true,50001,false]]){
  const s={positions:{A:{opened}},observer_resume_direct:{A:{opened,at}}};
  assert.deepEqual(directGapSeed(s,'lastDirect',100000),valid?{A:{opened,at}}:{});
}
const openedScope={A:{opened:100}};
for(const [exchange,valid] of [[99900,false],[100000,false],[100001,true]]){
  const newStats={};
  surveyDirect(newStats,openedScope,{A:{opened:100,exchange,at:100500}},100600);
  assert.equal(newStats.directCoverage.A.missing,valid?0:1);
}
const stats={},scope={A:{opened:1}},ack={A:{opened:1,at:101000,exchange:100900}};
surveyDirect(stats,scope,ack,101200); // fresh direct check
surveyDirect(stats,scope,ack,103200); // same ack never double-counted
ack.A={opened:1,at:104900,exchange:103001};
surveyDirect(stats,scope,ack,105200); // exchange older than 2s at survey
ack.A={opened:1,at:106000,exchange:106100};
surveyDirect(stats,scope,ack,106200); // invalid future exchange
ack.A={opened:2,at:107000,exchange:106900};
surveyDirect(stats,scope,ack,107200); // wrong identity
assert.equal(stats.directCoverage.A.checks,5);
assert.equal(stats.directCoverage.A.missing,4);

const row={symbol:'A',via:'push.depth.full',timestamp:100000,received:100010,bid1:99,ask1:101};
assert.deepEqual(hotBookTick(row,'A',100100,99000,105000),[100000,100010,99,101]);
for(const bad of [
  {...row,symbol:'B'}, {...row,via:'REST'}, {...row,timestamp:98999},
  {...row,received:99999}, {...row,received:100101},
  {...row,bid1:102}, {...row,ask1:Infinity}, {...row,bid1:'99'},
]) assert.equal(hotBookTick(bad,'A',100100,99000,105000),undefined);
assert.equal(hotBookTick(row,'A',100501,99000,105000),undefined); // cache freshness 500 ms
assert.equal(hotBookTick(row,'A',105000,99000,105000),undefined); // bridge expired
console.log('CORE10 direct-gap/coverage/bridge hot-book invariants PASS');
