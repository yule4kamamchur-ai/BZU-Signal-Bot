# MOON V3 FINAL CORE 9 — консолідований незалежний звіт (frozen research)

**Окремий від ALFA проєкт.** Початковий main `e36cbf707e3f763129a24cb88cfa55d947a65ed0`, Draft PR48 `a1df0231c0a3ea67261921c30edafb00285d320e`, native zenalgo-state `ccfa6b5e1232da34da638ac7c71ef458d828b1c8` 31.12.2026 16:08:02 Kyiv. Це незмінна дослідницька база, не подальший запис. Робота шістьох незалежних спеціалістів. Усе нижче — research-only, не дозвіл на зміну стратегії.

## 1. Факти PAPER (аудит 32/32)

Старт 100 USDT; Balance 75.6310; Equity 79.8680; realized −24.3690, open +4.237 (SUI LONG protected Profit Lock), total −20.132. 9 виграшів, 23 збитки, WR 28.125%, PF 0.5265, EV −0.7615 USDT, realized MDD 33.1897, sampled scan MDD 32.6735 (різні метрики). LONG 15/−1.9765 PF .913; SHORT 17/−22.3925 PF .221 — 91.9% сумарного чистого мінуса. 32/32 фінансові записи звірено. 0/32 підтверджених входів саме на main CORE8 e36cbf7: 12 різних попередніх ревізій у 30, дві без SHA. **Це результати змішаного історичного журналу, не доказ провалу нової CORE8.**

## 2. Висновки №1–№6

| Спеціаліст | Новий результат | Вердикт |
|---|---|---|
| №1 Стратег | 32/32 точні as-of цикли входу; фактична M1 відома у 7/17 SHORT замість 5/17 з коротких receipt; 7 спад ціни/OI−15.48; D має лише 1 SHORT і +1.0835 загалом. Новий причинний barrier test на 150 дедуплікованих shadow closes: BEFORE73 −88.764, PF .317; інший рівень47 −14.233; UNKNOWN30 +8.547; середнє 20% BEFORE13 +11.447, PF 1.657. | HOLD, no live filter |
| №2 Калібрувальник | 21/21 модель, 13 PARTIAL/8 APPROXIMATION, 0 full VERIFIED; 129 local tests PASS/18 missing, 0 FAIL. CoinX/Dominator дубль 32/32; Q/Mars/RSI спільна EMA5, directions match19/32. На 229 exact cuts 16/465 геометрій score change, 0/94 READY і 0/70 modeled competing груп змінили top/rank. | HOLD vendor parity, offline ablation |
| №3 Ринок | 840 хвилин×актив: strict319, extra exact thin519; 79/79 independent WS/REST exact thin. APT ревізія candle volume доведена; 112 asset×scan strict Δ14+OI16 (тільки SOL); five factors36/112; spot/perp37/112. Full verified watcher gap max52.294s. | PASS measurement facts, FAIL causal final-history replay; HOLD trading use |
| №4 Ризик | Відбір 32 native fills і нова модель 215 bookings/163 SHA, A–G нижче. Тільки 1 slot excluding down/down positive, disappears without 1 winner. 6 INVALIDATED next-cycle BBO hypothetical saved +7.676. 19/19 covered STOP retouch SL within15m. | HOLD rules / 2 slots / BE |
| №5 Інженер | 360.205d M5×7 contiguous; M1 42h42m, no full 3–6m executable tape. Exact 2262/2262 execution receipts; 12 initial NO_STRUCTURE →13 links/12 later plans/9 geometries, no native fills. Two offline causal defects proven. 4h static chart tests (not trades): NET_RR506 TP137/SL294/timeout62/right-censored13; READINESS139 TP21/SL72/timeout35/censor8/conflict3; SIZE116 TP27/SL34/timeout29/censor24/conflict2. | PASS data/replay defects, no change gates |
| №6 Аудитор | PR48 test_core81 5/5 locally, hosted tests success, public-market skipped. 32/32 ledger/entry receipts, 13/13 links, fixture failures reproduced. Independent review covers verified evidence, not predictive profitability. Node ran root exact code plus synthetic costs, risk A–G and all 84 post-exit window outcomes; four ablation cases source checked, full 229 enumeration by №2. | PASS evidence / FAIL specified data defects / insufficient OOS |

## 3. SHORT, LONG, 10 систем

Native cohort: A actual 32 −24.369 PF .527; B exclude SHORT falling price+OI 25 −8.889 PF .753; C require SHORT H1/H4 down22 −12.179 PF .662; D SHORT_ENTER+actual negative M1 plus original LONG16 +1.084 PF1.048 (one SHORT); E actual aligned Δ+opening OI both sides3 −1.313 PF .700; F climax/outer H1 band30 −33.181. Removing losing trades retrospectively ≠ replacement simulation; no future instrument/strategy prohibition. LONG still negative, avoid turning positive OI into blanket hard gate. Native 32 grouped by route (all model outputs for 10 in baseline JSON): Avenger9 −7.587; Starter6 −8.602; Orderflow8 −.953; Sniper3 +6.817 (one +10.96 responsible); Five Elements2 −4.226; Market Regime2 −4.938; Swing Map1 −2.440; Trend Rider1 −2.440; Breakout/Momentum 0, UNKNOWN WR/PF/EV. 50/8 582→518 observed candidates (not trades). Route/side details in strategy.md.

Nearest known opposing M5 OB or untouched confirmed H1 pivot before TP occurred in 15 native inputs (2W/13L −29.2435; 7 unknown and non-exhaustive barriers). On separate same-era model cohort removing 18 native duplicates +31 route duplicates, excluding BEFORE would avoid129.979 loss and forgo41.215 winners, remainder77 −5.686, not profit; middle temporal window reverses association. No independent holdout. Capture prospective tag, no hard filter.

## 4. Slots and management (not actual P&L)

| Arm | Native retained fills n/net | Model 215 bookings closes/net/PF |
|---|---:|---:|
| A 1 slot |19/−17.344|15/−3.765/.811|
| B 2 slots |32/−24.369|29/−24.941/.438|
| C 1, no down/down SHORT|15/+3.127|14/+7.228/1.362|
| D 2, no down/down SHORT|25/−8.889|27/−3.209/.912|
| E 2, different system|28/−15.477|26/−29.036/.362|
| F 2, signed correlation≥.70 restrict|24/−13.668|21/−16.468/.556|
| G rank cost/score|UNKNOWN|26/−23.535/.427|

Separate research book, 199 closed+16 open, replacements, variable balance/margin and contract sizes; not native fills, no all missed candidates or book depth, not OOS. 184/215 source BBO.asof пізніше nominal opened (median +1.272s, max +4.386s): grouped same-cycle model after data known, not executable fill at stated second. C without top +12.7645: −5.5367; chronological 60/20/20 contribution −1.1959/+10.9158/−2.4920, not independent holdout. No 1-slot switch. All23 native losses STOP,−51.4686; 5 BE+.5885; 4 TP+26.5111; 0 closed PL (SUI open). MFE/MAE terminal omission discovered, observed bounds only. 19/23 STOP full 4h: all19 re-touch SL first in15m, 0 TP60m, 3 later TP by4h (all after SL); 4/5 BE full 4h:2 original SL-first,2 TP-first. 6/27 recorded health ever INVALIDATED before exit, native6 STOP−14.2948 vs next causal BBO after signal −6.6189, +7.6758 hypothetically saved; 4/6 invalidation disappeared next cycle. No exit change; pre-register and forward validation.

## 5. ТОП-10 (severity distinguishes defect vs uncertain hypothesis)

| Priority | Finding | Evidence |
|---|---|---|
| P0 | Mutable revised M1 used as historical evidence | APT/SUI exact same-minute revision, no recovered_at; live rejection was correct |
| P0 | Offline same-bar quote/time order | portfolio_core t69 quote used for bar60→120, exact fixture |
| P0 | Offline invalid duplicate suppresses valid frame | flow_audit invalid→valid0 vs valid alone1 |
| P0 | Closed adapter and excursion attribution | all32 pnl_usd stale vs net; 23 MAE/2 MFE omit terminal print; ledger net correct |
| P0 | Fast entry promise not delivered | preview nonexecuting, 16-cycle max52.294s continuity, no ready-plan samples; actual entry interval UNKNOWN |
| P1 | Weak SHORT context | 7/7 falling price/OI loses; no approved prohibition, limited sample |
| P1 | Strict actual flow coverage / high-TF impossible | Δ14+OI16/112; 120-minute cap cannot supply Ultimate M15/H1/H4 actual |
| P1 | Duplicate/correlated indicator votes | CoinX/Dominator, Q/Mars/RSI; rank impact not proven loss causality |
| P1 | Structure when TP lies beyond observed obstacle | association native+model with chronological sign reversal; no GO |
| P2 | Full execution backtest and original vendor parity | 360d M5 yes, 42h M1/no synchronized months tape/BBO/OI; 0/21 verified parity |

Detailed minimal fix/test proposals in HANDOFF.md. Do not equate statistical associations or synthetic fixtures to proven trading losses. No program defect shown to cause realized −24.369; verified defects mainly measurement/replay/latency. Actual rules unchanged.

## 6. 12 original tasks — independently evaluate acceptance, not arbitrary % complete

| No | Area | Status | Remaining |
|---|---|---|---|
| 1 | Delta | PARTIAL | preserve first-known/revised receipt, strict low coverage, prospective exact-thin evidence |
| 2 | Setup Memory | PARTIAL | real trigger→sequence→fresh BBO admission, prospective 30/15/15; no high-confidence efficacy |
| 3 | Blockers | PARTIAL | 2262 exact receipts, 12 close NO_STRUCTURE pairs but no original causal geometry/fill; validate replacement on fresh data |
| 4 | Speed | FAIL acceptance | watcher/preview not entry; gap52.294s and no ready-plan entry interval; prove 2–3s actual native |
| 5 | 10 independent strategies | PARTIAL | shared 50/8 and duplicate factors; tiny groups, independent OOS and portfolio replacement |
| 6 | Five Elements | PARTIAL | 36/112 all factors; time synchronization, 76 missing delta |
| 7 | Momentum | PARTIAL | price-only 180d events 26/28/28/28, negative 25m pre-cost; real flow/OI/M1 and risk test absent |
| 8 | Market Regime | PARTIAL | all16 cycles same macro regime, duplicate relative voice, new regimes |
| 9 | 21 math models | INSUFFICIENT DATA | 13 partial/8 approximations, no source numerical parity |
|10| Management | PARTIAL | terminal metrics bug, limited native and 6 selected model exits; OOS |
|11| Backtests | INSUFFICIENT DATA | verified long OHLCV but limited synchronized trade, BBO/OI/spec |
|12| Charts | PARTIAL | 7/7 projected rows, 82 causal pivots, nominal availability clock issue, vendor visuals not fully verified |

Setup Memory: у 19/32 closure signal.execution_review збережено, тільки 1 non-null sequence (SOL Orderflow long sequence_confirmed/watch_ready, net −2.2179672), 18 null, 13 missing. Недостатньо для доказу ефективності. No full final acceptance yet; this is not 0% functionality. Implementation and evidence maturity are different; don't invent a single percentage from mixed criteria.

## 7. What to do next

P0 engineering fixes isolated: causal first-known receipts, BBO timeline and seen bug, dashboard closed P&L and terminal excursion, single-owner fast execution measurement. P1 pre-register directional and obstacle hypotheses, separate raw exact Delta and higher windows, family-dedup/independence tests, second-slot and INVALIDATED prospective checks. P2 source-matched numerical parity and synchronized execution data. Highest priority **truthful decision evidence** before strategy optimization. No new trade rule, threshold, slots, SL/TP/BE, reset or real trade. PR48 remains Draft. Full evidence, scripts and technical HANDOFF in this directory.
