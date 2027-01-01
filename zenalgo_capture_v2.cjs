'use strict';
// Passive, opt-in local capture. Integrity here means bytes actually accepted by
// this socket reader, never exchange-level completeness or an admission vote.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const fsp=fs.promises;
const PREFIX='moon-v2-', MANIFEST_RESERVE=1024, PART_ALLOWANCE=512;
const sha=x=>crypto.createHash('sha256').update(x).digest('hex');
const safeInt=x=>Number.isSafeInteger(x)&&x>=0;
const validStream=x=>['deals','book'].includes(x);
const validSession=x=>typeof x==='string'&&/^[0-9a-f-]{36}$/.test(x);
const base=(stream,id)=>PREFIX+stream+'-'+id+'-';
const noOp=()=>Object.assign(()=>false,{finish:async()=>false});
const validKind=x=>['open','close','data','gap','control'].includes(x);

// Link publishes atomically without ever replacing already committed evidence.
// fsync before link and directory fsync after publication; .tmp survives a fault
// so readers cannot infer completion. No archive deletion or risk-state writes.
async function durableFile(dir,name,text){
  const dst=path.join(dir,name),tmp=dst+'.tmp';
  const file=await fsp.open(tmp,'wx',0o600);
  try{await file.writeFile(text);await file.sync();}finally{await file.close();}
  await fsp.link(tmp,dst);
  await fsp.unlink(tmp);
  const folder=await fsp.open(dir,'r');
  try{await folder.sync();}finally{await folder.close();}
}

function archiveV2(stream,dir,limit=64*1024*1024,opts={}){
  if(!validStream(stream)||!safeInt(limit)||limit<=MANIFEST_RESERVE)return noOp();
  const segmentBytes=opts.segmentBytes??262144,queueBytes=opts.queueBytes??1048576;
  if(!safeInt(segmentBytes)||!segmentBytes||!safeInt(queueBytes)||!queueBytes||segmentBytes>queueBytes)return noOp();
  // Exactly one stream writer in this local directory. On abnormal termination
  // we intentionally retain the lock; never guess that an unknown writer died.
  // A supervisor/operator must reconcile its abandoned session on that storage.
  const lock=path.join(dir,PREFIX+stream+'.writer-lock');
  try{fs.closeSync(fs.openSync(lock,'wx',0o600));}catch{return noOp();}
  const release=()=>{try{fs.unlinkSync(lock);return true;}catch{return false;}};
  let existing=0;
  try{
    // Bound cumulative bytes across all V2 sessions for this stream in the
    // supplied directory. A new runner must mount or restore it explicitly.
    for(const name of fs.readdirSync(dir).filter(n=>n.startsWith(PREFIX+stream+'-'))){
      const x=fs.lstatSync(path.join(dir,name));
      if(!x.isFile()){release();return noOp();}
      existing+=x.size;
    }
  }catch{release();return noOp();}
  if(existing+MANIFEST_RESERVE+PART_ALLOWANCE>=limit){release();return noOp();}
  const id=crypto.randomUUID(),stem=base(stream,id);
  const budget=limit-existing-MANIFEST_RESERVE;
  let seq=0,part=0,prev=null,used=0,queued=0,committed=0,pending=[],pendingBytes=0;
  let accepting=true,status='OPEN',busy=false,finished=false;
  let resolveFinish;const done=new Promise(r=>{resolveFinish=r;});
  function stop(reason){
    if(accepting){accepting=false;status=reason;clearInterval(timer);}
  }
  // All accepted rows remain queued until their segment is durable; an
  // in-flight write does not prevent draining the remaining accepted rows.
  async function drain(force=false){
    if(busy||finished)return;
    busy=true;
    try{
      while(pending.length&&(force||!accepting||pendingBytes>=segmentBytes)){
        const batch=[];let n=0;
        while(pending.length&&(!batch.length||n+pending[0].n<=segmentBytes)){
          const x=pending.shift();batch.push(x);n+=x.n;pendingBytes-=x.n;
        }
        const body=batch.map(x=>x.line).join('');
        const header={version:2,session:id,stream,part,first:committed,count:batch.length,previous:prev,body_sha256:sha(body)};
        const text=JSON.stringify(header)+'\n'+body,name=stem+String(part).padStart(6,'0')+'.jsonl';
        if(Buffer.byteLength(text)>n+PART_ALLOWANCE*batch.length)throw Error('segment allowance');
        await durableFile(dir,name,text);
        prev=sha(text);part++;committed+=batch.length;queued-=n;
      }
    }catch{
      stop('IO_ERROR');status='IO_ERROR';pending=[];pendingBytes=0;
    }finally{busy=false;}
    if(!accepting&&!pending.length&&!finished){
      finished=true;
      const m=JSON.stringify({version:2,session:id,stream,parts:part,accepted:seq,
        committed,last_sha256:prev,status,at:Date.now()})+'\n';
      try{
        if(Buffer.byteLength(m)>MANIFEST_RESERVE)throw Error('manifest allowance');
        await durableFile(dir,stem+'manifest.json',m);
        resolveFinish(status!=='IO_ERROR'&&release());
      }catch{resolveFinish(false);}
    }else if(pending.length&&(!accepting||pendingBytes>=segmentBytes)){
      void drain();
    }
  }
  const timer=setInterval(()=>void drain(true),5000);timer.unref();
  function record(kind,at,raw){
    if(!accepting||!validKind(kind)||!safeInt(at)||typeof raw!=='string')return false;
    // Preserve exact original JSON text and integer trade IDs.
    const line=JSON.stringify([id,stream,seq,kind,at,raw])+'\n';
    const n=Buffer.byteLength(line);
    if(used+n+PART_ALLOWANCE>budget){stop('DISK_CAP');void drain();return false;}
    if(queued+n>queueBytes){stop('QUEUE_CAP');void drain();return false;}
    pending.push({line,n});pendingBytes+=n;queued+=n;used+=n+PART_ALLOWANCE;seq++;
    if(pendingBytes>=segmentBytes)void drain();
    return true;
  }
  record.session=id;
  record.finish=()=>{stop('CLOSED');void drain();return done;};
  return record;
}

function verifySession(dir,stream,id){
  const bad=status=>({integrity:status,provider_completeness:'UNKNOWN'});
  if(!validStream(stream)||!validSession(id))return bad('INVALID');
  try{
    const stem=base(stream,id),files=fs.readdirSync(dir).filter(n=>n.startsWith(stem)).sort();
    if(files.some(n=>n.endsWith('.tmp')))return bad('INCOMPLETE');
    const manifest=stem+'manifest.json';
    const parts=files.filter(n=>n.endsWith('.jsonl'));
    if(!files.includes(manifest))return bad('INCOMPLETE');
    if(files.length!==parts.length+1)return bad('INVALID');
    let size=0;
    for(const name of files){
      const st=fs.lstatSync(path.join(dir,name));
      if(!st.isFile())return bad('INVALID');
      size+=st.size;
      if(size>64*1024*1024)return bad('INVALID');
    }
    const m=JSON.parse(fs.readFileSync(path.join(dir,manifest),'utf8'));
    if(m.version!==2||m.session!==id||m.stream!==stream||!safeInt(m.parts)||m.parts!==parts.length||
      !safeInt(m.accepted)||!safeInt(m.committed)||m.committed>m.accepted||!safeInt(m.at)||
      !['CLOSED','DISK_CAP','QUEUE_CAP','IO_ERROR'].includes(m.status))return bad('INVALID');
    let prev=null,seq=0,lastAt=null,connected=false,lastClose=null,rows=[],gaps=[],disconnected=[];
    for(let i=0;i<parts.length;i++){
      if(parts[i]!==stem+String(i).padStart(6,'0')+'.jsonl')return bad('INVALID');
      const bytes=fs.readFileSync(path.join(dir,parts[i]));
      const p=bytes.indexOf(10);if(p<0||bytes[bytes.length-1]!==10)return bad('INVALID');
      const h=JSON.parse(bytes.subarray(0,p).toString('utf8')),body=bytes.subarray(p+1);
      if(h.version!==2||h.session!==id||h.stream!==stream||h.part!==i||h.first!==seq||
        h.previous!==prev||h.body_sha256!==sha(body)||!safeInt(h.count)||!h.count)return bad('INVALID');
      const lines=body.toString('utf8').slice(0,-1).split('\n');
      if(lines.length!==h.count)return bad('INVALID');
      for(const line of lines){
        const row=JSON.parse(line);const [s,t,n,k,at,raw]=row;
        if(!Array.isArray(row)||row.length!==6||s!==id||t!==stream||n!==seq++||
          !validKind(k)||!safeInt(at)||typeof raw!=='string')return bad('INVALID');
        // Wall-clock regressions, malformed observations and reconnects are
        // recorded as gaps rather than silently manufacturing continuity.
        if(lastAt!==null&&at<lastAt)gaps.push(at);
        if(k==='open'){
          if(connected)gaps.push(at);
          if(lastClose!==null)disconnected.push([lastClose,at]);
          connected=true;lastClose=null;
        }else if(k==='close'){
          if(!connected)gaps.push(at);
          connected=false;lastClose=at;
        }else if(k==='gap'||!connected)gaps.push(at);
        rows.push(row);lastAt=at;
      }
      prev=sha(bytes);
    }
    if(seq!==m.committed||prev!==m.last_sha256||
      (m.status!=='IO_ERROR'&&m.accepted!==m.committed))return bad('INVALID');
    return {integrity:'VERIFIED',status:m.status,provider_completeness:'UNKNOWN',parts:parts.length,rows,
      accepted:m.accepted,committed:m.committed,explicit_gaps:gaps,disconnected_intervals:disconnected,
      open_suffix:connected||lastClose!==null};
  }catch{return bad('INVALID');}
}
// Independent single-session, causal closed-M1 replay. Do NOT consume this
// reader in a trading decision: exact venue-reported bar volume corroborates
// our unique capture, but cannot independently prove the venue sent every tick.
function replayMinute(dir,id,symbol,bar,cutoff){
  const result=(quality,extra={})=>({status:'RESEARCH_ONLY',quality,provider_completeness:'UNKNOWN',...extra});
  if(typeof symbol!=='string'||!bar||!safeInt(bar.start)||bar.start%60000||
     !safeInt(bar.known_ms)||!safeInt(cutoff)||bar.known_ms<bar.start+60000||
     bar.known_ms>cutoff||!(Number.isFinite(bar.volume)&&bar.volume>0))return result('INVALID_BAR');
  const s=verifySession(dir,'deals',id);
  if(s.integrity!=='VERIFIED'||s.status==='IO_ERROR'||s.accepted!==s.committed)return result('ARCHIVE_UNVERIFIED');
  const from=bar.start,to=from+60000,ids=new Map();
  let buy=0,sell=0,trades=0,duplicates=0,rejected=0,conflicts=0;
  let connected=false,continuous=false,issue=false,last=null;
  for(const row of s.rows){
    const [, , ,kind,received,raw]=row;
    // The stored sequence is the authoritative order. Once a future receipt
    // appears, every subsequent sequence is beyond this prefix even if its
    // wall clock later rolls backward. A rollback within the prefix invalidates
    // the causal economic reading, rather than merely lowering confidence.
    if(received>cutoff)break;
    if(last!==null&&received<last)return result('CLOCK_REGRESSION');
    last=received;
    if(kind==='open'){if(connected)issue=true;connected=true;if(received<=from)continuous=true;continue;}
    if(kind==='close'){connected=false;if(received<=to)continuous=false;if(received>=from&&received<=cutoff)issue=true;continue;}
    if(kind==='gap'){if(received>=from&&received<=cutoff)issue=true;continue;}
    if(kind!=='data')continue;
    if(!connected)issue=true;
    let m;
    try{m=JSON.parse(raw,(key,x,ctx)=>key==='i'&&typeof x==='number'&&!Number.isSafeInteger(x)&&ctx?.source?ctx.source:x);}
    catch{if(received>=from)issue=true;continue;}
    if(m?.channel!=='push.deal')continue;
    for(const tick of Array.isArray(m.data)?m.data:[m.data]){
      if((m.symbol||tick?.symbol)!==symbol)continue;
      if(!tick||!safeInt(tick.t)||tick.t>received||!Number.isFinite(tick.p)||tick.p<=0||
         !Number.isFinite(tick.v)||tick.v<=0||![1,2].includes(tick.T)||
         (tick.symbol&&tick.symbol!==symbol)||
         !(typeof tick.i==='string'&&tick.i.trim()||Number.isSafeInteger(tick.i)&&tick.i>0)){
        rejected++;continue;
      }
      const key=String(tick.i).trim(),t=tick.t,inside=t>=from&&t<to;
      const old=ids.get(key);
      if(old){
        if(old.t!==t||old.p!==tick.p||old.v!==tick.v||old.T!==tick.T){
          if(inside||old.inside)conflicts++;
        }else if(inside)duplicates++;
        continue;
      }
      ids.set(key,{t,p:tick.p,v:tick.v,T:tick.T,inside});
      if(inside){trades++;if(tick.T===1)buy+=tick.v;else sell+=tick.v;}
    }
  }
  const total=buy+sell,volume_match=Number.isFinite(total)&&Math.abs(total-bar.volume)<=1e-10*Math.max(bar.volume,total);
  const evidence={trades,buy,sell,duplicates,rejected,conflicts,volume_match,bar_volume:bar.volume,
    socket_continuity:continuous&&!issue&&last!==null&&last>=to?'OBSERVED_OPEN_INTERVAL':'UNKNOWN'};
  if(conflicts)return result('CONFLICT_ID',evidence);
  if(rejected)return result('MALFORMED_DEALS',evidence);
  if(!volume_match||!trades)return result('VOLUME_MISMATCH',evidence);
  return result(trades<10?'EXACT_VOLUME_LOW_COUNT':'EXACT_VOLUME_COUNT_OK',{...evidence,delta:buy-sell});
}
module.exports={archiveV2,verifySession,replayMinute};
