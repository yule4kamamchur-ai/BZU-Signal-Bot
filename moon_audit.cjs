// Run Chromium against the same frozen snapshot on both revisions. No network from the page.
const fs=require('node:fs'),assert=require('node:assert/strict'),{chromium}=require('playwright-core');
(async()=>{
 const data=JSON.parse(fs.readFileSync(fs.existsSync('audit-state.json')?'audit-state.json':'sample/multi_scanner_state.json'));
 const browser=await chromium.launch({executablePath:process.env.CHROME});
 const errors=[],report={updated:data.zen.updated,assets:{},errors};
 fs.mkdirSync('screens',{recursive:true});
 try{
 const page=await browser.newPage({viewport:{width:1536,height:1040}});
 page.setDefaultTimeout(6000);
 await page.clock.setFixedTime(new Date((data.zen.updated+40)*1000));
 page.on('pageerror',e=>{console.error(e.stack);errors.push(e.message)});
 await page.routeWebSocket('**/*',()=>{});
 await page.route('**/*',r=>{
  const u=new URL(r.request().url()),file=u.pathname.split('/').pop();
  if(file==='multi_scanner_state.json')return r.fulfill({json:data,headers:{'Access-Control-Allow-Origin':'*'}});
  if(file.endsWith('_USDT.json'))return r.fulfill({json:data.zen.rows[file.slice(0,-5)].suite.visual.tail});
  if(['index.html','live_terminal.css','multi_scanner.js'].includes(file)){
    const path=(u.pathname.startsWith('/before/')?'before/':'')+file;
    if(file.endsWith('js')&&!path.startsWith('before/')){
      const code=fs.readFileSync(path,'utf8').replace('  wireLayers();init();',
       '  window.audit=()=>({tf,selected,bars:bars.length,panes:chart.panes().length,lines:priceLines.length,items:oscillators.length,chosen:indicatorChoice, time:bars.at(-1)[0],active:visualRow===state.rows[selected]});wireLayers();init();');
      return r.fulfill({body:code,contentType:'text/javascript'});
    }
    return r.fulfill({path});
  }
  if(file.includes('lightweight-charts'))return r.fulfill({path:'node_modules/lightweight-charts/dist/lightweight-charts.standalone.production.js'});
  return r.abort();
 });
 const load=async prefix=>{
   await page.goto('http://localhost/'+prefix+'index.html');
   await page.waitForSelector('#ms-chart canvas');await page.waitForTimeout(250);
 };
 const shot=async(name,selector)=>{await page.waitForTimeout(120);const opts={path:'screens/'+name+'.png',animations:'disabled'};
   if(selector)await page.locator(selector).screenshot(opts);else await page.screenshot({...opts,fullPage:true});};
 if(fs.existsSync('before/index.html')){await load('before/');await shot('00-before');}
 await load('');
 await shot('01-after');
 assert.equal(await page.locator('#observatory,#suite-performance,#suite-catalog').count(),0);
 assert.ok((await page.title()).includes('MOON'));
 report.source=data.zen.revision_sha||'FIXTURE';
 const select=k=>page.selectOption('#indicator-select',k);
 const symbols=Object.keys(data.zen.rows);
 const started=Date.now();
 const perf=await page.context().newCDPSession(page);
 await perf.send('HeapProfiler.collectGarbage');
 report.initialHeap=(await perf.send('Runtime.getHeapUsage')).usedSize;
 const names=Object.keys(data.zen.rows[symbols[0]].suite.modules);
 assert.equal(names.length,35);
 for(const k of symbols){
   await page.locator('.ms-row[data-symbol="'+k+'"]').click();
   report.assets[k]={};
   for(const [id,frame] of [['1m','M1'],['5m','M5'],['15m','M15'],['4h','H4']]){
     await page.click('#ms-tf-'+id);
     const result=await page.evaluate(names=>{
       const sel=document.getElementById('indicator-select'),res=[];
       for(const name of names){
         sel.value=name;sel.dispatchEvent(new Event('change',{bubbles:true}));
         res.push(window.audit());
       }
       return res;
     },names);
     for(const [i,x] of result.entries()){
       assert.equal(x.tf,frame);assert.equal(x.selected,k);assert.equal(x.chosen,names[i]);
       assert.ok(x.bars>5&&x.active&&x.panes<=2,JSON.stringify(x));
     }
     report.assets[k][frame]=result.length;
     await page.click('#ha-switch');await page.click('#ha-switch');
     await select('');
   }
 }
 report.switchDurationMs=Date.now()-started;
 await perf.send('HeapProfiler.collectGarbage');
 report.afterMatrixHeap=(await perf.send('Runtime.getHeapUsage')).usedSize;
 // Removing a series updates the model synchronously. Chromium commits
 // the pane DOM on the next animation frame. Compare settled empty charts.
 const emptyChart=async()=>{
   const view=await page.evaluate(async()=>{
     await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
     return {...window.audit(),count:document.querySelectorAll('#ms-chart canvas').length};
   });
   assert.equal(view.chosen,'');
   assert.equal(view.panes,1);
   assert.equal(view.items,0);
   assert.ok(view.count>0);
   return view.count;
 };
 const expectedCanvas=await emptyChart();
 const samples=[];
 for(let i=0;i<4;i++){
   for(const key of ['Waves','ADX','Advanced RSI','Mars','Haze',''])await select(key);
   await perf.send('HeapProfiler.collectGarbage');
   const bytes=(await perf.send('Runtime.getHeapUsage')).usedSize;
   const immediate=await page.locator('#ms-chart canvas').count();
   const canvases=await emptyChart();
   console.log('Cleanup audit',i,immediate,canvases,expectedCanvas);
   samples.push({bytes,canvases,immediate});
   assert.equal(canvases,expectedCanvas);
 }
 report.cleanup=samples;
 assert.equal(samples.at(-1).canvases,samples[0].canvases);
 assert.ok(samples.at(-1).bytes<samples[0].bytes+4000000,'unbounded heap growth during pane changes');
 await page.click('#ms-tf-15m');
 for(const k of ['trade','base'])if(await page.locator('[data-layer="'+k+'"]').getAttribute('aria-pressed')==='true')await page.click('[data-layer="'+k+'"]');
 const best=symbols.find(k=>data.zen.rows[k].suite.visual.channel)||symbols[0];
 await page.locator('.ms-row[data-symbol="'+best+'"]').click();
 for(const name of names){
   const sym=['ABC','Grid','Engine'].includes(name)?symbols.find(k=>data.zen.positions[k]?.signal?.geometry||data.zen.rows[k].suite.candidates.length)||best:best;
   await page.locator('.ms-row[data-symbol="'+sym+'"]').click();
   if(['Advanced RSI','Waves','Mars','Q','ADX','Avenger','Haze','Bender','Heavy Delta','Ultimate'].includes(name))await page.click('#ms-tf-5m');
   else if(['Advanced Open Interest','Delta','Detector','MoniThor','Squeeze'].includes(name))await page.click('#ms-tf-1m');
   else await page.click('#ms-tf-15m');
   await select(name);
   await shot(name.replaceAll(' ','-'),'#ms-chart-panel');
 }
 // Verify actual chart contents, not just menu switching. These are local
 // display series, with no authority to open/close a PAPER position.
 await page.click('#ms-tf-5m');
 await select('Advanced RSI');
 assert.match(await page.locator('#pane-values').textContent(),/RSI − MA/);
 assert.equal(await page.locator('#indicator-context table').count(),1);
 assert.ok((await page.evaluate(()=>audit())).items>=3,'RSI, MA and histogram');
 await select('Mars');
 assert.match(await page.locator('#pane-values').textContent(),/MA − сигнал/);
 assert.equal(await page.locator('#indicator-context tbody tr').count(),6);
 assert.ok((await page.evaluate(()=>audit())).items>=3,'Mars, signal and histogram');
 await select('Waves');
 assert.match(await page.locator('#pane-values').textContent(),/MoneyFlow/);
 assert.equal(await page.locator('#indicator-context tbody tr').count(),6);
 await select('Q');
 assert.match(await page.locator('#pane-values').textContent(),/RSI − 50/);
 await select('Advanced Open Interest');
 assert.equal(await page.locator('#indicator-context table').count(),2);
 await select('Avenger');
 assert.match(await page.locator('#indicator-context').textContent(),/Відстань/);
 await select('Engine');
 assert.match(await page.locator('#indicator-context').textContent(),/READY.*PAPER/);
 assert.ok(await page.locator('#indicator-context table').count()>=2);
 await select('Five Elements');
 assert.equal(await page.locator('#indicator-context table').count(),2);
 assert.equal(await page.locator('#indicator-context table').first().locator('tbody tr').count(),5);
 report.fidelity='RSI/Mars histograms, Waves moneyflow, Q centered histogram, Avenger distance, OI context, Engine vote table, Five Elements factor table';
 await select('ADX');await page.click('#pin-pane');await select('Waves');
 assert.equal((await page.evaluate(()=>audit())).panes,3);
 await page.locator('#ms-chart').scrollIntoViewIfNeeded();
 const rect=await page.locator('#ms-chart').boundingBox();
 const cx=rect.x+rect.width/2,cy=rect.y+rect.height/4;
 await page.mouse.move(cx,cy);await page.mouse.wheel(0,-150);
 await page.mouse.down();await page.mouse.move(cx+86,cy,{steps:8});await page.mouse.up();
 await page.mouse.move(rect.x+rect.width-35,cy);await page.mouse.down();
 await page.mouse.move(rect.x+rect.width-35,cy+60,{steps:8});await page.mouse.up();
 await page.click('#ms-chart-fullscreen');await page.waitForTimeout(200);await page.click('#ms-chart-fullscreen');
 await page.reload();await page.waitForSelector('#ms-chart canvas');
 assert.equal((await page.evaluate(()=>audit())).panes,3);
 await page.click('#clear-panes');
 assert.equal((await page.evaluate(()=>audit())).panes,1);
 for(const key of ['volume','money','actual','sessions','fvg','blocks','channel','distribution']){
   await page.click('[data-layer="'+key+'"]');
   await shot('Layer-'+key,'#ms-chart-panel');
   await page.click('[data-layer="'+key+'"]');
 }
 await page.click('#ms-tf-15m');
 await page.click('[data-layer="trade"]');
 await page.click('[data-layer="base"]');
 await page.setViewportSize({width:390,height:844});await page.evaluate(()=>window.scrollTo(0,0));await shot('02-mobile');
 report.mobileWidth=await page.evaluate(()=>document.documentElement.scrollWidth);
 await select('Five Elements');await shot('03-mobile-indicators','#ms-chart-panel');
 report.mobileIndicatorWidth=await page.evaluate(()=>document.documentElement.scrollWidth);
 assert.ok(report.mobileIndicatorWidth<=392,'indicator table overflows mobile viewport');
 await select('Engine');await shot('04-mobile-engine','#ms-chart-panel');
 report.mobileEngineWidth=await page.evaluate(()=>document.documentElement.scrollWidth);
 assert.ok(report.mobileEngineWidth<=392,'Engine table overflows mobile viewport');
 assert.deepEqual(errors,[]);
 console.log('MOON chart audit 7 × 4 × 35 OK');
 }finally{
   fs.writeFileSync('screens/audit.json',JSON.stringify(report,null,2));await browser.close();
 }
})().catch(e=>{console.error(e);process.exitCode=1});
