// Independent public deal aggregates and best-quote snapshots across scans.
'use strict';
const fs=require('node:fs');
function collector(symbols,started){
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
    ids.set(id,{row,p,T,v,t});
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
  return {ingest,snapshot};
}
function run(){
  const state=JSON.parse(fs.readFileSync('runtime/zenalgo_state.json'));
  if(state.mode!=='PAPER'||process.env.GITHUB_JOB!=='continue-paper')return;
  const symbols=Object.keys(state.rows),book=collector(symbols,Date.now());
  const file='runtime/.tape';
  const captureBook=require('./zenalgo_books.cjs').stream(symbols,'runtime/.book');
  let reconnects=0,errors=0;
  setInterval(()=>{
    try{
      fs.writeFileSync(file+'.tmp',JSON.stringify({...book.snapshot(Date.now()),reconnects,errors}));
      fs.renameSync(file+'.tmp',file);
    }catch{errors++;} // A failed write must not stop both subscriptions.
  },1000);
  const record=require('./zenalgo_capture.cjs').archive('deals');
  // Opt-in, orderly archival drain when the runner stops the tape process.
  // Never alter the cache or trading state and never block a scan.
  if(record.session||captureBook?.session){
    let ending=false;
    const finish=async()=>{
      if(ending)return;ending=true;
      await Promise.allSettled([record.finish?.(),captureBook?.finish?.()]);
      process.exit(0);
    };
    process.once('SIGTERM',finish);process.once('SIGINT',finish);
  }
  function connect(){
    const ws=new WebSocket('wss://contract.mexc.com/edge');
    let last=Date.now();
    const timer=setInterval(()=>{
      if(Date.now()-last>30000)ws.close();
      else if(ws.readyState===1)ws.send(JSON.stringify({method:'ping'}));
    },10000);
    ws.onopen=()=>{
      record("open",Date.now(),"");
      for(const symbol of symbols)ws.send(JSON.stringify({method:'sub.deal',param:{symbol,compress:false},gzip:false}));
    };
    ws.onmessage=e=>{
      const received=Date.now();
      if(record.session&&typeof e.data!=='string')record('gap',received,'NON_TEXT_FRAME');
      try{
        const m=JSON.parse(e.data,(key,x,ctx)=>key==='i'&&typeof x==='number'&&!Number.isSafeInteger(x)&&ctx?.source?ctx.source:x);
        if(m.channel!=='push.deal'){
          if(record.session)record('control',received,e.data);
          return;
        }
        last=Date.now();
        for(const tick of Array.isArray(m.data)?m.data:[m.data])book.ingest(m.symbol||tick.symbol,tick,last);
        record("data",received,e.data);
      }catch{
        errors++;
        if(record.session)record('gap',received,typeof e.data==='string'?e.data:'WIRE_PARSE_OR_INGEST');
      }
    };
    ws.onerror=()=>{errors++;if(record.session)record('gap',Date.now(),'WS_ERROR');ws.close();};
    ws.onclose=()=>{record("close",Date.now(),"");clearInterval(timer);reconnects++;setTimeout(connect,1500);};
  }
  connect();
}
module.exports={collector};
if(require.main===module)run();
