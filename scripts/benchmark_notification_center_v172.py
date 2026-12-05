"""Offline UI3 stress benchmark with Chromium, real HTML/CSS/JS and mocked exchange.
Run from repo root: PYTHONPATH=. python scripts/benchmark_notification_center_v172.py
No network or paper/financial state changes. Chart library and audio are mocked.
"""
import copy
import json
import re
import statistics
import time
from pathlib import Path
from playwright.sync_api import sync_playwright
from mexc_notification_center_v172 import journal, LIMIT
from mexc_dashboard_events_v1717 import event_index

ROOT=Path.cwd()
original=json.loads((ROOT/'multi_scanner_state.json').read_text())
# Reuse the existing offline chart/portfolio fixtures without running its benchmark.
# Load only these explicitly named definitions, not the script's entry point.
import ast
old=ast.parse((ROOT/'scripts/benchmark_dashboard_v172.py').read_text())
for node in old.body:
    if (isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='chart_stub' for t in node.targets)) or (isinstance(node,ast.FunctionDef) and node.name=='fixture'):
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<existing benchmark fixture>','exec'),globals())


def dump(s):
    return json.dumps(s,ensure_ascii=False,separators=(',',':')).encode()


def summary(times):
    times=sorted(times)
    return {'median_ms':round(statistics.median(times),3),'p95_ms':round(times[int(len(times)*.95)-1],3)}


def stress():
    state=fixture(5);now=state['updated_ts'];state['notification_center']=journal(state)
    # An extreme workload: five stops and five TP revisions every 2-minute cycle.
    # Simulates event processing only, not market behavior or P&L.
    timings=[];max_bytes=0;total_events=0
    for i in range(1,5041):
        new={'main_profile':state['main_profile'],'main_status':'OK','health':{'status':'OK'},'updated_ts':now+i*120000,'closed_history':[]}
        for slot in ('oil_slot','cm_slot'):
            rows=[dict(a,stop=a['stop']+.00001,tp=a['tp']+.00001,stop_effective_ts=new['updated_ts']) for a in state[slot]['active_positions']]
            new[slot]={'active_positions':rows}
        start=time.perf_counter();new['notification_center']=journal(new,state);timings.append((time.perf_counter()-start)*1000)
        j=new['notification_center'];max_bytes=max(max_bytes,len(dump(j)));assert len(j['events'])<=LIMIT
        if i>8:assert len(j['events'])==LIMIT
        total_events+=10;state=new
    base=fixture(5); base['updated_ts']=state['updated_ts'];base['last_attempt_ts']=base['updated_ts'];base['notification_center']=state['notification_center']
    with_j=dump(base);raw=dump({k:v for k,v in base.items() if k!='notification_center'})
    # Measure full snapshot decode + journal comparison + serialization separately.
    reads=[];reads_base=[]
    for _ in range(60):
        t=time.perf_counter();previous=json.loads(with_j);journal(base,previous);reads.append((time.perf_counter()-t)*1000)
        t=time.perf_counter();json.loads(raw);reads_base.append((time.perf_counter()-t)*1000)
    assert event_index(base)==event_index({k:v for k,v in base.items() if k!='notification_center'})
    return {'cycles':5040,'synthetic_events':total_events,'retained':len(state['notification_center']['events']),'max_journal_bytes':max_bytes,'fixture_payload_added_bytes':len(with_j)-len(raw),'journal_only':summary(timings),'snapshot_decode_and_journal':summary(reads),'base_decode':summary(reads_base),'event_index_bytes':len(dump(event_index(base)))}


def browser_test(browser):
    state=fixture(5);now=state['updated_ts'];symbols=[i['symbol'] for i in state['instruments'][:5]]
    # A retained journal, including confirmed entries, SLs, target changes and exits.
    events=[dict(id=f'event-{i:03}',symbol=symbols[i%5],kind=['entry','action','action','win','loss'][i%5],code=['OPEN','SL','TP','TP1_HIT','CLOSE'][i%5],when=now-600000+i*5000,title=['Відкрито угоду','Стоп перенесено','Тейк перенесено','TP1 · часткова фіксація','Угоду закрито'][i%5],detail='Тест · +2.00 USDT') for i in range(75)]
    state['notification_center']={'schema':1,'events':events}
    html=re.sub(r'<script[^>]*src=[^>]*></script>','',(ROOT/'index.html').read_text());html=re.sub(r'<link rel="stylesheet"[^>]*>','',html)
    js=(ROOT/'multi_scanner.js').read_text().replace('})();','window.__testLoad=loadScannerState;})();')
    css=(ROOT/'live_terminal.css').read_text(); page=None;errors=[]
    def install(s):
        nonlocal page
        # Sandbox disallows navigation; simulate the same localStorage across fresh pages.
        saved=page.evaluate('window.__store') if page else {}
        if page:page.close()
        page=browser.new_page(viewport={'width':1440,'height':900});page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_content(html);page.add_style_tag(content=css);page.add_script_tag(content=chart_stub)
        page.evaluate("saved=>{window.__store=saved;Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem(k){return window.__store[k]??null},setItem(k,v){window.__store[k]=String(v)},removeItem(k){delete window.__store[k]}}})}",saved)
        page.evaluate('''s=>{window.__fixture=s;window.__requests=[];window.__sounds=[];Date.now=()=>s.updated_ts;window.WebSocket=class{constructor(){window.__socket=this;this.readyState=1;setTimeout(()=>this.onopen?.(),0)}send(m){window.__charts.sub.push(JSON.parse(m))}close(){this.readyState=3}};window.fetch=async url=>{window.__requests.push(String(url));return {ok:true,json:async()=>String(url).includes('state.json')?structuredClone(s):String(url).includes('events.json')?{schema:1,main_profile:s.main_profile,revision:s.updated_ts,updated_ts:s.updated_ts,last_attempt_ts:s.updated_ts,active:[],closed:[]}:{success:false}}};window.AudioContext=class{constructor(){this.state='running';this.currentTime=100;this.destination={}}createOscillator(){let t={};window.__sounds.push(t);return{frequency:{setValueAtTime(f){t.freq=f}},connect(){},disconnect(){},start(v){t.start=v},stop(v){t.stop=v}}}createGain(){return{gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}}}};}''',s)
        page.add_script_tag(content=js);page.wait_for_function('document.querySelectorAll("#ms-position-tabs button").length===5');page.wait_for_timeout(60)
    install(state)
    assert page.locator('#ms-notice-count').inner_text()=='75';assert page.evaluate('window.__sounds.length')==0
    # Open a nonselected token and explicitly acknowledge just that event.
    sym=symbols[4];page.locator('#ms-trade-events button[data-symbol="'+sym+'"]').first.click();assert sym.replace('_USDT','') in page.locator('#ms-chart-title').inner_text() or state['instruments'][4]['label'] in page.locator('#ms-chart-title').inner_text()
    assert page.locator('#ms-notice-count').inner_text()=='74'
    # Reload using the same origin/localStorage: read status survives, no old sound.
    install(state);assert page.locator('#ms-notice-count').inner_text()=='74';assert page.locator('#ms-trade-events [data-unread=false]').count()==1
    # Five new entries at the same instant; all produce sequential sound patterns.
    page.locator('#ms-sound-btn').click();page.evaluate('window.__sounds=[]')
    added=[dict(id=f'new-{i}',symbol=symbols[i],kind='entry',code='OPEN',when=now+120000,title='Відкрито угоду',detail='LONG') for i in range(5)]
    state['notification_center']['events']+=added;state['updated_ts']+=120000;state['last_attempt_ts']=state['updated_ts']
    page.evaluate('''async s=>{Object.assign(window.__fixture,s);await window.__testLoad()}''',state)
    assert page.locator('#ms-notice-count').inner_text()=='79';assert page.locator('#ms-trade-events button').count()==80
    sounds=page.evaluate('window.__sounds');assert len(sounds)==15,sounds
    for n in range(1,5):assert sounds[n*3]['start']>max(x['stop'] for x in sounds[(n-1)*3:n*3])
    page.evaluate('window.__testLoad()');assert page.evaluate('window.__sounds.length')==15
    # Switching visibility never implicitly acknowledges the journal.
    page.evaluate('''()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));Object.defineProperty(document,'hidden',{configurable:true,value:false});document.dispatchEvent(new Event('visibilitychange'))}''');page.wait_for_timeout(80)
    assert page.locator('#ms-notice-count').inner_text()=='79'
    # Real DOM click/selection and quotes with a full notification journal.
    results=page.evaluate('''symbols=>{const times=[],req=window.__requests.length;for(let i=0;i<400;i++){const s=symbols[i%5],button=document.querySelector(`#ms-trade-events [data-symbol="${s}"]`);const t=performance.now();button.click();document.querySelector('#ms-highlight').getBoundingClientRect();times.push(performance.now()-t);if(document.querySelector('#ms-position-tabs [aria-pressed="true"]').dataset.asset!==s)throw Error('wrong token');}const count=document.querySelectorAll('*').length;const ticks=[];for(let i=0;i<3000;i++){const a=window.__fixture.instruments[i%window.__fixture.instruments.length],t=performance.now();window.__socket.onmessage({data:JSON.stringify({channel:'push.ticker',symbol:a.symbol,data:{lastPrice:a.price*(1+(i%5-2)*.001),riseFallRate:.01}})});ticks.push(performance.now()-t);}return {times,ticks,dom_before:count,dom_after:document.querySelectorAll('*').length,new_http:window.__requests.length-req,charts:window.__charts.created,events:document.querySelectorAll('#ms-trade-events button').length};}''',symbols)
    assert results['new_http']==0 and results['charts']==1 and results['dom_before']==results['dom_after'] and results['events']==80,results
    # Mark all read, reload, then verify state and mobile layout.
    page.locator('#ms-notice-read-all').click();assert page.locator('#ms-notice-count').is_hidden();assert page.locator('#ms-trade-events [data-unread=true]').count()==0
    install(state);assert page.locator('#ms-notice-count').is_hidden();assert page.locator('#ms-trade-events button').count()==80
    assert page.evaluate('JSON.parse(localStorage.getItem("atlas_notice_read_v1")).length')<=160
    desktop=page.evaluate('''()=>{let a=document.querySelector('.atlas-notification-center').getBoundingClientRect(),b=document.querySelector('.ms-right-col').getBoundingClientRect();return {left:a.right<=b.left+1,height:a.height,scroll:document.querySelector('#ms-trade-events').clientHeight};}''');assert desktop['left']
    page.screenshot(path='/tmp/atlas-ui3-desktop.png')
    page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(80);assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1');assert not errors,errors
    page.close();return {'switches':400,'switch':summary(results.pop('times')),'quote_updates':3000,'quote':summary(results.pop('ticks')),'sound_patterns':5,'no_historical_audio':True,'read_survives_mock_reload':True,'desktop':desktop,**results}

if __name__=='__main__':
    print(json.dumps({'storage':stress()},ensure_ascii=False,indent=2),flush=True)
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox']);print(json.dumps({'browser':browser_test(b)},ensure_ascii=False,indent=2));b.close()
