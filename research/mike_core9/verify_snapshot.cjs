// MOON CORE9: read-only retained PAPER snapshot sanity check.
// node verify_snapshot.cjs /path/to/zenalgo_state.json
'use strict';

function auditSnapshot(s) {
  if (!s || s.mode !== 'PAPER' || !Array.isArray(s.closed)) throw Error('Not a PAPER snapshot');
  const rows = s.closed;
  const unique = new Set();
  for (const r of rows) {
    if (![r.opened,r.closed,r.net,r.risk].every(Number.isFinite) || r.closed < r.opened || !(r.risk > 0))
      throw Error('Invalid closure');
    const k = [r.symbol,r.side,r.opened,r.closed].join('|');
    if (unique.has(k)) throw Error('Duplicate closure: '+k);
    unique.add(k);
  }
  function summary(a) {
    let wins=0, losses=0, net=0, pos=0, neg=0, peak=0, dd=0, netR=0;
    for (const r of [...a].sort((x,y)=>x.closed-y.closed || x.opened-y.opened)) {
      const z=r.net; if(z>0){wins++;pos+=z;} else if(z<0){losses++;neg-=z;}
      net+=z; peak=Math.max(peak,net); dd=Math.max(dd,peak-net); netR+=z/r.risk;
    }
    return {n:a.length,wins,losses,net,wr:a.length?wins/a.length:null,pf:neg?pos/neg:null,
      ev:a.length?net/a.length:null,netR,realizedMdd:dd,gains:pos,lossAmount:neg};
  }
  const systems=['Avenger Flow','Breakout Expansion','Five Elements','Market Regime','Momentum Scalp','Orderflow','Sniper Entry','Starter','Swing Map','Trend Rider'];
  const bySystem={};
  for(const name of systems){
    const q=rows.filter(r=>r.signal?.system===name);
    bySystem[name]={all:summary(q),long:summary(q.filter(r=>r.side===1)),short:summary(q.filter(r=>r.side===-1))};
  }
  const totals={detected:0,executed:0,rejected:0,reasons:{}};
  for(const r of Object.values(s.execution_audit?.counts??{})){
    totals.detected+=r.detected??0; totals.executed+=r.executed??0; totals.rejected+=r.rejected??0;
    for(const [k,n] of Object.entries(r.reasons??{})) totals.reasons[k]=(totals.reasons[k]??0)+n;
  }
  const actual=summary(rows); const open=Object.values(s.positions??{});
  return {runtime:s.revision_sha,updated:s.updated,ledger:s.ledger,actual,
    balanceReconciles:Math.abs(s.stats.balance-s.start-actual.net+open.reduce((a,r)=>a+r.entry_fee+r.funding,0))<1e-7,
    bySide:{long:summary(rows.filter(r=>r.side===1)),short:summary(rows.filter(r=>r.side===-1))},
    bySystem,openCount:open.length,openRiskFieldSum:open.reduce((a,r)=>a+(r.risk??0),0),
    executionAudit:totals,executionCountsReconcile:totals.detected===totals.executed+totals.rejected,
    reasonsReconcile:Object.values(totals.reasons).reduce((a,b)=>a+b,0)===totals.rejected,
    limitations:['Retained actual closed ledger; not a counterfactual or trade signal replay.',
      'PF null when no gross losses; actual state scan MDD separate from realized MDD.',
      'Execution audit counts are cumulative observations, not unique admissions or trades.']};
}
if (typeof module !== 'undefined' && module.exports) {
  module.exports = auditSnapshot;
  if (require.main === module) { const fs=require('node:fs'); const file=process.argv[2];if(!file)throw Error('Provide frozen snapshot path'); console.log(JSON.stringify(auditSnapshot(JSON.parse(fs.readFileSync(file,'utf8'))),null,2)); }
}
