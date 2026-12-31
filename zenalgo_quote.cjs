// Public BBO snapshot on demand. No access to the ledger or credentials.
'use strict';
function decode(m,k,now){
  const d=m.data;
  if(!d||m.symbol!==k)return;
  let bid,ask,t;
  if(m.channel==='push.depth.full'&&d.bids?.[0]?.[1]>0&&d.asks?.[0]?.[1]>0){
    bid=+d.bids[0][0];ask=+d.asks[0][0];t=+d.cts;
  }else if(m.channel==='push.ticker'){
    bid=+d.bid1;ask=+d.ask1;t=+(d.timestamp||m.ts);
  }else return;
  if(!(Number.isFinite(ask)&&ask>=bid&&bid>0&&Number.isSafeInteger(t)&&t<=now&&now-t<=2000))return;
  return {symbol:k,bid1:bid,ask1:ask,timestamp:t,received:now,via:m.channel};
}
function read(k){
  if(!/^[A-Z0-9]+_USDT$/.test(k))process.exit(1);
  setTimeout(()=>process.exit(2),4500);
  const ws=new WebSocket('wss://contract.mexc.com/edge');
  ws.onopen=()=>{
    for(const method of ['sub.depth.full','sub.ticker'])
      ws.send(JSON.stringify({method,param:method==='sub.ticker'?{symbol:k}:{symbol:k,limit:5},gzip:false}));
  };
  ws.onmessage=e=>{
    try{
      const row=decode(JSON.parse(e.data),k,Date.now());
      if(row)process.stdout.write(JSON.stringify(row),()=>process.exit(0));
    }catch{}
  };
  ws.onerror=()=>process.exit(2);
}
module.exports={decode};
if(require.main===module)read(process.argv[2]);
