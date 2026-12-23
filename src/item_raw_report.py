"""物品原始資料（item_master_raw 的 raw，Wiki API 整筆）裡有哪些欄位：查「使用效果」（醫療筆、食物飲料…）與
「配件效果」（瞄具、槍口、彈匣…）能顯示哪些。

每一類列出：筆數、raw 的欄位（含第二層）出現幾筆、description_data 的名稱出現幾筆，再列幾筆範例
（中英名稱、有沒有中文說明、raw 裡跟效果有關的區塊原樣印出來）。

用法（api 容器裡，src/ 是 bind mount，不用重 build）：
    docker compose exec api python -m src.item_raw_report                       # 預設：消耗品＋武器配件
    docker compose exec api python -m src.item_raw_report FPS_Consumable Food   # 指定類型（item_master.type）
    docker compose exec api python -m src.item_raw_report --name "MedPen"       # 名稱含這些字的物品
    docker compose exec api python -m src.item_raw_report --samples 5           # 每類印幾筆範例（預設 3）
"""

import json
import re
import sys
from collections import Counter

from src.sc_zh import item_desc_zh

DEFAULT_TYPES = ['FPS_Consumable', 'Food', 'Drink', 'WeaponAttachment']
#: 不印出來的大欄位（跟效果無關、或太長）
SKIP = {'description', 'description_data', 'name', 'uuid', 'class_name', 'type', 'sub_type', 'manufacturer',
        'version', 'updated_at', 'created_at', 'web_url', 'link', 'images', 'shops', 'variants'}


def _short(v, n=400):
    text = json.dumps(v, ensure_ascii=False, default=str)
    return text if len(text) <= n else text[:n] + '…'


def report(types=(), name='', samples=3) -> list:
    filt = {'is_current': True}
    if name:
        filt['name'] = {'$regex': re.escape(name), '$options': 'i'}
    elif types:
        filt['type'] = {'$in': list(types)}
    groups: dict = {}
    from src.models import item_raw   # raw 另外存（item_master_raw）
    for d in item_raw.iter_docs(filt, {'name': 1, 'name_zh': 1, 'type': 1, 'sub_type': 1, 'class_name': 1, 'description_en': 1}):
        # 中文說明（翻譯包，見 sc_zh.item_desc_zh）
        d['description_zh'] = item_desc_zh(d.get('class_name') or '', d.get('description_en') or '')
        key = f"{d.get('type') or '—'}/{d.get('sub_type') or '—'}"
        groups.setdefault(key, []).append(d)
    out = []
    for key in sorted(groups):
        docs = groups[key]
        fields, desc_names = Counter(), Counter()
        for d in docs:
            raw = d.get('raw') or {}
            for k, v in raw.items():
                if v in (None, '', [], {}):
                    continue
                fields[k] += 1
                if isinstance(v, dict):
                    for k2, v2 in v.items():
                        if v2 not in (None, '', [], {}):
                            fields[f'{k}.{k2}'] += 1
            for row in raw.get('description_data') or []:
                if isinstance(row, dict) and row.get('name'):
                    desc_names[row['name']] += 1
        picks = []
        for d in docs[:samples]:
            raw = d.get('raw') or {}
            picks.append({
                'name': d.get('name'), 'name_zh': d.get('name_zh'), 'has_desc_zh': bool(d.get('description_zh')),
                'description': (d.get('description_zh') or d.get('description_en') or '')[:300],
                'description_data': raw.get('description_data') or [],
                'blocks': {k: v for k, v in raw.items() if k not in SKIP and v not in (None, '', [], {})},
            })
        out.append({'group': key, 'count': len(docs), 'fields': fields.most_common(),
                    'desc_names': desc_names.most_common(), 'samples': picks,
                    'desc_zh': sum(1 for d in docs if d.get('description_zh'))})
    return out


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    name, samples, types = '', 3, []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == '--name' and i + 1 < len(argv):
            name, i = argv[i + 1], i + 2
            continue
        if a == '--samples' and i + 1 < len(argv):
            samples, i = int(argv[i + 1]), i + 2
            continue
        types.append(a)
        i += 1
    for g in report(types or (() if name else DEFAULT_TYPES), name, samples):
        print(f"\n######## {g['group']}：{g['count']} 筆（有中文說明 {g['desc_zh']} 筆）")
        print('== raw 欄位（出現筆數）：' + '、'.join(f'{k}×{n}' for k, n in g['fields']))
        print('== 說明數值列 description_data 的名稱：' + ('、'.join(f'{k}×{n}' for k, n in g['desc_names']) or '（沒有）'))
        for s in g['samples']:
            print(f"-- {s['name']}（{s['name_zh'] or '—'}）中文說明：{'有' if s['has_desc_zh'] else '沒有'}")
            if s['description']:
                print(f"   說明：{s['description']}")
            if s['description_data']:
                print(f"   數值列：{_short(s['description_data'])}")
            for k, v in s['blocks'].items():
                print(f'   {k}：{_short(v)}')


if __name__ == '__main__':
    main()
