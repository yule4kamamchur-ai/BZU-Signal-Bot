const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME});
 try{
 const page=await browser.newPage({viewport:{width:1440,height:940}});
 const errors=[];
 page.on('pageerror',e=>{errors.push(e.message);console.error(e.stack)});
 const data=JSON.parse(fs.readFileSync('sample/multi_scanner_state.json'));
 data.updated_ts=data.zen.updated*1000;
 let serving=data,advertised=0,fullReads=0,apiReads=0,apiSnapshot=null;
 const k='SOL_USDT',x=data.instruments.find(i=>i.symbol===k),entry=x.price;
 const now=Date.now();
 data.notification_center={schema:1,events:[{when:now,kind:'entry',title:'Відкрито угоду',id:'test',symbol:k,detail:'LONG'}]};
 data.updated_ts=data.last_attempt_ts=now;data.zen.updated=now/1000;
 Object.assign(x,{side:1,status:'IN_TRADE',entry,stop:entry*.97,tp:entry*1.04,phase:'OPEN',pnl_usd:1,current_price:entry,stop_reason:'BE_STOP',sizing:{position_usdt:100,leverage:5,margin_usdt:20,risk_usdt:2,reward_usdt:3}});
 data.cm_slot.active_positions=[x];data.zen.positions[k]={...x,opened:now/1000,sl:x.stop,
    signal:{system:'Five Elements',family:'TV',geometry:{points:[[data.zen.rows[k].chart.at(-5)[0],entry*.96,'X'],[data.zen.rows[k].chart.at(-3)[0],entry*1.02,'A'],[data.zen.rows[k].chart.at(-1)[0],entry,'B']],grid:[entry*1.005,entry,entry*.995],targets:[entry*1.04]}}};
 // Display-only fixtures exercise all five compact trend states on newly enrolled pairs.
 const trendCases=[['ETH_USDT','FULL_BULL','LONG ↑↑','ms-up',1],
   ['XRP_USDT','BULLISH','LONG ↑','ms-up',-1],['DOGE_USDT','FULL_BEAR','SHORT ↓↓','ms-dn',0],
   ['BNB_USDT','BEARISH','SHORT ↓','ms-dn',0],['AVAX_USDT','NEUTRAL','ФЛЕТ','ms-flat',0]];
 for(const [symbol,regime,,,side] of trendCases){
   data.zen.rows[symbol].trend.regime=regime;
   data.instruments.find(i=>i.symbol===symbol).side=side;
 }
 const link=data.zen.rows.LINK_USDT;
 const obs=link.suite.curves.Waves.at(-3)[0];
 link.suite.curves['Basis Z']=[[obs,1.5]];
 link.suite.curves['Delta Z']=[[obs,-1.2]];
 const zone={name:'D VWAP',lo:link.price,hi:link.price};
 link.scenario={setup_id:'test-cv',strategy_id:'Five Elements',signal_family:'CV',direction:1,zone,
    created_at:link.trigger_bar,expires_at:link.trigger_bar+900,invalidation_level:link.price*.99,
    pending_conditions:[],current_state:'ZONE_IDENTIFIED',confirmation_timestamps:{},provisional:true,
    five:{setup:'test-cv',family:'CV',observed:3,next:'TOUCH',
          factors:{volume:true,delta:null,oi:null,basis:false,stable:true}}};
 link.suite.geometry_rejections=[{system:'Starter',family:'PBV',side:-1,zone,cause:'ZONE_OUTSIDE_IMPULSE'}];
 await page.route('**/*',route=>{
  const file=new URL(route.request().url()).pathname.split('/').pop();
  if(file.endsWith('_USDT.json')){
    const row=data.zen.rows[file.replace('.json','')];
    const curve=row.suite.curves.Waves,price=row.price;
    const m5=curve.map(([t,v],i)=>[t,price*(1+i/10000),price*(1+i/10000+.002),price*(1+i/10000-.002),price*(1+i/10000+.0003)]);
    return route.fulfill({json:{M1:row.chart,M5:m5,M15:row.chart,H4:row.chart}});
  }
  if(file==='multi_scanner_events.json')return route.fulfill({json:{schema:1,main_profile:'ZENALGO',
    revision:advertised||serving.updated_ts,updated_ts:advertised||serving.updated_ts,last_attempt_ts:advertised||serving.updated_ts,active:[],closed:[]},
    headers:{'Access-Control-Allow-Origin':'*'}});
  if(file==='multi_scanner_state.json'){
    const api=new URL(route.request().url()).hostname==='api.github.com';
    if(api)apiReads++;else fullReads++;
    return route.fulfill({json:api?apiSnapshot:serving,headers:{'Access-Control-Allow-Origin':'*'}});
  }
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
 assert.deepEqual(await page.locator('.ms-row').evaluateAll(rows=>rows.map(r=>r.dataset.symbol)),
   'SOL LINK LTC APT ORDI SUI NEAR ETH XRP DOGE BNB AVAX'.split(' ').map(x=>x+'_USDT'));
 // All rows retain the same five horizontally aligned cells, including mobile sizes.
 assert.deepEqual(await page.locator('.ms-table thead th').allTextContents(),
   ['Актив','Ціна','Напрямок','Тренд','Рішення бота']);
 for(const [symbol,,label,tone,side] of trendCases){
   const row=page.locator('.ms-row[data-symbol="'+symbol+'"]');
   assert.equal(await row.locator('.ms-alpha-cell').textContent(),label);
   assert.equal(await row.locator('.ms-alpha-cell span').getAttribute('class'),tone);
   assert.equal(await row.locator('.ms-direction-cell').textContent(),side===1?'LONG':side===-1?'SHORT':'—');
 }
 assert.equal(await page.locator('.ms-row[data-symbol="SOL_USDT"] .ms-direction-cell').textContent(),'LONG');
 for(const width of [1440,1100,390,320]){
   await page.setViewportSize({width,height:940});
   const layout=await page.locator('.ms-table').evaluate(table=>{
      const rows=[table.querySelector('thead tr'),...table.querySelectorAll('.ms-row')];
      return {fitsPage:document.documentElement.scrollWidth<=innerWidth+1,
        rows:rows.map(row=>Array.from(row.children).map(c=>{
          const r=c.getBoundingClientRect();return {left:r.left,right:r.right,cy:r.y+r.height/2,width:r.width};
        }))};
   });
   assert.ok(layout.fitsPage,'no horizontal page overflow at '+width);
   for(const cells of layout.rows){
      assert.equal(cells.length,5);
      for(let i=0;i<cells.length;i++){
        assert.ok(cells[i].width>0,'visible column at '+width);
        assert.ok(Math.abs(cells[i].cy-cells[0].cy)<2,'single row at '+width);
        if(i)assert.ok(cells[i-1].right<=cells[i].left+1,'no column overlap at '+width);
      }
   }
 }
 console.log('Compact signals: five columns, 12 pairs, four viewport sizes OK');
 await page.setViewportSize({width:1440,height:940});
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
 // The compact MOON card keeps these populated but intentionally off screen.
 for(const sel of ['#systems','#details','.bz-score','#moon-thesis']){
   assert.equal(await page.locator(sel).count(),1);
   assert.equal(await page.locator(sel).isVisible(),false);
 }
 assert.equal(Object.keys(link.suite.routes).length,10);
 for(const system of Object.keys(link.suite.routes)){
   assert.ok((await page.locator('#systems').textContent()).includes(system));
 }
 assert.match(await page.locator('.bz-score').textContent(),/LONG \d+\/100.*SHORT \d+\/100/s);
 const thesis=await page.locator('#moon-thesis').textContent();
 assert.match(thesis,/Ринок/);
 assert.match(thesis,/виміряно 3\/5/);
 assert.match(thesis,/Δ14 \?/);
 assert.match(thesis,/Зона поза імпульсом M15/);
 assert.match(thesis,/Зону помічено до сигналу/);
 for(const id of ['observatory','suite-catalog','suite-performance','system-performance','v2-budget','route-checks','v2-research']){
   assert.equal(await page.locator('#'+id).count(),0);
 }
 assert.ok((await page.title()).endsWith('MOON · PAPER | MEXC'));
 assert.equal(await page.locator('#indicator-select option').count(),36);
 assert.equal(await page.locator('#wallet').innerText(),data.zen.stats.balance.toFixed(2));
 assert.ok(await page.locator('h1 img').evaluate(x=>x.complete&&x.naturalWidth>0));
 await page.click('#ms-tf-5m');
 await page.waitForFunction(()=>document.querySelector('#ohlc').textContent.includes('Київ'));
 await page.click('#ha-switch');
 assert.match(await page.locator('#ohlc').innerText(),/HA ·/);
 await page.click('#ha-switch');
 await page.selectOption('#indicator-select','Heavy Delta');
 assert.match(await page.locator('#indicator-caption').textContent(),/MA13 .*MA21 .*EMA50 .*EMA200/);
 await page.selectOption('#indicator-select','Detector');
 assert.match(await page.locator('#indicator-caption').textContent(),/немає повної пари/);
 await page.selectOption('#indicator-select','Q');
 assert.match(await page.locator('#indicator-caption').textContent(),/EMA 100/);
 await page.selectOption('#indicator-select','Squeeze');
 assert.match(await page.locator('#indicator-caption').textContent(),/Базис Z і Δ угод Z/);
 assert.match(await page.locator('#pane-values').textContent(),/Базис Z .*Δ угод Z/);
 await page.selectOption('#indicator-select','Waves');
 assert.match(await page.locator('#indicator-caption').innerText(),/Waves/);
 assert.ok(await page.locator('#ms-chart canvas').count()>=4);
 await page.selectOption('#indicator-select','Haze');
 assert.match(await page.locator('#indicator-caption').innerText(),/Haze/);
 await page.selectOption('#indicator-select','');
 await page.click('#ms-daily-total-btn');await page.click('#ms-history-close');
 await page.click('#ms-chart-fullscreen');await page.click('#ms-chart-fullscreen');
 // End-to-end monotonicity with the actual event timer. A stale standby must not roll back the UI.
 const before=await page.locator('#ms-updated').innerText();
 const stamp=now+120000;
 serving={...data,revision:stamp,updated_ts:stamp,last_attempt_ts:stamp,
   zen:{...data.zen,updated:stamp/1000,stats:{...data.zen.stats,balance:104.75}}};
 await page.waitForFunction(()=>document.getElementById('wallet').textContent==='104.75',null,{timeout:10000});
 assert.notEqual((await page.locator('#ms-updated').innerText()).split(' Київ')[0],before.split(' Київ')[0]);
 const reads=fullReads;
 advertised=stamp+120000;serving={...data,last_attempt_ts:advertised};
 // The newer event index must trigger full reads, including a stale standby.
 for(let i=0;i<60&&fullReads<reads+2;i++)await page.waitForTimeout(100);
 assert.ok(fullReads>=reads+2);
 await page.waitForTimeout(300);
 assert.equal(await page.locator('#wallet').innerText(),'104.75');
 assert.equal(await page.locator('#ms-updated').getAttribute('data-analysis-ts'),String(stamp/1000));
 // Simulate a Pages deployment with two cached sources and a more recent
 // failure heartbeat. Both the responses and the websocket are fully mocked.
 const old=Date.now()-160000;
 advertised=0;
 serving={...data,updated_ts:old,last_attempt_ts:now,zen:{...data.zen,updated:old/1000}};
 apiSnapshot={...data,updated_ts:now,last_attempt_ts:now,zen:{...data.zen,stats:{...data.zen.stats,balance:105.25}}};
 await page.goto('https://yule4kamamchur-ai.github.io/BZU-Signal-Bot/index.html');
 await page.waitForFunction(()=>document.getElementById('wallet').textContent==='105.25');
 assert.equal(apiReads,1);
 assert.match(await page.locator('#ms-updated').getAttribute('title'),/GitHub API/);
 await page.reload();
 await page.waitForSelector('.ms-row');
 await page.waitForTimeout(500);
 assert.equal(apiReads,1,'reload must respect the shared API cooldown');
 assert.deepEqual(errors,[]);
 console.log('Chrome UI and TradingView fixture OK');
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
