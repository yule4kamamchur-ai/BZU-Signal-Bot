// Research only. Native Node.js (no dependencies). Read-only; no MEXC/API, no orders.
// Usage: node entry_audit.cjs /path/to/already-fetched/BZU-Signal-Bot > result.json
// The clone must include the historical objects of zenalgo-state.
"use strict";
const {execFileSync}=require("node:child_process"); const assert=require("node:assert/strict");
const STATE="ccfa6b5e1232da34da638ac7c71ef458d828b1c8", FILE="zenalgo_state.json";
const ENTRY_COMMITS=[
  "8ead2198b2efa557330906850661cb06589cbdf8",
  "5e841baf34ed3c6e6ec426fbe87363182ad44894",
  "5ba98223c58c5c77fb446e703fc8f27dfb1a570a",
  "3ed37ec6e61bf3a48457bb7e5df88b7471956f46",
  "e879c4bd23e2f05aa0198cd10c06e8d49b824a86",
  "917336ea3a8335b2715b02297a25b30d83b381ae",
  "c99311ae73c41d304258914f376e774fe6763d9f",
  "9b73c45d785c933c142f6413774af1cf5d51cd7b",
  "2ea3d81b476a3a3b60c03e4e9693a54aa457f648",
  "641f90fe0a33483709a88c66bbce01ba7d6c6dd3",
  "ac2d662c9141ab35db416f75301ff3a215729502",
  "f817fd4deba5049621413bc5e7e73dd77357fd01",
  "e07cc043bc9c62decc9ff3cc510f96aa4c266670",
  "757d9a53efa4a613852db65f0924c1491732d0dd",
  "f45048f0587c744a7765701a7cc2ccb7012b56cc",
  "9b05cae67f404eeed04fad462b51a5a321001149",
  "0ded168d15d5c66f07a1d6afc07d584d0675ae89",
  "9540931a06df740b83eceee1a4164446f64e6772",
  "44f76ff512b8a873c919b224ccbf0c05ade46bc7",
  "4f5a4ebc9f3abc5a285bf2ff7e8528e255b0f69a",
  "201b03fe1db41826ee9da6d9b83739ed8b09c3c2",
  "ae60672414ebb29470386cd47ec6100d5a22f9ca",
  "7dc3b298c769d65e6e092fa0517da37790106ae2",
  "7e9f3341b9757adb3d087db88b21a3336c96c6df",
  "d6409b587b2dfbc46820728f03ead0d23790392c",
  "98a6c7c37cd14d9f6f7d583db2e71e40ff86c423",
  "080ff989fa743ed7460df46fb802de59893d888c",
  "e6c4ceeebb59a976fcd52974f730b78556c98a01",
  "f4492ac047f65e4c57292c65598d91ba72b84aa5",
  "54e9febfd613b2a18e0e760ae12a594d84ac76e0",
  "1d5281aba4dcf60a6b7a942f2244a4bbd518045d",
  "188c58f58cac2e73c77aba1464facb83fd56c469"
];
function read(sha){ return JSON.parse(execFileSync("git",["-C",process.argv[2]||".","show",sha+":"+FILE],{encoding:"utf8",maxBuffer:16*1024*1024}));}
function analyze(z,snaps){
 const round=x=>Number.isFinite(x)?+x.toFixed(6):null, finite=Number.isFinite,lg=z.closed,tk=["Five Elements","Avenger Flow","Sniper Entry","Breakout Expansion","Market Regime","Starter","Trend Rider","Momentum Scalp","Swing Map","Orderflow"], min=(v,cmp)=>v.sort(cmp)[0]||null;
 function metrics(v){const a=[...v].sort((p,q)=>p.closed-q.closed), n=a.length;let net=0,peak=0,dd=0,win=0,pos=0,neg=0;for(const p of a){net+=p.net;peak=Math.max(peak,net);dd=Math.max(dd,peak-net);win+=p.net>0;pos+=Math.max(0,p.net);neg+=Math.max(0,-p.net)}return {n,w:win,wr:round(100*win/n),pf:round(neg?pos/neg:null),ev:round(net/n),net:round(net),mdd:round(dd)}}
 function sides(z){return {all:metrics(z),L:metrics(z.filter(x=>x.side===1)),S:metrics(z.filter(x=>x.side===-1))}}
 const group=(xs,k)=>Object.fromEntries([...new Set(xs.map(k))].map(a=>[a,metrics(xs.filter(p=>k(p)===a))]));
 function chartDir(b,w,t){const end=Math.floor(t/w)*w;const f=b.filter(x=>x[0]>=end-w&&x[0]+3600<=end);if(f.length!==w/3600 || f.some((x,i)=>x[0]!==end-w+i*3600))return null;return Math.sign(f.at(-1)[4]-f[0][1])}
 function obstacle(d,px,side,t){const b=d.chart.filter(q=>q[0]+3600<=t),cand=[];for(let i=3;i<b.length-3;i++){let x=b[i],ix=side>0?2:3,v=x[ix],l=b.slice(i-3,i).concat(b.slice(i+1,i+4));if(l.some(a=>(v-a[ix])*side<=0)||b.slice(i+4).some(a=>(v-a[ix])*side<=0))continue; if((v-px)*side>0)cand.push({src:"H1 untouched pivot",v})}for(const x of d.suite.blocks||[]){if(x.side!==-side||!x.fresh||x.end>t)continue;let near=side>0?Math.max(px,x.lo):Math.min(px,x.hi);if((side>0?x.hi>=px:x.lo<=px))cand.push({src:"M5 opposing OB",v:near})}return min(cand,(a,b)=>Math.abs(a.v-px)-Math.abs(b.v-px))}
 const out=[];for(let i=0;i<lg.length;i++){const p=lg[i],snap=snaps[i], d=snap.row, g=p.signal,t0=p.opened,t=g.data_quality?.decision_timestamp??t0,q=g.execution_review,side=p.side, origZ=g.zone, M=d.suite.mtf??{},tape=d.suite.tape??{},ef=g.entry_flow??{},oi=g.oi;
 const S=r=>typeof r==="boolean"?r:null, str=x=>x===true?"PASS":x===false?"FAIL":"UNKNOWN", both=(a,b)=>a===false||b===false?false:a===true&&b===true?true:null;
 const htf=(k,w)=>{let m=M[k],chart=chartDir(d.chart,w,t);if(m?.valid&&m.asof<=t&&finite(m.ohlc)){if(chart!==null&&m.ohlc!==chart)throw Error("mtf mismatch "+i+":"+k);return [m.ohlc,"saved"]}return [chart,chart===null?"missing":"causal H1 OHLC rollup"]}, [h1,h1_src]=htf("H1",3600),[h4,h4_src]=htf("H4",14400);
 const flowok=tape.source==="DEALS"&&tape.valid===true&&!tape.disputed&&tape.at===g.trigger_bar+60&&tape.at<=t&&finite(tape.delta);
 const delta=flowok?tape.delta:null,sp=oi?.price_pct,so=oi?.oi_pct,quad=oi?.valid&&finite(sp)&&finite(so)?!sp||!so?"NEUTRAL":sp<0?(so<0?"LONG_CLOSE":"SHORT_ENTER"):(so<0?"SHORT_CLOSE":"LONG_ENTER"):"UNKNOWN";
 const vec=g.engine.flow.vector,bounds=g.trend.bands,exh=finite(g.price)&&bounds?.length===2&&vec?vec===(side>0?"CLIMAX_UP":"CLIMAX_DOWN") && (side>0?g.price>=bounds[1]:g.price<=bounds[0]):null;
 const openTag=quad==="UNKNOWN"?null:quad===(side<0?"SHORT_ENTER":"LONG_ENTER"),realAligned=delta===null?null:side*delta>0;
 const ab={A:"PASS",B:str(side>0?true:quad==="UNKNOWN"?null:quad!=="LONG_CLOSE"),C:str(side>0?true:both(h1===null?null:h1===-1,h4===null?null:h4===-1)),D:str(side>0?true:both(openTag,realAligned)),E:str(both(openTag,realAligned)),F:str(exh===null?null:!exh)};
 const rawReview=q?.at??g.data_quality?.execution_timestamp??p.opened,bb=side>0?q?.ask:q?.bid, ex=p.entry;const zz=side>0?origZ.lo:origZ.hi, leg=g.geometry?.points?.[1],o=obstacle(d,g.price,side,t),sx=g.engine.sides[String(side)];
 const cands=d.suite.candidates??[], picked=cands.filter(x=>x.side===side&&x.system===g.system&&x.family===g.family), co=cands.filter(x=>!x.reject&&x.side===side&&x.system!==g.system).map(x=>x.system), opp=cands.filter(x=>!x.reject&&x.side===-side).map(x=>x.system);
 let diff=p.net-((p.exit-p.entry)*side*p.qty-p.entry_fee-p.exit_fee-p.funding);if(Math.abs(diff)>1e-8)throw Error("Net "+i);
 out.push({i:i+1,sha:snap.sha,rev:snap.revision,cyc:snap.cyc,symbol:p.symbol,side,system:g.system,family:g.family,opened:p.opened,closed:p.closed,entry:ex,initial_sl:p.initial_sl,tp:p.tp,target:g.target_source,nrr:p.net_rr,net:p.net,reason:p.reason,OI:quad,op:sp,oo:so,legacyOI:oi?.tag,delta,delta_src:flowok?"matched native DEALS":tape.source??"NO_TAPE",compactDelta:ef.source==="DEALS"&&ef.at===g.trigger_bar+60&&ef.at<=t&&finite(ef.delta)?ef.delta:null,h1,h4,h1_src,h4_src,trend:g.trend.regime,market:g.market_state??null,structure:sx.votes.structure,channel:g.channel?.breakout??null,channelDir:g.channel?.side??null,btc:g.macro.btc,core:g.core?.basis??null,score:sx.score,gap:sx.score-g.engine.sides[String(-side)].score,seq:g.entry_confirmation?.ready??null,seqReasons:g.entry_confirmation?.reasons??null,zone:origZ.name,zoneLo:origZ.lo,zoneHi:origZ.hi,price:g.price,chosenChoices:sx.choices?.map(x=>x[0]),co:[...new Set(co)],opp:[...new Set(opp)],chosenPreview:!picked.length?"ABSENT":picked.map(x=>x.reject??"PLAN").join("+"),scanZone:(g.price-zz)*side>=0, execQuote:bb??null,quoteZone:finite(bb)?(bb-zz)*side>=0:null,zoneDistBps:round(10000*Math.max(0,origZ.lo-ex,ex-origZ.hi)/ex),fillZone:(ex-zz)*side>=0,lag:round(rawReview-g.trigger_bar-60),lagSource:q?"BBO_STAMP":g.data_quality?.execution_timestamp?"EX_STAMP":"OPENED_ROUNDED",ageLastImpulseMin:leg?round((t-leg[0])/60):null,legType:leg?["Breakout Expansion"].includes(g.system)||origZ.name==="M5"?"M5":"M15":null, runnerRoomPct:round((p.tp-p.entry)*side/p.entry*100),obSrc:o?.src??null,ob:o?.v??null,obDistPct:o?round((o.v-g.price)*side/g.price*100):null,obBeforeTp:o?(o.v-p.tp)*side<0:null,exh,vec,ab});
 }
 const ab={};for(const arm of ["A","B","C","D","E","F"])ab[arm]=Object.fromEntries(["PASS","FAIL","UNKNOWN"].map(x=>[x,sides(out.filter(p=>p.ab[arm]===x))]));
 return {trades:out,ab,sys:Object.fromEntries(tk.map(s=>[s,sides(out.filter(p=>p.system===s))])),quart:group(out,p=>`${p.side}/${p.OI}`),agg:{side:group(out,p=>p.side),delta:group(out,p=>`${p.side}/${p.delta===null?"NA":Math.sign(p.delta)}`), retest:group(out,p=>String(p.seq)), zones:group(out,p=>String(p.fillZone)),live:sides(out)}};
}
const ledger=read(STATE);assert.equal(ledger.closed.length, ENTRY_COMMITS.length);
const snaps={};for(const [i,sha] of ENTRY_COMMITS.entries()){const st=read(sha),p=ledger.closed[i],e=st.positions[p.symbol], d=st.rows[p.symbol];assert.equal(st.updated,p.entry_cycle??p.opened);assert.equal(e.opened,p.opened);assert.equal(p.signal.trigger_bar,d.trigger_bar);assert.deepStrictEqual(e.signal,p.signal);for(const k of ["entry","initial_sl","tp","qty"])assert.equal(e[k],p[k]);snaps[i]={sha,cyc:st.updated,revision:st.revision_sha??null,row:d};}
const result=analyze(ledger,snaps);for(const [name,x] of Object.entries(result.sys)){const sys=ledger.system_stats.systems[name];assert.equal(x.all.n,sys.trades);assert(Math.abs(sys.net-x.all.net)<0.000001);assert(Math.abs(sys.realized_mdd-x.all.mdd)<0.000001);}
assert.equal(result.trades.filter(p=>p.delta!==null).length,14);
assert.equal(result.trades.filter(p=>p.obBeforeTp===true).length,15);
assert.equal(result.ab.D.PASS.S.n,1);assert.equal(result.ab.B.FAIL.all.n,7);
assert.equal(result.trades.reduce((s,p)=>s+p.net,0).toFixed(4),"-24.3690");
console.log(JSON.stringify(result,null,2));