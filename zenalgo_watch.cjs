// Read-only MEXC observer between scans. No account keys or exchange orders.
'use strict';
const fs=require('node:fs');
function decode(buf){
  const fields={};let i=0;
  function integer(){
    let n=0,j=1;
    for(let k=0;k<10&&i<buf.length;k++){
      const byte=buf[i++];n+=(byte&127)*j;
      if(byte<128)return n;j*=128;
    }
    throw Error("invalid varint");
  }
  while(i<buf.length){
    const key=integer(),id=Math.floor(key/8),wire=key%8;
    let v;if(wire===0)v=integer();
    else if([1,2,5].includes(wire)){
      const n=wire===2?integer():wire===1?8:4;
      if(n>buf.length-i)throw Error('truncated protobuf');
      v=buf.subarray(i,i+n);i+=n;
    }else throw Error('unknown type');
    (fields[id]??=[]).push(v);
  }
  return fields;
}
function spotTrades(buf){
  const m=decode(buf),k=String(m[3]?.[0]).replace(/USDT$/,'_USDT');
  if(!m[314])return [];
  return (decode(m[314][0])[1]||[]).map(x=>{
    const f=decode(x);
    return {k,p:Number(f[1]?.[0]),v:Number(f[2]?.[0]),T:f[3]?.[0],t:f[4]?.[0],i:f[5]?.[0]?.toString()};
  });
}
function percentiles(gaps){
  if(!gaps.length)return null;
  const sorted=[...gaps].sort((a,b)=>a-b);
  const q=p=>sorted[Math.ceil(p*sorted.length)-1];
  return {n:sorted.length,p50:q(.5),p95:q(.95),p99:q(.99),max:q(1)};
}
function gapTracker(state){
  const previous={...state.observer_resume,...state.watch?.stats?.lastVerified}, lastVerified={}, gaps=[], bridges=[];
  for(const [k,p] of Object.entries(state.positions)){
    if(previous[k]?.opened===p.opened)lastVerified[k]=previous[k];
  }
  const first=new Set();
  function receive(k,at){
    const prior=lastVerified[k],p=state.positions[k];
    if(!p||!Number.isSafeInteger(at)||prior&&prior.at>=at)return;
    if(prior){
      const gap=at-prior.at;
      gaps.push(gap);
      if(!first.has(k))bridges.push(gap);
    }
    lastVerified[k]={opened:p.opened,at};
    first.add(k);
  }
  return {receive,summary:()=>({lastVerified,fullGapMs:percentiles(gaps),handoffMs:bridges})};
}
// CORE10 optional telemetry: preserve the most recent clock of the same
// active position. A replay or funding-pending sample never seeds direct time.
function directGapSeed(state,field,now){
  const names={lastDirect:'observer_resume_direct',lastObserved:'observer_resume_observed'};
  if(!names[field])return {};
  const result={};
  for(const clock of [state[names[field]],state.watch?.stats?.[field]]){
    if(!clock||typeof clock!=='object')continue;
    for(const [k,r] of Object.entries(clock)){
      const p=state.positions[k];
      if(!r||!p||!Number.isSafeInteger(p.opened*1000)||!Number.isSafeInteger(p.opened)||p.opened<=0||
         r.opened!==p.opened||!Number.isSafeInteger(r.at)||
         r.at<=p.opened*1000||r.at>now||r.at<=(result[k]?.at||0))continue;
      result[k]={opened:p.opened,at:r.at};
    }
  }
  return result;
}
// Unlike legacy coverage (a submitted BBO), this requires a *new direct
// worker acknowledgement* carrying an executable quote no older than 2 s.
// Replayed history and funding-pending samples are intentionally excluded.
function surveyDirect(stats,positions,direct,now){
  for(const [k,p] of Object.entries(positions)){
    const a=(stats.directCoverage??={})[k]??={opened:p.opened,checks:0,missing:0,maxGap:0};
    const v=direct[k];
    const fresh=v&&Number.isSafeInteger(p.opened)&&p.opened>0&&Number.isSafeInteger(p.opened*1000)&&
      v.opened===p.opened&&Number.isSafeInteger(v.at)&&Number.isSafeInteger(v.exchange)&&
      v.at>(a.last||0)&&p.opened*1000<v.exchange&&v.exchange<=v.at&&v.at<=now&&now-v.exchange<=2000;
    if(a.last)a.maxGap=Math.max(a.maxGap,now-a.last);
    a.last=now;a.checks++;
    if(!fresh)a.missing++;
  }
}

// Retire only the checked setup. A price on the executable side can cross
// invalidation before the last trade changes. Preserve its exchange time.
function bookInvalidation(events,plan,ack){
  const [t,received,bid,ask]=ack.book||[];
  if(ack.check!=='INVALIDATED'||!plan.armed||ack.setup!==plan.setup_id||
     ![t,received,ack.at].every(Number.isSafeInteger)||t>received||received>ack.at||
     ack.at-t>2000||ack.age!==ack.at-t||t<(plan.trigger_bar+60)*1000||
     ack.at>=plan.expires*1000||!(bid>0&&ask>=bid&&Number.isFinite(ask)))return;
  const x=plan.side>0?bid:ask;
  if(!(plan.side*(x-plan.invalidation)<=0))return;
  const id=ack.k+'/'+ack.setup+'/invalid';
  events[id]??={k:ack.k,status:'ZONE_INVALID',t,x,src:'BBO',setup_id:ack.setup};
}
function recordHour(stats,ack){
  const r=(stats.pendingHour??={})[ack.k]??={opened:ack.opened,first:ack.at,count:0,maxGap:0,maxAge:0};
  if(r.opened!==ack.opened||ack.at<=r.last)return;
  if(r.last)r.maxGap=Math.max(r.maxGap,ack.at-r.last);
  r.last=ack.at;r.count++;r.maxAge=Math.max(r.maxAge,ack.age);
  if(ack.pending_hour!=='INSIDE')r[ack.pending_hour]??={at:ack.at,price:ack.price};
}
// Count fresh decisions for each armed plan separately. A busy symbol, a
// previous cycle or a cached quote cannot fill another plan's missing interval.
function surveyPlans(stats,plans,now){
  for(const list of Object.values(plans))for(const a of list){
    if(!a.armed||a.retired||a.priceRetired||!a.setup_id||a.expires*1000<=now)continue;
    const id=a.setup_id,v=stats.priceChecks?.[id];
    const r=(stats.planSurvey??={})[id]??={checks:0,missing:0,maxGap:0};
    const fresh=v&&v.last>(r.last||0)&&v.last<=now&&now-v.exchange<=2000;
    if(r.last)r.maxGap=Math.max(r.maxGap,now-r.last);
    r.last=now;r.checks++;
    if(!fresh)r.missing++;
  }
}
function recorder(state){
  const latest={},tape={},seen=new Map(),events={},stats={start:Date.now(),reconnects:0,errors:0,duplicate:0,stale:0,rest:0,http429:0,samples:0,maxGap:0};
  const plans={};
  for(const [k,d] of Object.entries(state.rows)){
    const active=state.positions[k];
    plans[k]=active?[active]:[];
    if(active)continue;
    const zones=Object.values(state.scenarios?.[k]||{});
    if(!zones.length&&d.scenario)zones.push(d.scenario);
    for(const a of zones){
      if(!a.zone||a.expires_at*1000<=Date.now())continue;
      const armed=a.watch_ready===true&&d.data_quality?.quality==='OK'&&
        d.trigger_bar===a.last_bar&&a.updated_at===d.data_quality.decision_timestamp;
      plans[k].push({system:a.strategy_id,family:a.signal_family,side:a.direction,zone:a.zone,
        setup_id:a.setup_id,expires:a.expires_at,trigger_bar:a.last_bar,armed,
        validFrom:Math.max(a.created_at||0,a.updated_at||0)*1000,
        invalidation:a.invalidation_level,sl:a.entry_plan?.sl,tp:a.entry_plan?.tp});
    }
    for(const c of d.suite?.candidates||[]){
      if(!c.reject&&!plans[k].some(a=>a.system===c.system&&a.family===c.family&&a.side===c.side))
        plans[k].push(c);
    }
  }
  function accept(k,x,t,src){
    const age=Date.now()-t;
    if(!state.rows[k]||!Number.isFinite(t)||!Number.isFinite(x)||x<=0||age>2000||age<0||t<(latest[k]?.t||0)){stats.stale++;return;}
    if(latest[k])stats.maxGap=Math.max(stats.maxGap,t-latest[k].t);
    latest[k]={x,t,src};
    for(const p of plans[k]){
      if(p.expires&&t>=p.expires*1000)continue;
      const id=k+'/'+(p.opened||p.setup_id||[p.system,p.family,p.side,p.trigger_bar].join('/'));
      if(p.setup_id){
        if(t<p.validFrom||t<(p.trigger_bar+60)*1000||p.retired)continue;
        if(p.side*(x-p.invalidation)<=0){
          p.retired=true;
          events[id+'/invalid']={k,status:'ZONE_INVALID',t,x,src,setup_id:p.setup_id};
          continue;
        }
        if(p.armed){
          const r=(stats.reviews??={})[id]??={n:0,maxGap:0};
          if(r.at)r.maxGap=Math.max(r.maxGap,t-r.at);
          r.n++;r.at=t;
          r.status=p.side*(x-p.sl)<=0||p.side*(x-p.tp)>=0?'OUTSIDE_PLAN':
            p.zone.lo<=x&&x<=p.zone.hi?'RECHECK':'WAIT';
          if(r.status==='OUTSIDE_PLAN')p.retired=true;
        }
      }
      const status=!p.setup_id&&p.side*(x-p.sl)<=0?'STOP_TOUCH':!p.setup_id&&p.side*(x-p.tp)>=0?'TARGET_TOUCH':
         p.zone&&p.zone.lo<=x&&x<=p.zone.hi?'ZONE_TOUCH':null;
      if(status&&!events[id+'/'+status])events[id+'/'+status]={k,status,t,x,src,setup_id:p.setup_id};
    }
  }
  function trade(src,{k,t,i,v,p,T}){
    if(!state.rows[k]||!i||![1,2].includes(T)||!Number.isSafeInteger(t)||!(v>0&&Number.isFinite(v)&&p>0&&Number.isFinite(p)))return;
    if(t<stats.start||t>Date.now())return;
    if(typeof i==='string')i=i.trim();
    if(!i||!['number','string'].includes(typeof i))return;
    if(typeof i==='number'&&!Number.isSafeInteger(i)){stats.unsafeIds=(stats.unsafeIds||0)+1;return;}
    const key=JSON.stringify([src,k,String(i)]);
    const at=Math.floor(t/60000)*60;
    const row=tape[src+k+at]??={k,at,src,buy:0,sell:0,n:0};
    const prior=seen.get(key);
    if(prior){
      stats.duplicate++;
      if(prior.t!==t||prior.v!==v||prior.p!==p||prior.T!==T){
        prior.row.conflict=row.conflict=true;
        stats.conflicts=(stats.conflicts||0)+1;
      }
      return;
    }
    seen.set(key,{row,t,v,p,T});
    row.lastReceived=Date.now();
    row[T===1?'buy':'sell']+=v;row.n++;
    if(src==='perp')accept(k,p,t,'deal');
  }
  return {stats,latest,plans,tape,events,trade,accept};
}
function observe(state,until,path){
  if(state.mode!=='PAPER'||until<=Date.now())return;
  const symbols=Object.keys(state.rows),{stats,latest,plans,tape,events,trade,accept}=recorder(state);
  const tracker=gapTracker(state);
  const fast=[],lastBook={},lastAck={},ackGaps=[],planGaps=[],planAges=[],liveAges=[],processing=[];
  const firstSeen=new Set();
  const priorChecks=state.watch?.stats?.priceChecks||{};
  // Do not seed direct-only handoff gaps from a buffered replay.
  const strictContinuity=process.env.MOON_FAST_CONTINUITY_ENABLED==='1';
  const direct={};
  const clockLimit=state.updated*1000;
  const liveTracker=gapTracker({...state,observer_resume:{},watch:{stats:{
    lastVerified:strictContinuity?directGapSeed(state,'lastDirect',clockLimit):state.watch?.stats?.lastDirect||{}}}});
  // Observation continuity includes funding-pending samples. These must never
  // advance the separate executable tracker or authorize proposals.
  const observed=gapTracker({...state,observer_resume:{},watch:{stats:{
    lastVerified:strictContinuity?directGapSeed(state,'lastObserved',clockLimit):state.watch?.stats?.lastObserved||{}}}});
  // Stop the auxiliary socket only after the new observer has started.
  const prior=state.watch?.parent;
  if(Number.isSafeInteger(prior)){
    const marker=path+'.bridge.'+prior+'.done';
    try{fs.writeFileSync(marker,'');}catch{stats.markerError=true;}
  }
  let worker;
  const monitored=k=>state.positions[k]||plans[k]?.some(a=>a.armed&&!a.retired&&!a.priceRetired);
  if(symbols.some(monitored)){
    worker=require('node:child_process').spawn('python3',['-u','zenalgo_fast.py',process.argv[2],path+'.bridge'],{stdio:['pipe','pipe','inherit']});
    worker.on('error',()=>stats.workerErrors=(stats.workerErrors||0)+1);
    worker.stdin.on('error',()=>stats.workerErrors=(stats.workerErrors||0)+1);
    require('node:readline').createInterface({input:worker.stdout}).on('line',line=>{
      try{
        const ack=JSON.parse(line);
        if(ack.pending_hour){
          observed.receive(ack.k,ack.at);
          recordHour(stats,ack);
          return;
        }
        if(ack.setup){
          const target=plans[ack.k]?.find(a=>a.armed&&a.setup_id===ack.setup);
          if(!target||target.retired||target.priceRetired)return;
          if(ack.check==='INVALIDATED')bookInvalidation(events,target,ack);
          if(['INVALIDATED','SEQUENCE_EXPIRED','INACTIVE'].includes(ack.check))target.priceRetired=true;
          const v=(stats.priceChecks??={})[ack.setup]??={count:0,maxGap:0,reasons:{}};
          if(ack.preview&&ack.preview.setup===ack.setup&&ack.preview.parent===state.updated&&
             ack.check==='PRICE_OK'&&!ack.replayed_at&&!v.preview)v.preview=ack.preview;
          const prev=v.last||priorChecks[ack.setup]?.last;
          if(prev&&ack.at>prev){
            planGaps.push(ack.at-prev);
            v.maxGap=Math.max(v.maxGap,ack.at-prev);
          }
          if(!firstSeen.has(ack.setup)){v.first=ack.at;firstSeen.add(ack.setup);}
          planAges.push(ack.age);
          v.count++;v.last=ack.at;v.exchange=ack.at-ack.age;
          v.reasons[ack.check]=(v.reasons[ack.check]||0)+1;
          return;
        }
        if(ack.replayed_at!==undefined){
          stats.scanChecks=(stats.scanChecks||0)+1;
          stats.maxReplayDelay=Math.max(stats.maxReplayDelay||0,ack.replayed_at-ack.at);
          if(ack.event)stats.scanEvents=(stats.scanEvents||0)+1;
          delete ack.replayed_at;
        }else{
          liveTracker.receive(ack.k,ack.at);
          if(strictContinuity&&state.positions[ack.k])
            direct[ack.k]={opened:state.positions[ack.k].opened,at:ack.at,exchange:ack.at-ack.age};
          liveAges.push(ack.age);
          processing.push(Math.max(0,Date.now()-ack.at));
        }
        stats.fastVerified=(stats.fastVerified||0)+1;
        if(lastAck[ack.k]){
          const gap=ack.at-lastAck[ack.k];
          if(gap>=0)ackGaps.push(gap);
          stats.fastMaxGap=Math.max(stats.fastMaxGap||0,gap);
        }
        observed.receive(ack.k,ack.at);
        tracker.receive(ack.k,ack.at);
        lastAck[ack.k]=ack.at;
        stats.fastMaxAge=Math.max(stats.fastMaxAge||0,ack.age);
        if(ack.event)fast.push(ack);
      }catch{stats.errors++;}
    });
  }
  function quote(k,d,t,received=Date.now()){
    if(Date.now()>=until||!worker||!monitored(k)||!worker.stdin.writable||worker.stdin.writableNeedDrain)return;
    const now=Date.now(),bid=+d.bid1,ask=+d.ask1;
    if(!Number.isSafeInteger(t)||!Number.isSafeInteger(received)||!Number.isFinite(ask)||
       !(bid>0&&ask>=bid)||received<t||received>now||now-t>2000||t<=(lastBook[k]||0))return;
    lastBook[k]=t;
    worker.stdin.write(JSON.stringify([k,[t,received,bid,ask]])+'\n');
    return true;
  }
  function stream(spot){
    if(Date.now()>=until)return;
    const ws=new WebSocket(spot?'wss://wbs-api.mexc.com/ws':'wss://contract.mexc.com/edge');
    ws.binaryType='arraybuffer';
    const send=obj=>ws.send(JSON.stringify(obj));
    const ping=setInterval(()=>{if(ws.readyState===1)send({method:spot?'PING':'ping'});},15000);
    ws.onopen=()=>{
      if(spot)send({method:'SUBSCRIPTION',params:symbols.map(k=>'spot@public.aggre.deals.v3.api.pb@100ms@'+k.replace('_',''))});
      else for(const symbol of symbols){
        send({method:'sub.deal',param:{symbol,compress:false},gzip:false});
        send({method:'sub.ticker',param:{symbol},gzip:false});
        if(monitored(symbol))send({method:'sub.depth.full',param:{symbol,limit:5},gzip:false});
      }
    };
    ws.onmessage=e=>{
      try{
        if(spot){if(typeof e.data!=='string')for(const t of spotTrades(Buffer.from(e.data)))trade('spot',t);return;}
        const m=e.data.includes('push.deal')?JSON.parse(e.data,(key,value,context)=>
          key==='i'&&typeof value==='number'&&!Number.isSafeInteger(value)&&context?.source?context.source:value):JSON.parse(e.data),d=m.data,k=m.symbol||d?.symbol;
        if(m.channel==='push.depth.full'&&d.bids?.[0]?.[1]>0&&d.asks?.[0]?.[1]>0){
          quote(k,{bid1:d.bids[0][0],ask1:d.asks[0][0]},+d.cts);
        }
        if(m.channel==='push.deal')for(const t of Array.isArray(d)?d:[d])trade('perp',{...t,k});
        if(m.channel==='push.ticker'){const t=+(d.timestamp||m.ts);accept(k,+d.lastPrice,t,'ticker');quote(k,d,t);}
      }catch{stats.errors++;}
    };
    ws.onclose=()=>{clearInterval(ping);stats.reconnects++;setTimeout(()=>stream(spot),Math.min(5000,750*stats.reconnects));};
    ws.onerror=()=>{stats.errors++;ws.close();};
  }
  stream(false);stream(true);
  // Reuse the warm subscription during startup, stalled sockets and reconnects.
  // Never convert a cached BBO into a trade, a new arrival, or a zone touch.
  if(worker){
    const file=require('node:path').join(require('node:path').dirname(path),'.book');
    const poll=()=>{
      const now=Date.now();
      if(now>=until)return;
      try{
        if(!fs.existsSync(file)||fs.statSync(file).size>16384)return;
        const rows=JSON.parse(fs.readFileSync(file));
        for(const k of symbols){
          const r=rows[k];
          if(r?.symbol!==k||!['push.depth.full','push.ticker'].includes(r.via)||
             ![r.bid1,r.ask1].every(Number.isFinite)||!Number.isSafeInteger(r.received)||
             now-r.timestamp>500||r.timestamp<=state.updated*1000)continue;
          if(quote(k,r,r.timestamp,r.received))stats.hotQuotes=(stats.hotQuotes||0)+1;
        }
      }catch{stats.bookErrors=(stats.bookErrors||0)+1;}
    };
    poll();setInterval(poll,200);
  }
  let next=0,busy=false;
  setInterval(async()=>{
    const now=Date.now();stats.samples++;
    // A gap is a missing observation, never a repeated quote or simulated execution.
    if(!stats.lastSurvey||now-stats.lastSurvey>=1900){
      stats.lastSurvey=now;
      surveyPlans(stats,plans,now);
      if(strictContinuity)surveyDirect(stats,state.positions,direct,now);
      for(const k of symbols.filter(monitored)){
        const a=(stats.coverage??={})[k]??={checks:0,missing:0};
        a.checks++;
        if(now-(lastBook[k]||0)>2000)a.missing++;
      }
    }
    if(busy||now<next||!symbols.some(k=>monitored(k)?now-(lastBook[k]||0)>1000:plans[k].length&&now-(latest[k]?.t||0)>1800))return;
    busy=true;next=now+2000;stats.rest++;
    try{
      const r=await fetch('https://api.mexc.com/api/v1/contract/ticker',{signal:AbortSignal.timeout(4000)});
      if(r.status===429){stats.http429++;next=until;return;}
      const j=await r.json();
      if(+j.code===429){stats.http429++;next=until;return;}
      for(const d of j.data)if(plans[d.symbol]?.length){accept(d.symbol,+d.lastPrice,+d.timestamp,'REST');quote(d.symbol,d,+d.timestamp);}
    }catch{stats.restErrors=(stats.restErrors||0)+1;}finally{busy=false;}
  },500);
  setTimeout(async()=>{
    if(worker){
      const finished=new Promise(resolve=>worker.once('close',resolve));
      const active=worker;
      worker=null;
      active.stdin.end();
      const code=await Promise.race([finished,new Promise(resolve=>setTimeout(()=>resolve(-1),500))]);
      if(code!==0){
        stats.workerErrors=(stats.workerErrors||0)+1;
        fast.length=0;
        if(code===-1)active.kill();
      }
    }
    stats.startDelayMs=Math.max(0,stats.start-state.updated*1000);
    stats.fastGapMs=percentiles(ackGaps);
    stats.planGapMs=percentiles(planGaps);
    stats.planAgeMs=percentiles(planAges);
    stats.liveBookAgeMs=percentiles(liveAges);
    stats.workerReplyMs=percentiles(processing);
    for(const k of symbols)for(const a of plans[k]){
      if(a.armed&&!stats.priceChecks?.[a.setup_id])stats.noPlanQuote=(stats.noPlanQuote||0)+1;
    }
    const seen=observed.summary();
    stats.lastObserved=seen.lastVerified;
    stats.observedGapMs=seen.fullGapMs;
    const live=liveTracker.summary();
    stats.unbufferedHandoffMs=live.handoffMs;
    stats.lastDirect=live.lastVerified;
    stats.unbufferedGapMs=live.fullGapMs;
    const result={parent:state.updated,fast,stats:{...stats,...tracker.summary(),end:Date.now()},latest,events:Object.values(events),tape:Object.values(tape)};
    fs.writeFileSync(path+'.tmp',JSON.stringify(result));fs.renameSync(path+'.tmp',path);
    console.log('PAPER observer',result.stats,'symbols',Object.keys(latest).length,'buckets',result.tape.length);
    process.exit(0);
  },Math.max(1,until-Date.now()));
}
module.exports={bookInvalidation,gapTracker,recordHour,surveyPlans,recorder,spotTrades,observe,percentiles,directGapSeed,surveyDirect};
if(require.main===module){
  const state=JSON.parse(fs.readFileSync(process.argv[2]));
  observe(state,Math.min(Date.now()+120000,(state.updated+state.interval-1)*1000),process.argv[3]);
}
