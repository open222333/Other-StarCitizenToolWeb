"""物品同名統計（待辦「物品資料庫同名重複」）：玩家看得到的現行物品裡，同名的有幾組、多出幾筆、哪些名稱最多。

用法（api 容器裡，src/ 是 bind mount，不用重 build）：
    docker compose exec api python -m src.item_same_name_report            # 先重跑物品的顯示整理再統計
    docker compose exec api python -m src.item_same_name_report --no-apply # 只統計
    docker compose exec api python -m src.item_same_name_report CF-227 CF-557   # 另外列出這幾個名稱的每一筆
"""

import sys
from collections import Counter

from src.models import visibility
from src.mongo import get_db


def report(top: int = 25) -> dict:
    col = get_db()['item_master']
    rows = list(col.find({'is_current': True, 'player_visible': {'$ne': False}}, {'name': 1, 'type': 1}))
    by_name = Counter((r.get('name') or '').strip() for r in rows)
    groups = {n: c for n, c in by_name.items() if c > 1}
    types = Counter()
    for r in rows:
        if groups.get((r.get('name') or '').strip()):
            types[r.get('type') or '—'] += 1
    hidden = Counter(r.get('player_hidden_reason', '').split('（')[0] for r in col.find(
        {'is_current': True, 'player_visible': False}, {'player_hidden_reason': 1}))
    return {
        'visible': len(rows), 'groups': len(groups), 'extra': sum(c - 1 for c in groups.values()),
        'top': sorted(groups.items(), key=lambda kv: -kv[1])[:top],
        'types': types.most_common(top), 'hidden_reasons': hidden.most_common(),
    }


def detail(name: str) -> list:
    return list(get_db()['item_master'].find(
        {'is_current': True, 'name': {'$regex': f'^{name}', '$options': 'i'}},
        {'name': 1, 'class_name': 1, 'type': 1, 'size': 1, 'tags': 1, 'player_visible': 1, 'player_hidden_reason': 1}))


def main(argv) -> int:
    if '--no-apply' not in argv:
        print('重新整理物品的顯示欄位：變動', visibility.apply('items'), '筆')
    r = report()
    print(f"\n玩家看得到的現行物品 {r['visible']} 筆；同名 {r['groups']} 組、多出 {r['extra']} 筆")
    print('\n同名最多的名稱：')
    for n, c in r['top']:
        print(f'  {c:>5}  {n}')
    print('\n同名物品的類型：')
    for t, c in r['types']:
        print(f'  {c:>5}  {t}')
    print('\n不顯示的原因（現行物品）：')
    for t, c in r['hidden_reasons']:
        print(f'  {c:>5}  {t}')
    for name in [a for a in argv if not a.startswith('--')]:
        print(f'\n「{name}」開頭的物品：')
        for d in detail(name):
            mark = '顯示' if d.get('player_visible') is not False else f"不顯示：{d.get('player_hidden_reason')}"
            print(f"  {d.get('name')} | {d.get('class_name')} | {d.get('type')} S{d.get('size')} | {mark}")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
