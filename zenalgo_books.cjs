// Ephemeral public BBO cache. Independent from deals, no position or ledger data.
'use strict';
const fs=require('node:fs'),{decode}=require('./zenalgo_quote.cjs');
function cache(symbols){
  const allowed=new Set(symbols),rows=Object.create(null);
  function ingest(msg,received){
    const k=msg.symbol;
    if(!allowed.has(k)||!Number.isSafeInteger(received))return false;
    const row=decode(msg,k,received);
    if(!row||row.timestamp<=(rows[k]?.timestamp||0))return false;
    rows[k]={...row,received};
    return true;
  }
  return {rows,ingest};
}
function stream(symbols,path){
  const book=cache(symbols);
  let dirty=false;
  setInterval(()=>{
    if(!dirty)return;
    try{
      fs.writeFileSync(path+'.tmp',JSON.stringify(book.rows));
      fs.renameSync(path+'.tmp',path);dirty=false;
    }catch{} // readers reject old records even when publication fails
  },100);
  const record=require('./zenalgo_capture.cjs').archive('book');
  function connect(){
    const ws=new WebSocket('wss://contract.mexc.com/edge');
    let last=Date.now();
    const timer=setInterval(()=>{
      if(Date.now()-last>20000)ws.close();
      else if(ws.readyState===1)ws.send(JSON.stringify({method:'ping'}));
    },9000);
    ws.onopen=()=>{
      record("open",Date.now(),"");
      for(const symbol of symbols){
        ws.send(JSON.stringify({method:'sub.depth.full',param:{symbol,limit:5},gzip:false}));
        ws.send(JSON.stringify({method:'sub.ticker',param:{symbol},gzip:false}));
      }
    };
    ws.onmessage=e=>{
      try{
        const received=Date.now();
        const msg=JSON.parse(e.data);
        if(book.ingest(msg,received)){last=received;dirty=true;}
        if(msg.channel==='push.depth.full'||msg.channel==='push.ticker')record('data',received,e.data);
      }catch{}
    };
    ws.onerror=()=>ws.close();
    ws.onclose=()=>{record("close",Date.now(),"");clearInterval(timer);setTimeout(connect,1000);};
  }
  connect();
}
module.exports={cache,stream};
