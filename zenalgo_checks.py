"""Pre-geometry diagnostics. A branch is one route in one direction on one M1."""
LABELS={
 'zone_side':'Повернення ціни на потрібний бік рівня',
 'trend':'Тренд не узгоджений','breakout':'Немає пробою M5','vector':'Вектор не підтверджено',
 'pressure':'Дельта не підтримує напрямок','reverse':'Немає реакції на край діапазону',
 'div':'Немає дивергенції','slope':'Крутий зустрічний нахил','stack':'Бракує узгоджених VWAP',
 'value':'Немає реакції в зоні вартості','pull':'Немає відкату','shift':'Потік не змінився',
 'sniper':'Немає сесійного рівня з реакцією','bias':'Немає тренду або дивергенції',
 'detector':'Обсяг або дельта не підтверджує','release':'Немає виходу зі стиснення',
 'wave':'Імпульс слабкий','adx':'ADX не зростає, слабкий або DI проти',
 'level':'Немає реакції на рівень','channel':'Канал і тренд не підтверджують',
 'haze':'Хмара Haze не підтримує','avenger':'Avenger не підтримує',
 'cross':'Немає перетину Waves у цей бік','extreme':'Waves поза екстремумом',
 'mars':'Mars не підтримує','rsi':'RSI не підтримує','qqe':'Q не підтримує',
 'money':'Грошовий потік протилежний або нульовий','swing':'Немає реакції на структурну зону',
 'boxer':'Boxer не підтримує','control':'Control не підтримує','flow_zone':'Поза блоком або POC',
 'ultimate':'Ultimate не підтримує','oi':'OI не підтверджує','heavy':'Heavy Delta не підтримує',
 'regime':'Режим не узгоджений','coin':'Немає відносної сили','crypto':'Крипторинок не підтримує',
 'vein':'Ціна не з потрібного боку Golden Vein','di':'DI не підтримує','counter':'Рух за трендом'
}

def check(out, trace, name, family, zone, **tests):
    missing=[key for key,value in tests.items() if not value]
    if trace is not None:
        trace.setdefault(name,[]).append(dict(family=family,missing=missing))
    if not missing:
        out.append((name,family,zone))

def accumulate(counts,trace):
    for name,branches in trace.items():
        item=counts.setdefault(name,dict(checked=0,passed=0,branches={}))
        item['checked']+=1
        item['passed']+=int(any(not b['missing'] for b in branches))
        for b in branches:
            row=item['branches'].setdefault(b['family'],dict(checked=0,passed=0,missing={},sole={}))
            row['checked']+=1
            row['passed']+=int(not b['missing'])
            for key in b['missing']:
                for table in (['missing','sole'] if len(b['missing'])==1 else ['missing']):
                    row[table][key]=row[table].get(key,0)+1

def record(state,rows,now):
    log=state.setdefault('detectors',dict(start=now,latest={},counts={},unavailable=0))
    for symbol,d in rows.items():
        t=d.get('trigger_bar')
        sides=d.get('engine',{}).get('sides',{})
        if t is None or any(not sides.get(key,{}).get('checks') for key in ('1','-1')):
            log['unavailable']+=1
            continue
        if t<=log['latest'].get(symbol,-1):continue
        log['latest'][symbol]=t
        for key in ('1','-1'):
            accumulate(log['counts'].setdefault(key,{}),sides[key]['checks'])
