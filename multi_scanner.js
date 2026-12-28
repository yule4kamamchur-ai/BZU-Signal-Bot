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
const direction=side=>side===1?'LONG':side===-1?'SHORT':'НЕМАЄ НАПРЯМКУ';
function verdict(d,p){
  const side=p?.side??d.side;
  if(!side)return ['НЕМАЄ НАПРЯМКУ · очікуємо структуру / OI',explain(d)[1]];
  const [action,reason]=explain(d);
  const target=p?' · вхід '+fmt(p.entry):d.reason&&d.zone?' · '+fmt(d.zone.lo):'';
  return [direction(side)+' · '+action+target,reason];
}
function explain(d) {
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
const layers=new Set(['base','channel','trade']);
let period='D', profileIndex=0, vwapIndex=-1, zones=[];
function levelSet(d,p){
  const lines=[],areas=[];
  function line(price,title,color){
    if(!Number.isFinite(price))return;
    const same=lines.find(l=>l[0]===price);
    if(same){same[1]+=' · '+title;same[2]=color;}
    else lines.push([price,title,color]);
  }
  function area(pair,title,color){
    if(!pair)return;
    const [lo,hi]=pair;
    areas.push({lo,hi,color});
    line(lo,title+' ↓',color);line(hi,title+' ↑',color);
  }
  const v=d.vwap,ch=d.channel;
  if(layers.has('base')){
    line(v.anchors.D,'VWAP','#ca9dff');
    line(d.daily.open,'Відкриття дня','#ffa650');
    d.daily.monday.forEach((x,i)=>line(x,i?'Верх Пн':'Низ Пн','#ffcb91'));
    line(v.history[vwapIndex]?.price,'Мин. VWAP','#eda9ff');
  }
  if(layers.has('vein')){
    for(const [k,x] of Object.entries(v.anchors))if(k!=='D'||!layers.has('base'))line(x,k+' VWAP','#c6a9ff');
    line(v.vein,'Golden Vein','#ffce52');
    v.bands.forEach((x,i)=>line(x,(i%2?'+':'−')+(1+Math.floor(i/2))+'σ','#eeb751'));
  }
  if(layers.has('profile')){
    const pr=d.profile[period],dev=pr.developing;
    for(const name of ['POC','VAH','VAL']){
      line(dev[name],period+' d'+name,'#84aaff');
      line(pr.prev?.[name],period+' prev '+name,'#b6cbfb');
    }
    for(const k of ['+DPOC','-DPOC'])line(dev[k],period+' '+k,k==='+DPOC'?'#53e9ab':'#ff90a0');
    area(dev.Ditch,period+' Ditch','#dba2ff');
    for(const x of d.profile.naked.filter(x=>x.unit===period).slice().reverse().slice(profileIndex*3,profileIndex*3+3)){
      line(x.price,period+' '+x.name,'#79c1ff');
    }
  }
  if(layers.has('range'))for(const [k,x] of Object.entries(d.profile.daily_range))line(x,k+'R','#85b8e4');
  if(layers.has('avg'))line(d.trend.avg,'AVG 100','#b5d5a2');
  if(layers.has('channel')&&ch){
    line(ch.VAH,'Верх каналу · VAH','#54c9ff');
    line(ch.LOC,'LOC','#6ed8ea');
    line(ch.VAL,'Низ каналу · VAL','#48d5b8');
    area(ch.Ditch,'Канал Ditch','#5fd5bd');
  }
  if(layers.has('fvg'))d.fvg.forEach(([lo,hi,s],i)=>area([lo,hi],'FVG '+(i+1)+(s>0?' LONG':' SHORT'),s>0?'#43d4a6':'#ff7895'));
  if(layers.has('trade')){
    if(p){
      const lock={BE_STOP:'BE',PROFIT_LOCK_STOP:'Profit Lock'}[p.stop_reason];
      line(p.entry,'ВХІД'+(p.side?' '+direction(p.side):''),'#ffcf61');
      line(p.sl,lock?'SL · '+lock:'SL','#ff5977');line(p.tp,'TP','#39e68b');
    }else{
      const zone=reaction(d);
      if(zone&&d.side)line(zone.price,direction(d.side)+' · Реакція','#ffdb48');
    }
  }
  return {lines,areas};
}
function levels(d,p){return levelSet(d,p).lines;}
function fillZones(){
  const view={zOrder:()=>'bottom',renderer:()=>({
    draw(target){
      target.useMediaCoordinateSpace(({context:ctx,mediaSize:size})=>{
        ctx.save();
        for(const {lo,hi,color} of zones){
          const a=series.priceToCoordinate(lo),b=series.priceToCoordinate(hi);
          if(a==null||b==null)continue;
          ctx.fillStyle=color+'24';
          ctx.fillRect(0,Math.min(a,b),size.width,Math.max(1,Math.abs(a-b)));
        }
        ctx.restore();
      });
    }
  })};
  return {paneViews:()=>[view]};
}
function selectors(d){
  const profile=d.profile.naked.filter(x=>x.unit===period&&x.name==='nPOC').reverse();
  $('period').hidden=!layers.has('profile');
  $('historical').hidden=!layers.has('profile')||!profile.length;
  $('historical').innerHTML=profile.map((x,i)=>'<option value="'+i+'">nPOC/VA · '+date(x.start).split(',')[0]+'</option>').join('');
  profileIndex=Math.min(profileIndex,Math.max(0,profile.length-1));
  $('historical').value=String(profileIndex);
  $('pastVwap').hidden=!layers.has('base');
  $('pastVwap').innerHTML='<option value="-1">Історія VWAP</option>'+d.vwap.history.map((x,i)=>'<option value="'+i+'">VWAP '+fmt(x.price)+'</option>').reverse().join('');
  $('pastVwap').value=String(vwapIndex);
}
function redrawLayers(){
  drawnState=null;
  if(state){selectors(state.rows[selected]);paint();if(chart)chart.priceScale('right').applyOptions({autoScale:true});}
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
  series.attachPrimitive(fillZones());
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
    const {lines:list,areas}=levelSet(d,p);
    zones=areas;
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
    esc(verdict(x,positions[k])[0])+'</td></tr>').join('');
  const [action,reason]=verdict(d,p),plan=p||(d.status==='READY'?{...d,entry:d.price}:null);
  $('detail').innerHTML='<div class="bar"><h2>'+coin(selected)+' / USDT</h2><small>'+regimes[d.trend.regime]+'</small></div>'+
    '<b id="price">'+fmt(d.price)+'</b><h3 id="decision" class="'+(p?'up':'warn')+'">'+esc(action)+'</h3><p>'+reason+'</p>'+
    (plan?fields([['Вхід',fmt(plan.entry)],['SL',fmt(plan.sl)],['TP',fmt(plan.tp)]]):'')+
    '<details id="details" '+(keep?'open':'')+'><summary>Деталі ZenAlgo</summary>'+fields(indicators(d))+'</details>';
  $('slots').textContent=Object.keys(positions).length+' / '+s.slots;
  $('open').innerHTML=Object.values(positions).map(trade).join('')||'<small>Відкритих позицій немає</small>';
  $('closed').innerHTML=s.closed.slice().reverse().map(trade).join('')||'<small>Немає закритих угод</small>';
  selectors(d);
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
const POLL=2000, restCache=new Map();
let pollTimer,restController,cooldown=0,source='',lastWs=0,received=[],restHost="contract",restInfo="",wsInfo="";
function feedStatus(){
  const now=Date.now(),live=!!lastTick&&now-lastTick<=POLL;
  $('feed').className=live?'badge up':'badge warn';
  $('feed').textContent=live?'LIVE · 2с':'ОФЛАЙН';
  $('freshness').textContent=lastTick?source+' · '+((now-lastTick)/1000).toFixed(1)+' с тому':'Підключення…';
  const gaps=received.slice(1).map((x,i)=>x-received[i]);
  $('freshness').title='Оновлень: '+received.length+' · найбільша пауза: '+Math.max(0,...gaps)+' мс · '+wsInfo+' · '+restInfo;
}
function connect(force=false){
  const key=selected+tf;
  if(!force&&key===liveKey){if(bars.length)quote(bars.at(-1)[4]);paint();return;}
  const id=++epoch,symbol=selected,[interval,step]=times[tf];
  if(socket)socket.close();
  if(pollTimer)clearTimeout(pollTimer);
  restController?.abort();
  if(liveKey!==key){
    lastMessage=0;bars=[];lastTick=lastWs=0;received=[];restInfo=wsInfo="";
    if(series)series.setData([]);$('ohlc').textContent='Завантажуємо свічки…';
  }
  liveKey=key;
  $('chartTitle').textContent=coin(symbol)+' / USDT · '+tf+' · Київ';
  feedStatus();
  const active=()=>id===epoch;
  const current=t=>t<=Date.now()/1000+2&&t+step>Date.now()/1000;
  function accept(bar,via,stamp){
    if(!active()||!bar.every(Number.isFinite)||!current(bar[0])||bar[0]<(bars.at(-1)?.[0]||0))return;
    const now=Date.now();
    if(via==='WS'&&stamp)wsInfo='WS затримка '+(now-stamp)+' мс';
    if(stamp&&(stamp<lastMessage||now-stamp>POLL||stamp>now+POLL))return;
    if(stamp)lastMessage=stamp;
    if(!bars.length||bar[0]>bars.at(-1)[0])bars.push(bar);else bars[bars.length-1]=bar;
    if(bars.length>400)bars.shift();
    if(via==='WS')lastWs=now;
    lastTick=now;source=via;
    received.push(now);if(received.length>60)received.shift();
    quote(bar[4]);feedStatus();requestAnimationFrame(paint);
  }
  function schedule(delay){
    if(!active())return;
    if(pollTimer)clearTimeout(pollTimer);
    pollTimer=setTimeout(poll,Math.max(1,delay));
  }
  async function poll(){
    if(!active())return;
    const start=Date.now(),old=restCache.get(key);
    const wait=Math.max(lastWs+1150,cooldown,(old?.start||0)+POLL)-start;
    if(wait>0){schedule(wait);return;}
    const end=Math.floor(start/1000);
    const url='https://'+restHost+'.mexc.com/api/v1/contract/kline/'+symbol+'?interval='+interval+'&start='+(end-step)+'&end='+end;
    const controller=restController=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),1800);
    restCache.set(key,{start});
    try{
      const r=await fetch(url,{signal:controller.signal,cache:'no-store'});
      restInfo='REST '+restHost+' '+r.status+' · '+(Date.now()-start)+' мс';
      if(r.status===429){cooldown=Date.now()+Math.max(60,Number(r.headers.get('Retry-After'))||0)*1000;return;}
      if(!r.ok)throw Error('HTTP '+r.status);
      const payload=await r.json();
      if(Number(payload.code)===429){cooldown=Date.now()+60000;return;}
      if(!active()||lastWs>=start)return;
      const d=payload.data;
      const bar=['time','open','high','low','close'].map(k=>Number(d[k].at(-1)));
      if(!current(bar[0]))throw Error('поза інтервалом');
      restCache.set(key,{start,bar});
      accept(bar,'REST',start);
    }catch(err){
      if(active()){
        restInfo='REST '+restHost+' '+err.message;
        restHost=restHost==='contract'?'api':'contract';
      }
    }finally{
      clearTimeout(timeout);
      schedule(start+POLL-Date.now());
    }
  }
  const cached=restCache.get(key);
  if(cached?.bar&&Date.now()-cached.start<POLL)accept(cached.bar,'REST',cached.start);
  if(!bars.length||bars.length<2)fetch('./'+symbol+'.json',{cache:'no-store'}).then(r=>r.json()).then(data=>{
    if(!active())return;
    mergeBars([...data[tf].map(row=>row.map(Number)),...bars]);
  }).catch(()=>{});
  schedule(1150);
  function open(){
    if(!active())return;
    let ws;
    try{ws=socket=new WebSocket('wss://contract.mexc.com/edge');}
    catch{schedule(1);setTimeout(open,6000);return;}
    ws.onopen=()=>{
      if(!active())return ws.close();
      ws.send(JSON.stringify({method:'sub.kline',param:{symbol,interval},gzip:false}));
      ws.send(JSON.stringify({method:'sub.deal',param:{symbol},gzip:false}));
      ws.send(JSON.stringify({method:'sub.ticker',param:{symbol},gzip:false}));
    };
    ws.onmessage=e=>{
      if(!active()||socket!==ws)return;
      let m;try{m=JSON.parse(e.data);}catch{return;}
      const d=m.data;
      if(!d||(m.symbol||d.symbol)!==symbol)return;
      const ts=Number(m.ts||d.timestamp||0),stamp=ts&&ts<1e12?ts*1000:ts;
      if(m.channel==='push.kline'&&d.interval===interval){
        const bar=[d.t,d.o,d.h,d.l,d.c].map(Number);
        accept(bar,'WS',stamp);
      }else if(m.channel==='push.ticker'||m.channel==='push.deal'){
        // Ticks continue between full kline packets. Never invent an opening price.
        const ticker=m.channel==='push.ticker';
        const ticks=ticker?[d]:Array.isArray(d)?d.slice().sort((a,b)=>a.t-b.t):[d];
        for(const tick of ticks){
          const b=bars.at(-1),x=Number(ticker?tick.lastPrice:tick.p);
          const at=ticker?stamp:Number(tick.t||stamp);
          if(b&&x>0&&at>=b[0]*1000&&at<(b[0]+step)*1000)
            accept([b[0],b[1],Math.max(x,b[2]),Math.min(x,b[3]),x],'WS',at);
        }
      }
    };
    ws.onclose=()=>{if(active()&&socket===ws){lastWs=0;schedule(1);setTimeout(open,4000);}};
    ws.onerror=()=>{if(active()&&socket===ws)ws.close();};
  }
  open();
}
function clock(){
  if(!state)return;
  const age=Math.max(0,Math.floor(Date.now()/1000)-state.updated);
  $('timer').textContent='Вік зрізу '+Math.floor(age/60)+' хв '+age%60+' с · цикл 2 хв · '+(age>=120?'очікуємо зріз':'через '+(120-age)+' с');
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
  $('layers').onclick=e=>{
    const k=e.target.dataset.layer;
    if(!k)return;
    if(layers.has(k))layers.delete(k);else layers.add(k);
    e.target.setAttribute('aria-pressed',layers.has(k));
    redrawLayers();
  };
  $('period').onchange=e=>{period=e.target.value;profileIndex=0;redrawLayers();};
  $('historical').onchange=e=>{profileIndex=Number(e.target.value);redrawLayers();};
  $('pastVwap').onchange=e=>{vwapIndex=Number(e.target.value);redrawLayers();};
  setInterval(feedStatus,200);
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
