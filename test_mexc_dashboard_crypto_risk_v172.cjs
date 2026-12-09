const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const src=fs.readFileSync('multi_scanner.js','utf8').replace(/\}\)\(\);\s*$/, 'globalThis.__test={formatLeverage,SYMBOLS,calcSizing,displayedSizing}; })();');
const ctx={document:{readyState:'loading',addEventListener(){},querySelector(){return null},getElementById(){return null}},window:{},console,Date,Intl};
vm.createContext(ctx);vm.runInContext(src,ctx);
const t=ctx.__test;
for(const v of [2,3,4,5])assert.equal(t.formatLeverage(v),String(v));
assert.equal(t.formatLeverage(1.620432),'1.62');
assert(!t.SYMBOLS.includes('UKOIL_USDT'));assert(!t.SYMBOLS.includes('XPT_USDT'));assert(!t.SYMBOLS.includes('ATOM_USDT'));assert.equal(t.SYMBOLS.length,8);assert(t.SYMBOLS.includes('BTC_USDT'));
assert.equal(t.calcSizing(100,91,125).effLev,'0.56');assert.equal(t.calcSizing(100,95,114).effLev,'1');assert.equal(t.calcSizing(100,97,108).effLev,'1.67');
const s=t.displayedSizing({status:'IN_TRADE',sizing:{position_usdt:162,v168_margin_usd:100,v168_leverage:1.62,portfolio_reserved_risk_usd:5}});assert.equal(s.contractLev,'1.62');
const html=fs.readFileSync('index.html','utf8');assert(!html.includes('MEXC Live · UKOIL'));assert(html.includes('data-hslot="OIL"'));assert(html.includes('id="ms-lev" type="number" value="5" min="1"'));
console.log('Crypto universe, integer leverage display, historical leverage and local preview passed');

const sui=t.displayedSizing({status:'IN_TRADE',phase:'PENDING_LIMIT',sizing:{position_usdt:216.4085,deposit_usdt:100,effective_leverage:2.164085,v168_leverage:5,v168_margin_usd:43.2817,portfolio_reserved_risk_usd:4.99094454}});assert.equal(sui.effLev,'2.16');assert.equal(sui.marginUsd,'43.28');assert.equal(sui.contractLev,'5');assert.equal(sui.riskUsd,'4.99');assert(src.includes('Маржа: ${sz.marginUsd} USDT'));
