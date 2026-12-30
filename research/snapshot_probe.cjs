'use strict';
// Public snapshots only. Same price and age rules as the read-only watcher.
const {decode}=require('../zenalgo_quote.cjs'),{percentiles}=require('../zenalgo_watch.cjs');
const keys=['LINK_USDT','LTC_USDT'], log=[], ws=new WebSocket('wss://contract.mexc.com/edge');
const start=Date.now()+4000,end=start+90000;
const stats={calls:0,errors:0,rateLimited:0,stale:0,valid:0,fields:[]};
const send=m=>ws.send(JSON.stringify(m));
ws.onopen=()=>{for(const symbol of keys){
  send({method:'sub.depth.full',param:{symbol,limit:5},gzip:false});
  send({method:'sub.ticker',param:{symbol},gzip:false});
}};
ws.onerror=()=>stats.errors++;
setInterval(()=>{if(ws.readyState===1)send({method:'ping'})},12000);
function record(m,via){
  const at=Date.now(),k=m.symbol;
  if(at<start||at>end||!keys.includes(k))return;
  const b=decode(m,k,at);
  if(b)log.push({at,k,t:b.timestamp,via,px:[b.bid1,b.ask1].join('/'),v:m.data.version});
  if(via==='rest')stats[b?'valid':'stale']++;
}
ws.onmessage=e=>{try{record(JSON.parse(e.data),'socket')}catch{stats.errors++}};
let i=0,busy=false;
setInterval(async()=>{
  if(busy||Date.now()<start||Date.now()>=end||stats.rateLimited)return;
  const symbol=keys[i++%2];
  if(log.some(r=>r.k===symbol&&Date.now()-r.t<1100))return;
  busy=true;stats.calls++;
  try{
    const res=await fetch('https://api.mexc.com/api/v1/contract/depth/'+symbol+'?limit=5',{signal:AbortSignal.timeout(1600)});
    if(res.status===429){stats.rateLimited++;return}
    const j=await res.json();
    if(+j.code===429){stats.rateLimited++;return}
    if(!j.success||!j.data)throw Error();
    stats.fields=Object.keys(j.data);
    record({symbol,channel:'push.depth.full',data:{...j.data,cts:j.data.cts??j.data.timestamp}},'rest');
  }catch{stats.errors++}finally{busy=false}
},800);
setTimeout(()=>{
  console.log('PROBE',JSON.stringify(stats));
  for(const k of keys){
    const rows=log.filter(r=>r.k===k);
    const seen=new Map();let paired=0,conflicts=0;
    for(const r of rows.filter(r=>r.v)){
      const prior=seen.get(r.v);
      if(prior&&prior.via!==r.via){paired++;if(prior.px!==r.px)conflicts++}
      seen.set(r.v,r);
    }
    for(const include of [false,true]){
      let prev=start,t=0,added=0;const gaps=[];
      for(const r of rows){
        if(!include&&r.via==='rest'||r.t<=t)continue;
        t=r.t;gaps.push(r.at-prev);prev=r.at;
        if(r.via==='rest')added++;
      }
      gaps.push(end-prev);
      console.log('PROBE',k,include,JSON.stringify({paired,conflicts,added,...percentiles(gaps),over3:gaps.filter(g=>g>3000).length}));
    }
  }
  process.exit(0);
},end-Date.now());
