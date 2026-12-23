"""物品說明對不到中文的原因（sc_zh.item_desc_zh 查不到的物品）。

玩家看得到的現行物品、有英文說明但查不到中文的，分成：
  untranslated   翻譯包有 item_Desc<class_name> 這個條目，但沒有中文（只有英文，或中文跟英文一樣＝沒翻）
  key_differs    沒有 item_Desc<class_name>，但有 key 含這個 class_name 的說明條目（key 寫法不同，例如多了底線、後綴）
  other_prefix   英文說明在翻譯包裡找得到，但 key 不是 item_Desc 開頭（說明放在別類條目）
  text_differs   class_name 對不到、英文也對不到，但英文說明的開頭在 item_Desc* 裡找得到（Wiki 英文跟遊戲版本不同）
  missing        翻譯包完全沒有
每一類列出筆數、物品類型分佈、幾筆範例，順便算有幾筆 Wiki 自帶簡體中文（raw.description.zh_CN）可以補。

用法（api 容器裡，src/ 是 bind mount，不用重 build）：
    docker compose exec api python -m src.item_desc_report               # 統計＋每類 5 筆範例
    docker compose exec api python -m src.item_desc_report --samples 15  # 每類多看幾筆
"""

import sys
from collections import Counter, defaultdict

from src.models import translation as T
from src.sc_zh import item_desc_zh

REASONS = {
    'untranslated': '翻譯包有這個條目，但沒有中文',
    'key_differs': 'key 寫法不同（有含 class_name 的說明條目）',
    'other_prefix': '英文說明在別類條目裡',
    'text_differs': 'Wiki 英文跟遊戲版本不同（開頭對得到）',
    'missing': '翻譯包完全沒有',
}


def _cn(raw) -> str:
    desc = (raw or {}).get('description')
    return (desc.get('zh_CN') or '').strip() if isinstance(desc, dict) else ''


def _desc_index() -> list:
    """翻譯包所有 item_Desc* 條目：[(key, key_lower, en_norm)]（一次載進記憶體，逐筆比對不用每次查資料庫）。"""
    return [(d['_id'], d.get('key_lower') or '', d.get('en_norm') or '')
            for d in T._col().find({'key_lower': {'$regex': '^item_desc'}}, {'key_lower': 1, 'en_norm': 1})]


def classify(item: dict, index: list = None) -> tuple:
    """回傳 (原因, 線索)。線索是找到的 key 或文字，給人判斷。"""
    col = T._col()
    index = _desc_index() if index is None else index
    cls = (item.get('class_name') or '').strip().lower()
    en = (item.get('description_en') or '').strip()
    if cls:
        doc = col.find_one({'key_lower': f'item_desc{cls}'}, {'_id': 1})
        if doc:
            return 'untranslated', doc['_id']
        hit = next((key for key, kl, _ in index if cls in kl), None)
        if hit:
            return 'key_differs', hit
    if en:
        doc = col.find_one({'$or': [{'en_lower': en.lower()}, {'en_norm': T.normalize_english(en)}]}, {'_id': 1})
        if doc:
            return 'other_prefix', doc['_id']
        head = T.normalize_english(en)[:40]
        if len(head) >= 20:
            hit = next((key for key, _, n in index if n.startswith(head)), None)
            if hit:
                return 'text_differs', hit
    return 'missing', ''


def report(samples: int = 5) -> dict:
    from src.models import item_raw   # raw 另外存（item_master_raw）
    items = list(item_raw.iter_docs(
        {'is_current': True, 'player_visible': {'$ne': False}, 'description_en': {'$nin': [None, '']}},
        {'name': 1, 'class_name': 1, 'type': 1, 'description_en': 1}, ['description']))
    reasons, types, picks = Counter(), defaultdict(Counter), defaultdict(list)
    cn = Counter()
    matched = 0
    index = _desc_index()
    for it in items:
        if item_desc_zh(it.get('class_name') or '', it.get('description_en') or ''):
            matched += 1
            continue
        reason, clue = classify(it, index)
        reasons[reason] += 1
        types[reason][it.get('type') or '—'] += 1
        if _cn(it.get('raw')):
            cn[reason] += 1
        if len(picks[reason]) < samples:
            picks[reason].append({'name': it.get('name'), 'class_name': it.get('class_name'), 'type': it.get('type'),
                                  'en': (it.get('description_en') or '')[:160].replace('\n', ' '), 'clue': clue,
                                  'cn': _cn(it.get('raw'))[:60].replace('\n', ' ')})
    return {'total': len(items), 'matched': matched, 'reasons': reasons, 'types': types, 'samples': picks, 'cn': cn}


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    samples = 5
    if '--samples' in argv:
        samples = int(argv[argv.index('--samples') + 1])
    d = report(samples)
    miss = d['total'] - d['matched']
    print(f"== 有英文說明的物品 {d['total']} 個：對到中文 {d['matched']}，對不到 {miss}")
    print(f"   對不到的裡面，有 Wiki 簡體中文（zh_CN）可以補的：{sum(d['cn'].values())}")
    for key, label in REASONS.items():
        n = d['reasons'].get(key, 0)
        if not n:
            continue
        print(f"\n######## {label}（{key}）：{n} 個，其中有簡體中文 {d['cn'].get(key, 0)} 個")
        print('   類型：' + '、'.join(f'{t}×{c}' for t, c in d['types'][key].most_common(10)))
        for s in d['samples'][key]:
            print(f"-- {s['name']}｜{s['class_name']}｜{s['type']}")
            print(f"   英文：{s['en']}")
            if s['clue']:
                print(f"   線索：{s['clue']}")
            if s['cn']:
                print(f"   簡體：{s['cn']}")


if __name__ == '__main__':
    main()
