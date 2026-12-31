# MOON CORE 9 · №2 · абляція залежних голосів у ранжуванні

31.12.2026, зріз 16:08:02 Київ. **Висновок: дублювання сигналів доведене; вплив на порядок реальних кандидатів у перевіреній вибірці не доведений.** 0/94 конкурентних READY-груп змінили порядок, 0/70 конкурентних груп із позитивною модельною економікою змінили порядок. 16/465 геометрій мали зміну route_support, 4/215 окремих модельних відкриттів. НЕ рекомендація активувати нове ранжування або послаблювати 50/8. Угоду/прибуток, яких не було, не зараховано. PAPER, main, Draft #48, runtime, ризик і SL/TP не змінено.

## 1. Заморожені дані

- [main e36cbf707e3f763129a24cb88cfa55d947a65ed0](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/tree/e36cbf707e3f763129a24cb88cfa55d947a65ed0), [Draft #48 a1df0231c0a3ea67261921c30edafb00285d320e](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/pull/48), [останній стан ccfa6b5e1232da34da638ac7c71ef458d828b1c8](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/ccfa6b5e1232da34da638ac7c71ef458d828b1c8/zenalgo_state.json).
- 76 immutable state SHA №5 (2262 унікальні історичні terminal IDs, а не 2262 виконані угоди!) + 163 state SHA №4, що є першими доказами для його 215 окремих модельних відкриттів. Перетин 10; разом 229 SHA (0 помилок fetch). Вікно 29.12 12:41:16 — 31.12 16:08:02 Київ. Повний точний маніфест SHA/blob/updated та кодових ревізій додається.
- 24 відомі кодові ревізії; у кожній вручну через програмний пошук збіглися рядки формули route_support, складу двох досліджуваних маршрутів і rank tuple з frozen main. Одна найстаріша копія f8ec6b40a990a92e215760ad2cd84c59da08cfc4, blob 808a05c51261c745bab23fa2ac6908521f6c2545, не має revision_sha: виключено від початку; отже 228/229 відомих state cuts, 1596 рядків активів, 3192 напрямкові рядки (7 активів × 2). З неї виключено 2 геометрії. Не підставляти голоси з пізніших кадрів.
- Відтворені 2262/2262 IDs із execution_audit.recent та 2262/2262 з research.recent рівно на 76 відомих №5 зрізах. Ключ: symbol/system/family/side/trigger. Exact-native join: рядок того самого активу й trigger_bar, event.at == snapshot.updated, відповідна сторона, route_support.evidence; для raw candidate також suite.candidates з тим самим ключем і trigger, а збережений score звірений із середнім прямих голосів. 465/465 відповідних research-рядків мають точний збіг support. Для 215/215 №4 перевірено opening proof research.open, його ID/відкриття, research.recent з at==updated та support, повний raw candidate.
- Самі 76 cuts №5 є систематично розрідженим архівом; 163 №4 цільово відібрані на модельних відкриттях і не випадкова вибірка. Об'єднання не оцінює частоту в часі чи генеральну стійкість.

## 2. Єдина зафіксована абляція

Джерело: [zenalgo_suite.py:201–218](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/e36cbf707e3f763129a24cb88cfa55d947a65ed0/zenalgo_suite.py#L201-L218).
- BASE = arithmetic mean усіх доступних directional votes в evidence, включно з нулем нейтралі; Grid, ABC, Engine виключені як у native коді.
- DEDUP = одна вага родини Coin X / Dominator для Market Regime, та одна вага родини Q / Mars / Advanced RSI для Momentum Scalp. Vote родини = середнє саме доступних голосів (не OR, не MAX, не оптимістичний голос, не вибір переможця за P&L). Відсутні не стають нулями. Усі інші голоси залишено однаково. Це одна зафіксована математична абляція, а не відтворення закритих формул ZenAlgo.
- Усі actual scores перераховані з evidence, а збережені support у valid candidates звірені: 0 mismatch; 0 неоднозначних геометричних ключів. Стабільне native сортування [zenalgo_systems.py:348–425](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/e36cbf707e3f763129a24cb88cfa55d947a65ed0/zenalgo_systems.py#L348-L425): (support descending, grid_match descending, distance від scan-price до ABC anchor ascending, стабільний порядок). До ранжування входять лише готові geometry candidates на стороні engine winner, engine.ready==true; ties не змінюємо. Ні 50/8, ні direction, ні veto, ні regime, ні native geometry/SL/TP, ні queue/size/margin/risk не переписуються.
- Окремий розріз тільки кандидатів із позитивною економікою, яку runtime спроєктував при C.START, див. [zenalgo.py:153–160](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/e36cbf707e3f763129a24cb88cfa55d947a65ed0/zenalgo.py#L153-L160) (не актуальна вільна маржа, не допуск PAPER). Саме rank визначає пріоритет планів [zenalgo_core.py:153–213](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/e36cbf707e3f763129a24cb88cfa55d947a65ed0/zenalgo_core.py#L153-L213); score support не є окремим фінансовим або readiness-гейтом. Між активами primary code ранжує за max(engine LONG, SHORT), що не змінюється цією абляцією.

## 3. Результат exact evidence

| Показник (зі знімків, не угод) | №5 cuts (75 із 76) | №4 cuts (163) | Union (228 із 229) | Лише frozen main (4) |
|---|---:|---:|---:|---:|
| Side rows | 1050 | 2282 | 3192 | 56 |
| Coin X = Dominator (обидва доступні) | 1050 | 2282 | 3192 | 56 |
| Market Regime: score змінено | 1050 | 2278 | 3188 | 56 |
| Q/Mars/RSI: усі 3 однакової сторони | 710 | 1576 | 2186 | 42 |
| Q/Mars/RSI: хоча б один не збігається | 340 | 706 | 1006 | 14 |
| Momentum Scalp: score змінено | 1034 | 2264 | 3160 | 56 |
| Raw geometry candidates | 98 | 396 | 465 | 11 |
| Geometry support змінено | 7 | 9 | 16 (3.44%) | 0 |
| READY геометричні групи (кандидати) | 48 (80) | 199 (321) | 235 (380) | 4 (9) |
| READY групи, де є 2+ конкурентів | 21 | 78 | 94 | 3 |
| READY групи: зміна рангу / top | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Модельна позитивна економіка: групи (кандидати) | 32 (47) | 177 (278) | 197 (304) | 4 (9) |
| Модельна позитивна економіка: 2+ конкурентів | 11 | 64 | 70 | 3 |
| Модельна позитивна економіка: зміна рангу / top | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |

Для 3192 side rows, Market Regime: зміна в бік підвищення/зниження 1594/1594, середня абсолютна зміна серед змінених 0.143559, max 0.266667. Momentum: підвищення/зниження 1580/1580, середня абсолютна 0.123066, max 0.400000. Збіг directional votes Q/Mars/RSI 68.48% (2186/3192), тобто спільна RSI MA не є доказом ідентичності трьох сигналів; не видаляти окремі компаратори. 16 змінених raw геометрій належать виключно Market Regime; усі зі зниженням від −0.100000 до −0.033333 (mean −0.079167), 15/16 мають READY engine. Не було жодної геометрії Momentum Scalp у цій зміненій cohort, тому її фактична нова ефективність UNKNOWN.

### Прив'язка до 2262 і 215

- Native #5 universe 2262 terminal IDs: exact-current-trigger support 638/2262 (28.21%), candidate geometry 465/2262 (20.56%), native READY геометрії 380 і 239 позицій у 94 конкурентних групах. 18/638 scores змінено (16 з геометрією, 2 без: ZONE_SIDE). Усі 239 конкретні candidate ranks без змін. Інші 1624 IDs без contemporaneous votes, 1797 без contemporaneous raw geometry proof — rank UNKNOWN, не нуль. Використання raw snapshots №4 розширило покриття без збільшення кількості первинних IDs #5.
- Model №4 universe 215/215 original opening receipts перевірено причинно; 176 належали до native READY geometry, 95 до конкурентних READY груп, але модельні книги не використовують спільні native slots. 4/215 (1.86%) score змінився, 0/95 rank змінився. Це 4 score differences, **не 4 додаткові угоди**.
- Серед 32 фактично закритих PAPER із початкового аудиту 15/32 мають точний current-trigger EXECUTED + native candidate з цієї ширшої вибірки, 4/15 мали 2+ кандидатів; 1 із 15 (LINK SHORT, Market Regime) має зміну support, 0/4 raw order/rank змін. Решта 17/32 повний native competing candidate набір тут відсутній; результати 32 локальних entry receipt score не дорівнюють rank outcome.
- Фінансові admission rules та геометрія frozen; нуль змін їхньої eligibility є наслідком конструкції rank-only абляції, не доказом нульового майбутнього впливу на фактичну чергу чи прибуток. За відсутності перестановки в перевірених candidate groups немає підстав приписувати будь-які додаткові fill, Net R, PF, MDD. Exact execution path для counterfactual не моделювався.

### Два точні приклади для незалежного аудита №6

| Незмінний стан | Маршрут | Native -> DEDUP | Конкурент | Native запис |
|---|---|---|---|---|
| [f817fd4...](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/f817fd4deba5049621413bc5e7e73dd77357fd01/zenalgo_state.json), LINK SHORT, trigger 1798608000 | Market Regime [1,1,1,1,0,1] | 5/6 = 0.8333 → 4/5 = 0.8 | Five Elements 0.25, обидва grid false, той самий ABC | EXECUTED, rank #1 до та після |
| [16eef750...](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/16eef750185b4de7aa4dd7eb5076d4763c01cff0/zenalgo_state.json), APT SHORT, trigger 1798600800 | Market Regime [1,1,1,1,0,−1] | 3/6 = 0.5 → 2/5 = 0.4 | Avenger Flow 0.2, обидва grid true, той самий ABC | native SLOTS, model ELIGIBLE + окремий opening; не зміна native eligibility |

## 4. Рішення для основного розробника

**HOLD / Research-only.** Не змінювати score/50/8 або списки моделей для live admission, не обіцяти кращих входів. Документувати кореляційну залежність, а за окремою згодою записувати (тільки пасивно) route-family diagnostics: raw evidence та source/availability/asof, family IDs, raw і grouped support, повний список конкуруючих geometry IDs і native/paired dedup ranks, tie break, exact candidate status, actual selected ID, native terminal reason, незмінні ризик/ціна/SL/TP. Час decision і trigger обов'язково causal, не переносити з пізнішого state. Виявити всі дійсні рангові перестановки із майбутньої проспективної вибірки, окремо від model P&L, до будь-якого ON. Резервні mathematical indicator families (Delta/Heavy Delta/Bender etc.) не абльовано: це інша гіпотеза й окремі причинні докази.

Позитивні та негативні тести: duplicate same votes, disagreement neutral/null, only one available member, no family member, exact stable tie, no geometry, 50/8 і regime blocked, SLOTS/size/used/quotes незалежно від rank, exact engine score/eligibility unchanged; причинні timestamps/набір candidate IDs; відсутність будь-якої зміни paper orders/history. Невстановлені дані — UNKNOWN, не backfill.

Repro: скрипт moon-core9-factor-ablation.cjs + moon-core9-factor-ablation-manifest.json (229 frozen state commit/blob, 24 code-revision source blob IDs, №5/№4 manifests, тільки ID/time без P&L). Алгоритм виконано на всіх отриманих JSON у незалежному JS sandbox; 229/229 fetch і 2262/2262 reconciliation; companion CLI пройшов Node syntax check, на локальному повному raw archive не запускався (файли не дублювали). Додається machine result JSON з усіма score changes і exact examples. Повні raw JSON можна відтворити з immutable SHA; CLI перевіряє git blob hash, revision_sha, updated та ключові результати.
