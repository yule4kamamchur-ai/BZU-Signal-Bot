"""Offline Chromium DOM benchmark; run from repo root with Playwright and Chromium.
Uses the 2026-12-05 supplied state (one active UKOIL) to create synthetic portfolios.
Network, WebSocket and chart drawing are mocked; not a live delivery test.
"""
import copy,json,statistics,time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path.cwd()
original=json.loads((ROOT/'multi_scanner_state.json').read_text())
chart_stub='''window.__charts={created:0,removed:0,lines:[],bars:[],sub:[],requests:0};window.LightweightCharts={CandlestickSeries:{},createChart(el){const st=window.__charts;st.created++;el.append(document.createElement('canvas'));const series={setData(x){st.bars=x},update(){},applyOptions(){},createPriceLine(x){st.lines.push(x);x.applyOptions=(o)=>Object.assign(x,o);return x},removePriceLine(x){st.lines=st.lines.filter(y=>y!==x)}};return {addSeries(){return series},addCandlestickSeries(){return series},timeScale(){return {fitContent(){},scrollToRealTime(){}}},remove(){st.removed++;el.replaceChildren();st.lines=[]},applyOptions(){},resize(){}}},createSeriesMarkers(s,m){return{setMarkers(){},detach(){}}}};'''

def fixture(n):
    s=copy.deepcopy(original);now=s['updated_ts']; acts=[];base=s['oil_slot']['active'];
    for item in s['instruments'][n:]:
        item.update(status='WATCH',phase=None)
    for idx,i in enumerate(s['instruments'][:n]):
        a=copy.deepcopy(base);price=i['price'];entry=round(price*.99,6);stop=round(entry*.98,6);tp=round(entry*1.06,6)
        a.update(symbol=i['symbol'],label=i['label'],short=i['short'],cluster=i['cluster'],cluster_ua=i['cluster_ua'],tick=i['tick'],entry=entry,stop=stop,tp=tp,initial_stop=stop,risk=entry-stop,side=1,side_ua='LONG',phase='OPEN',pnl_usd=(idx+1.)*(-1 if idx%2 else 1),pnl_r=.2,current_price=price,v171_runner=False,v1713_runner_state=None,v1715_decision=None,be_trigger=None,action_alert=None,trade_id='fixture-'+str(idx),signal_id='fixture-'+str(idx),opened_ts=now-3600000,sizing={**base['sizing'],'position_usdt':300,'v168_margin_usd':100,'v168_leverage':3})
        i.update({k:a[k] for k in ('entry','stop','tp','side','side_ua','phase','sizing','v171_runner','v1713_runner_state','v1715_decision','be_trigger','action_alert','opened_ts','signal_id')},status='IN_TRADE',status_ua='OPEN',analysis_fresh=True,quote_valid=True,quote_ts=now,rr=3.,tp1_enabled=False,tp1_hit=False)
        acts.append(a)
    s['oil_slot'].update(active=acts[0],active_positions=acts[:1],occupied=True)
    s['cm_slot'].update(active=acts[1] if n>1 else None,active_positions=acts[1:],occupied=n>1)
    s['main_summary'].update(max_positions=5,balance_usdt=1000,equity_usdt=1000+sum(a['pnl_usd'] for a in acts),free_margin_usdt=1000-100*n,reserved_usdt=5*n,risk_budget_usdt=25)
    return s

def run(browser,n):
    s=fixture(n); requests=[];errors=[];page=browser.new_page(viewport={'width':1440,'height':900});page.on('pageerror',lambda e:errors.append(str(e)))
    import re
    html=(ROOT/'index.html').read_text()
    html=re.sub(r'<script[^>]*src=[^>]*></script>','',html)
    html=re.sub(r'<link rel="stylesheet"[^>]*>','',html)
    page.set_content(html)
    page.add_style_tag(content=(ROOT/'live_terminal.css').read_text())
    page.add_script_tag(content=chart_stub)
    page.evaluate("""({s,events})=>{Date.now=()=>s.updated_ts;window.WebSocket=class{constructor(){window.__socket=this;this.readyState=1;setTimeout(()=>this.onopen?.(),0)}send(m){window.__charts.sub.push(JSON.parse(m))}close(){this.readyState=3}};window.__fixture=s;window.__requests=[];window.fetch=async(url)=>{window.__requests.push(String(url));return {ok:true,json:async()=>String(url).includes('state.json')?structuredClone(s):String(url).includes('events.json')?events:{success:false}}};}""",{'s':s,'events':json.loads((ROOT/'multi_scanner_events.json').read_text())})
    page.add_script_tag(content=(ROOT/'multi_scanner.js').read_text().replace('})();','window.__testLoad=loadScannerState;})();'))
    page.wait_for_function('document.querySelectorAll("#ms-position-tabs button").length === '+str(n));page.wait_for_timeout(100)
    assert page.locator('iframe').count()==0
    assert page.locator('#ms-chart').is_visible()
    assert page.locator('.ms-chart-mode-label').inner_text()=='Рівні входу'
    for idx,item in enumerate(s['instruments'][:n]):
        btn=page.locator(f'#ms-position-tabs [data-asset="{item["symbol"]}"]')
        tone='loss' if idx%2 else 'profit'
        assert btn.get_attribute('data-tone')==tone
        assert btn.evaluate('e=>getComputedStyle(e).backgroundColor')==('rgb(118, 45, 58)' if idx%2 else 'rgb(18, 88, 62)')
    before=page.evaluate('window.__requests.length');start=page.evaluate('window.__charts.created')
    result=page.evaluate('''({symbols,expected,n})=>{
      const rows=[...document.querySelectorAll('#ms-rows .ms-row')], tabs=[...document.querySelectorAll('#ms-position-tabs button')], times=[];
      for(let k=0;k<200;k++){
        const sym=symbols[(k+1)%symbols.length], row=rows.find(x=>x.dataset.symbol===sym), tab=tabs.find(x=>x.dataset.asset===sym), t=performance.now();
        (k%2===0&&tab?tab:row).click();document.querySelector('#ms-highlight').getBoundingClientRect();times.push(performance.now()-t);
        if(!document.querySelector('#ms-highlight h3').textContent.includes(expected[sym].label))throw Error('Wrong panel '+sym);
        if(!document.querySelector('#ms-chart-title').textContent.includes(expected[sym].label))throw Error('Wrong chart '+sym);
        if(expected[sym].active){let prices=window.__charts.lines.map(x=>x.price);for(let p of expected[sym].levels)if(!prices.includes(p))throw Error('Wrong levels '+sym+' '+p);if(!document.querySelector('#ms-highlight .atlas-pnl-panel').textContent.includes(expected[sym].pnl))throw Error('Wrong PnL '+sym);}
      }
      return {times,created:window.__charts.created,removed:window.__charts.removed,iframes:document.querySelectorAll('iframe').length,subscriptions:window.__charts.sub.length};
    }''',{'symbols':[i['symbol'] for i in s['instruments'][:5]],'expected':{i['symbol']:{'label':i['label'],'active':idx<n,'levels':[i.get('entry'),i.get('stop'),i.get('tp')],'pnl':f'{(idx+1)*(-1 if idx%2 else 1):+.2f}'} for idx,i in enumerate(s['instruments'][:5])},'n':n})
    page.wait_for_timeout(50)
    added=page.evaluate("window.__requests")[before:];assert not errors,errors;assert result['created']==start==1,result;assert not result['iframes'];assert not [r for r in added if 'multi_scanner_state.json' in r or 'api.mexc' in r],added
    # Simulate live price crossing through zero, using existing WebSocket handler.
    first=s['instruments'][0]['symbol']
    page.evaluate('''({sym,price})=>window.__socket.onmessage({data:JSON.stringify({channel:'push.ticker',symbol:sym,data:{lastPrice:price}})})''',{'sym':first,'price':s['instruments'][0]['price']*.97})
    assert page.locator(f'#ms-position-tabs [data-asset="{first}"]').get_attribute('data-tone')=='loss'
    page.evaluate('''({sym,price})=>window.__socket.onmessage({data:JSON.stringify({channel:'push.ticker',symbol:sym,data:{lastPrice:price}})})''',{'sym':first,'price':s['instruments'][0]['price']*1.03})
    assert page.locator(f'#ms-position-tabs [data-asset="{first}"]').get_attribute('data-tone')=='profit'
    # Burst of quote updates over all nine assets; no new chart or state request.
    burst=page.evaluate("""(items)=>{let times=[],before=document.querySelectorAll('*').length,req=window.__requests.length;for(let k=0;k<1500;k++){const i=items[k%items.length],t=performance.now();window.__socket.onmessage({data:JSON.stringify({channel:'push.ticker',symbol:i.symbol,data:{lastPrice:i.price*(1+(k%5-2)*.001),riseFallRate:.01}})});times.push(performance.now()-t);}times.sort((a,b)=>a-b);return {ticks:times.length,median_tick_ms:times[Math.floor(times.length/2)],p95_tick_ms:times[Math.floor(times.length*.95)],dom_before:before,dom_after:document.querySelectorAll('*').length,new_http:window.__requests.length-req,charts:window.__charts.created};}""",s['instruments'])
    assert burst['charts']==1 and burst['new_http']==0 and burst['dom_after']==burst['dom_before'],burst
    # A new committed snapshot with a pending LIMIT and closed trades: neither gets a tab.
    page.evaluate("""async()=>{let s=window.__fixture;s.updated_ts+=120000;s.last_attempt_ts=s.updated_ts;s.instruments.forEach((i,k)=>{i.status=k===0?'IN_TRADE':'WATCH';i.phase=k===0?'PENDING_LIMIT':null});await window.__testLoad()}""")
    assert page.locator('#ms-position-tabs button').count()==0
    assert page.locator('#ms-position-tabs').is_hidden()
    ts=sorted(result.pop('times'));out={'positions':n,'switches':len(ts),'median_ms':round(statistics.median(ts),3),'p95_ms':round(ts[int(.95*len(ts))-1],3),'max_ms':round(max(ts),3),'extra_http':len(added),'quote_burst':burst,**result};page.close();return out
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox']);print(json.dumps([run(browser,1),run(browser,5)],indent=2));browser.close()
