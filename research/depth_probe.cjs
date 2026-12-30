'use strict';
// Paired public feed experiment. No account, execution, ledger or write access.
const {decode}=require('../zenalgo_quote.cjs');
const {percentiles}=require('../zenalgo_watch.cjs');
const keys='LINK LTC SOL SUI APT NEAR ORDI'.split(' ').map(k=>k+'_USDT');
const rows=[],report={},start=Date.now()+5000,end=start+90000;
function stream(limit){
  const ws=new WebSocket('wss://contract.mexc.com/edge');
  const info=report[limit]={errors:0,invalid:0,depths:{},bytes:0};
  const send=obj=>ws.send(JSON.stringify(obj));
  const ping=setInterval(()=>{if(ws.readyState===1)send({method:'ping'});},12000);
  ws.onopen=()=>{
    for(const symbol of keys){
      send({method:'sub.depth.full',param:{symbol,limit},gzip:false});
      if(limit===5)send({method:'sub.ticker',param:{symbol},gzip:false});
    }
  };
  ws.onerror=()=>info.errors++;
  ws.onclose=()=>clearInterval(ping);
  ws.onmessage=e=>{
    try{
      const m=JSON.parse(e.data),now=Date.now();
      if(m.channel==='rs.error'){info.errors++;return;}
      if(!keys.includes(m.symbol)||now<start||now>=end)return;
      info.bytes+=e.data.length;
      if(m.channel==='push.depth.full'){
        const n=m.data.bids.length;info.depths[n]=(info.depths[n]||0)+1;
      }
      const b=decode(m,m.symbol,now);
      if(!b){info.invalid++;return;}
      rows.push({k:m.symbol,at:now,t:b.timestamp,tag:b.via==='push.ticker'?0:limit,price:[b.bid1,b.ask1].join('/')});
    }catch{info.errors++}
  };
}
for(const n of [5,20,50])stream(n);
setTimeout(()=>{
  console.log('STREAM',JSON.stringify(report));
  for(const k of keys){
    const obs=rows.filter(x=>x.k===k);
    const result={};const prices=new Map();let conflicts=0,matches=0;
    for(const x of obs.filter(x=>x.tag)){
      const old=prices.get(x.t);
      if(old&&old.tag!==x.tag){matches++;if(old.price!==x.price)conflicts++;}
      prices.set(x.t,x);
    }
    for(const depth of [5,20,50]){
      let prev=start,last=0,maxAge=0,missing=0,next=start+2000;
      const gaps=[];
      for(const x of obs){
        if(x.tag&&x.tag!==depth||x.t<=last)continue;
        while(next<x.at){if(next-last>2000)missing++;next+=2000;}
        gaps.push(x.at-prev);prev=x.at;last=x.t;maxAge=Math.max(maxAge,x.at-x.t);
      }
      while(next<=end){if(next-last>2000)missing++;next+=2000;}
      gaps.push(end-prev);
      result[depth]={...percentiles(gaps),missing,maxAge,over3:gaps.filter(x=>x>3000).length};
    }
    console.log('DEPTH',k,matches,conflicts,JSON.stringify(result));
  }
  process.exit(0);
},end-Date.now());
