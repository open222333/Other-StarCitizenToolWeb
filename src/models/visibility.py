"""遊戲資料「是否在玩家頁面顯示」（藍圖、任務、礦床、礦物、採礦地點、艦船、地點、物品）。

每個資料庫的文件上有這幾個欄位（只有同步後的整理步驟 apply() 會寫，mapper 不輸出，
所以重新同步不會蓋掉）：

  - player_visible_auto：自動判斷（名稱明顯是佔位／開發中的、物品是船體內建零件 → False）
  - player_hidden_reason：自動判斷成不顯示的原因（顯示用）
  - player_visible_override：後台手動設定 True／False，None = 跟著自動判斷
  - player_visible：實際結果 = override ?? auto

手動設定另外存在 player_visibility collection（_id = "<資料庫>:<id>"），apply() 每次
從那裡讀回來，就算主檔被整個重建也不會遺失。

礦物沒有自己的 collection（從礦床成分彙整，見 MiningView.vue），只存手動設定，
查詢時用 minerals_state() 算。

玩家端查詢一律用 hidden_filter()（player_visible != False），還沒整理過的舊資料
沒有這個欄位 → 照常顯示。
"""

import re
from datetime import datetime
from typing import Optional

from pymongo import UpdateOne

from src.mongo import get_db

OVERRIDE_COLLECTION = 'player_visibility'

#: 資料庫 key → (顯示名稱, collection, 名稱欄位)；collection 是 None 的是彙整出來的（礦物）
DATASETS = {
    'blueprints':       ('藍圖', 'blueprint_master', 'name'),
    'missions':         ('任務', 'mission_master', 'title'),
    'mining_deposits':  ('礦床', 'mining_deposit_master', 'deposit_name'),
    'minerals':         ('礦物', None, 'resource_name'),
    'mining_locations': ('採礦地點', 'mining_location_master', 'location_name'),
    'vehicles':         ('艦船', 'vehicle_master', 'name'),
    'locations':        ('地點', 'starmap_master', 'name'),
    'items':            ('物品', 'item_master', 'name'),
    'factions':         ('勢力', 'faction_master', 'name'),
    # 商品：後台「商品資料庫」（UEX 商品 uex_commodities，_id＝UEX id 字串）；玩家頁的貨物選單、商品購買地點用
    'commodities':      ('商品', 'uex_commodities', 'name'),
}

#: 同步項目（src/models/sync_schedule.py 的 SYNC_JOBS）→ 同步完要重新整理的資料庫
SYNC_JOB_DATASETS = {
    'blueprints': ['blueprints'],
    'missions': ['missions'],
    'mining': ['mining_deposits', 'mining_locations'],
    'vehicles': ['vehicles'],
    'locations': ['locations'],
    'items': ['items'],
    'factions': ['factions'],
    # 物品：「與 Wiki 同名」的補充物品要看 UEX 售價，價格更新後重新判斷
    'uex': ['commodities', 'items'],
}

# ── 自動判斷 ─────────────────────────────────────────────────────

#: (regex, 原因)。比對的是英文名稱；順序 = 優先顯示的原因
_UNFINISHED = [
    (r'^\s*$', '沒有名稱'),
    (r'<=.*=>', '佔位文字'),
    (r'\bplace\s*holder\b|\bplaceholder', '佔位文字'),
    (r'\buninitiali[sz]ed\b', '佔位文字'),
    (r'^@|^loc_', '未翻譯的文字代碼'),
    (r'\[\s*(ph|wip|tbd|todo|test|dev|unused|temp)\s*\]', '開發中標記'),
    (r'^\s*ph[\s_:\-]', '開發中標記'),
    (r'\b(wip|tbd|todo)\b', '開發中標記'),
    (r'work\s*in\s*progress|in\s+development|coming\s+soon', '開發中標記'),
    (r'do\s*not\s*use|\bdnu\b|\bnot\s+used\b|\bunused\b|\bdeprecated\b|\bobsolete\b', '停用標記'),
    (r'\b(test|testing|debug|dummy|temp)\b|(^|_)(test|debug|dummy|temp)(_|$)', '測試用'),
    (r'^[A-Za-z0-9]+(_[A-Za-z0-9]+)+$', '內部代碼（不是顯示名稱）'),
]
_UNFINISHED_RE = [(re.compile(p, re.IGNORECASE), reason) for p, reason in _UNFINISHED]

#: 內部代碼（藍圖 key、礦床 key、任務 debug_name、艦船 class_name）裡的測試／範本標記。
#: 代碼本來就是底線連起來的英文，所以只看這幾個字，不套用上面的「內部代碼」規則。
_KEY_UNFINISHED_RE = re.compile(
    r'(^|_)(test|testing|template|debug|dummy|temp|placeholder|wip|unused|deprecated|dnu)(_|$)', re.IGNORECASE)

#: 資料庫 → 要另外檢查的代碼欄位
_KEY_FIELDS = {
    'blueprints': 'key', 'mining_deposits': 'key', 'missions': 'debug_name', 'vehicles': 'class_name',
    'items': 'class_name',
}


#: 物品類型：船體內建零件（綁在特定船上、不會在商店出現、也不能拆下來放倉庫）→ 玩家頁不顯示。
#: 後台仍可以逐筆手動改回顯示。
BUILTIN_ITEM_TYPES = frozenset({
    'Turret', 'FlightController', 'FuelTank', 'QuantumFuelTank', 'Armor', 'SelfDestruct',
    'MainThruster', 'ManneuverThruster', 'FuelIntake', 'WeaponDefensive',
})

#: 物品類型：船上內裝（座椅、床、螢幕、控制台、門、燈、按鈕…），跟著船、不能單獨買賣，
#: 同名的一大堆（「Seat」、「TRGT. STATUS」、「SHIELDS」…）→ 玩家頁不顯示。後台仍可以逐筆手動改回顯示。
SHIP_INTERIOR_TYPES = frozenset({
    'Seat', 'SeatAccess', 'SeatDashboard', 'Bed', 'Display', 'Door', 'Button',
    'DockingCollar', 'LifeSupportVent', 'WheeledController', 'StatusScreen',
})
#: 船上內裝的名稱（類型是 Misc／Container 這種太廣的，用名稱判斷）
_INTERIOR_NAME_RE = re.compile(r'^\s*(personal\s+storage|access|seat|bed|bunk)\b', re.IGNORECASE)
_INTERIOR_NAME_TYPES = frozenset({'Misc', 'Container', 'Cargo', 'Usable'})

#: 點防禦砲塔用的武器（例如 KLWE_LaserRepeater_PDC_S2，名稱跟一般版一樣）
_PDC_RE = re.compile(r'(^|_)pdc(_|$)', re.IGNORECASE)

#: 遠景低模：主力艦遠距離顯示用的低面數模型（例如 BEHR_LaserCannon_S7_LowPoly），名稱跟本體一樣
_LOWPOLY_RE = re.compile(r'(^|_)lowpoly(_|$)', re.IGNORECASE)
#: 船用武器（WeaponGun）這個尺寸以上是主力艦武器：玩家買不到也拆不下來（M9A 等一整批同名的變體）
CAPITAL_WEAPON_SIZE = 7


def unfinished_reason(name) -> Optional[str]:
    """名稱明顯是佔位／開發中／測試用的 → 原因；看起來正常回 None。"""
    text = name if isinstance(name, str) else ''
    for pattern, reason in _UNFINISHED_RE:
        if pattern.search(text):
            return reason
    return None


def option_visible(*names, hidden=frozenset(), doc_id=None) -> bool:
    """玩家頁篩選選項能不能列：名稱（可給好幾個，例如廠商名稱與代碼）都不是佔位文字，
    給了 doc_id 時也不在 hidden（呼叫端先取一次 hidden_ids(資料庫)）裡。艦船、物品的廠商、任務的勢力選項共用。"""
    if any(unfinished_reason(n) for n in names):
        return False
    return doc_id is None or doc_id not in hidden


def ship_only(doc: dict, ctx: Optional[dict]) -> Optional[str]:
    """這個物品是不是某艘船專用的版本 → 船名（看不出來回 None）。

    - tags 只有船的標籤（例如 CF-557 的 Idris 版只有 AEGS_Idris_M_PU）
    - class_name 結尾帶船名（例如 KLWE_LaserRepeater_S5_Idris_M）
    ctx 由 items_context() 準備（艦船代碼）；沒有 ctx 就不判斷。
    """
    if not ctx:
        return None
    tags = [t for t in (doc.get('tags') or []) if isinstance(t, str) and t]
    ship_tags = ctx.get('ship_tags') or {}
    if tags:
        names = [ship_tags.get(_tag_key(t)) for t in tags]
        if all(names):
            return names[0]
    cls = (doc.get('class_name') or '').lower()
    if cls:
        for suffix, name in (ctx.get('ship_suffixes') or {}).items():
            if cls.endswith('_' + suffix) and len(cls) > len(suffix) + 1:
                return name
    return None


def _tag_key(tag: str) -> str:
    t = tag.strip().lower()
    return t[:-3] if t.endswith('_pu') else t


#: 多來源合併補進物品主檔的來源、同名比對的正規化（src/name_norm.py，跟 src/source_merge.py 共用）
from src.name_norm import SUPPLEMENT_SOURCES, norm_name as _norm_name  # noqa: E402


def items_context(docs, vehicles=None, manual: Optional[dict] = None) -> dict:
    """物品規則要的整體資訊：艦船標籤／代碼結尾 → 船名、「有一般版」的物品名稱（小寫）、
    玩家看得到的 Wiki 物品名稱、「只有補充這筆有 UEX 售價」的補充物品。

    vehicles：[{class_name, name}]，沒給就從 vehicle_master＋ship_loadout_master 讀。
    「一般版」＝同名物品裡不是點防禦、也不是船專用的那筆；只有一般版存在時，船專用版才藏起來，
    避免把只有專用版的物品整個藏掉。
    manual：後台手動設定 {doc_id: True/False}（手動設成不顯示的 Wiki 物品不算「玩家看得到」）。
    """
    if vehicles is None:
        db = get_db()
        vehicles = list(db['vehicle_master'].find({}, {'class_name': 1, 'name': 1}))
        vehicles += list(db['ship_loadout_master'].find({}, {'class_name': 1, 'name': 1}))
    ship_tags, suffixes = {}, {}
    for v in vehicles:
        cls = (v.get('class_name') or '').strip()
        if not cls or '_' not in cls:
            continue
        name = v.get('name') or cls
        ship_tags.setdefault(cls.lower(), name)
        short = cls.split('_', 1)[1].lower()        # AEGS_Idris_M → idris_m
        if len(short) >= 4:
            suffixes.setdefault(short, name)
    ctx = {'ship_tags': ship_tags, 'ship_suffixes': suffixes}
    generic = set()
    for d in docs:
        if d.get('is_current') is False:
            continue
        cls = d.get('class_name') or ''
        if _PDC_RE.search(cls) or ship_only(d, ctx):
            continue
        generic.add(_norm_name(d.get('name')))
    ctx['generic_names'] = generic

    # 補充物品（scunpacked／uex 補進來的）跟玩家看得到的 Wiki 物品同名：以 Wiki 為主（見 auto_reason）。
    # Wiki 那筆自己被隱藏、下架時補充的要留著，不然整個物品會消失
    manual = manual or {}
    wiki_by_name: dict = {}
    for d in docs:
        if d.get('_source') in SUPPLEMENT_SOURCES or d.get('is_current') is False:
            continue
        name = _norm_name(d.get('name'))
        if not name:
            continue
        shown = manual.get(d['_id']) if d.get('_id') in manual else auto_reason('items', d, ctx) is None
        if shown:
            wiki_by_name.setdefault(name, []).append(d['_id'])
    ctx['wiki_names'] = set(wiki_by_name)
    # 只有補充這筆有 UEX 售價、同名 Wiki 物品都沒有：留著（藏了玩家就看不到售價），一次批次查
    supplements = [d for d in docs if d.get('_source') in SUPPLEMENT_SOURCES and _norm_name(d.get('name')) in wiki_by_name]
    keep = set()
    if supplements:
        from src.models import uex_item_price
        ids = [d['_id'] for d in supplements] + [i for d in supplements for i in wiki_by_name[_norm_name(d.get('name'))]]
        priced = uex_item_price.priced_ids(ids)
        keep = {d['_id'] for d in supplements
                if d['_id'] in priced and not any(i in priced for i in wiki_by_name[_norm_name(d.get('name'))])}
    ctx['supplement_priced_only'] = keep
    return ctx


def auto_reason(dataset: str, doc: dict, ctx: Optional[dict] = None) -> Optional[str]:
    """自動判斷「不顯示」的原因（None = 顯示）。除了名稱，任務另外看上游的開發中旗標。
    ctx：物品用的整體資訊（items_context()），船專用版的判斷要用；沒給就不判斷船專用版。

    任務的未發佈（Wiki released=false／not_for_release）、開發中（work_in_progress）不當作不顯示的理由：
    裡面有遊戲裡接得到的任務（Headhunters／CFP 的派送、Foxwell 銷毀毒品…）。照樣顯示，玩家頁另外標紅色
    「未發佈」「開發中」（frontend/src/utils/mission.js missionFlags）。真的沒做完的任務標題多半是佔位文字，
    由下面的名稱規則擋掉。"""
    reason = unfinished_reason(doc.get(DATASETS[dataset][2]))
    if reason:
        return reason
    if dataset == 'items' and doc.get('type') in BUILTIN_ITEM_TYPES:
        return f'船體內建零件（{doc.get("type")}）'
    if dataset == 'items' and isinstance(doc.get('class_name'), str) and _LOWPOLY_RE.search(doc['class_name']):
        return f'遠景低模（{doc["class_name"]}）'
    if dataset == 'items' and doc.get('type') == 'WeaponGun' and isinstance(doc.get('size'), (int, float)) \
            and doc['size'] >= CAPITAL_WEAPON_SIZE:
        return f'主力艦武器（S{doc["size"]:g}）'
    if dataset == 'items':
        cls = doc.get('class_name') if isinstance(doc.get('class_name'), str) else ''
        if cls and _PDC_RE.search(cls):
            return f'點防禦砲塔（{cls}）'
        if doc.get('type') in SHIP_INTERIOR_TYPES:
            return f'船上內裝（{doc.get("type")}）'
        if doc.get('type') in _INTERIOR_NAME_TYPES and _INTERIOR_NAME_RE.search(doc.get('name') or ''):
            return f'船上內裝（{doc.get("name")}）'
        ship = ship_only(doc, ctx)
        if ship and _norm_name(doc.get('name')) in (ctx or {}).get('generic_names', ()):
            return f'{ship} 專用（{cls or "、".join(doc.get("tags") or [])}）'
        # 補充物品（scunpacked／uex）跟玩家看得到的 Wiki 物品同名（砲塔版、測試版…）：以 Wiki 為主；
        # 只有它有 UEX 售價的留著。其他來源的資料在 Wiki 那筆的「其他來源資料」看得到
        if doc.get('_source') in SUPPLEMENT_SOURCES and _norm_name(doc.get('name')) in (ctx or {}).get('wiki_names', ()) \
                and doc.get('_id') not in (ctx or {}).get('supplement_priced_only', ()):
            return f'與 Wiki 同名（{cls or doc.get("_source")}）'
    code = doc.get(_KEY_FIELDS.get(dataset, ''))
    if isinstance(code, str) and _KEY_UNFINISHED_RE.search(code):
        return f'代碼含測試／範本標記（{code}）'
    return None


def hidden_filter() -> dict:
    """玩家端查詢要加的條件（沒整理過、沒有欄位的照常顯示）。"""
    return {'player_visible': {'$ne': False}}


def add_filter(filt: dict, *, visible_only: bool = False, visibility=None) -> dict:
    """查詢條件加上顯示篩選：visible_only（玩家端）或後台篩選 visibility（True 顯示／False 不顯示）。"""
    if visible_only or visibility is True:
        filt['player_visible'] = {'$ne': False}
    elif visibility is False:
        filt['player_visible'] = False
    return filt


def is_visible(doc: dict) -> bool:
    return (doc or {}).get('player_visible') is not False


# ── 手動設定 ─────────────────────────────────────────────────────

def _col():
    return get_db()[OVERRIDE_COLLECTION]


def overrides(dataset: str) -> dict:
    """{doc_id: True/False}"""
    return {r['doc_id']: r['visible'] for r in _col().find({'dataset': dataset},
                                                           {'doc_id': 1, 'visible': 1})}


def _state(dataset: str, doc: dict, override, ctx: Optional[dict] = None) -> dict:
    reason = auto_reason(dataset, doc, ctx)
    auto = reason is None
    return {
        'player_visible_auto': auto,
        'player_hidden_reason': reason,
        'player_visible_override': override,
        'player_visible': auto if override is None else bool(override),
    }


#: auto_reason() 會讀到的欄位（apply()／set_override() 只取這些）。auto_reason 新規則用到新欄位時要加在這裡，
#: 否則讀到的永遠是 None、規則不會生效（tests/test_visibility.py 的 test_apply_items_uses_all_rule_fields 會抓）
_EXTRA_FIELDS = {'key': 1, 'debug_name': 1, 'class_name': 1,
                 'type': 1, 'size': 1, 'tags': 1, 'is_current': 1, '_source': 1}

STATE_FIELDS = ('player_visible_auto', 'player_hidden_reason', 'player_visible_override', 'player_visible')


def apply(dataset: str) -> int:
    """重新整理一個資料庫的顯示欄位（同步完、翻譯更新完會跑），回傳變動筆數。"""
    label, collection, name_field = DATASETS[dataset]
    if not collection:
        return 0
    col = get_db()[collection]
    manual = overrides(dataset)
    projection = {name_field: 1, **_EXTRA_FIELDS, **{f: 1 for f in STATE_FIELDS}}
    rows = list(col.find({}, projection))
    # 物品：船專用版要看同名的有沒有一般版，先整批算好
    ctx = items_context(rows, manual=manual) if dataset == 'items' else None
    ops = []
    for row in rows:
        new = _state(dataset, row, manual.get(row['_id']), ctx)
        if any(row.get(k) != v for k, v in new.items()):
            ops.append(UpdateOne({'_id': row['_id']}, {'$set': new}))
    for i in range(0, len(ops), 1000):
        col.bulk_write(ops[i:i + 1000], ordered=False)
    return len(ops)


def apply_for_job(job_key: str) -> int:
    return sum(apply(ds) for ds in SYNC_JOB_DATASETS.get(job_key, []))


def set_override(dataset: str, doc_id: str, value, username: str = '') -> Optional[dict]:
    """後台手動設定：True／False 蓋過自動判斷，None 回到自動。回傳新的顯示欄位，找不到回 None。"""
    if dataset not in DATASETS:
        raise ValueError(f'不支援的資料庫：{dataset}')
    if value not in (True, False, None):
        raise ValueError('player_visible 只能是 true、false 或 null')
    doc_id = (doc_id or '').strip()
    label, collection, name_field = DATASETS[dataset]
    if collection:
        doc = get_db()[collection].find_one({'_id': doc_id}, {name_field: 1, **_EXTRA_FIELDS})
    else:
        doc = _mineral(doc_id)
    if not doc:
        return None

    key = f'{dataset}:{doc_id}'
    if value is None:
        _col().delete_one({'_id': key})
    else:
        _col().update_one({'_id': key}, {'$set': {
            'dataset': dataset, 'doc_id': doc_id, 'visible': value,
            'updated_by': username or None, 'updated_at': datetime.utcnow()}}, upsert=True)
    ctx = None
    if dataset == 'items':
        # 船專用版、與 Wiki 同名的判斷要看同名（不分大小寫）的其他物品；改了這筆可能影響同名的補充物品，一起重算
        name = _norm_name(doc.get(name_field))
        siblings = [r for r in get_db()[collection].find(
            # 用 name 比對（不靠 name_lower：舊資料、手動補的不一定有）；後台改單筆才跑，不在意索引
            {'name': {'$regex': f'^\\s*{re.escape(name)}\\s*$', '$options': 'i'}},
            {name_field: 1, **_EXTRA_FIELDS, **{f: 1 for f in STATE_FIELDS}})] if name else [doc]
        manual = {k: v for k, v in overrides(dataset).items() if k in {r['_id'] for r in siblings}}
        ctx = items_context(siblings, manual=manual)
        for r in siblings:
            if r['_id'] == doc_id:
                continue
            new = _state(dataset, r, manual.get(r['_id']), ctx)
            if any(r.get(k) != v for k, v in new.items()):
                get_db()[collection].update_one({'_id': r['_id']}, {'$set': new})
    state = _state(dataset, doc, value, ctx)
    if collection:
        get_db()[collection].update_one({'_id': doc_id}, {'$set': state})
    # 篩選選項、礦物資料這些依同步版本的短期快取（src/sync_version.py VersionedTtlCache）：這個 process 立刻重算，
    # 其他 worker 最多晚 ttl 秒
    from src.sync_version import clear_ttl_caches
    clear_ttl_caches()
    if dataset in ('commodities', 'locations'):
        from src.models import nav   # 航線／合約分配的地點、貨物選單快取（5 分鐘）
        nav.clear_cache()
    return state


def _new_hidden_cache():
    from src.sync_version import VersionedTtlCache
    return VersionedTtlCache(60)


_hidden_cache = _new_hidden_cache()


def hidden_ids(dataset: str) -> set:
    """這個資料庫裡玩家頁面不顯示的 _id（量小的資料庫用：勢力、商品；回傳的是唯讀的 frozenset）。

    玩家端點每次請求都會用：依「同步 run_id」快取最多 60 秒（VersionedTtlCache）；後台改顯示時
    set_override 會 clear_ttl_caches()，本 worker 馬上生效、其他 worker 最慢 60 秒。"""
    from src.sync_version import run_ids
    collection = DATASETS[dataset][1]
    jobs = tuple(job for job, sets in SYNC_JOB_DATASETS.items() if dataset in sets)
    return _hidden_cache.get(dataset, run_ids(*jobs) if jobs else '', lambda: frozenset(
        d['_id'] for d in get_db()[collection].find({'player_visible': False}, {'_id': 1})))


#: 自動判斷規則的版本與每一版動到的資料庫：auto_reason 的規則改了就加一版、寫上改了哪些資料庫，
#: 部署後啟動時（ensure_rules_current，背景執行）只重算這幾個，不用等下一次同步。
RULES_CHANGES = {
    2: ('missions',),   # 任務 Wiki 標記未發佈的不顯示
    3: ('missions',),   # 改回顯示（玩家頁標「未發佈」）
    4: ('missions',),   # 任務開發中也改成顯示（標「開發中」）
}
RULES_VERSION = max(RULES_CHANGES)
_RULES_SETTING_ID = 'visibility_rules_version'


def ensure_applied(*datasets) -> dict:
    """新加入的資料庫第一次部署時還沒有顯示欄位：有缺的才整批算一次（run.py 啟動時呼叫）。"""
    out = {}
    for ds in datasets:
        collection = DATASETS[ds][1]
        if collection and get_db()[collection].find_one({'player_visible': {'$exists': False}}, {'_id': 1}):
            out[ds] = apply(ds)
    return out


def ensure_rules_current() -> dict:
    """規則版本比上次算的新：只重算上次之後各版動到的資料庫、記下版本。回傳 {資料庫: 變動筆數}。

    好幾個 process 同時啟動時，先用條件更新「搶」版本號，搶到的才重算（其他的直接回 {}）。
    run.py 在背景執行緒呼叫（ensure_rules_current_async），不拖慢啟動。"""
    col = get_db()['app_settings']
    doc = col.find_one({'_id': _RULES_SETTING_ID}) or {}
    old = doc.get('version') if isinstance(doc.get('version'), int) else 1
    if old >= RULES_VERSION:
        return {}
    claimed = col.update_one({'_id': _RULES_SETTING_ID, 'version': doc.get('version')},
                             {'$set': {'version': RULES_VERSION}}, upsert=not doc)
    if not (claimed.modified_count or claimed.upserted_id):
        return {}
    datasets = sorted({ds for v, sets in RULES_CHANGES.items() if v > old for ds in sets})
    return {ds: apply(ds) for ds in datasets if DATASETS.get(ds, (None, None))[1]}


def ensure_rules_current_async() -> None:
    """啟動時用：背景執行緒跑 ensure_rules_current，失敗只記 log。"""
    import logging
    import threading

    def run():
        try:
            out = ensure_rules_current()
            if out:
                logging.getLogger(__name__).info('玩家頁面顯示規則更新，重算：%s', out)
        except Exception:  # noqa: BLE001 — 不影響服務
            logging.getLogger(__name__).exception('玩家頁面顯示規則重算失敗')
    threading.Thread(target=run, name='visibility-rules', daemon=True).start()


# ── 礦物（從礦床成分彙整，沒有自己的文件）──────────────────────────

def _mineral(resource_key: str) -> Optional[dict]:
    row = get_db()['mining_deposit_master'].find_one(
        {'is_current': True, 'parts.resource_key': resource_key}, {'parts': 1})
    for part in (row or {}).get('parts') or []:
        if part.get('resource_key') == resource_key:
            return {'_id': resource_key, 'resource_name': part.get('resource_name')}
    return None


def minerals_state(deposits: list) -> dict:
    """{resource_key: 顯示欄位}，礦物清單從礦床的 parts 取。"""
    manual = overrides('minerals')
    out = {}
    for dep in deposits or []:
        for part in dep.get('parts') or []:
            key = part.get('resource_key')
            if key and key not in out:
                out[key] = _state('minerals', {'resource_name': part.get('resource_name')}, manual.get(key))
    return out
