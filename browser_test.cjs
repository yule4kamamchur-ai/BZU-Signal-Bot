const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME});
 try{
 const page=await browser.newPage({viewport:{width:1440,height:940}});
 const errors=[];
 page.on('pageerror',e=>{errors.push(e.message);console.error(e.stack)});
 const data=JSON.parse(fs.readFileSync('sample/multi_scanner_state.json'));
 data.updated_ts=data.zen.updated*1000;
 const k='SOL_USDT',x=data.instruments.find(i=>i.symbol===k),entry=x.price;
 const now=Date.now();
 data.notification_center={schema:1,events:[{when:now,kind:'entry',title:'Відкрито угоду',id:'test',symbol:k,detail:'LONG'}]};
 data.updated_ts=now;data.zen.updated=now/1000;
 Object.assign(x,{side:1,status:'IN_TRADE',entry,stop:entry*.97,tp:entry*1.04,phase:'OPEN',pnl_usd:1,current_price:entry,stop_reason:'BE_STOP',sizing:{position_usdt:100,leverage:5,margin_usdt:20,risk_usdt:2,reward_usdt:3}});
 data.cm_slot.active_positions=[x];data.zen.positions[k]={...x,opened:now/1000,sl:x.stop,
    signal:{system:'Five Elements',family:'TV',geometry:{points:[[data.zen.rows[k].chart.at(-5)[0],entry*.96,'X'],[data.zen.rows[k].chart.at(-3)[0],entry*1.02,'A'],[data.zen.rows[k].chart.at(-1)[0],entry,'B']],grid:[entry*1.005,entry,entry*.995],targets:[entry*1.04]}}};
 await page.route('**/*',route=>{
  const file=new URL(route.request().url()).pathname.split('/').pop();
  if(file.endsWith('_USDT.json')){
    const row=data.zen.rows[file.replace('.json','')];
    const curve=row.suite.curves.Waves,price=row.price;
    const m5=curve.map(([t,v],i)=>[t,price*(1+i/10000),price*(1+i/10000+.002),price*(1+i/10000-.002),price*(1+i/10000+.0003)]);
    return route.fulfill({json:{M1:row.chart,M5:m5,M15:row.chart,H4:row.chart}});
  }
  if(file==='multi_scanner_state.json')return route.fulfill({json:data,headers:{'Access-Control-Allow-Origin':'*'}});
  if(['index.html','live_terminal.css','multi_scanner.js'].includes(file))return route.fulfill({path:file});
  if(file.includes('lightweight-charts'))return route.fulfill({path:'node_modules/lightweight-charts/dist/lightweight-charts.standalone.production.js'});
  return route.abort();
 });
 await page.routeWebSocket('**/*',ws=>ws.onMessage(raw=>{
   const m=JSON.parse(raw);
   if(m.method==='sub.kline')ws.send(JSON.stringify({channel:'push.kline',symbol:m.param.symbol,data:{...m.param,t:Math.floor(Date.now()/1000)-1,o:10,h:11,l:9,c:10}}));
 }));
 await page.goto('http://localhost/index.html');
 page.setDefaultTimeout(4500);
 await page.waitForSelector('.ms-row');
 assert.equal(await page.locator('.ms-row').count(),7);
 await page.waitForSelector('#ms-chart canvas');
 assert.equal(await page.locator('#freshness').isVisible(),false);
 assert.equal(await page.locator('#freshness').textContent(),'');
 assert.match(await page.locator('#ms-highlight').innerText(),/LONG/);
 assert.match(await page.locator('#ms-highlight').innerText(),/BE/);
 assert.match(await page.locator('#ms-trade-events').innerText(),/LONG/);
 for(const key of ['1m','5m','15m','4h'])await page.click('#ms-tf-'+key);
 for(const key of ['base','vein','channel','profile','fvg','trade','structure','sessions','blocks','distribution']){
  const l=page.locator('[data-layer="'+key+'"]'),v=await l.getAttribute('aria-pressed');
  await l.click();assert.notEqual(await l.getAttribute('aria-pressed'),v);await l.click();
 }
 await page.click('[data-symbol="LINK_USDT"]');
 await page.click('#systems summary');
 for(const system of ['Avenger Flow','Sniper Entry','Five Elements','Market Regime','Breakout Expansion']){
   assert.ok((await page.locator('#systems').innerText()).includes(system));
 }
 assert.match(await page.locator('.bz-score').innerText(),/LONG .*%.*SHORT/s);
 assert.equal(await page.locator('#system-performance tbody tr').count(),10);
 assert.equal(await page.locator('#family-performance tbody tr').count(),3);
 await page.click('#suite-catalog summary');
 assert.equal(await page.locator('#suite-indicators tbody tr').count(),35);
 await page.locator('#route-checks > summary').click();
 assert.equal(await page.locator('#route-now tbody tr').count(),10);
 assert.match(await page.locator('#route-now').innerText(),/Momentum Scalp/);
 assert.match(await page.locator('#route-now').innerText(),/Market Regime/);
 await page.locator('#route-checks details summary').click();
 assert.ok(await page.locator('#route-stats tbody tr').count()>=20);
 await page.locator('#route-checks > summary').click();
 assert.equal(await page.locator('#v2-frames span').count(),9);
 assert.equal(await page.locator('#v2-research tbody tr').count(),10);
 await page.click('#ms-tf-5m');
 await page.waitForFunction(()=>document.querySelector('#ohlc').textContent.includes('Київ'));
 await page.click('#ha-switch');
 assert.match(await page.locator('#ohlc').innerText(),/HA ·/);
 await page.click('#ha-switch');
 await page.selectOption('#indicator-select','Waves');
 assert.match(await page.locator('#indicator-caption').innerText(),/Waves/);
 assert.ok(await page.locator('#ms-chart canvas').count()>=4);
 await page.selectOption('#indicator-select','Haze');
 assert.match(await page.locator('#indicator-caption').innerText(),/Haze/);
 await page.selectOption('#indicator-select','');
 await page.click('#ms-daily-total-btn');await page.click('#ms-history-close');
 await page.click('#ms-chart-fullscreen');await page.click('#ms-chart-fullscreen');
 assert.deepEqual(errors,[]);
 console.log('Chrome UI and TradingView fixture OK');
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
