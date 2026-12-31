# CORE 9B — продовження Майком і командою

## Межі
Власниця передала завдання 31.12.2026 о 20:48 Київ після завершення ліміту головного розробника. Найновіша база **d783a217ca973211550932d2ea9d4666aabe99ab**, Draft PR52, містить CORE8.1 + CORE9A + PR50/51/52. PR51 (7f90f0b) та PR52 (d783a217) головного розробника виявлено окремо; внесені в цей стек без дублювання чи перезапису чужої роботи. PR51 містить наявний known_ms cutoff, family/UTC/retention diagnostics; PR52 extraction _admit та owner timing. Наш optional strict guard зберігає baseline #51 і при OFF. Правка тестів route_retry пройшла на _admit. Активний main **e36cbf707e3f763129a24cb88cfa55d947a65ed0**, не змінювати. Новий ізольований Draft, без мерджу або активації, без API біржі, без зміни рахунку, історії, 7 активів, стопів, плеча ×5, 2 слотів чи лімітів ризику 2–3/2.5/5 USDT.

## Відтворювані дефекти та виправлення
| Доказ red | Виправлення | Межі |
|---|---|---|
| `USED` top M5 winner блокував інструмент до поальтернативної перевірки; синтетичний Market owner | `MOON_USED_ROUTE_RETRY=true` default OFF: лише новіші native альтернативи того ж напрямку, точний int, існуючі гейти, одноразовий refresh | Історично 0 підтверджених втрачених входів; same-cycle close та risk cap незмінні |
| Q EMA100 доступна при 101 M5 / 87 прогрітих RSI; Ultimate H4 вимагає 3360 M1 при retention 120 | `MOON_INDICATOR_WARMUP_DIAGNOSTICS=1` default OFF: окремі діагностичні поля; 114 свічок, закритий contiguous prefix | Не змінює native голоси, не заявляє формулу ZenAlgo |
| PR50: corrected WS + candle known=302000 записує flow at 180000; primary #51 вже фіксує late known, але відсутній ключ вважає 0 | `MOON_CAUSAL_INTERMEDIATE_FLOW=1` default OFF: додатково відхиляє невідомий/невалідний час proof, зберігає cutoff #51 в OFF | Current scan sequence remains available; вплив пропуску історичних проміжних marks не виміряно |
| Nonterminal fast quote MFE4.3659 vs stored2.0218 (LONG), reverse SHORT аналогічно | Уточнити спостережений MFE/MAE на підтвердженому stop-upgrade | Net/ціни/SL/TP/protection незмінні; не повний tick excursion |
| Settlement 3600, opened3603, previous scan3598: до входу ±0.110 | Виключити pending funding строго до фактичного opened; next checked cursor prevents duplicates | Майбутній облік, не переписувати старі trades. 14/14 реальних funding events були коректні |

## Перевірка
Використовується реальний код exact PR52; первинна red→green локалізація на exact PR50 у локальному ізольованому checkout, детермінований fixture, без MEXC API. Red→green відтворено окремо. №6 незалежно перевірив MFE/MAE обидва напрямки, funding обидва напрямки й рівність на межі, часову перевірку проміжних flow і поточне підтвердження, Q warmup/prefix invariance, native owner route retry, same-cycle close і portfolio risk. Повний тест та hosted CI фіксувати на SHA кінцевого Draft, не на старій базі.

## Порядок увімкнення
Перші три прапорці OFF. Без окремої згоди не активувати навіть технічний Draft. У разі погодження: повторно перевірити exact head/CI/audit, зафіксувати живий стан і SHA, зберегти positions/closed/used і risk; два повних цикли та незалежні фактичні входи. Відкат прапорців або коду **без** відновлення старого стану. Прибутковість, фактичне покриття та реальні затримки не доведені цими тестами. Матриця: [READINESS.md](READINESS.md). 
