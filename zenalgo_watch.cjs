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
function recorder(state){
  const latest={},tape={},seen=new Set(),events={},stats={start:Date.now(),reconnects:0,errors:0,duplicate:0,stale:0,rest:0,http429:0,samples:0,maxGap:0};
  const plans={};
  for(const [k,d] of Object.entries(state.rows)){
    plans[k]=state.positions[k]?[state.positions[k]]:d.suite?.candidates?.filter(p=>!p.reject)||[];
    const a=d.scenario;
    if(!state.positions[k]&&a?.zone&&a.expires_at*1000>Date.now()&&
       !plans[k].some(p=>p.system===a.strategy_id&&p.side===a.direction&&p.family===a.signal_family)){
      plans[k].push({system:a.strategy_id,family:a.signal_family,side:a.direction,zone:a.zone,
                     setup_id:a.setup_id,expires:a.expires_at,trigger_bar:a.last_bar});
    }
  }
  function accept(k,x,t,src){
    const age=Date.now()-t;
    if(!state.rows[k]||!Number.isFinite(t)||!Number.isFinite(x)||x<=0||age>2000||age<0||t<(latest[k]?.t||0)){stats.stale++;return;}
    if(latest[k])stats.maxGap=Math.max(stats.maxGap,t-latest[k].t);
    latest[k]={x,t,src};
    for(const p of plans[k]){
      if(p.expires&&t>=p.expires*1000)continue;
      const id=k+'/'+(p.opened||[p.system,p.family,p.side,p.trigger_bar].join('/'));
      const status=p.side*(x-p.sl)<=0?'STOP_TOUCH':p.side*(x-p.tp)>=0?'TARGET_TOUCH':
         p.zone&&p.zone.lo<=x&&x<=p.zone.hi?'ZONE_TOUCH':null;
      if(status&&!events[id+'/'+status])events[id+'/'+status]={k,status,t,x,src,setup_id:p.setup_id};
    }
  }
  function trade(src,{k,t,i,v,p,T}){
    if(!state.rows[k]||!i||![1,2].includes(T)||!Number.isSafeInteger(t)||!(v>0&&Number.isFinite(v)&&p>0&&Number.isFinite(p)))return;
    if(t<stats.start||t>Date.now())return;
    const key=src+k+i;
    if(seen.has(key)){stats.duplicate++;return;}
    seen.add(key);
    const at=Math.floor(t/60000)*60;
    const row=tape[src+k+at]??={k,at,src,buy:0,sell:0,n:0};
    row[T===1?'buy':'sell']+=v;row.n++;
    if(src==='perp')accept(k,p,t,'deal');
  }
  return {stats,latest,plans,tape,events,trade,accept};
}
function observe(state,until,path){
  if(state.mode!=='PAPER'||until<=Date.now())return;
  const symbols=Object.keys(state.rows),{stats,latest,plans,tape,events,trade,accept}=recorder(state);
  const fast=[],lastBook={},lastAck={},ackGaps=[];
  let worker;
  if(Object.keys(state.positions).length){
    worker=require('node:child_process').spawn('python3',['-u','zenalgo_fast.py',process.argv[2]],{stdio:['pipe','pipe','inherit']});
    worker.on('error',()=>stats.workerErrors=(stats.workerErrors||0)+1);
    worker.stdin.on('error',()=>stats.workerErrors=(stats.workerErrors||0)+1);
    require('node:readline').createInterface({input:worker.stdout}).on('line',line=>{
      try{
        const ack=JSON.parse(line);
        stats.fastVerified=(stats.fastVerified||0)+1;
        if(lastAck[ack.k]){
          const gap=ack.at-lastAck[ack.k];
          if(gap>=0)ackGaps.push(gap);
          stats.fastMaxGap=Math.max(stats.fastMaxGap||0,gap);
        }
        lastAck[ack.k]=ack.at;
        stats.fastMaxAge=Math.max(stats.fastMaxAge||0,ack.age);
        if(ack.event)fast.push(ack);
      }catch{stats.errors++;}
    });
  }
  function quote(k,d,t){
    if(Date.now()>=until||!worker||!state.positions[k]||!worker.stdin.writable||worker.stdin.writableNeedDrain)return;
    const now=Date.now(),bid=+d.bid1,ask=+d.ask1;
    if(!Number.isSafeInteger(t)||!(bid>0&&ask>=bid)||now<t||now-t>2000||t<=(lastBook[k]||0))return;
    lastBook[k]=t;
    worker.stdin.write(JSON.stringify([k,[t,now,bid,ask]])+'\n');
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
        if(state.positions[symbol])send({method:'sub.depth.full',param:{symbol,limit:5},gzip:false});
      }
    };
    ws.onmessage=e=>{
      try{
        if(spot){if(typeof e.data!=='string')for(const t of spotTrades(Buffer.from(e.data)))trade('spot',t);return;}
        const m=JSON.parse(e.data),d=m.data,k=m.symbol||d?.symbol;
        if(m.channel==='push.depth.full'&&d.bids?.[0]?.[1]>0&&d.asks?.[0]?.[1]>0){
          quote(k,{bid1:d.bids[0][0],ask1:d.asks[0][0]},+d.cts);
        }
        if(m.channel==='push.deal')for(const t of Array.isArray(d)?d:[d])trade('perp',{...t,k});
        if(m.channel==='push.ticker'){const t=+(d.timestamp||m.ts);accept(k,+d.lastPrice,t,'ticker');quote(k,d,t);}
      }catch{stats.errors++;}
    };
    ws.onclose=()=>{clearInterval(ping);stats.reconnects++;setTimeout(()=>stream(spot),2500);};
    ws.onerror=()=>{stats.errors++;ws.close();};
  }
  stream(false);stream(true);
  let next=0,busy=false;
  setInterval(async()=>{
    const now=Date.now();stats.samples++;
    if(busy||now<next||!symbols.some(k=>state.positions[k]?now-(lastBook[k]||0)>1800:plans[k].length&&now-(latest[k]?.t||0)>1800))return;
    busy=true;next=now+2000;stats.rest++;
    try{
      const r=await fetch('https://api.mexc.com/api/v1/contract/ticker',{signal:AbortSignal.timeout(4000)});
      if(r.status===429){stats.http429++;next=until;return;}
      const j=await r.json();
      if(+j.code===429){stats.http429++;next=until;return;}
      for(const d of j.data)if(plans[d.symbol]?.length){accept(d.symbol,+d.lastPrice,+d.timestamp,'REST');quote(d.symbol,d,+d.timestamp);}
    }catch{stats.restErrors=(stats.restErrors||0)+1;}finally{busy=false;}
  },1000);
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
    stats.fastGapMs=percentiles(ackGaps);
    const result={parent:state.updated,fast,stats:{...stats,end:Date.now()},latest,events:Object.values(events),tape:Object.values(tape)};
    fs.writeFileSync(path+'.tmp',JSON.stringify(result));fs.renameSync(path+'.tmp',path);
    console.log('PAPER observer',result.stats,'symbols',Object.keys(latest).length,'buckets',result.tape.length);
    process.exit(0);
  },Math.max(1,until-Date.now()));
}
module.exports={recorder,spotTrades,observe,percentiles};
if(require.main===module){
  const state=JSON.parse(fs.readFileSync(process.argv[2]));
  observe(state,Math.min(Date.now()+120000,(state.updated+state.interval-3)*1000),process.argv[3]);
}
