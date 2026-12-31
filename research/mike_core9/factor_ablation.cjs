/* Offline, stdlib Node.js. No network, no trading writes.
 * Usage: node moon-core9-factor-ablation.cjs ./moon-core9-factor-ablation-manifest.json /immutable_snapshots
 * Each immutable_snapshot filename <state commit sha>.json; verify Git blob sha on raw bytes.
 * Historical code signatures and blob IDs are in the manifest for independent verification.
 */
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto"),assert=require("node:assert/strict");
function extract(d,sha,blob) {
 const join = (e) => [e.symbol,e.system,e.family,e.side,e.trigger].join("/");
 const rows=[];
 for (const [symbol,r] of Object.entries(d.rows||{})){
   let sides={};
   for(const [side,q] of Object.entries(r.engine?.sides||{})){
     sides[side]={score:q.score,veto:q.veto,regime:q.regime?.allowed,choices:q.choices,supports:q.supports};
   }
   rows.push({symbol,trigger:r.trigger_bar,price:r.price,side:r.side,system:r.system,family:r.family,zone:r.zone,
     decision:r.data_quality?.decision_timestamp,status:r.status,reason:r.reason,ready:r.engine?.ready,
     core:r.core?.passed,sides,candidates:r.suite?.candidates?.map(c=>({system:c.system,family:c.family,side:c.side,
     zone:c.zone,trigger:c.trigger_bar,abc:c.abc,grid_match:c.grid_match,support:c.support,net_rr:c.net_rr,cost_r:c.cost_r,
     reject:c.reject,risk:c.risk_usdt,reward:c.reward_usdt,sl:c.sl,tp:c.tp,entry:c.entry})),geoRej:r.suite?.geometry_rejections?.map(c=>({system:c.system,family:c.family,side:c.side,reason:c.reason,zone:c.zone})),plan_checks:r.plan_checks?.map(x=>({system:x.system,family:x.family,side:x.side,zone:x.zone,reason:x.reason})),
     execution_review:!!r.execution_review,alternatives:r.alternatives?.map(c=>({system:c.system,family:c.family,side:c.side,zone:c.zone,support:c.support})),data_quality:r.data_quality?.quality});
 }
 return {sha,blob,rev:d.revision_sha,updated:d.updated,rows,
  executions:(d.execution_audit?.recent||[]).map(e=>({id:join(e),stage:e.stage,reason:e.reason,at:e.at})),
  research:(d.research?.recent||[]).map(e=>({id:e.id??join(e),support:e.support,at:e.at,reason:e.reason,status:e.status,entry:e.entry,sl:e.sl,tp:e.tp})),
  opening:(Object.values(d.research?.open||{})).filter(p=>p.signal?.id).map(p=>({id:p.signal.id,opened:p.opened}))
 }
}
function factorAnalysis(all,eng,risk,code) {
 const main="e36cbf707e3f763129a24cb88cfa55d947a65ed0";
 const byRoute={"Market Regime":["Coin X","Dominator"],"Momentum Scalp":["Q","Mars","Advanced RSI"]};
 const near=(a,b)=>typeof a==="number"&&typeof b==="number"&&Math.abs(a-b)<1e-12;
 const mean=x=>x.length?x.reduce((s,v)=>s+v,0)/x.length:0;
 const ab=(name,s)=>{
   if(!s?.evidence||!Number.isFinite(s.score))return;
   const vals=Object.values(s.evidence); if(vals.some(x=>![-1,0,1].includes(x)))return;
   const old=mean(vals),f=byRoute[name]||[],fam=f.filter(k=>Object.hasOwn(s.evidence,k)).map(k=>s.evidence[k]);
   const dedup=fam.length>1?mean([...Object.entries(s.evidence).filter(([k])=>!f.includes(k)).map(([k,v])=>v),mean(fam)]):old;
   return {old,new:dedup,ok:near(old,s.score),fam,delta:dedup-old};
 };
 const inc=(o,k,n=1)=>o[k]=(o[k]||0)+n;
 const key=c=>[c.system,c.family,c.side,c.zone?.name,c.zone?.lo,c.zone?.hi].join("/");
 const evId=(r,c)=>[r.symbol,c.system,c.family,c.side,r.trigger].join("/");
 const qc=(c,r)=>c.trigger===r.trigger&&Number.isFinite(r.price)&&Number.isFinite(c.abc?.[2])&&typeof c.grid_match==="boolean"&&Number.isFinite(c.support)&&c.zone;
 const normRoutes=(snap,r,side)=>{
   const sideQ=r.sides[side];
   return Object.fromEntries(Object.entries(sideQ?.supports||{}).map(([n,s])=>[n,ab(n,s)]).filter(([n,v])=>v));
 };
 // For exact tuple use direct numeric arithmetic like Python, not toleranced scores.
 const exactRank=(cs,r,scores,newScore=false)=>cs.map((c,i)=>({c,i})).sort((a,b)=>{
  const x=a.c,y=b.c;return scores[y.system][newScore?"new":"old"]-scores[x.system][newScore?"new":"old"]||Number(y.grid_match)-Number(x.grid_match)||Math.abs(r.price-x.abc[2])-Math.abs(r.price-y.abc[2])||a.i-b.i;
 }).map(x=>x.c);
 const foundExec=new Map(),allExec=new Map(),allEngResearch=new Map(),foundRisk=new Map(),riskIds=new Map();
 for(const e of risk.events)riskIds.set(e[0],e);
 for(const sha of eng){const d=all.find(s=>s.sha===sha);for(const e of d.executions)allExec.set(e.id,e);for(const e of d.research)allEngResearch.set(e.id,e);}
 const outcomes={};
 for(const scope of ["eng76","risk163","union229","frozen_main"]){
   const shas=scope==="eng76"?eng:scope==="risk163"?Object.values(risk.shaByTime):scope==="union229"?all.map(x=>x.sha):all.filter(x=>x.rev===main).map(x=>x.sha);
   const z={n:shas.length,counts:{},family:{},routeRank:{},projectedRank:{},newFirst:[],rankCases:[],changedCandidates:[],codeRevs:{},natives:{},riskEvents:{},scoreIssues:[],duplicateIds:[]};
   const classify=(out,key,s)=>{inc(out,key);if(s?.delta&&Math.abs(s.delta)>1e-12)inc(out,key+"_changed");};
   const noteRanking=(out,cs,r,scores,d,kind)=>{
     inc(out,"groups");inc(out,"candidates",cs.length);const old=exactRank(cs,r,scores),nw=exactRank(cs,r,scores,true);if(cs.length<2)return {old,nw};
     inc(out,"competition");
     const changes=old.filter((x,i)=>key(x)!==key(nw[i])).length;
     if(changes){
       inc(out,"groups_changed");inc(out,"candidate_rank_changed",changes);
       z.rankCases.push({sha:d.sha,rev:d.rev,symbol:r.symbol,trigger:r.trigger,kind,old:old.map(c=>[c.system,c.family,scores[c.system].old,c.grid_match,Math.abs(r.price-c.abc[2])]),next:nw.map(c=>[c.system,c.family,scores[c.system].new,c.grid_match,Math.abs(r.price-c.abc[2])])});
     }
     if(key(old[0])!==key(nw[0])){
       inc(out,"top_changed");z.newFirst.push({sha:d.sha,rev:d.rev,updated:d.updated,symbol:r.symbol,trigger:r.trigger,kind,ready:r.ready,status:r.status,reason:r.reason,old:old.map(c=>[c.system,c.family,scores[c.system].old,c.reject]),next:nw.map(c=>[c.system,c.family,scores[c.system].new,c.reject]),selected:r.system,execution:r.execution_review});
     }
     return {old,nw};
   };
   const matchedNatives=new Set(),matchedRisk=new Set();
   for (const sha of shas){
     const d=all.find(s=>s.sha===sha);if(!d)continue;
     inc(z.codeRevs,d.rev??"UNKNOWN"); const codeOK=!!code[d.rev];
     if(!codeOK)inc(z.counts,"snapshot_code_unknown");
     for(const r of d.rows){
       inc(z.counts,"rows");
       if(!codeOK)continue;
       if(!Number.isFinite(r.trigger)||!Number.isFinite(r.price)||!["1","-1"].every(k=>Number.isFinite(r.sides[k]?.score))) {inc(z.counts,"row_incomplete");continue;}
       const win=r.sides["1"].score>=r.sides["-1"].score?1:-1;
       const knownSides={};
       for(const side of ["1","-1"]){
         inc(z.counts,"side_rows");const scores=normRoutes(d,r,side);knownSides[side]=scores;
         for(const name of Object.keys(byRoute)){
           const b=scores[name];const x=z.family[name]??={};if(!b){inc(x,"missing");continue;}
           inc(x,"rows");if(!b.ok){inc(x,"recompute_mismatch");z.scoreIssues.push({sha:d.sha,symbol:r.symbol,side,name,type:"route_score",b});continue;}
           inc(x,"available_family_"+b.fam.length);
           if(b.fam.length>1 && b.fam.every(v=>v===b.fam[0]))inc(x,"identical_family");
           if(b.fam.length>1 && b.fam.some(v=>v!==b.fam[0]))inc(x,"different_family");
           if(Math.abs(b.delta)>1e-12){inc(x,"changed");inc(x,b.delta>0?"increase":"decrease");x.max_abs=Math.max(x.max_abs||0,Math.abs(b.delta));x.avg_abs=(x.avg_abs||0)+Math.abs(b.delta);}
         }
       }
       const cs=r.candidates||[];inc(z.counts,"raw_geometry_candidates",cs.length);
       if(new Set(cs.map(key)).size!==cs.length){inc(z.counts,"geometry_key_ambiguous");z.duplicateIds.push({sha:d.sha,symbol:r.symbol,trigger:r.trigger});continue;}
       let valid=true;
       for(const c of cs){const s=knownSides[String(c.side)]?.[c.system];if(!qc(c,r)||!s?.ok||!near(s.old,c.support)){valid=false;inc(z.counts,"candidate_receipt_mismatch");z.scoreIssues.push({sha:d.sha,symbol:r.symbol,trigger:r.trigger,system:c.system,family:c.family,side:c.side,type:"candidate_score",old:s?.old,saved:c.support});}}
       if(!valid){inc(z.counts,"rank_row_invalid");continue;}
       for(const c of cs){const s=knownSides[String(c.side)][c.system]; if(Math.abs(s.delta)>1e-12){inc(z.counts,"geometry_score_changed");z.changedCandidates.push({sha:d.sha,updated:d.updated,symbol:r.symbol,trigger:r.trigger,side:c.side,route:c.system,old:s.old,new:s.new,ready:r.ready,status:r.status,reason:r.reason,candidateReject:c.reject});}}
       const eligible=Boolean(r.ready); if(eligible)inc(z.counts,"ready_rows");
       let result={};
       if(eligible&&cs.some(c=>c.side===win)){
         const pool=cs.filter(c=>c.side===win);
         result.native=noteRanking(z.routeRank,pool,r,knownSides[String(win)],d,"native_ready_geometry");
         const econ=pool.filter(c=>!c.reject&&Number.isFinite(c.risk)&&c.risk>0&&Number.isFinite(c.reward)&&c.reward>0);
         if(econ.length) result.projected=noteRanking(z.projectedRank,econ,r,knownSides[String(win)],d,"C_START_projected");
       }
       // Exact same current trigger and per-route evidence for terminal archive, include rejected geometries separately.
       for(const e of [...d.executions]){
         if(!allExec.has(e.id)||e.at!==d.updated)continue;
         const parts=e.id.split("/");if(parts[0]!==r.symbol||+parts[4]!==r.trigger)continue;
         const [symbol,route,family,sd]=parts;
         const s=knownSides[sd]?.[route];
         if(!s?.ok||matchedNatives.has(e.id))continue;
         const cand=cs.filter(c=>evId(r,c)===e.id);if(cand.length>1){inc(z.natives,"ambiguous");continue;}
         matchedNatives.add(e.id);classify(z.natives,"support_exact",s);if(cand.length===1)classify(z.natives,"candidate_exact",s);
         const cx=result.native;
         if(cand.length===1&&cx&&cx.old.includes(cand[0])){
           inc(z.natives,"ready_geometry_exact"); if(cx.old.length>1){inc(z.natives,"ready_competition_exact");if(cx.old.indexOf(cand[0])!==cx.nw.indexOf(cand[0]))inc(z.natives,"rank_changed");if(key(cx.old[0])!==key(cx.nw[0]))inc(z.natives,"top_changed_group_event");}
         }
         if(scope==="union229")foundExec.set(e.id,{sha:d.sha,reason:e.reason,delta:s.delta,geometry:cand.length,rankChanged:cand.length===1&&cx?.old.includes(cand[0])?cx.old.indexOf(cand[0])!==cx.nw.indexOf(cand[0]):null});
       }
       // Exact model opening witness: opening ID/proof + associated research.receipt + current trigger.
       for (const p of d.opening) {
         const e=riskIds.get(p.id);if(!e||matchedRisk.has(p.id)||p.opened!==e[1])continue;
         const parts=p.id.split("/");if(parts[0]!==r.symbol||+parts[4]!==r.trigger)continue;
         if(risk.shaByTime[String(e[1])]!==d.sha)continue;
         const re=d.research.find(x=>x.id===p.id);
         const cand=cs.filter(c=>evId(r,c)===p.id);
         const s=knownSides[parts[3]]?.[parts[1]];
         if(!re||re.at!==d.updated||!s?.ok||!near(re.support,s.old)||cand.length!==1)continue;
         matchedRisk.add(p.id);classify(z.riskEvents,"exact_opening",s);
         const cx=result.native;
         if(cx&&cx.old.includes(cand[0])){inc(z.riskEvents,"ready_geometry_exact");if(cx.old.length>1){inc(z.riskEvents,"ready_competition_exact");if(cx.old.indexOf(cand[0])!==cx.nw.indexOf(cand[0]))inc(z.riskEvents,"rank_changed");}}
         if(scope==="union229")foundRisk.set(p.id,{sha:d.sha,delta:s.delta,rankChanged:cx?.old.includes(cand[0])?cx.old.indexOf(cand[0])!==cx.nw.indexOf(cand[0]):null});
       }
     }
   }
   for(const f of Object.values(z.family)){if(f.changed)f.avg_abs/=f.changed;}
   outcomes[scope]=z;
 }
 return {scope:outcomes,archive:{native_all:allExec.size,research_all:allEngResearch.size,native_matched:foundExec.size,risk_all:riskIds.size,risk_matched:foundRisk.size,exact_native_changes:[...foundExec].filter(([id,x])=>Math.abs(x.delta)>1e-12),exact_risk_changes:[...foundRisk].filter(([id,x])=>Math.abs(x.delta)>1e-12)}};
}
function decodeManifest(m){
 const sample=m.sample.map(([sha,blob,idx,updated])=>({sha,blob,rev:idx===null?null:m.revs[idx],updated}));
 return {...m,sample,engine_shas:m.engine_idx.map(i=>sample[i].sha),
  risk:{shaByTime:Object.fromEntries(m.risk_idx.map(i=>[String(sample[i].updated),sample[i].sha])),events:m.risk_events}};
}
const m=decodeManifest(JSON.parse(fs.readFileSync(process.argv[2])));const root=process.argv[3];
assert.equal(m.sample.length,229);assert.equal(new Set(m.sample.map(x=>x.sha)).size,229);
const full=m.sample.map(x=>{
 const raw=fs.readFileSync(path.join(root,x.sha+".json"));
 const actual=crypto.createHash("sha1").update(Buffer.from("blob "+raw.length+"\0")).update(raw).digest("hex");
 assert.equal(actual,x.blob);
 const d=JSON.parse(raw);assert.equal(d.revision_sha??null,x.rev);assert.equal(d.updated,x.updated);
 return extract(d,x.sha,x.blob);
});
const result=factorAnalysis(full,m.engine_shas,m.risk,m.code);
const u=result.scope.union229;
assert.equal(result.archive.native_all,2262);
assert.equal(result.archive.native_matched,638);
assert.equal(result.archive.risk_all,215);
assert.equal(result.archive.risk_matched,215);
assert.equal(u.counts.geometry_score_changed,16);
assert.equal(u.routeRank.competition,94);
assert.equal(u.projectedRank.competition,70);
assert.equal(u.routeRank.groups_changed??0,0);
assert.equal(u.projectedRank.groups_changed??0,0);
console.log(JSON.stringify(result,null,2));
