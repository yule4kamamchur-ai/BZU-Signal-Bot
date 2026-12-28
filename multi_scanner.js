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
    ['OI / Δ OI',o.tag+' · '+fmt(o.oi_pct,3)+'%'],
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
    esc(p.reason||p.stop_reason)+' · '+amt(p.net??p.unrealized)+' USDT</summary>'+
    fields([['Вхід / SL / TP',[p.entry,p.sl,p.tp].map(x=>fmt(x)).join(' / ')],
            ['Обсяг / плече',fmt(p.qty)+' ×'+p.leverage],['Ризик / витрати',amt(p.risk)+' · '+fmt(p.cost_r,3)+'R'],
            ['Комісії',fmt(p.entry_fee+(p.exit_fee||0))],['Спред / сліпейдж',fmt(p.spread_cost)+' / '+fmt(p.slippage_cost)],
            ['Фандинг',fmt(p.funding)],['Вихід',p.closed?date(p.closed)+' · '+fmt(p.exit):'—']])+
    '<h3>Умови входу</h3>'+fields(indicators(p.signal))+'</details>';
}

function chart(bars,p) {
  const levels = p ? [[p.entry,'Вхід','#f97316'],[p.sl,'SL','#f43f5e'],[p.tp,'TP','#10b981']] : [];
  const max=Math.max(...bars.map(b=>b[2]),...levels.map(l=>l[0]));
  const min=Math.min(...bars.map(b=>b[3]),...levels.map(l=>l[0]));
  const y=x=>14+200*(max-x)/(max-min||1);
  const w=1060/bars.length;
  let svg='<svg viewBox="0 0 1180 245" role="img" aria-label="Свічки H1">';
  for(let i=0;i<=4;i++) {
    const x=min+(max-min)*i/4;
    svg+='<path d="M0 '+y(x)+'h1060" stroke="#30344a"/><text x="1075" y="'+(y(x)+4)+'" fill="#a3aabd">'+fmt(x)+'</text>';
  }
  bars.forEach(([ts,o,h,l,c],i)=>{
    const color=c>=o?'#10b981':'#f43f5e', x=(i+.5)*w;
    svg+='<path stroke="'+color+'" d="M'+x+' '+y(h)+'V'+y(l)+'"/>'+
      '<rect x="'+(x-w*.32)+'" y="'+y(Math.max(o,c))+'" width="'+w*.64+'" height="'+Math.max(1,Math.abs(y(o)-y(c)))+'" fill="'+color+'">'+
      '<title>'+date(ts)+' · O '+o+' H '+h+' L '+l+' C '+c+'</title></rect>';
    if(i%16===0) svg+='<text x="'+x+'" y="239" fill="#a3aabd">'+new Date(ts*1000).toISOString().slice(5,16).replace('T',' ')+'</text>';
  });
  for(const [x,label,color] of levels) svg+='<path d="M0 '+y(x)+'h1060" stroke="'+color+'" stroke-dasharray="5 4"/><text x="6" y="'+(y(x)-3)+'" fill="'+color+'">'+label+' '+fmt(x)+'</text>';
  return svg+'</svg>';
}

function render(s) {
  if(s.schema!=='zenalgo-paper-1'||!Object.keys(s.rows).length) throw Error('Невідомий формат');
  state=s;
  const {rows,stats:a,positions,health}=s;
  if(!rows[selected]) selected=Object.keys(positions)[0]||Object.keys(rows)[0];
  const d=rows[selected], p=positions[selected];
  $('stamp').textContent=s.mode+' · '+date(s.updated)+' Київ';
  $('macro').textContent=d.macro.tag;
  $('health').textContent='HTTP '+health.requests+' · 429 ×'+health.http429;
  $('stats').innerHTML=[['Старт',amt(s.start)],['Баланс',amt(a.balance)],['Equity',amt(a.equity)],
    ['PnL',amt(a.pnl)],['WR',a.wr==null?'—':amt(a.wr)+'%'],['PF',a.pf==='∞'?'∞':amt(a.pf)],['MDD',amt(a.mdd)]]
    .map(([k,v])=>'<div><small>'+k+'</small><b class="'+(k==='PnL'?tone(a.pnl):'')+'">'+v+'</b></div>').join('');
  $('rows').innerHTML=Object.entries(rows).map(([k,x])=>'<tr data-coin="'+esc(k)+'" class="'+(selected===k?'selected':'')+
    '"><td><button aria-pressed="'+(selected===k)+'">'+esc(coin(k))+'</button></td><td>'+fmt(x.price)+'</td><td>'+
    esc(x.trend.regime)+'<small>'+esc(x.trend.squeeze)+'</small></td><td>'+esc(x.oi.tag)+'<small class="'+tone(x.flow.cumulative)+'">'+
    fmt(x.flow.cumulative,1)+'</small></td><td class="'+(x.status==='IN_TRADE'?'up':'warn')+'">'+esc(x.status)+'</td></tr>').join('');
  $('detail').innerHTML='<div class="bar"><h2>'+esc(coin(selected))+' · '+fmt(d.price)+'</h2><span class="badge">'+esc(d.status)+'</span></div>'+
    (p?'<p>Вхід '+fmt(p.entry)+' · SL '+fmt(p.sl)+' · TP '+fmt(p.tp)+'</p>':'')+fields(indicators(d));
  $('chartTitle').textContent=coin(selected)+' / USDT · H1';
  $('chart').innerHTML=chart(d.chart,p);
  $('slots').textContent=Object.keys(positions).length+' / '+s.slots;
  $('open').innerHTML=Object.values(positions).map(trade).join('')||'<small>Відкритих позицій немає</small>';
  $('closed').innerHTML=s.closed.slice().reverse().map(trade).join('')||'<small>Немає закритих угод</small>';
  const stale=Date.now()/1000-s.updated>2*(s.interval||300);
  $('notice').hidden=!stale&&s.mode==='PAPER';
  $('notice').textContent=s.mode==='FIXTURE'?'Тестові дані':stale?'Дані застаріли. Перевірте час останнього циклу.':'';
}

async function refresh(){
  if(busy) return;
  busy=true;
  try {
    const r=await fetch('./zenalgo_state.json',{cache:'no-store'});
    if(!r.ok) throw Error('HTTP '+r.status);
    const data=await r.json();
    if(!state||data.updated>=state.updated) render(data);
  } catch(e) {
    $('notice').hidden=false;
    $('notice').textContent='Не вдалося оновити дані · '+e.message;
  } finally { busy=false; }
}
$('refresh').onclick=refresh;
$('rows').onclick=e=>{
  const row=e.target.closest('tr[data-coin]');
  if(row){selected=row.dataset.coin;render(state);}
};
refresh();
setInterval(refresh,60000);
