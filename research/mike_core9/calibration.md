# MOON CORE 9 · №2 · 21 модель ZenAlgo: числова звірка й реальний вплив

31.12.2026. **Вердикт: 0/21 повних моделей VERIFIED; 13 PARTIAL, 8 APPROXIMATION.** Верифіковано кілька відкритих компонентів, але не повні індикатори. UNKNOWN — числовий паритет із оригіналом для всіх 21 та наслідки будь-якої переробки для майбутнього P&L. Це не 0% працездатності MOON. Нічого не змінено в PAPER, PR48 чи ризику.

## Джерела та одиниці

- [Досліджуваний код main](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/tree/e36cbf707e3f763129a24cb88cfa55d947a65ed0), [Draft #48](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/pull/48), [конкретний стан](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/ccfa6b5e1232da34da638ac7c71ef458d828b1c8/zenalgo_state.json), git blob `406584135392cb4adbf5b123be94e38250efbf62`; 31.12 16:08:02 Київ, 7 активів, 32 PAPER-закриття. Перевірялись локальні метрики з main за допомогою [checks із Draft](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/research/core81.py), без активації Draft. Поля й виправлення, присутні тільки в Draft, не позначені як активні.
- Переглянуті [попередня матриця](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/docs/modernization/FIDELITY_MATRIX.json), [CORE 8](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/research/core8.md), [8.1](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/research/core81.md), CORE 6/7, реєстр і попередні матеріали MOON. Для рядків нижче відкриті 19 індивідуальних офіційних wiki-сторінок; для Five Elements і Engine — доступні [описи виробника](https://zenalgo.com/explore/) та [офіційний каталог](https://wiki.zenalgo.com/docs/indicators/). Офіційні сторінки Q/Doji посилаються на [публічну Q](https://www.tradingview.com/script/nAFriN5n-ZenAlgo-Q/) та [Doji](https://www.tradingview.com/script/FnBPUotK-ZenAlgo-Doji/); числових експортів із часом, біржею, TF і набором налаштувань не отримано. [Офіційний канал](https://www.youtube.com/@ZenAlgo/videos): не отримано відеоряду/підписаних часових рядів; список старих описів не є математичним джерелом. Ілюстративні числа з підписів Avenger та Dominator без однакового timestamp/ринку/налаштувань не є еталонною парою. Не відтворювали закритих формул.
- **Одиниці аналізу:** 147 = 21 локальна перевірка × 7 активів в одному знімку. 32 — окремі записи закритих PAPER з часовими квитанціями входу, не незалежні валідаційні вікна. 82 — *збережені маркери в трьох панелях*, не окремі угоди; рахунок між панелями не дедуплікований.

## Нові перевірки, а не повтор минулого звіту

1. **129/147 локальних PASS, 18 бракує даних, 0 FAIL.** Це контроль меж, тотожностей і внутрішніх полів; жоден із 129 не порівнює з числовим рядом вендора. У попередній записці 8.1 було 126/21 на іншому зрізі. Бракує Delta 4/7, Bender 4/7, Heavy Delta 6/7, Detector 4/7. Сувора стрічка M1 3/7, суворий Δ14/Engine tape score 1/7; не змішувати з окремим вимірюваним low-count Δ14.
2. **Реальний дубль у Market Regime, але не пояснення двох збитків.** Вхідний side Coin X та Dominator одним присвоєнням отримують знак однакової відносної дохідності актив/BTC ([suite L153–157, 201–218](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/zenalgo_suite.py#L153-L218)). Це 7/7 поточних і 32/32 entry receipts. Коли всі шість ознак доступні, єдиний фактор має дві з шести часток. Якщо лише у вже наявній таблиці відкинути другий голос і перерахувати середнє, APT −2.4240: підтримка Market Regime 0.50→0.40 проти Avenger Flow 0.20; LINK −2.5139: 0.8333→0.80 проти Five Elements 0.25. В обох порядок зберігся. Без записів відхилених і альтернативного портфеля приписувати цим голосам втрати або обіцяти покращення PF не можна.
3. **Dominator спирається не на ту часову базу щодо офіційного intraday change.** На одному й тому самому останньому закритому H1, за даними MEXC у зрізі, 7/7 збережених доходностей точно відтворені за rolling 24h (від попереднього H1 close за 24 години), а не від денного open. У NEAR 8.2483% проти 4.0016%, LINK 3.1325% проти 1.8082%. Ці числа — контроль за *UTC-сесією MEXC*, не біла скринька вендора чи full verification dominance.
4. **Momentum Scalp не є збігом трьох незалежних сімей.** Q RSI, Mars MA і Advanced RSI MA є *однією* EMA5(RSI14 close), точна рівність 7/7. Їхні кінцеві умови різні (trail / друга EMA / raw RSI vs EMA): однакові знаки 19/32 на вході й 7/7 у нинішньому зрізі. [Momentum Scalp](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/zenalgo_suite.py#L219-L241) також вимагає Waves cross/extreme, правильний знак свічкового money і контекст. За 32 закриття немає входів цієї системи; без кандидатів і matched абляції не можна пояснити це саме трійкою голосів.
5. **Ultimate: конструктивний брак старших actual, а не просто тихий ринок.** Для 14 свічок на M1/M5/M15/H1/H4 потрібно 14/70/210/840/3360 підтверджених M1; [ліміт перевірки](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/zenalgo_math.py#L233-L253) дорівнює 120. У фактичному зрізі actual доступний 1/7 для M1, 1/7 для M5, 0/7 для кожного M15/H1/H4; ніколи не буде actual M15+ з цим обмеженням. 5-TF голос Ultimate на вході — majority OHLC proxies, а не majority перевіреної стрічки. Прямий вплив на Orderflow: 8 із 32 закриттів, що **не є** доказом збитків від цього.
6. **Перевірені вузькі компоненти.** Чотири напрями Δціни × ΔOI відповідають [таблиці виробника](https://wiki.zenalgo.com/docs/indicators/advanced-open-interest/) за всіма 7 наявними зрізами (лише 3 різні стани фактично представлені в цьому зрізі). Усі 82/82 збережені маркери дивергенцій (Advanced RSI 35, Mars 33, Waves 14) мають confirmation timestamp на 1 200 с пізніше від *початку* другого півотного M5, тобто три повні наступні M5 після його close. Жодний known не пізніше стану. На півоті в момент його появи такого сигналу ще не було. Це локальний тест для цих полів, не доказ відсутності repaint в усіх 21 оригіналах.
7. **Маршрутні голоси і research_v2 не взаємозамінні.** [Запис діагностики](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/zenalgo_math.py#L279-L291) сам не змінює side; [flow_review та pressure_block](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a1df0231c0a3ea67261921c30edafb00285d320e/zenalgo_core.py#L10-L60) можуть використати підтверджені Engine/Delta для кінцевого вето чи повторної оцінки, а не створити новий тригер. Два доступні числа або навіть однаковий напрям не встановлюють відповідність торгового рішення оригіналу.

## Матриця: ORIGINAL / MOON / DIFFERENCE / FIX / TEST / SOURCE

FIX і TEST нижче є пропозиціями ізольованої перевірки, не непогодженими змінами. MARKER/COLOR = семантичні стани в документації; піксельний паритет, алерти оригіналу, repaint оригіналу й відсутні налаштування/точний numerical warm-up — UNKNOWN для всіх 21 без синхронної зовнішньої серії. Локальний M1/M5/M15 агрегатор пропускає неповні бакети; це не означає, що всі рекурсивні індикатори автоматично скидаються після прогалин. Верифікований `known_at` і суфіксний gap-reset треба оцінювати окремо в кожного споживача. Не інтерпретувати lookback із назви індикатора як доведений preset вендора.

### 1. Five Elements · APPROXIMATION
- **ORIGINAL / SOURCE:** Обсяг, Delta, OI, basis і стейблкоїни в Z-шкалах, режими домінування, контекст VWAP; каталог не дає числових ваг чи синхронного експорту. [Офіційний опис](https://zenalgo.com/explore/)
- **MOON / вплив:** У suite напрям = знак суми flow, OI-категорії та знака basis Z; окремо Engine рахує 10 локальних голосів. П'ять Z / joint RMS і спрямований потік — діагностика. Z: до 30 попередніх значень, мін. 24 для zenalgo_math.zscore; USDC-проксі не є dominance. Роль: готовність + маршрут TV/CV.
- **DIFFERENCE:** 3/7 мають усі п’ять Z; 4/7 тільки чотири. RMS без знака не відновлює напрям. Не видавати миттєву оцінку / USDC за власницьку модель.
- **FIX / TEST (офлайн):** Протокол походження кожного голосу, індекс повноти. На пресетах не заповнювати пропуски нулями; flat-SD та неповні п’ять факторів → null. Окремо порівнювати readiness із реєстром рішень.

### 2. Engine · APPROXIMATION
- **ORIGINAL / SOURCE:** Спрямована готовність у відсотках, сімейства тренду/контртренду/відкату; поєднання структури, потоку та контексту; пороги настроювані. [Офіційний опис](https://zenalgo.com/explore/)
- **MOON / вплив:** Бінарні голоси за обсяг/Delta/OI/basis/stable/trend/structure/value/relative/vector = 12/18/12/8/5/15/10/10/5/5; мін. 50, перевага 8. Закриті M1/M5/H1/H4 та зріз OI; сувора стрічка може змінити фінальне підтвердження/вето. Роль: прямий відбір усіх маршрутів.
- **DIFFERENCE:** 50/8 і ваги не параметри ZenAlgo. Підтверджена підміна двох голосів Delta/OI доступна тільки 1/7 у зрізі; відсутність даних не означає bearish.
- **FIX / TEST (офлайн):** Фіксувати окремо базовий score, фінальний score, source та час доступності; фікстури меж 49/50 і gap 7/8, симетрія боків, measured не створює заблокований план. Вендорній ймовірності ціна 50 не відповідає.

### 3. Avenger · PARTIAL
- **ORIGINAL / SOURCE:** Адаптивна AVG, структура EMA, денний VWAP, FVG та дистанції; кроси контекстні, не тотожні входу. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/avenger/)
- **MOON / вплив:** Голос M5 EMA13 vs EMA56; M5 ribbon 13/21/29/38/47/56, ефективність за 10 і адаптивна EMA, ділення ширини на ATR в research_v2; системні AVG100 H1 та VWAP/FVG окремо. Роль: Avenger Flow, Trend Rider.
- **DIFFERENCE:** Локальна швидка/повільна лінії ≠ еталонна AVG. Числовий приклад AVG і відстані у wiki без часу/ринку/налаштувань не є golden series.
- **FIX / TEST (офлайн):** Не змінювати голос з огляду на схожість графіка; дабл-тест відстані %, ATR-ширини та перетину на ідентичних закритих барах. Різні шкали й одиниці позначати.

### 4. Delta · PARTIAL
- **ORIGINAL / SOURCE:** Оцінює між ціною і спрямованою участю; CVD, MA, звичайні/приховані дивергенції та маркери; це не механічний вхід. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/delta/)
- **MOON / вплив:** M1/M5 split на основі тіл і ґнотів окремо від unscaled validated MEXC tape; 14-хв сума, EMA9, CVD перезапускається після розриву, діагностика regular/hidden на підтверджених півотах. Фінал може перевіряти measured pressure. Роль: голос у кількох маршрутах; можливе фінальне вето.
- **DIFFERENCE:** Біржа, вибір агрегації, точка скидання CVD і реалізація сигналів не відтворюють оригінал. Суворий Δ14: 1/7; на зрізі actual M1 3/7; low-count не дорівнює протилежному потоку.
- **FIX / TEST (офлайн):** Зберігати actual/proxy окремо; тести gap/duplicate/coverage, `buy-sell` без домальовування. При зіставленні експорту фіксувати одиниці, venue, часові межі і якорі CVD.

### 5. Squeeze · PARTIAL
- **ORIGINAL / SOURCE:** Дві Z-шкали (basis і delta), кроси, стани для денного/тижневого/місячного/квартального/піврічного/річного періодів, BEST за кількістю збігів. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/squeeze/)
- **MOON / вплив:** M1 basis проти spot, 30 prior/мін.24; парний Z у діагностиці. Локальний breakout: 12 M5, ширина ≤4.5 ATR, зміщення ≥0.25 ATR, обсяг ≥1.1×, підтвердження тригера. Роль: Breakout Expansion.
- **DIFFERENCE:** Ані стиснення ціни, ані одиночна пара Z не еквівалентні BEST по шести періодах; фіксується окремо. Відсутність basis Z допускає інші умови локального release, не є збігом сигналу.
- **FIX / TEST (офлайн):** У звітах розрізняти `price_compression` / `paired_z` / vendor BEST (останнє UNKNOWN); тести zero SD, асинхронні/відсутні пари, кроси та число підтверджених періодів.

### 6. Bender · APPROXIMATION
- **ORIGINAL / SOURCE:** Об’єднує spot/perp різних бірж, оцінює buy/sell з OHLC, 14-барову cumulative delta, PVSRA та кілька TF. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/bender/)
- **MOON / вплив:** Голос — знак EMA9 від M5 14-барової свічкової частки. Діагностика MEXC порівнює підтверджені M1 spot/perp нормовані (buy−sell)/(buy+sell). Роль: підтримка Avenger Flow / Sniper.
- **DIFFERENCE:** Різні біржі, тип обсягу, вікно та джерело. Обидві сторони пари наявні у 3/7. Подібний знак не робить їх тією самою метрикою.
- **FIX / TEST (офлайн):** Публікувати `mexc_actual_m1_spread` окремо від `m5_estimated_pressure`. Фікстури однакового timestamp, одиниць, нульової суми й відсутньої сторони; не підставляти 0.

### 7. Q · PARTIAL
- **ORIGINAL / SOURCE:** Два RSI, адаптивні смуги, EMA100 RSI, фільтр EMA13/21 ціни, переходи, дивергенції та підтверджені діаманти. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/q/)
- **MOON / вплив:** Один M5 RSI14(Close, локальний Wilder), EMA5, подвійна Wilder27 ширина×4.236, trail; друга лінія EMA100 і крос у діагностиці; голос RSI_MA відносно trail. Роль: прямий Momentum Scalp.
- **DIFFERENCE:** Немає другого незалежного RSI або golden для повних шести diamond-alerts. `rsi_signals` повертає EMA100 тільки після >100 RSI; не сертифіковано як прогрів виробника.
- **FIX / TEST (офлайн):** Підписати як QQE-проксі, а не копію. Тести на 99/100/101 барі та крос від рівності; перевірити 13/21 price-veto і другий RSI тільки за документованим пресетом/еталоном.

### 8. Coin X · APPROXIMATION
- **ORIGINAL / SOURCE:** Нормалізовані Z для тикера, BTC, альтів, домінування, стейблів і макроризику; відносні стани та кроси. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/coin-x/)
- **MOON / вплив:** Торговий знак: (24h close-to-close доходність активу − доходність BTC); діагностика — різниці з ETH та середнім доступних альтів. Не дублювати одиниці: `relative_pct` у %. Роль: прямий Market Regime + рейтинг.
- **DIFFERENCE:** Немає незалежного ряду dominance, макроризику чи повного multi-index Z. Один і той самий знак призначено і Dominator.
- **FIX / TEST (офлайн):** Мітка `MEXC relative/BTC`, розвести `source_id`. Офлайн вимкнути один дубль для ранжування при незмінних кандидатах; порівняти з конкуруючими рейтингами, не вигадувати альтернативні P&L.

### 9. Dominator · APPROXIMATION
- **ORIGINAL / SOURCE:** Зміна від відкриття дня, BTC/ETH і сукупне ринкове домінування, режими лідерства; огляд, не торговий наказ. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/dominator/)
- **MOON / вплив:** Той самий `relative_side`, що Coin X; окремий percentile проти шести інших та розкид за rolling 24h. У справжньому ранжуванні голос percentile не використовується. Роль: рейтинг Market Regime; дубль Coin X.
- **DIFFERENCE:** 7/7 повернень точно відповідають close-to-close, а не від open сесії. Напр. NEAR 8.2483% проти MEXC UTC day open 4.0016% на одному close; це не порівняння різних цін чи серверів.
- **FIX / TEST (офлайн):** Розвести local percentile / session return / dominance. Фікстури UTC rollover, сесія символу, нічиї, відсутнє джерело; не видавати MEXC UTC-контроль за інший trading session.

### 10. Advanced RSI · PARTIAL
- **ORIGINAL / SOURCE:** RSI, MA, різниця RSI−MA та її напрямок, 30/50/70, типи дивергенцій, опціональні смуги і MTF. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/advanced-rsi/)
- **MOON / вплив:** M5 close Wilder14 з локальним seed першої зміни=0, EMA5, гістограма, прискорення, напрям/крос і regular/hidden; окремо MFI. Використовує ту саму EMA5(RSI14), що Q/Mars. Роль: прямий Momentum Scalp.
- **DIFFERENCE:** Збіг знака і гістограми не встановлює seed, опціональний тип MA, BB та еквівалентність усіх плашок/TF. Параметри MOON не називати vendor defaults.
- **FIX / TEST (офлайн):** Перевірити RSI≈50 на плоскому вводі лише як локальну конвенцію, синтетичні стрибки/seed, крос у 30/70, і `known_at` півота. Не зараховувати 3 голоси як незалежні.

### 11. Heavy Delta · PARTIAL
- **ORIGINAL / SOURCE:** MA13/21, EMA50/200, order blocks, розходження delta/ціни, VWAP/AVG, символи OB і таблиця станів. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/heavy-delta/)
- **MOON / вплив:** На закритій M5 SMA13/21, EMA50/200, розрив скидає warm-up; 5 послідовних підтверджених M1 для actual_M5, знак абсорбції. Голос Heavy — поєднання dflow та OB, не є самою actual_M5. Роль: прямий Orderflow.
- **DIFFERENCE:** У 6/7 actual_M5 не підтверджено, хоча модуль має доступний локальний голос; не доведено тотожність визначень OB, WT/AVG, станів і маркерів.
- **FIX / TEST (офлайн):** Виділяти source для сигналу/actual5: нуль/відсутнє — різні. Тести gap→ще 200 M5 для EMA200, OB touch і свічка проти підтвердженої delta.

### 12. Advanced Open Interest · PARTIAL
- **ORIGINAL / SOURCE:** Напрями змін price/OI задають 4 квадранти open/close; lower-TF estimated volume дає окремий flow-контекст, не реєстр індивідуальних позицій. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/advanced-open-interest/)
- **MOON / вплив:** `oi_state()` окремо рахує чотири знаки; native tag/голос може залежати від потоку, окремо actual `tag_by_tape` і `flow_agrees`; 120s між знімками, не обов’язково chart-bar. Роль: прямий Orderflow; голос OI в readiness.
- **DIFFERENCE:** Базова таблиця знаків відтворюється 7/7, але це не підтвердження точних source/TF або активного відкриття шортів конкретними учасниками.
- **FIX / TEST (офлайн):** Фіксувати price/OI quadrant та flow separately; тести всіх 4 квадрантів, 0/NaN/None та незбіг меж. Не інтерпретувати відсутність M1 як протилежний потік.

### 13. Ultimate · PARTIAL
- **ORIGINAL / SOURCE:** MTF up/down volume, умовна delta, PVSRA, порівняння підтверджених і непідтверджених кросів, дивергенції. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/ultimate/)
- **MOON / вплив:** Виконавчий голос — majority знаків 14-барового OHLC-проксі на M1/M5/M15/H1/H4. Паралельна стрічка по MTF діагностична; PR48 відтинає префікс до розриву. Роль: прямий Orderflow.
- **DIFFERENCE:** Для M15/H1/H4 210/840/3360 хвилин необхідні, а верхня межа OBSERVATIONS=120. Actual M15+ не з’явиться і на довшому календарному запуску цього коду. Не помилка venue/мережі.
- **FIX / TEST (офлайн):** Показати документований structural no-coverage, не називати proxy фактичним. Якщо потрібна точна MTF — незалежні closed bucket із доказом 14 послідовних, лише офлайн до валідації. Тест пропусків/повноти/0 обсягу.

### 14. Waves · PARTIAL
- **ORIGINAL / SOURCE:** WaveTrend, signal, MoneyFlow, Extra MA, regular/hidden на wave/flow; таблиця M1/M5/M15/H1/H4/D1. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/waves/)
- **MOON / вплив:** Локальний HLC3, EMA10 центр і MAD, scale .015, EMA21 та EMA4 сигнал; M5 гроші = signed candle volume over 14 bars; окремо старші фрейми і consensus. Екстремум ±53, lookback confirmation 2. Роль: прямий Momentum Scalp.
- **DIFFERENCE:** У `research_v2.frames` п’ять, а не шість фреймів; немає D1. Знак money — OHLC оцінка, не реальна стрічка. Події і маркери не тотожні vendor alert.
- **FIX / TEST (офлайн):** Тест на рівну HLC3/нульовий dev; інверсний крос, MoneyFlow окремо, D1 → UNKNOWN. Валідація known_at, час closed MTF й власний preset.

### 15. Detector · PARTIAL
- **ORIGINAL / SOURCE:** Багатобіржовий total vs perp, поділ buy/sell, delta, MA/піки, маркери та таблиця. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/detector/)
- **MOON / вплив:** MEXC minutes: реальний парний spot/perp → total, якщо обидва валідні; окремо `side` за cumulative, рішення Sniper потребує локального cumulative та обсягу; фінальний валідний tape може вето. Роль: Sniper Entry; підтримка Orderflow.
- **DIFFERENCE:** Лише 3/7 мають paired volume у зрізі; діамант/timestamp агрегатора ≠ вітчизняний proxy-legacy. Важливо розділити діагностику та рішення.
- **FIX / TEST (офлайн):** Тести строгого спільного close, скінченності, одиниць base, перестановки buy/sell, суми total=perp+spot. Для відсутньої ноги → None.

### 16. Mars · PARTIAL
- **ORIGINAL / SOURCE:** RSI-based main MA, signal MA, різниця та крос; звичайні/приховані дивергенції, сильні/попереджувальні сигнали, MTF. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/mars/)
- **MOON / вплив:** Main=EMA5(RSI14(Close)); signal=EMA5(main); histogram=main−signal. M5 score за знаком різниці; 5 діагностичних TF з відсіканням розриву в PR48. Роль: прямий Momentum Scalp.
- **DIFFERENCE:** Числова тотожність гістограми всередині MOON не перевіряє точні пресети чи селекцію офіційних сигналів. Main повторює Q RSI й Advanced RSI MA.
- **FIX / TEST (офлайн):** Граничні кроси/розриви, взаємозалежність голосів і rank ablation; зберігати `source_family=rsi14_close` в аналізі, не міняти торгівлю.

### 17. Platinum · APPROXIMATION
- **ORIGINAL / SOURCE:** Широка конлюенція MA13/21, EMA50/200, OB, delta, хвиля, flow, RSI, D VWAP/AVG, master states та сигнали біля блоків. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/platinum/)
- **MOON / вплив:** Торговий знак — сума 7 локальних ознак (flow, trend, waves, Mars, RSI, Haze, денний VWAP); research score середній з 4 груп, додатково ціна проти 4 MA. Роль: ранг Breakout Expansion.
- **DIFFERENCE:** Багато голосів похідні від того ж RSI/flow; 7-голосний sign не є master state. Не встановлені оригінальні ваги/таблиця.
- **FIX / TEST (офлайн):** Показувати склад локального голосу, не підміняти master/OB-метки. Тести відсутньої групи, scale та осмисленого denominator, однофакторна абляція.

### 18. Seasonality Match · APPROXIMATION
- **ORIGINAL / SOURCE:** Рейтинг часових вікон з історії; optional delta/OI/обсяг/stables/basis/Zen, кількість спостережень. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/seasonality-match/)
- **MOON / вплив:** H1 close/open: Kyiv local weekday+hour, мін. 8; fallback all-hour у suite. Research exact weekday+hour, Wilson 95% для знака, mean/dispersion. Роль: рейтинг Market Regime, не тригер.
- **DIFFERENCE:** Не композит сезонних факторів вендора. Fallback і exact — різні вибірки; коротка історія та DST змінюють n.
- **FIX / TEST (офлайн):** Відображати method, n, timezone та asof. Фікстури переходу DST і заборона поточної незакритої H1. Для EV — окремий час поза вибіркою.

### 19. Doji · PARTIAL
- **ORIGINAL / SOURCE:** Мале тіло, опційні volume spike і delta flip, типи ґноту і пресети. Сигнал може стосуватися поточної або попередньої свічки. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/doji/)
- **MOON / вплив:** M5 |C−O|/(H−L)≤0.12; volume ≥1.3× попередніх 10; у research дві перевірені M5 на flip. Локальний ранжувальний side спирається на proxy/divergence. Роль: ранг Sniper/Momentum.
- **DIFFERENCE:** Є лише своя фіксована пресета; локальна active не доводить офіційний DOJI Bull/Bear. При нульовому діапазоні локальна div повертає 0; це окремий крайовий випадок.
- **FIX / TEST (офлайн):** Тести zero range/zero volume, стандартні різні форми / поточний або попередній бар, true/false/unknown Δ flip. Не оголошувати zero-range справжнім маркером.

### 20. MoniThor · PARTIAL
- **ORIGINAL / SOURCE:** До 9 ринків, нормований OI й обсяг відносно кожного ринку; опорні рівні ±1.2, без built-in alerts. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/monithor/)
- **MOON / вплив:** 7 активів MEXC, локальні Z, добуток і Z приросту OI за 120s; PR48 бере only adjacent real OI observations (відфільтровуючи M1 backfills). Роль: ранг Market Regime.
- **DIFFERENCE:** Різний universe і невідомий window виробника. Наступність зрізів важлива; малі n та 0 variance не дають обґрунтованих Z.
- **FIX / TEST (офлайн):** Тест separate return/level Z; вставлення M1 без OI, duplicate/gap/flat SD, `previous cutoff` і відсутність штучних alert. Не робити висновок з відсутніх пар як 0.

### 21. Zen · APPROXIMATION
- **ORIGINAL / SOURCE:** Окремі ZEN/GRAVITY/ANCHOR/ORBIT, pressure та confidence; permission/execute і кілька waiting states із власними alert. [Офіційний опис](https://wiki.zenalgo.com/docs/indicators/zen/)
- **MOON / вплив:** Локальний знак тренд+flow+Haze; просторовий проксі gravity = середнє наявних VWAP, σ та ATR-відстань з діапазоном; не замінює готовність Engine. Роль: ранг Five Elements.
- **DIFFERENCE:** Напр. LINK діагностично −63.30 ATR до mean anchors — не vendor confidence і не score ±5. Вендорська формула й mapping станів невідомі.
- **FIX / TEST (офлайн):** Явно не перетворювати ±ATR у ZEN шкалу/наказ на вхід. Тести зміни scale, відсутньої/рівної anchor, відокремлені permission/execute; exact composite UNKNOWN.

## Хендоф

1. Додати лише в research `source_family` та незалежний group ablation у `route_support`: порахувати base vs залишити один голос Coin X/Dominator, не видавати контроль двох точок за A/B. Зберігати весь порядок інших кандидатів, причини, початкові ризики/комісії/маржу й час; на 30/15/15 зрізах перевірити Net, ΔEV, PF, MDD. Без спільної доходності й покриття жоден production-поріг не схвалений.
2. Розвести назви `rolling24_relative` / `session_pct` / `dominance_observed` / `unavailable`; для Ultimate — `actual_ratio` / `proxy_ratio` / `insufficient_retention`. Не додавати біржових запитів і не зараховувати low-count як торгове підтвердження за замовчуванням.
3. Офіційний референс, якого бракує: `indicator_version, preset hash, exact TradingView symbol/exchange, chart and source TF, UTC source close, known_at, numeric fields/alerts, visible history start`. Дві незалежні серії: значення в момент закриття та повторний експорт тих же барів після надходження майбутніх. Порівняти пропуски, знак, крос, окремі маркери, timestamp, тільки потім похибку; не підганяти локальні константи до пари скріншотів. Закритий код, акаунт чи секрети не потрібні.
4. Відтворення: `git show ccfa6b5e1232da34da638ac7c71ef458d828b1c8:zenalgo_state.json > snapshot.json` з наявного checkout із runtime ref, потім `python3 -B core9_calibration.py snapshot.json --pr48 /path/to/detached/a1df023`. Хеш стану перевіряється до аналізу. Без `--pr48` — тільки незалежні емпіричні зрізи, без локальних identity checks. `--pr48` не дозволяє інший HEAD.
