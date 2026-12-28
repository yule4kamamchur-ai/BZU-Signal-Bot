'use strict';
const $ = id => document.getElementById(id);
const fmt = (x,d=6) => Number.isFinite(x) ? Number(x.toFixed(d)).toString() : '—';
const amt = x => Number.isFinite(x) ? x.toFixed(2) : '—';
const date = t => new Date(t*1000).toLocaleString('uk-UA',{timeZone:'Europe/Kyiv'});
const coin = k => k.split('_')[0];
const esc = text => String(text??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const tone = n => n>0?'up':n<0?'down':'';
const fields = pairs => '<dl>'+pairs.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl>';
const level = x => x ? fmt(x.price)+(x.state?' · '+x.state+' ×'+x.touch_count:' · '+x.name) : '—';
let selected, state, busy=false;

function indicators(d) {
  const {trend:t,flow:f,oi:o,channel:c,near:n,daily:a}=d;
  return [
    ['MA / AVG Squeeze',t.regime+' · '+t.squeeze],
    ['Crypto Trend',d.macro.tag],
    ['OI / Δ OI',fmt(o.oi,0)+' · '+oiText(o)],
    ['Δ14 / PVSRA',fmt(f.cumulative,2)+' · '+f.vector],
    ['Spot / Perp · Δ', (f.spot_ratio==null?'Perp only':fmt(f.spot_ratio,4))+' · '+f.source],
    ['VWAP',level(n.vwap)],['Golden Vein',fmt(n.vein)],['nPOC',level(n.npoc)],
    ['Канал · LOC',fmt(c?.LOC)],['VAH / VAL',fmt(c?.VAH)+' / '+fmt(c?.VAL)],
    ['Ditch',c?.Ditch?.map(x=>fmt(x)).join(' – ')||'—'],
    ['Пробій',c?.breakout],['Daily Open',fmt(a.open)],
    ['Monday Range',a.monday.map(x=>fmt(x)).join(' – ')||'—'],['Daily Range',fmt(a.pct,1)+'%'],
    ['Зона / сигнал',[d.zone?.name,d.proof||d.reason].filter(Boolean).join(' · ')||'—']
  ];
}

function trade(p) {
  const side = p.side>0?'LONG':'SHORT';
  return '<details><summary>'+esc(coin(p.symbol))+' · '+side+' · '+date(p.opened)+' · '+
    esc(exits[p.reason||p.stop_reason])+' · '+amt(p.net??p.unrealized)+' USDT</summary>'+
    fields([['Вхід / SL / TP',[p.entry,p.sl,p.tp].map(x=>fmt(x)).join(' / ')],
            ['Обсяг / плече',fmt(p.qty)+' ×'+p.leverage],['Ризик / витрати',amt(p.risk)+' · '+fmt(p.cost_r,3)+'R'],
            ['Комісії',fmt(p.entry_fee+(p.exit_fee||0))],['Спред / сліпейдж',fmt(p.spread_cost)+' / '+fmt(p.slippage_cost)],
            ['Фандинг',fmt(p.funding)],['Вихід',p.closed?date(p.closed)+' · '+fmt(p.exit):'—']])+
    '<h3>Умови входу</h3>'+fields(indicators(p.signal))+'</details>';
}

const exits={STOP:'Стоп',TAKE_PROFIT:'Ціль',BE_STOP:'Беззбиток',PROFIT_LOCK_STOP:'Захист прибутку',MANUAL:'Вручну'};
const regimes={FULL_BEAR:'Сильний ведмежий',FULL_BULL:'Сильний бичачий',BULLISH:'Бичачий',BEARISH:'Ведмежий',NEUTRAL:'Боковик'};
const macroLabels={BTC_UP_ALT_UP:'BTC + альти ↑',BTC_DOWN_ALT_DOWN:'BTC + альти ↓',ALT_STRONG:'Альти сильніші',MIXED:'Ринок різноспрямований'};
const oiText=o=>o.oi_pct==null?'Перший зріз':(o.oi_pct>0?'+':'')+fmt(o.oi_pct,4)+'%';
function verdict(d) {
  const reasons={SLOTS:'Обидві позиції зайняті',USED:'Цей сигнал уже використано',STALE_SIGNAL:'Сигнал застарів',SIZE_OR_COST:'Ризик або витрати завеликі',NO_STRUCTURE:'Немає надійної цілі чи стопа'};
  if(d.status==='IN_TRADE') return ['У позиції','Бот супроводжує угоду'];
  if(d.status==='READY') return ['Готово до входу','Сигнал підтверджено'];
  if(d.reason) return ['Не входимо',reasons[d.reason]||'Умови входу не виконані'];
  const zone=reaction(d);if(zone)return [zone.text,''];
  if(d.status==='WAIT_CONFIRM') return ['Чекаємо підтвердження дельти й обсягу',''];
  return ['Не входимо',d.oi.oi_pct==null?'Чекаємо другий зріз відкритого інтересу':d.oi.tag==='NEUTRAL'?'Відкритий інтерес не підтверджує напрямок':'Тренд і напрямок сигналу не узгоджені'];
}

let tf='M15', bars=[], liveKey='', socket, epoch=0, lastTick=0, lastMessage=0;
const times={M1:['Min1',60],M5:['Min5',300],M15:['Min15',900],H4:['Hour4',14400]};
const zoneNames={'D VWAP':'денного VWAP','W VWAP':'тижневого VWAP','M VWAP':'місячного VWAP',
  'Daily Open':'відкриття дня','Monday Range':'межі понеділка',VAH:'верху каналу',VAL:'низу каналу',
  LOC:'центру каналу',Ditch:'зони малого обсягу'};
function reaction(d){
  if(d.reason||!['WAIT_AREA','WAIT_CONFIRM'].includes(d.status))return null;
  let z=d.zone;
  if(!z){
    // Compatibility with snapshots written before WAIT_AREA included its nearest zone.
    const candidates=[d.near.vwap,d.near.npoc,{name:'Golden Vein',price:d.near.vein},
      {name:'Daily Open',price:d.daily.open},...['LOC','VAH','VAL'].map(name=>({name,price:d.channel?.[name]}))];
    const best=candidates.filter(x=>Number.isFinite(x?.price)).sort((a,b)=>Math.abs(a.price-d.price)-Math.abs(b.price-d.price))[0];
    if(!best)return null;
    z={lo:best.price,hi:best.price,name:best.name};
  }
  const name=zoneNames[z.name]||z.name;
  const price=d.price>z.hi?z.hi:d.price<z.lo?z.lo:d.side>0?z.hi:z.lo;
  const label=name+' '+fmt(price);
  let text;
  if(d.status==='WAIT_AREA')text='Чекаємо повернення до '+label;
  else if(z.fresh)text='Чекаємо реакції з дельтою й обсягом біля '+label;
  else if(d.channel?.breakout==='POTENTIAL'&&d.channel.side===d.side){
    return {price:d.chart.at(-1)[4],text:'Чекаємо закриття H1 '+(d.side>0?'вище ':'нижче ')+fmt(d.chart.at(-1)[4])};
  }else text='Чекаємо '+(d.side>0?'відскоку':'відбою')+' від '+label;
  return {price,text};
}
function levels(d,p){
  const lines=[[d.vwap.anchors.D,'VWAP','#ca9dff'],[d.daily.open,'Відкриття дня','#ffa650'],
    [d.channel?.VAH,'Верх каналу','#54c9ff'],[d.channel?.VAL,'Низ каналу','#48d5b8']];
  if(p){
    const lock={BE_STOP:'BE',PROFIT_LOCK_STOP:'Profit Lock'}[p.stop_reason];
    lines.push([p.entry,'ВХІД','#ffcf61'],[p.sl,lock?'SL · '+lock:'SL','#ff5977'],[p.tp,'TP','#39e68b']);
  }else{
    const zone=reaction(d);
    if(zone){
      const same=lines.find(l=>l[0]===zone.price);
      if(same){same[1]+=' · Реакція';same[2]='#ffdb48';}
      else lines.push([zone.price,'Зона реакції','#ffdb48']);
    }
  }
  return lines.filter(l=>Number.isFinite(l[0]));
}
const kyiv=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const kyivDay=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',day:'2-digit',month:'2-digit'});
let chart,series,drawnKey,drawnState,priceLines=[],rangeLevels=[],lastBar,hover,hasHistory=false;
const candle=([time,open,high,low,close])=>({time,open,high,low,close});
function info(b){
  if(b)$('ohlc').textContent=date(b.time)+' Київ · O '+b.open+' H '+b.high+' L '+b.low+' C '+b.close;
}
function home(){
  if(!chart)return;
  chart.priceScale('right').applyOptions({autoScale:true});
  chart.timeScale().applyOptions({barSpacing:Math.max(5,Math.min(15,$('chart').clientWidth/95)),rightOffset:12});
  chart.timeScale().scrollToPosition(12,false);
}
function mount(){
  const L=LightweightCharts;
  $('chart').textContent='';
  chart=L.createChart($('chart'),{
    autoSize:true,layout:{background:{type:L.ColorType.Solid,color:'#11131e'},textColor:'#abb5ce',fontSize:12},
    grid:{vertLines:{color:'#1b2030'},horzLines:{color:'#232839'}},
    rightPriceScale:{minimumWidth:85,alignLabels:true,scaleMargins:{top:.15,bottom:.14},borderColor:'#343b52'},
    timeScale:{timeVisible:true,secondsVisible:false,rightOffset:12,barSpacing:11,borderColor:'#343b52',
      tickMarkFormatter:(t,type)=>type<=2?kyivDay.format(t*1000):kyiv.format(t*1000)},
    localization:{locale:'uk-UA',timeFormatter:t=>date(t)+' Київ'},
    crosshair:{mode:L.CrosshairMode.Normal},
    handleScale:{axisPressedMouseMove:{time:true,price:true},axisDoubleClickReset:true,mouseWheel:true,pinch:true},
    handleScroll:{mouseWheel:true,pressedMouseMove:true,horzTouchDrag:true,vertTouchDrag:true}
  });
  series=chart.addSeries(L.CandlestickSeries,{
    upColor:'#20ce9e',downColor:'#f05778',wickUpColor:'#20ce9e',wickDownColor:'#f05778',borderVisible:false,
    lastValueVisible:true,priceLineVisible:true,priceLineWidth:2,priceLineColor:'#00ecff',
    priceLineStyle:L.LineStyle.Solid,priceLineSource:L.PriceLineSource.LastBar,
    autoscaleInfoProvider:base=>{
      const original=base();
      if(!original?.priceRange)return original;
      const r=original.priceRange;
      return {...original,priceRange:{minValue:Math.min(r.minValue,...rangeLevels),maxValue:Math.max(r.maxValue,...rangeLevels)}};
    }
  });
  chart.subscribeCrosshairMove(e=>{
    hover=e.seriesData.get(series);
    info(hover||lastBar);
  });
}
function paint(history=false){
  if(!state||!bars.length)return;
  if(typeof LightweightCharts==='undefined'){
    $('chart').textContent='Не вдалося завантажити TradingView Lightweight Charts';
    return;
  }
  if(!chart)mount();
  const d=state.rows[selected],key=selected+tf;
  const changed=key!==drawnKey;
  if(changed||state!==drawnState){
    const tick=d.quote?.tick||.0001;
    series.applyOptions({priceFormat:{type:'price',minMove:tick,precision:Math.max(0,Math.ceil(-Math.log10(tick)))}});
    const p=state.positions[selected]||(d.status==='READY'?{...d,entry:d.price}:null);
    const list=levels(d,p);
    rangeLevels=list.map(l=>l[0]);
    priceLines.forEach(l=>series.removePriceLine(l));
    priceLines=list.map(([price,title,color])=>series.createPriceLine({
      price,title,color,axisLabelVisible:true,axisLabelColor:color,axisLabelTextColor:'#101321',
      lineWidth:title.includes('еакці')?3:1,lineStyle:LightweightCharts.LineStyle.Dashed
    }));
    drawnState=state;drawnKey=key;
  }
  if(changed){hover=null;hasHistory=false;}
  lastBar=candle(bars.at(-1));
  if(changed||history===true)series.setData(bars.map(candle));
  else series.update(lastBar);
  if(changed||(!hasHistory&&bars.length>1))home();
  hasHistory=bars.length>1;
  info(hover||lastBar);
}
function render(s){
  if(s.schema!=='zenalgo-paper-1'||!Object.keys(s.rows).length)throw Error('Невідомий формат');
  state=s;
  const {rows,stats:a,positions}=s;
  if(!rows[selected])selected=Object.keys(positions)[0]||Object.keys(rows)[0];
  const d=rows[selected],p=positions[selected], keep=$('details')?.open;
  $('stamp').textContent='Аналіз · '+date(s.updated)+' Київ';
  $('macro').textContent=macroLabels[d.macro.tag];
  $('health').textContent=Object.keys(rows).length+' / '+(s.expected||7)+' активів';
  $('stats').innerHTML=[['Старт',amt(s.start)],['Баланс',amt(a.balance)],['Equity',amt(a.equity)],
    ['PnL',amt(a.pnl)],['WR',a.wr==null?'—':amt(a.wr)+'%'],['PF',a.pf==='∞'?'∞':amt(a.pf)],['MDD',amt(a.mdd)]]
    .map(([k,v])=>'<div><small>'+k+'</small><b class="'+(k==='PnL'?tone(a.pnl):'')+'">'+v+'</b></div>').join('');
  $('rows').innerHTML=Object.entries(rows).map(([k,x])=>'<tr data-coin="'+esc(k)+'" class="'+(selected===k?'selected':'')+
    '"><td><button aria-pressed="'+(selected===k)+'">'+esc(coin(k))+'</button></td><td id="price-'+k+'">'+fmt(x.price)+'</td><td>'+
    regimes[x.trend.regime]+'</td><td class="'+tone(x.oi.oi_pct)+'">'+oiText(x.oi)+'</td><td class="'+(x.status==='IN_TRADE'?'up':'warn')+'">'+
    verdict(x)[0]+'</td></tr>').join('');
  const [action,reason]=verdict(d),plan=p||(d.status==='READY'?{...d,entry:d.price}:null);
  $('detail').innerHTML='<div class="bar"><h2>'+coin(selected)+' / USDT</h2><small>'+regimes[d.trend.regime]+'</small></div>'+
    '<b id="price">'+fmt(d.price)+'</b><h3 id="decision" class="'+(p?'up':'warn')+'">'+action+(p?(p.side>0?' · Лонг':' · Шорт'):'')+'</h3><p>'+reason+'</p>'+
    (plan?fields([['Вхід',fmt(plan.entry)],['SL',fmt(plan.sl)],['TP',fmt(plan.tp)]]):'')+
    '<details id="details" '+(keep?'open':'')+'><summary>Деталі ZenAlgo</summary>'+fields(indicators(d))+'</details>';
  $('slots').textContent=Object.keys(positions).length+' / '+s.slots;
  $('open').innerHTML=Object.values(positions).map(trade).join('')||'<small>Відкритих позицій немає</small>';
  $('closed').innerHTML=s.closed.slice().reverse().map(trade).join('')||'<small>Немає закритих угод</small>';
  if(typeof window==='undefined'||location.protocol==='file:'){
    bars=d.chart; $('chartTitle').textContent=coin(selected)+' · H1 · знімок';paint();
  } else connect();
}
function quote(value){
  for(const id of ['price','price-'+selected])if($(id))$(id).textContent=fmt(value);
}
function mergeBars(data){
  const byTime=new Map(data.map(b=>[b[0],b]));
  for(const b of bars)if(!byTime.has(b[0]))byTime.set(b[0],b);
  bars=[...byTime.values()].sort((a,b)=>a[0]-b[0]).slice(-400);
  if(bars.length){quote(bars.at(-1)[4]);paint(true);}
}
function connect(force=false){
  const key=selected+tf;
  if(!force&&key===liveKey){if(bars.length)quote(bars.at(-1)[4]);paint();return;}
  const id=++epoch,symbol=selected,[interval,step]=times[tf];
  if(socket)socket.close();
  if(liveKey!==key){
    lastMessage=0;bars=[];lastTick=0;
    if(series)series.setData([]);$('ohlc').textContent='Завантажуємо свічки…';
  }
  liveKey=key;
  $('chartTitle').textContent=coin(symbol)+' / USDT · '+tf+' · Київ';
  async function history(){
    if(id!==epoch)return;
    const end=Math.floor(Date.now()/1000),before=lastTick;
    try{
      const r=await fetch('https://api.mexc.com/api/v1/contract/kline/'+symbol+'?interval='+interval+'&start='+(end-step*300)+'&end='+end);
      const d=(await r.json()).data;
      if(id!==epoch)return;
      const batch=d.time.map((t,i)=>[t,d.open[i],d.high[i],d.low[i],d.close[i]].map(Number)).filter(b=>b.every(Number.isFinite));
      if(lastTick!==before&&bars.length)batch.push(bars.at(-1));
      mergeBars(batch);
      
    }catch{if(id===epoch&&!bars.length)$('ohlc').textContent='Очікуємо дані MEXC…';}
    setTimeout(()=>{if(id===epoch&&(bars.length<2||Date.now()-lastTick>15000))history();},20000);
  }
  fetch('./'+symbol+'.json',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(id!==epoch)return;
    const saved=data[tf].map(row=>row.map(Number));
    mergeBars([...saved,...bars]);
  }).catch(()=>{});
  history();
  const ws=socket=new WebSocket('wss://contract.mexc.com/edge');
  ws.onopen=()=>ws.send(JSON.stringify({method:'sub.kline',param:{symbol,interval},gzip:false}));
  ws.onmessage=e=>{
    if(id!==epoch)return;
    let m;try{m=JSON.parse(e.data);}catch{return;}
    const d=m.data;
    if(m.channel!=='push.kline'||(m.symbol||d.symbol)!==symbol||d.interval!==interval)return;
    const bar=[d.t,d.o,d.h,d.l,d.c].map(Number);
    if(!bar.every(Number.isFinite)||bar[0]<(bars.at(-1)?.[0]||0))return;
    if(m.ts && +m.ts<lastMessage)return;
    lastMessage=+m.ts||lastMessage;
    if(!bars.length||bar[0]>bars.at(-1)[0])bars.push(bar);else bars[bars.length-1]=bar;
    if(bars.length>400)bars.shift();
    lastTick=Date.now();quote(bar[4]);requestAnimationFrame(paint);
  };
  ws.onclose=()=>setTimeout(()=>{if(id===epoch)connect(true);},6000);
}
function clock(){
  if(!state)return;
  const age=Math.max(0,Math.floor(Date.now()/1000)-state.updated);
  $('timer').textContent='Вік зрізу '+Math.floor(age/60)+' хв '+age%60+' с · цикл 2 хв · '+(age>=120?'очікуємо зріз':'через '+(120-age)+' с');
  const live=Date.now()-lastTick<20000;
  $('feed').className=live?'badge up':'badge warn';
  $('feed').textContent=live?'Живі свічки':'Очікуємо свічки';
  if(age>150){$('notice').hidden=false;$('notice').textContent='Аналіз затримується. Час останнього зрізу вказано вгорі.';}
}
let nextCheck=0;
async function refresh(){
  if(busy)return;
  busy=true;
  try{
    const raw='https://raw.githubusercontent.com/yule4kamamchur-ai/BZU-Signal-Bot/zenalgo-state/zenalgo_state.json';
    const remote=typeof location!=='undefined'&&location.hostname==='yule4kamamchur-ai.github.io';
    const get=async url=>{
      const r=await fetch(url,{cache:'no-store'});
      if(!r.ok)throw Error('HTTP '+r.status);
      return r.json();
    };
    const now=Date.now();
    let s=remote?await get(raw+'?t='+Math.floor(now/10000)).catch(()=>get('./zenalgo_state.json?t='+now)):await get('./zenalgo_state.json');
    if(remote && now>=nextCheck && now/1000-Math.max(s.updated,state?.updated||0)>124){
      nextCheck=now+75000;
      try{
        const url='https://api.github.com/repos/yule4kamamchur-ai/BZU-Signal-Bot/contents/zenalgo_state.json?ref=zenalgo-state&t='+now;
        const r=await fetch(url,{headers:{Accept:'application/vnd.github.raw+json'},cache:'no-store'});
        const fresh=await r.json();
        if(fresh.schema===s.schema&&fresh.updated>s.updated)s=fresh;
      }catch{}
    }
    if(!state||s.updated>state.updated)render(s);
    $('notice').hidden=true;clock();
  }catch(e){$('notice').hidden=false;$('notice').textContent='Зріз недоступний · '+e.message;}
  finally{busy=false;}
}
$('refresh').onclick=refresh;
$('rows').onclick=e=>{const row=e.target.closest('tr[data-coin]');if(row){selected=row.dataset.coin;render(state);}};
if(typeof window!=='undefined'){
  $('tools').onclick=e=>{
    if(!e.target.dataset.tf)return;
    tf=e.target.dataset.tf;
    for(const b of document.querySelectorAll('[data-tf]'))b.setAttribute('aria-pressed',b.dataset.tf===tf);
    if(state)connect();
  };
  $('full').onclick=async()=>{
    const panel=$('terminal');
    try{
    if(panel.classList.contains('expanded'))panel.classList.remove('expanded');
    else if(document.fullscreenElement)await document.exitFullscreen();
    else if(panel.requestFullscreen){panel.classList.add('expanded');await panel.requestFullscreen();panel.classList.remove('expanded');}
    else panel.classList.toggle('expanded');
    }catch{panel.classList.add('expanded');}
    $('full').textContent=panel.classList.contains('expanded')||document.fullscreenElement?'Згорнути':'⛶ На весь екран';
    requestAnimationFrame(paint);
  };
  $('home').onclick=home;
  setInterval(()=>{if(socket?.readyState===1)socket.send('{"method":"ping"}');},12000);
  setInterval(clock,1000);
}
refresh();
setInterval(refresh,10000);
