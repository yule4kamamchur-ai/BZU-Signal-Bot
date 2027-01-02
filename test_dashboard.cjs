const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const data=JSON.parse(fs.readFileSync(process.argv[2]));
const html=fs.readFileSync('index.html','utf8');
const nodes=Object.fromEntries([...html.matchAll(/ id="([\w-]+)"/g)].map(m=>[m[1],{}]));
const ctx={document:{getElementById:id=>nodes[id]},setInterval(){},fetch:async()=>({ok:true,json:async()=>data})};
const lines=new Set();
let options,latest,updates=0;
const series={attachPrimitive(){},setData:rows=>latest=rows.at(-1),update:b=>{updates++;latest=b;},applyOptions(){},
  createPriceLine:l=>{lines.add(l);return l;},removePriceLine:l=>lines.delete(l)};
ctx.LightweightCharts={ColorType:{},LineStyle:{},PriceLineSource:{},CrosshairMode:{},
  createChart:(el,opts)=>{options=opts;return {addSeries:()=>series,subscribeCrosshairMove(){},
  priceScale:()=>({applyOptions(){}}),timeScale:()=>({applyOptions(){},scrollToPosition(){}})};}};

const src=fs.readFileSync('multi_scanner.js','utf8');

{
  const fn=vm.runInNewContext('('+src.slice(src.indexOf('function cohortLines('),src.indexOf('function renderChartFor('))+')');
  const p={start:1798796455,scan:1798820695,closed:3,opened:1,net:-6.7139107,flags:[true,false,false],other:0,unknown:0};
  const show=extra=>fn({updated:p.scan,paper_cohort:{...p,...extra}});
  assert.match(show({})[0],/Закрито 3.*-6\.7139 USDT.*Відкрито 1/);
  assert.match(show({})[1],/\bON\b.*OFF.*OFF/);
  assert.doesNotMatch(show({flags:[1,null,'yes'],closed:0}).join(' '),/\bON\b|\bOFF\b|-6\.7139/);
  assert.equal(show({scan:p.scan-1}),null);
  assert.equal(fn({}),null);
  assert.ok(nodes['moon-cohort-config']);
  console.log('CORE15 cohort provenance and missing flags OK');
}

const chart="const $=id=>document.getElementById(id);const livePrices={},livePriceTs={};function patchLivePriceDom(){};"+src.split('// ZenAlgo chart adapter')[1].split('  wireLayers();init();')[0];
ctx.fixture=data;
vm.runInNewContext(chart+";state=fixture;selected='LINK_USDT';bars=state.rows[selected].chart;paint(true)",ctx);
setImmediate(()=>{
  for(const id of ['ms-chart','ms-highlight','ms-rows','ms-trade-events','ms-chart-fullscreen','layers'])assert.ok(nodes[id],id);
  assert.match(src,/Деталі ZenAlgo/);
  assert.match(src,/Беззбиток/);
  assert.match(src,/PVSRA/);
  assert.ok(options.timeScale.rightOffset>=8);
  const before=updates;
  vm.runInContext('drawnState=null;paint(false,true)',ctx);
  assert.equal(updates,before,'layer changes must not rewrite the active candle');
  assert.equal(options.timeScale.tickMarkFormatter(Date.UTC(2026,0,1)/1000,3),'02:00');
  assert.equal(options.timeScale.tickMarkFormatter(Date.UTC(2026,6,1)/1000,3),'03:00');
  assert.ok(options.handleScale.axisPressedMouseMove.price);
  assert.match(vm.runInContext("verdict({status:'WAIT_CONFIRM',side:1,zone:{name:'D VWAP',lo:2.135,hi:2.135}})[0]",ctx),/VWAP 2.135/);
  assert.deepEqual(Array.from(ctx.levels(data.rows.SOL_USDT,{entry:10,sl:11,tp:12,stop_reason:'BE_STOP'}),x=>x[1]).slice(-3),['ВХІД','SL · BE','TP']);
  console.log('Dashboard snapshot OK');
});
setImmediate(()=>{
  let ws;
  ctx.WebSocket=class {constructor(){ws=this;}close(){}};
  ctx.clearTimeout=()=>{};ctx.setTimeout=()=>{};
  ctx.requestAnimationFrame=f=>f();
  for(const [tf,interval] of [['M1','Min1'],['M5','Min5'],['M15','Min15'],['H4','Hour4']]){
    vm.runInContext("tf='"+tf+"';connect(true)",ctx);
    for(const c of [100,101]){
      ws.onmessage({data:JSON.stringify({channel:'push.kline',symbol:'LINK_USDT',data:{interval,t:Math.floor(Date.now()/1000)-1,o:100,h:101,l:99,c}})});
      assert.ok(nodes.ohlc.textContent.endsWith('C '+c));
    }
    assert.ok([...lines].some(l=>l.title.includes('VWAP')));
    assert.equal(latest.close,101);
    assert.equal(vm.runInContext('bars.filter(b=>b[4]===101).length',ctx),1);
  }
  console.log('Four live candle intervals OK');
});

setImmediate(async()=>{
  const d=data.rows.LTC_USDT;
  for(const [side,name] of [[1,'LONG'],[-1,'SHORT']]){
    const row={...d,reason:null,status:'WAIT_AREA',side,zone:{lo:2.135,hi:2.135,name:'D VWAP'}};
    assert.ok(ctx.verdict(row)[0].startsWith(name+' · '));
    assert.ok(ctx.levels(row).some(l=>l[1].includes(name)));
  }
  assert.match(ctx.verdict({...d,side:null,status:'CHOP_NEUTRAL'})[0],/^НЕМАЄ НАПРЯМКУ/);
  assert.match(ctx.verdict({...d,side:1,status:'IN_TRADE'},{side:-1,entry:3})[0],/^SHORT/);
  const model={...d,fvg:[[12,13,1]],status:'CHOP_NEUTRAL'};
  for(const [layer,tag] of [['base','VWAP'],['vein','Golden Vein'],['profile','dPOC'],['fvg','FVG'],['trade','ВХІД'],['avg','AVG'],['range','R']]){
    vm.runInContext("layers.clear();layers.add('"+layer+"')",ctx);
    const {lines,areas}=ctx.levelSet(model,{entry:9,sl:8,tp:10});
    assert.ok(lines.some(l=>l[1].includes(tag)),tag);
    assert.ok(lines.every(l=>l[1]&&Number.isFinite(l[0])));
    if(layer==='fvg')assert.equal(areas.length,1);
    vm.runInContext('layers.clear()',ctx);
    assert.equal(ctx.levels(model,{entry:9,sl:8,tp:10}).length,0);
  }
  vm.runInContext("layers.clear();layers.add('channel')",ctx);
  assert.equal(ctx.levelSet(model).lines.length,0,'no flat M15 channel labels');
  vm.runInContext("layers.clear()",ctx);
  console.log('Direction, layers and FVG checks OK');
  nodes.freshness.dataset={};
  let now=Math.floor(Date.now()/60000)*60000,ws,timerId=0;
  const timers=new Map(),calls=[];
  const c={...ctx,AbortController,Date:class extends Date{static now(){return now;}},
    WebSocket:class{constructor(){ws=this;}close(){}},
    setTimeout:(f,ms)=>{timers.set(++timerId,[now+ms,f]);return timerId;},
    clearTimeout:id=>timers.delete(id),
    fetch:async url=>{
      if(!url.startsWith('https:'))return {ok:true,json:async()=>data};
      calls.push([now,url]);
      return {ok:true,json:async()=>({data:{time:[Math.floor(now/60000)*60],open:[10],high:[12],low:[9],close:[11]}})};
    }};
  const sandbox={document:c.document,setInterval(){},LightweightCharts:c.LightweightCharts,
    Date:c.Date,WebSocket:c.WebSocket,fetch:c.fetch,setTimeout:c.setTimeout,clearTimeout:c.clearTimeout,
    AbortController,requestAnimationFrame:f=>f()};
  sandbox.fixture=data;vm.runInNewContext(chart+';state=fixture;',sandbox);
  await new Promise(ok=>setImmediate(ok));
  vm.runInContext("selected='SUI_USDT';tf='M1';connect(true)",sandbox);
  ws.onclose();
  async function elapse(ms){
    const end=now+ms;
    while(true){
      const item=[...timers.entries()].sort((a,b)=>a[1][0]-b[1][0])[0];
      if(!item||item[1][0]>end)break;
      timers.delete(item[0]);now=item[1][0];await item[1][1]();
    }
    now=end;
  }
  await elapse(4100);
  assert.equal(calls.length,3);
  assert.ok(calls.every(([time,url],i)=>time===calls[0][0]+2000*i&&url.includes('SUI_USDT?interval=Min1')));
  assert.ok(!nodes.feed||nodes.feed.hidden);
  assert.match(nodes.freshness.dataset.source,/REST/);
  await elapse(1000);
  ws.onmessage({data:JSON.stringify({channel:'push.kline',symbol:'SUI_USDT',data:{interval:'Min1',t:Math.floor(now/60000)*60,o:10,h:12,l:9,c:10.5}})});
  await elapse(1000);
  assert.equal(calls.length,3);
  assert.match(nodes.freshness.dataset.source,/WS/);
  await elapse(700);
  const push=(channel,data)=>ws.onmessage({data:JSON.stringify({channel,symbol:'SUI_USDT',ts:now,data})});
  push('push.ticker',{lastPrice:13});
  assert.equal(vm.runInContext('bars.at(-1)[4]',sandbox),13);
  await elapse(900);
  push('push.deal',[{t:now,p:12},{t:now-1,p:8}]);
  assert.equal(vm.runInContext('bars.at(-1).slice(1).join()',sandbox),'10,13,8,12');
  let denied=0;
  sandbox.fetch=async()=>{denied++;throw new TypeError('Failed to fetch');};
  await elapse(12000);
  assert.equal(denied,2);
  assert.match(nodes.freshness.title,/повтор через хвилину/);
  push('push.ticker',{lastPrice:11.5});
  assert.equal(vm.runInContext('bars.at(-1)[4]',sandbox),11.5);
  sandbox.fetch=c.fetch;
  await elapse(60000);
  assert.ok(calls.length>3);
  console.log('REST 2s failover, selected pair and WS recovery OK');
});


// CORE9B dashboard-only observation epoch; original ledger remains authoritative.
{
  const epochSource=src.split('  const historyDayFormatter =')[1].split('  function renderHistorySummary')[0];
  assert.ok(epochSource,'history helpers present');
  const epochCtx={Intl,Date};
  vm.createContext(epochCtx);
  vm.runInContext('const historyDayFormatter ='+epochSource,epochCtx);
  const epoch=vm.runInContext('assistantHistoryStart',epochCtx), now=epoch+120000;
  assert.equal(epoch,Date.parse('2026-12-31T21:06:12+02:00'));
  const rows=[
    {id:'old',opened_ts:epoch-3600000,closed_ts:epoch-1,net_usd:-2,net_r:-1},
    {id:'carried',opened_ts:epoch-3600000,closed_ts:epoch+1,net_usd:1,net_r:.5},
    {id:'new',opened_ts:epoch,closed_ts:epoch+1,net_usd:3,net_r:1.5},
    {id:'future',opened_ts:epoch+1,closed_ts:now+1,net_usd:9,net_r:4}
  ];
  const original=JSON.stringify(rows);
  epochCtx.rows=rows;epochCtx.now=now;
  for(const period of ['TODAY','TWO_DAYS','WEEK']){
    const result=vm.runInContext('filterVisibleHistory(rows,'+JSON.stringify(period)+',now)',epochCtx);
    assert.deepEqual(Array.from(result,r=>r.id),['new']);
    assert.equal(vm.runInContext('historyRangeLabel('+JSON.stringify(period)+',now)',epochCtx).startsWith('з 31.12.2026 21:06:12'),true);
  }
  assert.deepEqual(Array.from(vm.runInContext("filterVisibleHistory(rows,'ALL',now)",epochCtx),r=>r.id),['old','carried','new','future']);
  assert.equal(JSON.stringify(rows),original,'history filter cannot mutate actual records');
  console.log('CORE9B history epoch and archive OK');
}

{
  const summary=vm.runInNewContext('('+src.slice(src.indexOf('function paperLines('),src.indexOf('function renderMeta('))+')');
  const model={stats:{trades:40},paper_summary:{realized:-39.4046,open_net:-1.465917,
    booked_fees:0,booked_funding:-.00838,funding_uncertain:true,last_flags:[true,false,false]}};
  const [heading,costs,gates]=summary(model);
  assert.match(heading,/40.*-39\.4046.*-1\.4659/);
  assert.match(costs,/0\.0000.*-0\.0084.*незвірені/);
  assert.match(gates,/ON.*OFF.*OFF/);
  const fallback=summary({stats:{trades:40}});
  assert.doesNotMatch(fallback.join(' '),/NaN|undefined|0\.0000|\bON\b|\bOFF\b/);
  assert.ok(nodes['moon-split']);
}
