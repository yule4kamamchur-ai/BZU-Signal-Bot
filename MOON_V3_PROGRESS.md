# MOON V3 · стан перевірки PAPER

База [22e5e44](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/commit/22e5e449d271bb8d7b7e64957a7c06e14ed3458a) · тег [moon-v3-pre-22e5e44](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/tree/moon-v3-pre-22e5e44). Відкат стосується коду. Робочий леджер zenalgo-state зберігається окремо. Схема і фінансові правила без змін.

## Що виправлено

- 29.12.2026 о 22:06 Києва GitHub відхилив публікацію стану (commit_refs_rules). Останній успішний цикл 22:04:04, наступний після відновлення 22:56:02. Обидві позиції з початковими ідентифікаторами. Пропуск у швидких даних не відновлюється. Повторюємо запис того самого SHA до чотирьох спроб, зупиняємося при іншому parent. Автостворення порожнього леджера в робочих jobs заборонене.
- Шлях виконання Market → frames → analyze/evaluate → enrich → observe → повторна перевірка часу → size → позиція → advance/manage → journal → атомарний Git commit. Перенесено повторне використання геометрії у вибір плану. Ціна і ризик перевіряються окремо. Час рішення, відкриття і ключ циклу розділені.
- Відсутній OI та розриви M1 дають UNKNOWN. Tape та свічкова оцінка розрізняються. Поточний вхід і далі використовує свічкову оцінку потоку. Стрічка з покриттям потрібна для повної оцінки позиції.
- Журнал scenarios тримає одну поточну зону на монету, систему, сімейство і бік. TTL спостереження TV/CV/PBV 10/15/30 хв, підтвердження до 5 хв, буфер повторного тесту 0,25 ATR. Це гіпотези MOON. Виконання потребує повного чинного сигналу. Ознаки узгодженості зберігаються окремо для двох напрямків. Ваги в zenalgo_config.WEIGHTS складають 100 балів. Вони не оцінюють ймовірність.
- Переоцінка позиції на повному циклі використовує незмінну початкову гіпотезу з signal та окремий журнал причин. Старі відсутні поля залишаються порожніми. Розрахунок здоров’я не змінює стоп, ціль чи вихід.
- Швидкий спостерігач записує дотики і пропонує захисні події для перевірки єдиним власником. Немає незалежного швидкого відкриття. fastGapMs охоплює тільки сусідні підтверджені оновлення однієї позиції в межах запуску. Перерви між jobs не входять. Інтервал 2–3 с не доведений.
- На діаграмі додано залишок FVG, сценарій, інвалідацію, MFI до RSI, CVD до фактичної Delta. Нові шари не є повною візуальною відповідністю. Перевірки Chrome охоплюють 7 активів × 4 інтервали × 35 назв, перемикання панелей, масштаб, HA й помилки JS.

## Фактичний PAPER до змін

[Зріз о 22:04:04](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/commit/3f20a30ed8bfc1bff030a38f548a0bb62d269f06). Детектори рахують збіг на напрямок і цикл, не унікальні угоди. Відсоток виграшів, PF, Net, максимальна просадка та очікування стосуються PAPER. Просадка включає переоцінку відкритих позицій. Нульова вибірка не доводить нульове очікування.

|Система|Збіги|Відкрито зараз|Закрито|WR %|PF|Net USDT|MDD|EV|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|Avenger Flow|163|1|1|100|∞|3.1185|2.3895|3.1185|
|Breakout Expansion|2|0|0|—|—|0|0|—|
|Five Elements|34|0|1|0|0|-2.0717|3.6696|-2.0717|
|Market Regime|0|0|0|—|—|0|0|—|
|Momentum Scalp|0|0|0|—|—|0|0|—|
|Orderflow|59|1|2|50|1.4253|0.9131|3.3907|0.4565|
|Sniper Entry|37|0|0|—|—|0|0|—|
|Starter|52|0|1|100|∞|0.0535|2.109|0.0535|
|Swing Map|33|0|0|—|—|0|0|—|
|Trend Rider|40|0|0|—|—|0|0|—|

## Незалежне відтворення

[240 циклів, звіт A/B/C/D](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/actions/runs/52612168293/artifacts/18182597606) · python3 -m research.moon_v3 3f20a30ed8bfc1bff030a38f548a0bb62d269f06 replay за наявності 240 комітів стану. Серед 1 680 спостережень 1 140 без достатньої стрічки, 3 з розбіжністю обсягу, 537 пройшли звірку. Ще 1 відхилено за відхиленням ціни. Книги систем окремі. Ціни виконання наближені за доступним спредом, комісіями, funding і проковзуванням. Хронологічні частини 60/20/20 закривають облік окремо, тому позиції через межу не входять у суму закриттів частин.

A — 50/8, B — без балів, C — додатковий дозвіл за фактичною Delta, D — без балів лише в ALIGNED. Дозвіл режиму однаковий. Тому це не повна незалежність. Нижче кількість закриттів та Net USDT.

|Система|A|B|C|D|
|---|---|---|---|---|
|Five Elements|0 / 0|2 / 2.2723|2 / 2.1391|0 / 0|
|Avenger Flow|2 / 3.1185|2 / 3.1185|2 / 3.1185|2 / 3.1185|
|Sniper Entry|1 / -2.144|1 / -2.144|1 / -2.144|1 / -2.144|
|Breakout Expansion|0 / 0|0 / 0|0 / 0|0 / 0|
|Market Regime|0 / 0|0 / 0|0 / 0|0 / 0|
|Starter|2 / -2.133|2 / -2.133|2 / -2.133|2 / -2.133|
|Trend Rider|0 / 0|0 / 0|0 / 0|0 / 0|
|Momentum Scalp|0 / 0|0 / 0|0 / 0|0 / 0|
|Swing Map|0 / 0|0 / 0|0 / 0|0 / 0|
|Orderflow|3 / -2.1241|3 / -2.1241|3 / -2.1241|3 / -2.1241|

Жодна система не досягла 20 закриттів. Не послаблювати 50/8 за цими результатами. Потрібні нові незалежні періоди. Bootstrap, вибір порогів та фінансові висновки передчасні.

За 64 послідовні зрізи 19:58:03–22:04:04 отримано 448 спостережень, 173 з реальною Delta. 896 перевірок системи за обома напрямками. 23 спостереження екстремуму Waves, 24 з |tilt| ≤ 0,055, перетин порожній. Це повторні спостереження M5. Жоден із варіантів 1/2/3/5 закритих M5 на цій ділянці не утворив повного імпульсу. Базовий Momentum вже бачить останні три значення Waves, але вимагає одночасного перетину, Mars, RSI, Q, грошей і реакції. Новий журнал зберігає окремі моменти екстремуму, перетину, MFI, Mars і таймінгу. Експеримент не відкриває угод.

[Market Regime](https://zenalgo.com/trading-systems/system/market-regime) за описом є контекстом для експозиції. У MOON існують самостійний тригер та оцінка ризику. Для окремого порівняння цих функцій потрібні подальші спостереження. [Five Elements](https://zenalgo.com/trading-systems/system/five-elements) описує повторний аналіз після входу. [Momentum Scalp](https://zenalgo.com/trading-systems/system/momentum-scalp) передбачає придатний канал і впорядковані події.

## Реєстр і першоджерела

Статус є оцінкою доступного наближення у цьому зрізі. ADAPTED не означає рівності закритих формул. Усі рядки мають перевірку реєстру та перемикання у Chrome. Участь означає прямий внесок або бали ранжування згідно з ROUTE_MODULES. Grid і ABC визначають геометрію без додаткового голосу. Супровід використовує також похідні від структури і режиму.

|Модуль і джерело|Статус|Системи|Супровід|Роль та обмеження|
|---|---|---|---|---|
|[Five Elements](https://wiki.zenalgo.com/docs/indicators/five-elements/)|PARTIAL|Five Elements|оцінка|ваги готовності|
|[Engine](https://wiki.zenalgo.com/docs/indicators/engine/)|PARTIAL|Five Elements|оцінка|сукупний бал 50/8|
|[Avenger](https://wiki.zenalgo.com/docs/indicators/avenger/)|ADAPTED|Avenger Flow, Trend Rider|—|дві EMA, не повна реалізація|
|[Boxer](https://wiki.zenalgo.com/docs/indicators/boxer/)|PARTIAL|Breakout Expansion, Swing Map|—|межі тижня й місяця|
|[Delta](https://wiki.zenalgo.com/docs/indicators/delta/)|PARTIAL|Five Elements, Avenger Flow, Orderflow|оцінка|M1 proxy у сигналі, tape в оцінці|
|[Channel](https://wiki.zenalgo.com/docs/indicators/channel/)|ADAPTED|Breakout Expansion, Starter, Trend Rider|оцінка|нахил та рівні|
|[Grid](https://wiki.zenalgo.com/docs/indicators/grid/)|ADAPTED|Starter, Swing Map|—|проєкція XAB|
|[ABC](https://wiki.zenalgo.com/docs/indicators/abc/)|ADAPTED|Starter, Swing Map|—|цілі проєкції|
|[Squeeze](https://wiki.zenalgo.com/docs/indicators/squeeze/)|PARTIAL|Breakout Expansion|—|стиснення та базис|
|[Bender](https://wiki.zenalgo.com/docs/indicators/bender/)|PARTIAL|Avenger Flow, Sniper Entry|—|тільки MEXC, sweep дослідницький|
|[Multiverse](https://wiki.zenalgo.com/docs/indicators/multiverse/)|ADAPTED|Avenger Flow|—|доступні прив’язки|
|[Ranger](https://wiki.zenalgo.com/docs/indicators/ranger/)|ADAPTED|Trend Rider|—|смуги значення|
|[Golden Vein](https://wiki.zenalgo.com/docs/indicators/golden-vein/)|ADAPTED|Avenger Flow, Market Regime|оцінка|середнє доступних VWAP, не точні ваги|
|[Q](https://wiki.zenalgo.com/docs/indicators/q/)|PARTIAL|Momentum Scalp|—|QQE-подібний розрахунок|
|[Control](https://wiki.zenalgo.com/docs/indicators/control/)|PARTIAL|Breakout Expansion, Swing Map|—|попередні профілі|
|[Coin X](https://wiki.zenalgo.com/docs/indicators/coin-x/)|PARTIAL|Market Regime|—|відносно BTC, без ринкової капіталізації|
|[Dominator](https://wiki.zenalgo.com/docs/indicators/dominator/)|ADAPTED|Market Regime|—|ранг серед альткоїнів, проксі|
|[Advanced RSI](https://wiki.zenalgo.com/docs/indicators/advanced-rsi/)|PARTIAL|Momentum Scalp|—|M5 RSI і MFI, без закритої формули|
|[Heavy Delta](https://wiki.zenalgo.com/docs/indicators/heavy-delta/)|PARTIAL|Orderflow|оцінка|поглинання за наявності стрічки|
|[Crypto Trend](https://wiki.zenalgo.com/docs/indicators/trend/)|PARTIAL|Market Regime, Orderflow|оцінка|кошик із 7 активів і BTC/ETH|
|[Sessions](https://wiki.zenalgo.com/docs/indicators/sessions/)|ADAPTED|Sniper Entry|—|сесійні межі|
|[Advanced Open Interest](https://wiki.zenalgo.com/docs/indicators/advanced-open-interest/)|ADAPTED|Five Elements, Orderflow|оцінка|зміна між зрізами, не позиції окремих учасників|
|[Haze](https://wiki.zenalgo.com/docs/indicators/haze/)|ADAPTED|Trend Rider|—|зсунутий канал|
|[Ultimate](https://wiki.zenalgo.com/docs/indicators/ultimate/)|PARTIAL|Orderflow|—|свічкова Delta|
|[Waves](https://wiki.zenalgo.com/docs/indicators/waves/)|PARTIAL|Momentum Scalp|оцінка|M5, послідовність дослідницька|
|[Detector](https://wiki.zenalgo.com/docs/indicators/detector/)|PARTIAL|Sniper Entry, Orderflow|—|тільки парні MEXC|
|[Mars](https://wiki.zenalgo.com/docs/indicators/mars/)|PARTIAL|Momentum Scalp|—|згладжений RSI|
|[Levels](https://wiki.zenalgo.com/docs/indicators/levels/)|ADAPTED|Sniper Entry, Starter|—|свіжість історичних рівнів|
|[ADX](https://wiki.zenalgo.com/docs/indicators/adx/)|ADAPTED|Starter, Trend Rider, Swing Map|—|Wilder + DI|
|[Platinum](https://wiki.zenalgo.com/docs/indicators/platinum/)|PARTIAL|Breakout Expansion|—|агрегація локальних голосів|
|[Seasonality Match](https://wiki.zenalgo.com/docs/indicators/seasonality-match/)|PARTIAL|Market Regime|—|вибірка за годиною і днем|
|[Doji](https://wiki.zenalgo.com/docs/indicators/doji/)|PARTIAL|Sniper Entry, Momentum Scalp|—|розмір тіла й обсяг|
|[MoniThor](https://wiki.zenalgo.com/docs/indicators/monithor/)|PARTIAL|Market Regime|—|OI кошика|
|[Swing Volume Profile](https://wiki.zenalgo.com/docs/indicators/swing-volume-profile/)|ADAPTED|Swing Map|—|профіль від свінга|
|[Zen](https://wiki.zenalgo.com/docs/indicators/zen/)|PARTIAL|Five Elements|—|локальна композиція|

Доступ до 14 [відео каналу](https://www.youtube.com/@ZenAlgo/videos) обмежено локально збереженими описами. Зображення, звук, субтитри й актуальність переліку не підтверджені. [1OHQzZtKoVg](https://www.youtube.com/watch?v=1OHQzZtKoVg) · [xq1ZzO1j580](https://www.youtube.com/watch?v=xq1ZzO1j580) · [a24IHZCx_J4](https://www.youtube.com/watch?v=a24IHZCx_J4) · [ExN7vwT69uY](https://www.youtube.com/watch?v=ExN7vwT69uY) · [E1ZirdBZm6I](https://www.youtube.com/watch?v=E1ZirdBZm6I) · [LV7V-iaWoZo](https://www.youtube.com/watch?v=LV7V-iaWoZo) · [WJqkY-YZUtg](https://www.youtube.com/watch?v=WJqkY-YZUtg) · [2yiq518Ty0w](https://www.youtube.com/watch?v=2yiq518Ty0w) · [WWgiXXvpY-U](https://www.youtube.com/watch?v=WWgiXXvpY-U) · [4gw_JUsZuT0](https://www.youtube.com/watch?v=4gw_JUsZuT0) · [e-CTbe3_V8U](https://www.youtube.com/watch?v=e-CTbe3_V8U) · [gqdJc1e3gnE](https://www.youtube.com/watch?v=gqdJc1e3gnE) · [K2y4Mc4d4L8](https://www.youtube.com/watch?v=K2y4Mc4d4L8) · [3AE92FexeEA](https://www.youtube.com/watch?v=3AE92FexeEA).

Apex, Inspector та Zero Gravity залишаються UNKNOWN як окремі алгоритми. Для завершення потрібні довші синхронні архіви, перевірка альтернатив виходу, незалежних правил, швидких входів та додаткових графічних шарів. Усі фінансові зміни виходу вимагають окремого погодження.

## Після активації

На перших трьох циклах d6c3285 о 23:04:29, 23:06:29, 23:08:29 було 504 перевірки напрямків і сімейств, 4 повні сигнали Avenger Flow, 0 планів. На всіх чотирьох SHORT ціна була вище межі повернення. Код помилково позначав відсутність плану як NO_STRUCTURE. Відтепер ZONE_SIDE означає, що ціна ще не повернулася, а NO_STRUCTURE залишається для відсутньої геометрії. Попередня історія не переписується.

На опублікованій сторінці обидва хости MEXC відмовляють браузеру в доступі через CORS. Після двох мережевих помилок браузер робить паузу 60 с. WS і збережені зрізи PAPER залишаються окремими джерелами. Пауза не стосується серверного PAPER.

[Додатковий незалежний тест ролі Market Regime й вікон Momentum](research/regime_v3.md) виконаний на іншому збереженому зрізі. Періоди можуть перетинатись. Висновків про перевагу немає.

## 30.12.2026 · MOON FINAL · PAPER

База 6fcda60, резервна гілка backup/moon-final-6fcda60, тег moon-final-pre-6fcda60 встановлюється під час scan. Відкат лише коду зі збереженням поточного zenalgo-state. Порогів, балансу та механіки виходів не змінено.

- Виміри угод звіряються з обсягом M1. REST та WS не додаються між собою. При розбіжності знаків двох якісних джерел або конфлікті ID підтвердження відсутнє. Поріг залишено 10 угод і 95% покриття. Окрема статистика `funnel_v3.tape_counts` за активами.
- Збережений свічковий голос не підтверджує нову послідовність. Підтвердження OI використовує фактичну Delta без пропусків за наближеним інтервалом між зрізами OI. Стан позиції UNKNOWN при неповному покритті, крім явного порушення інвалідації. Вихід за оцінкою стану не активований.
- Реєстр містить 35 модулів. Наведені вище статуси стосуються відповідності відкритим описам. Окремий математичний шар research_v2 має інше охоплення. Додано паралельні оцінки Engine за фактичним потоком, відстані Boxer та Control в ATR, баланс ширини Crypto Trend, фактичний Ultimate на повних вікнах M1/M5. Heavy Delta зберігає останню закриту M5, якщо наступна M1 неповна. Довгі вікна без стрічки залишаються порожніми.
- Нові лічильники independent_plan, common_plan та watch_ready рахують спостереження гілок від verified_since. Перші два порівнюють економічні плани з однаковим фільтром режиму до та після 50/8. Це не кількість виконань.
- Спостерігач стежить за всіма зонами вільних активів, прив'язує дотики та інвалідації до setup_id. Для готових планів перевіряє свіжі bid/ask, межі, слоти, ризик, маржу та чисту економіку через штатне size. PRICE_OK не створює позиції. Швидкі входи, заміна сигналу на tape_score та скасування 50/8 не активовані. Виконання залишається за єдиним власником PAPER на повному циклі зі свічковою оцінкою. fullGapMs включає перерву за наявності попередньої підтвердженої позначки тієї самої позиції. При втраті watch-файлу наскрізний вимір неможливий.

### Заморожена перевірка

[142 цикли, результати за системами та часовими частинами](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/actions/runs/52661245244/artifacts/18202584351). Відтворення через python3 -m research.final_v3 6b213d90895ac779155da5b2ff1949cc0878a28e cache з історією гілки стану. На 994 зрізах 266 пройшли звірку, 68 знаків Delta протилежні оцінці за свічкою, 728 без якісної стрічки. Ще 1 відсіяно за зміщенням ціни. Когорта memory використовує старий запис послідовності та фактичний потік на момент рішення, тому не доводить нову схему OI. У кожному з чотирьох варіантів Avenger Flow, Swing Map і Trend Rider отримали по 1 закриттю +3,726 USDT в окремих книгах. Ці результати не підсумовувати. Інші сім систем без закриттів. Режим A/C по 1 закриттю, B без закриттів. Вибірки для калібрування немає.

| Причина | Всього | TP раніше | SL раніше | Без розв'язки | Немає плану |
|---|---:|---:|---:|---:|---:|
| ZONE_SIDE |45|0|0|0|45|
| NET_RR |39|2|3|34|0|
| SLOTS |27|0|2|25|0|
| READINESS |14|0|1|13|0|
| NO_STRUCTURE |13|0|0|0|13|
| OCCUPIED |8|3|1|4|0|
| REGIME |5|2|0|3|0|

Перше досягнення фіксованих рівнів за повними M1 після рішення до кінця вибірки. Це діагностика без моделювання угоди, не PnL. Для двох завершених позицій оцінка при першому AT_RISK відрізнялась від фактичного результату на +0,496 та −10,209 USDT. Підстав закривати за цим станом немає.

[Історія MEXC, до 30.12 00:00 UTC](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/actions/runs/52661557153/artifacts/18204265855). Відтворення через python3 -m research.momentum_history 1798596698. Сім інструментів, окремий день прогріву, без прогалин. Розрахунок за послідовним рядом M5 і нахилом M15. Вікна вкладені. Реакція ціни, Q, OI, потік і виконання тут не перевірялись.

| Днів | M5 | Екстремуми | З них у пласкому каналі | 1 | 2 | 3 | 5 свічок |
|---|---:|---:|---:|---:|---:|---:|---:|
|30|60480|11395|1656|53|77|98|108|
|90|181440|34330|5903|184|256|319|368|
|180|362880|64949|11129|354|511|619|716|

Потрібні довші синхронні ряди угод, OI і котирувань. Частота моментуму не доводить фінансової переваги. Оригінальні закриті формули не верифіковані.

### 30.12 · контроль позицій під час повного аналізу

База 4b7cb08, резервна гілка backup/moon-scan-4b7cb08, тег moon-scan-pre-4b7cb08. Зафіксовано паузи 19,767 і 20,569 с між основними спостерігачами о 04:32 за Києвом. У continue-paper за 9 секунд до межі запускається тимчасова підписка на MEXC BBO лише для відкритих позицій. Обмеження 45 секунд після межі, до 1200 записів, без REST. При запуску наступного спостерігача підписка завершується. Немає запису в торговий леджер із допоміжного процесу.

- На свіжих котируваннях оцінюється захист копії позиції. У наступну перевірку потрапляють лише спостереження після нового ринкового зрізу для тієї самої позиції та сторони. Дані пропускаються через штатні observe, verified і reconcile, включно з правилом неоднозначної свічки. Перший запуск, зміна власника, перехід години або збій потоку можуть залишити прогалини.
- scanChecks показує число повторно перевірених котирувань, scanEvents — запропоновані захисні події. fullGapMs вимірює проміжки за часом спостереження. unbufferedHandoffMs окремо показує паузу до поточного потоку. maxReplayDelay показує найбільшу затримку повторного розрахунку в мс. Час остаточної публікації угоди залежить від основного циклу. Гарантії виконання за 2–3 с немає.
- 93 тести Python, перевірка спостерігача, локальна інтеграція на синтетичному BBO і smoke дашборда. Нових правил входу або виходу не додано.

### 30.12 · потік та пам'ять між циклами

База 9272b07, гілка backup/moon-flow-9272b07, тег moon-flow-pre-9272b07. [Зіставлення 10 систем, сім моделей і причини відмов](research/flow_results.md).

Збережена зона враховує закриту проміжну M1 після створення сетапу. У цей крок не передаються пізніший OI, рішення про вхід, ATR чи нові ваги. Проміжний крок не виконує угод. Коли немає стрічки, свічкова оцінка більше не записується як зустрічна фактична Delta під час оцінки позиції.

flow_audit окремо зберігає результат виконання та причини відсутності підтвердження для економічно допустимих планів. Дашборд показує до трьох останніх планів на вибраному активі та дослідницькі вікна 1/2/3/5 хв. Перевіряється кожна хвилина окремо, дублі або конфлікти джерел не приймаються. Вимір відхиляється, якщо неврахований обсяг може змінити знак Delta. Пулінг малих хвилин використовується лише в дослідженні. Чинний поріг 10 угод на M1 збережено. У базовій моделі не замінено свічкового голосу і не ввімкнено автономні швидкі входи.
