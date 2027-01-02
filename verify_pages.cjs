// Observe the deployed terminal in stock Chrome. No injected prices or orders.
const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const errors=[],counts={},prices=new Set();
  page.on('pageerror',e=>errors.push(e.message));
  page.on('websocket',socket=>socket.on('framereceived',({payload})=>{
    try{
      const m=JSON.parse(payload);
      if(m.channel?.startsWith('push.'))counts[m.channel]=(counts[m.channel]||0)+1;
    }catch{}
  }));
  const probes={},failures={};
  page.on('requestfailed',r=>{
    if(!r.url().includes('multi_scanner_'))return;
    const key=new URL(r.url()).hostname+' '+r.failure()?.errorText;
    failures[key]=(failures[key]||0)+1;
  });
  page.on('response',async r=>{
    if(!r.url().includes('multi_scanner_'))return;
    const url=new URL(r.url()),key=url.hostname+'/'+url.pathname.split('/').pop();
    const record=probes[key]??={count:0,status:{},revisions:[]};
    record.count++;
    record.status[r.status()]=(record.status[r.status()]||0)+1;
    if(!r.ok())return;
    try{
      const body=await r.json(),stamp=body.updated_ts;
      if(!record.revisions.includes(stamp))record.revisions.push(stamp);
    }catch{record.unreadable=(record.unreadable||0)+1;}
  });
  await page.goto(process.env.PAGE+'?v='+Date.now());
  await page.waitForSelector('#ms-chart canvas');
  assert.deepEqual(await page.locator('.ms-row').evaluateAll(rows=>rows.map(r=>r.dataset.symbol)),
   'SOL LINK LTC APT ORDI SUI NEAR ETH XRP DOGE BNB AVAX'.split(' ').map(x=>x+'_USDT'));
  const initial=await page.locator('#ms-updated').innerText();
  console.log(initial);
  const initialTime=Number(await page.locator('#ms-updated').getAttribute('data-analysis-ts'));
  assert.ok(initialTime>0);
  await page.click('#ms-chart-fullscreen');
  for(const k of ['base','vein','profile','channel','trade','fvg','structure','avg','range','sessions','blocks','distribution']){
    const l=page.locator('[data-layer="'+k+'"]'),prev=await l.getAttribute('aria-pressed');
    await l.click();assert.notEqual(await l.getAttribute('aria-pressed'),prev);await l.click();
  }
  await page.waitForFunction(()=>document.getElementById('ohlc').textContent.includes('Київ'));
  await page.click('#ha-switch');
  assert.match(await page.locator('#ohlc').innerText(),/HA ·/);
  await page.click('#ha-switch');
  const box=await page.locator('#ms-chart').boundingBox();
  const x=box.x+box.width/2,y=box.y+box.height/2;
  await page.mouse.move(x,y);await page.mouse.wheel(0,-180);
  await page.mouse.move(box.x+box.width-30,y);await page.mouse.down();await page.mouse.move(box.x+box.width-30,y+65,{steps:8});await page.mouse.up();
  await page.mouse.move(1,1);
  assert.equal(await page.locator('#freshness').isVisible(),false);
  let live=0;
  for(let i=0;i<40;i++){
    await page.waitForTimeout(500);
    if(await page.locator('#freshness').getAttribute('data-live')==='1')live++;
    prices.add((await page.locator('#ohlc').innerText()).split(' C ').pop());
  }
  console.log('Pages sample',JSON.stringify({live,counts,prices:[...prices],timing:await page.locator('#freshness').getAttribute('title'),errors}));
  try{await page.waitForFunction(old=>Number(document.getElementById('ms-updated').dataset.analysisTs)>old,initialTime,{timeout:170000});}finally{
    console.log('MOON delivery',JSON.stringify({probes,failures,errors}));
  }
  const newer=await page.locator('#ms-updated').innerText();
  console.log('Next analysis without reload',newer,await page.locator('#ms-updated').getAttribute('title'));
  assert.match(newer,/Вік зрізу [012] хв/);
  assert.deepEqual(errors,[]);
  assert.ok(live>0&&counts['push.kline']>0,'No fresh MEXC kline observed');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
