// One bounded, read-only BBO subscription across the scan. No ledger writes.
// An independent feed failure must not interrupt the regular watcher or scan.
const fs=require('node:fs'),cp=require('node:child_process');
// Reuse already received WS BBO during the scan, without a new request or
// fabricated receipt timestamp. Both sockets share the same exchange-time
// monotonic gate. The normal Python bridge independently verifies each quote.
function hotBookTick(row,k,now,min,expires){
  if(!row||row.symbol!==k||!['push.depth.full','push.ticker'].includes(row.via)||
     ![row.timestamp,row.received].every(Number.isSafeInteger)||
     ![row.bid1,row.ask1].every(Number.isFinite)||!(0<row.bid1&&row.bid1<=row.ask1)||
     !(min<=row.timestamp&&row.timestamp<=row.received&&row.received<=now&&now<expires&&
       now-row.timestamp<=500))return;
  return [row.timestamp,row.received,row.bid1,row.ask1];
}
function run(file,root){
  const state=JSON.parse(fs.readFileSync(file));
  const keys=Object.keys(state.positions);
  if(state.mode!=='PAPER'||!keys.length)return;
  const boundary=(state.updated+state.interval)*1000;
  const expires=boundary+45000;
  if(Date.now()>=expires)return;
  const dest=root+'.'+state.updated;
  const child=cp.spawn('python3',['-u','zenalgo_bridge.py',file],{stdio:['pipe','pipe','inherit']});
  child.stdin.on('error',()=>process.exit(1));
  child.once('close',code=>process.exit(code||0));
  const items=[],last={};
  require('node:readline').createInterface({input:child.stdout}).on('line',line=>{
    if(items.length>=1200)return;
    const row=JSON.parse(line);
    items.push(row);
    fs.writeFileSync(dest+'.tmp',JSON.stringify({parent:state.updated,items}));
    fs.renameSync(dest+'.tmp',dest);
  });
  setTimeout(()=>process.exit(0),expires-Date.now());
  setInterval(()=>{
    if(fs.existsSync(dest+'.done'))process.exit(0);
  },500);
  function connect(){
    if(Date.now()>=expires)return;
    const ws=new WebSocket('wss://contract.mexc.com/edge');
    const send=m=>ws.send(JSON.stringify(m));
    const timer=setInterval(()=>{if(ws.readyState===1)send({method:'ping'});},12000);
    ws.onopen=()=>{
      for(const symbol of keys){
        send({method:'sub.depth.full',param:{symbol,limit:5},gzip:false});
        send({method:'sub.ticker',param:{symbol},gzip:false});
      }
    };
    ws.onmessage=e=>{
      try{
        const m=JSON.parse(e.data),d=m.data,k=m.symbol||d?.symbol;
        if(!keys.includes(k))return;
        const now=Date.now();
        let bid,ask,t;
        if(m.channel==='push.depth.full'&&d.bids?.[0]?.[1]>0&&d.asks?.[0]?.[1]>0){
          bid=+d.bids[0][0];ask=+d.asks[0][0];t=+d.cts;
        }else if(m.channel==='push.ticker'){
          bid=+d.bid1;ask=+d.ask1;t=+(d.timestamp||m.ts);
        }else return;
        if(!Number.isSafeInteger(t)||t<boundary-1000||t<=(last[k]||0)||now<t||now-t>2000||
           !(bid>0&&ask>=bid)||child.stdin.writableNeedDrain)return;
        last[k]=t;
        child.stdin.write(JSON.stringify([k,[t,now,bid,ask]])+'\n');
      }catch{}
    };
    ws.onerror=()=>ws.close();
    ws.onclose=()=>{clearInterval(timer);setTimeout(connect,900);};
  }
  // Independent OFF switch: simply read the existing atomic hot-book file
  // every 200 ms while the bridge is alive. No subscription/API change.
  if(process.env.MOON_BRIDGE_HOT_BOOK_ENABLED==='1'){
    const path=require('node:path').join(require('node:path').dirname(root),'.book');
    const poll=()=>{
      const now=Date.now();
      if(now>=expires||!child.stdin.writable||child.stdin.writableNeedDrain)return;
      try{
        if(!fs.existsSync(path)||fs.statSync(path).size>16384)return;
        const rows=JSON.parse(fs.readFileSync(path));
        for(const k of keys){
          const tick=hotBookTick(rows[k],k,now,boundary-1000,expires);
          if(!tick||tick[0]<=(last[k]||0)||child.stdin.writableNeedDrain)continue;
          last[k]=tick[0];
          child.stdin.write(JSON.stringify([k,tick])+'\n');
        }
      }catch{} // stale/malformed/failing cache must not break direct WS
    };
    poll();setInterval(poll,200);
  }
  connect();
}
module.exports={hotBookTick};
if(require.main===module)run(process.argv[2],process.argv[3]);
