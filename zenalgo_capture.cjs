// Optional bounded public market archive. Never read by a trade decision.
// Each stream has its own writer and closed segments. Missing end = incomplete.
'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
function archive(stream,dir='runtime',limit=64*1024*1024,options={}){
  const idle=()=>false;
  if(process.env.MOON_PUBLIC_ARCHIVE!=='1'||!['deals','book'].includes(stream))return idle;
  if(process.env.MOON_PUBLIC_ARCHIVE_V2==='1')return require('./zenalgo_capture_v2.cjs').archiveV2(stream,dir,limit,options);
  const id=crypto.randomUUID();
  let bytes=0,seq=0,part=0,pending=[],queued=0,writing=false,stopped=false;
  function flush(){
    if(writing||!pending.length||stopped)return;
    const name=path.join(dir,'moon-'+stream+'-'+id+'-'+String(part++).padStart(6,'0')+'.jsonl');
    const batch=pending.join('');
    pending=[];queued=0;writing=true;
    fs.writeFile(name+'.tmp',batch,{flag:'wx'},err=>{
      writing=false;
      try{
        if(err)throw err;
        fs.renameSync(name+'.tmp',name);
        if(queued>=262144)flush();
      }catch{stopped=true;console.warn('MOON capture incomplete',stream,seq);}
    });
  }
  const timer=setInterval(flush,5000);timer.unref();
  return function record(kind,at,raw){
    if(stopped||!Number.isSafeInteger(at)||typeof raw!=='string')return false;
    // Preserve the wire text, including integer IDs beyond JS safe precision.
    const line=JSON.stringify([id,stream,seq,kind,at,raw])+'\n';
    const n=Buffer.byteLength(line);
    if(bytes+n>limit||queued+n>1048576){
      flush();stopped=true;clearInterval(timer);console.warn('MOON capture capped',stream,seq);return false;
    }
    queued+=n;bytes+=n;seq++;pending.push(line);
    if(queued>=262144)flush();
    return true;
  };
}
module.exports={archive};
