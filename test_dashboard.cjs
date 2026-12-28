const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const data=JSON.parse(fs.readFileSync(process.argv[2]));
const html=fs.readFileSync('index.html','utf8');
const nodes=Object.fromEntries([...html.matchAll(/ id="([\w-]+)"/g)].map(m=>[m[1],{}]));
const ctx={document:{getElementById:id=>nodes[id]},setInterval(){},fetch:async()=>({ok:true,json:async()=>data})};
vm.runInNewContext(fs.readFileSync('multi_scanner.js','utf8'),ctx);
setImmediate(()=>{
  assert.equal(nodes.rows.innerHTML.match(/data-coin=/g).length,7);
  assert.match(nodes.detail.innerHTML,/Golden Vein/);
  assert.match(nodes.stats.innerHTML,/100\.00/);
  nodes.rows.onclick({target:{closest:()=>({dataset:{coin:'LINK_USDT'}})}});
  assert.match(nodes.chartTitle.textContent,/LINK/);
  assert.match(nodes.chart.innerHTML,/<rect/);
  const p={symbol:'SOL_USDT',side:1,opened:1,entry:100,tp:101,sl:99,signal:data.rows.SOL_USDT};
  data.positions.SOL_USDT=p;
  data.closed.push({...p,reason:'BE_STOP'});
  ctx.render(data);
  assert.match(nodes.closed.innerHTML,/Беззбиток/);
  assert.match(nodes.open.innerHTML,/PVSRA/);
  console.log('Dashboard snapshot OK');
});
setImmediate(()=>{
  assert.doesNotMatch(nodes.rows.innerHTML,/CHOP_NEUTRAL|FULL_BEAR|—%/);
  assert.match(nodes.detail.innerHTML,/Деталі ZenAlgo/);
  let ws;
  ctx.WebSocket=class {constructor(){ws=this;}close(){}};
  ctx.setTimeout=()=>{};
  ctx.requestAnimationFrame=f=>f();
  for(const [tf,interval] of [['M1','Min1'],['M5','Min5'],['M15','Min15'],['H4','Hour4']]){
    vm.runInContext("tf='"+tf+"';connect(true)",ctx);
    for(const c of [100,101]){
      ws.onmessage({data:JSON.stringify({channel:'push.kline',symbol:'LINK_USDT',data:{interval,t:1800000000,o:100,h:101,l:99,c}})});
      assert.ok(nodes.ohlc.textContent.endsWith('C '+c));
    }
    assert.match(nodes.legend.innerHTML,/VWAP/);
    assert.equal(vm.runInContext('bars.length',ctx),1);
  }
  console.log('Four live candle intervals OK');
});
