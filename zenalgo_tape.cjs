// Independent public deal aggregates and best-quote snapshots across scans.
'use strict';
const fs=require('node:fs');
function collector(symbols,started,withPrints=false){
  const minutes=new Map(),ids=new Map(),allow=new Set(symbols);
  function ingest(k,tick,now){
    const {t,v,p,T}=tick;
    const i=typeof tick.i==='string'?tick.i.trim():tick.i;
    if(!allow.has(k)||!i||!(typeof i==='string'||Number.isSafeInteger(i))||
       !Number.isSafeInteger(t)||t<started||t>now||now-t>900000||
       ![1,2].includes(T)||!Number.isFinite(p)||!Number.isFinite(v)||p<=0||v<=0)return;
    const at=Math.floor(t/60000)*60;
    const id=k+'/'+i,key=k+'/'+at;
    if(!minutes.has(key))minutes.set(key,{row:{k,at,n:0,buy:0,sell:0},keys:[]});
    const {row,keys}=minutes.get(key);
    const old=ids.get(id);
    if(old){
      if(old.t!==t||old.p!==p||old.T!==T||old.v!==v)old.row.conflict=row.conflict=true;
      return;
    }
    if(ids.size>=200000){row.conflict=true;return;}
    row.lastReceived=now;
    keys.push(id);
    ids.set(id,withPrints?{row,p,T,v,t,received:now}:{row,p,T,v,t});
    row[T===1?'buy':'sell']+=v;row.n++;
  }
  function snapshot(now){
    const rows=[];
    for(const [key,{row,keys}] of minutes){
      if(row.at*1000<now-1020000){
        for(const id of keys)ids.delete(id);
        minutes.delete(key);
      }else if((row.at+60)*1000<=now)rows.push({...row});
    }
    return {started,now,rows};
  }
  // Optional private sidecar. Never add raw prints to the native aggregate.
  function proof(now){
    if(!withPrints)return null;
    const rows=Object.create(null),from=Math.floor(now/60000)*60-180;
    const eligible=[...minutes.values()].filter(({row})=>
      row.at>=from&&row.at*1000>=started&&(row.at+60)*1000<=now);
    // Reserve all conflict markers ahead of complete buckets, newest first.
    for(const {row,keys} of eligible.sort((a,b)=>
      Number(!!b.row.conflict)-Number(!!a.row.conflict)||b.row.at-a.row.at)){
      const group=rows[row.k]??=Object.create(null);
      if(row.conflict){group[row.at]='CONFLICT';continue;}
      if(!keys.length||keys.length>1000||keys.length!==row.n)continue;
      const events=[];
      for(const key of keys){
        const x=ids.get(key),id=key.slice(row.k.length+1);
        if(!x||x.row!==row||id.length>128)break;
        events.push([id,x.t,x.T,x.v,x.p,x.received]);
      }
      if(events.length!==row.n)continue;
      group[row.at]=events;
      if(Buffer.byteLength(JSON.stringify(group))>36*1024)delete group[row.at];
    }
    const payload={started,now,rows};
    return Buffer.byteLength(JSON.stringify(payload))<=256*1024?payload:null;
  }
  return {ingest,snapshot,proof};
}
function run(){
  const state=JSON.parse(fs.readFileSync('runtime/zenalgo_state.json'));
  if(state.mode!=='PAPER'||process.env.GITHUB_JOB!=='continue-paper')return;
  const active=process.env.MOON_PASSIVE_DATA_PROOF_ENABLED==='1'&&
    process.env.MOON_PASSIVE_WS_PRINTS_ENABLED==='1';
  const symbols=Object.keys(state.rows),book=collector(symbols,Date.now(),active);
  const file='runtime/.tape';
  require('./zenalgo_books.cjs').stream(symbols,'runtime/.book');
  let reconnects=0,errors=0;
  setInterval(()=>{
    try{
      fs.writeFileSync(file+'.tmp',JSON.stringify({...book.snapshot(Date.now()),reconnects,errors}));
      fs.renameSync(file+'.tmp',file);
    }catch{errors++;} // A failed write must not stop both subscriptions.
  },1000);
  if(active)setInterval(()=>{
    const dest='runtime/.moon-ws-prints';
    try{
      const obj=book.proof(Date.now());
      if(!obj)return;
      fs.writeFileSync(dest+'.tmp',JSON.stringify(obj),{mode:0o600});
      fs.renameSync(dest+'.tmp',dest);
    }catch{} // Independent failure path. Reader rejects stale snapshots.
  },2000);
  function connect(){
    const ws=new WebSocket('wss://contract.mexc.com/edge');
    let last=Date.now();
    const timer=setInterval(()=>{
      if(Date.now()-last>30000)ws.close();
      else if(ws.readyState===1)ws.send(JSON.stringify({method:'ping'}));
    },10000);
    ws.onopen=()=>{
      for(const symbol of symbols)ws.send(JSON.stringify({method:'sub.deal',param:{symbol,compress:false},gzip:false}));
    };
    ws.onmessage=e=>{
      try{
        const m=JSON.parse(e.data,(key,x,ctx)=>key==='i'&&typeof x==='number'&&!Number.isSafeInteger(x)&&ctx?.source?ctx.source:x);
        if(m.channel!=='push.deal')return;
        last=Date.now();
        for(const tick of Array.isArray(m.data)?m.data:[m.data])book.ingest(m.symbol||tick.symbol,tick,last);
      }catch{errors++;}
    };
    ws.onerror=()=>{errors++;ws.close();};
    ws.onclose=()=>{clearInterval(timer);reconnects++;setTimeout(connect,1500);};
  }
  connect();
}
module.exports={collector};
if(require.main===module)run();
