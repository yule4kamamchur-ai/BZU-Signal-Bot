# MOON CORE9B — реєстр приймання

Стан 31.12.2026, 20:49 Київ. Активний `e36cbf7`; база інтеграції `d783a217` (Draft PR52), повний стек Draft PR48–52; PR51/52 основного розробника з'явились до передачі. Власна гілка `mike/moon-core9b-integration`. Підстави: [CORE9 Research](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a52fa710a53405c430c80f08b825dc5d4081508a/research/mike_core9/CORE9_REPORT.md), [HANDOFF](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/blob/a52fa710a53405c430c80f08b825dc5d4081508a/research/mike_core9/HANDOFF.md), [PR50](https://github.com/yule4kamamchur-ai/BZU-Signal-Bot/pull/50).

## Методика

Шість незалежних осей для кожного завдання: реалізація, тести, інтеграція, активація, живий PAPER, незалежна валідація. **Не підміняємо** відсоток готовності технічного коду прибутковістю або математичною відповідністю. Тести CI підтверджують тестований Draft, не його чинний runtime. PASS_RESEARCH означає відтворення конкретного обмеженого дослідження, а не готовність стратегії. Невиміряне = INSUFFICIENT, не 0. Усі 12 напрямів мають відкриті критерії приймання. Після дозволу активації потрібні правильний runtime SHA, два повні цикли, незмінна історія/позиції та фактичні торгові рішення; для статистичної оцінки потрібні достатні незалежні події.

| № | Напрям | Реалізація / свідчення | Тест | Незалежна валідація | Відкритий критерій |
|---|---|---|---|---|---|
| 1 | Real Delta / OI | PARTIAL: PR48–50: джерела, дедуплікація, час доступності | PASS_CI | INSUFFICIENT | Строгий M1/M5/Δ14/CVD, повнота OI, причинні ревізії після рестарту; після ON порівняти зі свідченнями 16 циклів |
| 2 | Setup Memory | PARTIAL: PR49: повторний дотик, receipt після відмови | PASS_CI | INSUFFICIENT | Одна послідовність серед 32 закриттів; перевірити шлях дотик → реакція → каскад → новий BBO → відкриття; 30/15/15 незалежних подій |
| 3 | Entry Blockers | PARTIAL: PR48/49 журнал; 2 262 receipts; 12 пізніх NO_STRUCTURE збігів | PASS_CI | INSUFFICIENT | Перевірити якісні альтернативи та реальну частку корисних/шкідливих відмов без підгонки; не називати модельні входи PAPER |
| 4 | Fast Execution | PARTIAL: PR49 локальна оптимізація, PR52 owner timing + 20 route-side fixture; runtime не активований | PASS_CI | FAIL_ACTIVE | 52.294 s між спостереженнями; 2–3 s реальні прямі перевірки через handoff і відкриття, не preview |
| 5 | 10 незалежних стратегій | PARTIAL: Нативні route audits; груповані фактори 229 immutable snapshots | PASS_RESEARCH | INSUFFICIENT | Власні causal умови, дійсні заміщення, незалежний rank/portfolio на достатній вибірці |
| 6 | Five Elements | PARTIAL: Оцінка п’яти факторів: 36/112 повний комплект | PASS_RESEARCH | INSUFFICIENT | Обидві гілки та часово синхронізовані реальні фактори; out-of-sample |
| 7 | Momentum | PARTIAL: Вікна 1/2/3/5: 180d M5 proxy, не фактична M1 tape+OI | PASS_RESEARCH | INSUFFICIENT | Синхронна M1+OI, витрати, незалежні часові відрізки, не markout-only |
| 8 | Market Regime | PARTIAL: PR49 теги; 16/16 одна BTC_UP_ALT_UP | PASS_CI | INSUFFICIENT | Достатня різноманітність trend/range/transition і незалежна оцінка |
| 9 | 21 моделі ZenAlgo | PARTIAL: 13 PARTIAL / 8 APPROXIMATION / 0 VERIFIED vendor originals | PASS_INTERNAL | INSUFFICIENT | Первинні офіційні формули/числа, прогрів, MTF, причинні маркери; без вигадування закритих формул |
| 10 | Position management | PARTIAL: PR50 terminal excursion/closed net; 23 STOP у базі | PASS_CI | INSUFFICIENT | Актуальна незмінність ledger, підтвердження покращення INVALIDATED/BE/Profit Lock; не змінювати SL/TP |
| 11 | Бектести | PARTIAL: PR50 causal bar-open and first valid; historical M5 360d, M1 ~43h | PASS_CI | INSUFFICIENT | Багатомісячна синхронна tape/OI/BBO відсутня; causal walk-forward, replacement і stress; усі припущення окремо |
| 12 | Графіки | PARTIAL: PR49 browser CI, PR50 decision timestamp/closed net fix | PASS_CI | INSUFFICIENT | Піксельна/еталонна звірка фактичного vendor origin, реальні події і dashboard після ON |

Для всіх 12: інтеграція тільки Draft/дослідження, **активації не було**, живий PAPER кандидата не перевірено.

## Прибутковість: frozen baseline (32 закриття, 16:08)

- Фактичний MOON: −24.369 USDT, WR 28.125%, PF 0.527, 12 різних ревізій; 0/32 входів на CORE8. Не прирівнювати змішану історію до якості поточного SHA.
- Фіксовані підвибірки доводять лише ефект вилучення на відомому наборі. Вилучення LONG_CLOSE SHORT прибирає 7 збиткових угод, але решта також збиткова. SHORT_ENTER + реальна від’ємна Delta: лише один із SHORT, немає статистичної сили.
- Ризик: портфель C модель +7.23 USDT, PF 1.36, але без одного переможця −5.54 USDT, два з трьох відрізків збиткові. Не перемикати слоти.
- Незалежне 30/15/15, walk-forward і витрати виконуються лише за достатньої синхронної історії, без припущення, що 360d M5 = 360d native trades. Підтверджені чисті технічні фікси відокремити від торгових гіпотез; комбінація змін, заміщення і істинний live P&L наразі UNKNOWN.
