"""python3 -m research.entries6 zenalgo_state.json sample/core6.json > entries6.md"""
from collections import Counter,defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
import json,math,sys
from pathlib import Path


def fmt(x,n=3):
    if x is None:return '—'
    return f'{x:.{n}f}' if isinstance(x,float) else str(x)


def stamp(t):
    return datetime.fromtimestamp(t,ZoneInfo('Europe/Kyiv')).strftime('%d.%m %H:%M:%S')


def table(labels,rows):
    print('\n| '+' | '.join(labels.split('/'))+' |')
    print('|'+'---|'*len(labels.split('/')))
    for r in rows:
        assert len(r)==len(labels.split('/'))
        print('| '+' | '.join(map(str,r))+' |')
    print()


def audit(state,fills):
    closed=state['closed']
    pts=[];factors=[];costs=[];groups=defaultdict(list);counts=Counter()
    for i,p in enumerate(closed,1):
        k=p['symbol'];d=p['signal'];s=p['side'];z=d['zone'];px=p['entry']
        t=p['opened'];time=d['trigger_bar']+60
        snap=fills.get(k+'/'+str(t),{})
        if snap:assert snap['cycle']==p.get('entry_cycle',t)<=t
        rev=d.get('execution_review') or {};q=d.get('data_quality') or {}
        a=p.get('scenario') or {}
        raw=snap.get('delta');spot=snap.get('spot')
        ex=rev.get('at',q.get('execution_timestamp') or t)
        dx=max(0,z['lo']-px,px-z['hi'])*10000/px
        assert ex>=time
        if rev:assert rev['exchange']<=rev['received']<=rev['at']
        pts.append([i,stamp(t),k.split('_')[0],d['system']+' '+d['family'],'L' if s>0 else 'S',
            fmt(ex-time,1),fmt(rev.get('age_ms')),fmt(px,6),z['name']+' '+fmt(z['lo'],6)+'–'+fmt(z['hi'],6),
            fmt(dx,1),fmt(p['initial_sl'],6),fmt(p['tp'],6),fmt(p['net_rr'],2),fmt(p['risk'])])
        mtf=snap.get('mtf',{});eng=d['engine'];m=d['macro'];oi=d['oi']
        signs={1:'↑',0:'=',-1:'↓',None:'·'}
        flags=[]
        for label,v in [('BTC',m.get('btc')),('Δ1',raw),('Spot',spot)]:
            if v is not None and v*s<0:flags.append(label)
            groups[label+(' н/д' if v is None else ' проти' if v*s<0 else ' за' if v*s>0 else ' нуль')].append(p['net'])
        if rev:counts['review']+=1
        if snap:counts['snapshot']+=1
        if raw is not None:counts['delta']+=1
        if raw is not None and snap.get('proxy') is not None and raw*snap['proxy']<0:flags.append('Δ≠оц.')
        reasons=(d.get('entry_confirmation') or {}).get('reasons')
        if reasons:flags+=reasons
        basis=rev.get('basis') or (d.get('core') or {}).get('basis') or '—'
        groups['Вхід '+basis].append(p['net'])
        groups['Система '+d['system']].append(p['net'])
        factors.append([i,''.join(signs.get(mtf.get(x),'·') for x in ('H4','H1','M15','M5','M1')),
            d['trend']['regime'],str(m.get('tag','—'))+' '+signs[m.get('btc')],str(eng['long'])+' / '+str(eng['short']),
            oi.get('tag','—'),fmt(raw),fmt(spot),fmt(snap.get('count')),fmt(snap.get('coverage')),basis,
            a.get('execution_basis','—'),', '.join(flags) or '—'])
        gross=(p['exit']-px)*s*p['qty']
        assert math.isclose(gross-p['entry_fee']-p['exit_fee']-p['funding'],p['net'],abs_tol=1e-8)
        costs.append([i,stamp(p['closed']),p['reason'],fmt(p['exit'],6)]+[fmt(p.get(x),4) for x in
            ('mae','mfe','entry_fee','exit_fee','spread_cost','slippage_cost','funding')]+[fmt(gross,4),fmt(p['net'],4)])
    print('# MOON 6 · аудит закритих PAPER-угод\n')
    print(f"На {stamp(state['updated'])} Київ. Закрито {len(closed)}, сума Net {sum(p['net'] for p in closed):+.4f} USDT. "
          f"Зіставлено {counts['snapshot']} знімків при вході, {counts['delta']} підтверджених Δ1 і {counts['review']} записів ціни виконання. "
          "Порядок за журналом закриттів. Пропуски позначені рискою. Поля ранніх версій не відновлюються з майбутніх свічок.")
    print('\n## Виконання\n\nЛаг від закриття M1 до виконання у секундах. Без точної мітки взято час відкриття з округленням угору. Відстань поза зоною у базисних пунктах від ціни входу. Ретест міг бути раніше.')
    table('№/Київ/Актив/Система/Бік/Лаг/Вік BBO мс/Ціна/Зона/б.п./SL поч./TP/Net RR/Ризик',pts)
    print('## Ознаки в момент входу\n\nПослідовність напрямків закритих свічок H4, H1, M15, M5, M1. Крапка означає пропуск. Стрілка біля макро показує BTC. У стовпці розбіжностей BTC, Δ1 та Spot позначають протилежний напрямок. Δ≠оц. означає різні знаки фактичної і свічкової Delta. NO_TOUCH стосується журналу послідовності. Сам по собі цей запис не доводить хибність входу.')
    table('№/MTF/Тренд/Макро/L і S/OI/Δ1/Spot Δ/Угоди/Покриття/Основа/Сценарій/Розбіжності й пропуски',factors)
    print('## Фінансова звірка\n\nВитрати спреду і прослизання вже відображено в цінах. Для кожного запису перевірено Net = результат за цінами виконання мінус комісії обох сторін і funding зі знаком. MAE та MFE за наявними спостереженнями.')
    table('№/Київ/Вихід/Ціна/MAE/MFE/Fee вх./Fee вих./Спред/Прослиз./Funding/Gross/Net',costs)
    print('## Зрізи закриттів\n\nГрупи різних ознак перетинаються. Це опис спостережень. Причинність і робота фільтрів перевіряються окремо.')
    table('Ознака/N/WR %/EV/Net',[[k,len(v),fmt(100*sum(x>0 for x in v)/len(v),1),fmt(sum(v)/len(v)),fmt(sum(v))] for k,v in sorted(groups.items())])


if __name__=='__main__':
    data=json.loads(Path(sys.argv[2]).read_text())
    audit(json.loads(Path(sys.argv[1]).read_text()),data.get('fills',data))
