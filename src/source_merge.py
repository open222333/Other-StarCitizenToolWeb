"""多來源合併：同一筆資料（艦船、物品）有好幾個來源時，依「欄位群組」的來源優先順序決定要顯示哪個值。

規則
----
- 每個欄位群組（FIELD_GROUPS）有自己的來源清單和預設順序；後台「資料同步排程 › 來源優先順序」可調整
  （存在 app_settings `source_priority`，SourcePriority）。
- 依順序找，前面的來源沒有值（None、空字串）才往下一個找；全部都沒有就維持原值。
- 合併結果直接寫回主檔的欄位（例如 vehicle_master.msrp），所有讀取的地方不用改；每筆另外記
  `_merge.fields`（各欄位用了哪個來源）與 `_merge.values`（各來源的原始值，後台看衝突用）。
- Wiki 的原始值一律從 `raw`（上游原始 JSON）讀，所以合併可以重跑、不會讀到上次合併後的值。

觸發時機
--------
相關的同步項目跑完（tasks/scdata_sync.py 的 MERGE_AFTER_JOBS），以及後台改了優先順序時。
合併失敗只記 log，不影響同步結果。

補上缺少的物品（item_basic 群組）
-------------------------------
Wiki 沒有、但 scunpacked（ship_item_master）或 UEX（uex_items，要有遊戲 uuid）有的物品，用遊戲 uuid
當 _id 補進 item_master，`_source` 標 'scunpacked'／'uex'（WIKI_SCOPES 的物品範圍排除這兩種，Wiki 同步
不會把它們下架）。之後 Wiki 有了同一個 uuid，Wiki 同步會整筆覆蓋成 Wiki 的資料（_source 變 items）。
來源裡不見了的補充物品標成下架（is_current=False）。
"""

import logging
import re
from datetime import datetime
from typing import Callable, Optional

from pymongo import InsertOne, UpdateOne

from src.mongo import get_db
from src.name_norm import SUPPLEMENT_SOURCES, name_lower_variants, norm_name

logger = logging.getLogger(__name__)

SETTING_ID = 'source_priority'

SOURCE_LABELS = {
    'wiki': 'Star Citizen Wiki',
    'scunpacked': 'scunpacked（遊戲解包）',
    'uex': 'UEX',
    'rsi': 'RSI 官方商店',
    'openhangar': 'Open Hangar',
}

#: 欄位群組：label、合併的主檔、欄位（主檔欄位 → 說明）、可用來源與預設順序
FIELD_GROUPS = {
    'vehicle_msrp': {
        'label': '船的美金價',
        'collection': 'vehicle_master',
        'fields': {'msrp': '美金標準價'},
        'default': ['rsi', 'openhangar', 'wiki'],
    },
    'vehicle_stats': {
        'label': '船的基本數值',
        'collection': 'vehicle_master',
        'fields': {'cargo_capacity_scu': '貨艙 SCU', 'crew_max': '最多乘員', 'mass_hull': '船體質量',
                   'size_class': '尺寸'},
        'default': ['wiki', 'scunpacked', 'uex'],
    },
    'item_basic': {
        'label': '物品基本資料（含補上缺少的物品）',
        'collection': 'item_master',
        'fields': {'name': '名稱', 'type': '類型', 'sub_type': '子類型', 'size': '尺寸', 'grade': '等級',
                   'manufacturer_code': '廠商代碼', 'manufacturer_name': '廠商', 'mass': '質量'},
        'default': ['wiki', 'scunpacked', 'uex'],
    },
}


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value) if '.' in value else int(value)
        except ValueError:
            return None
    return None


def _crew_max(value):
    """UEX 的 crew 是 '1,4' 這種字串（最少,最多）；數字直接用。"""
    if isinstance(value, str):
        nums = [int(n) for n in re.findall(r'\d+', value)]
        return max(nums) if nums else None
    return _num(value)


# ── 優先順序設定 ───────────────────────────────────────────────────────

class SourcePriority:
    """各欄位群組的來源順序（app_settings `source_priority`：{groups: {group: [source…]}}）。"""

    @staticmethod
    def get() -> dict:
        doc = get_db()['app_settings'].find_one({'_id': SETTING_ID}) or {}
        out = {}
        newer = SourcePriority.scunpacked_first()
        for key in FIELD_GROUPS:
            order = SourcePriority._order_of(doc, key)
            # 遊戲解包比 Wiki 新（Wiki 還沒跟上改版）：解包排到 Wiki 前面（後台可關，src/scunpacked_source.py）
            if newer and 'scunpacked' in order and 'wiki' in order and order.index('scunpacked') > order.index('wiki'):
                order.remove('scunpacked')
                order.insert(order.index('wiki'), 'scunpacked')
            out[key] = order
        return out

    @staticmethod
    def scunpacked_first() -> bool:
        """「新版本優先」開著、而且最近一次選到的解包資料比 Wiki 主檔新。"""
        try:
            from src import scunpacked_source
            return scunpacked_source.settings()['prefer_newer'] and scunpacked_source.scunpacked_newer_than_wiki()
        except Exception:  # noqa: BLE001 — 判斷失敗就照設定的順序
            logger.exception('source_merge: 判斷解包是否較新失敗')
            return False

    @staticmethod
    def saved_order(group: str) -> list:
        """後台設定的順序（沒套「新版本優先」）。"""
        return SourcePriority._order_of(get_db()['app_settings'].find_one({'_id': SETTING_ID}) or {}, group)

    @staticmethod
    def _order_of(doc: dict, group: str) -> list:
        """設定文件裡某個群組的順序：不認得的來源丟掉，新增的來源（設定裡沒有的）接在最後。"""
        default = FIELD_GROUPS[group]['default']
        order = [s for s in (doc.get('groups') or {}).get(group) or [] if s in default]
        return order + [s for s in default if s not in order]

    @staticmethod
    def describe() -> list:
        """後台用：[{key, label, fields: [{key, label}], order: [{key, label}]（設定的順序，可編輯）,
        effective: [source…]（實際套用的，「新版本優先」時解包排在 Wiki 前面）, default}]"""
        current = SourcePriority.get()
        return [{'key': key, 'label': g['label'],
                 'fields': [{'key': f, 'label': lab} for f, lab in g['fields'].items()],
                 'order': [{'key': s, 'label': SOURCE_LABELS[s]} for s in SourcePriority.saved_order(key)],
                 'effective': current[key],
                 'default': g['default']}
                for key, g in FIELD_GROUPS.items()]

    @staticmethod
    def set(group: str, order, updated_by: Optional[str] = None) -> list:
        if group not in FIELD_GROUPS:
            raise ValueError(f'沒有這個欄位群組：{group}')
        allowed = FIELD_GROUPS[group]['default']
        if not isinstance(order, list) or sorted(order) != sorted(allowed):
            raise ValueError(f'來源順序要剛好包含：{"、".join(allowed)}')
        get_db()['app_settings'].update_one({'_id': SETTING_ID}, {'$set': {
            f'groups.{group}': order, 'updated_at': datetime.utcnow(), 'updated_by': updated_by}}, upsert=True)
        return order


# ── 各來源的值 ─────────────────────────────────────────────────────────

def _vehicle_sources(db) -> dict:
    """{source: {vehicle_uuid: {欄位: 值}}}"""
    rsi, oh, sc, uex = {}, {}, {}, {}
    for d in db['rsi_ships'].find({'vehicle_uuid': {'$ne': None}, 'is_current': {'$ne': False}},
                                  {'vehicle_uuid': 1, 'msrp': 1}):
        if _num(d.get('msrp')):
            rsi.setdefault(d['vehicle_uuid'], {'msrp': _num(d['msrp'])})
    for d in db['ship_sale_history'].find({'vehicle_uuid': {'$ne': None}}, {'vehicle_uuid': 1, 'msrp': 1}):
        if _num(d.get('msrp')):
            oh.setdefault(d['vehicle_uuid'], {'msrp': _num(d['msrp'])})
    for d in db['ship_loadout_master'].find({}, {'cargo': 1, 'crew': 1, 'mass': 1, 'size': 1}):
        sc[d['_id']] = {'cargo_capacity_scu': _num(d.get('cargo')), 'crew_max': _num(d.get('crew')),
                        'mass_hull': _num(d.get('mass')), 'size_class': _num(d.get('size'))}
    # UEX 的 uuid 可能填成別艘的，用價格那邊的對應（同步途中不走快取）
    from src.models.uex_vehicle_price import _vehicle_links
    links = _vehicle_links()
    for d in db['uex_vehicles'].find({'uuid': {'$nin': [None, '']}}, {'id': 1, 'uuid': 1, 'scu': 1, 'crew': 1, 'mass': 1}):
        uex[links.get(str(d.get('id', d['_id'])), d['uuid'])] = {'cargo_capacity_scu': _num(d.get('scu')), 'crew_max': _crew_max(d.get('crew')),
                          'mass_hull': _num(d.get('mass'))}
    return {'rsi': rsi, 'openhangar': oh, 'scunpacked': sc, 'uex': uex}


def _vehicle_wiki(doc: dict) -> dict:
    raw = doc.get('raw') or {}
    return {'msrp': _num(raw.get('msrp')), 'cargo_capacity_scu': _num(raw.get('cargo_capacity')),
            'crew_max': _num((raw.get('crew') or {}).get('max')), 'mass_hull': _num(raw.get('mass_hull')),
            'size_class': _num(raw.get('size_class'))}


def _item_sources(db) -> dict:
    sc, uex = {}, {}
    # 解包的物品：艦船配件（ship-items.json，「配裝」同步）＋個人裝備（fps-items.json，「物品」同步）
    fields = {'name': 1, 'class_name': 1, 'type': 1, 'sub_type': 1, 'size': 1, 'grade': 1, 'manufacturer': 1,
              'manufacturer_name': 1, 'mass': 1}
    rows = list(db['ship_item_master'].find({}, fields))
    rows += list(db['fps_item_master'].find({'is_current': {'$ne': False}}, fields))
    for d in rows:
        sc.setdefault(d['_id'], {'name': d.get('name'), 'type': d.get('type'), 'sub_type': d.get('sub_type') or None,
                        'size': _num(d.get('size')), 'grade': d.get('grade'),
                        'manufacturer_code': d.get('manufacturer'), 'manufacturer_name': d.get('manufacturer_name'),
                        'mass': _num(d.get('mass')), '_class_name': d.get('class_name')})
    for d in db['uex_items'].find({'wiki_uuid': {'$nin': [None, '']}},
                                  {'wiki_uuid': 1, 'name': 1, 'size': 1, 'company_name': 1}):
        uex[d['wiki_uuid']] = {'name': d.get('name'), 'size': _num(d.get('size')),
                               'manufacturer_name': d.get('company_name')}
    return {'scunpacked': sc, 'uex': uex}


def _item_wiki(doc: dict) -> dict:
    raw = doc.get('raw')
    if not raw:     # 補充物品（不是 Wiki 來的）沒有 Wiki 的值
        return {}
    mfr = raw.get('manufacturer') or {}
    return {'name': raw.get('name'), 'type': raw.get('type'), 'sub_type': raw.get('sub_type'),
            'size': _num(raw.get('size')), 'grade': raw.get('grade'),
            'manufacturer_code': mfr.get('code'), 'manufacturer_name': mfr.get('name'), 'mass': _num(raw.get('mass'))}


# ── 合併 ──────────────────────────────────────────────────────────────

def _resolve(fields, order, values: dict) -> tuple:
    """values：{source: {欄位: 值}} → ({欄位: 值}, {欄位: 來源}, {欄位: {來源: 值}})"""
    picked, used, seen = {}, {}, {}
    for field in fields:
        per = {s: values[s][field] for s in order if not _empty((values.get(s) or {}).get(field))}
        if per:
            seen[field] = per
            src = next(iter(per))
            picked[field], used[field] = per[src], src
    return picked, used, seen


def _merge_docs(col, docs: list, groups: dict, wiki_of: Callable, extra: Callable = None) -> int:
    """groups：{group_key: (fields, order, sources)}；回傳更新筆數。"""
    ops = []
    for doc in docs:
        wiki = wiki_of(doc)
        sets, merge_fields, merge_values = {}, {}, {}
        for fields, order, sources in groups.values():
            values = {'wiki': wiki, **{s: sources[s].get(doc['_id']) or {} for s in sources}}
            picked, used, seen = _resolve(fields, order, values)
            for f, v in picked.items():
                if doc.get(f) != v:
                    sets[f] = v
            merge_fields.update(used)
            merge_values.update(seen)
        old = doc.get('_merge') or {}
        if old.get('fields') != merge_fields or old.get('values') != merge_values:
            sets['_merge'] = {'fields': merge_fields, 'values': merge_values}
        if extra:
            sets.update(extra(doc, sets))
        if sets:
            ops.append(UpdateOne({'_id': doc['_id']}, {'$set': sets}))
    _flush(col, ops)
    return len(ops)


def _flush(col, ops: list) -> None:
    """補充資料的寫入一次送（InsertOne／UpdateOne），每批 1000 筆。"""
    for i in range(0, len(ops), 1000):
        col.bulk_write(ops[i:i + 1000], ordered=False)


def strip_manufacturer(name: str, code: str = '', manufacturer_name: str = '') -> str:
    """解包的船名開頭帶廠商（'Anvil HM6 Auxilia'、'MISC Raptor'、'RSI Galaxy'），Wiki 的不帶：去掉跟廠商代碼或
    廠商名稱第一個字相同的開頭字。只有一個字的不動。"""
    name = (name or '').strip()
    first, _, rest = name.partition(' ')
    if not rest.strip():
        return name
    word = first.rstrip('.').lower()
    keys = {(code or '').lower(), ((manufacturer_name or '').split(' ', 1)[0]).rstrip('.').lower()}
    return rest.strip() if word and word in keys - {''} else name


def _supplement_vehicles(db, stamp: datetime) -> dict:
    """Wiki 還沒收錄的船（遊戲改版後的新船）先用解包資料（ship_loadout_master）補進 vehicle_master。

    - 只補 uuid、class_name 都不在 Wiki 艦船裡的；同名只留一筆、排除 NPC／任務／登船版（_VARIANT_RE）；
      名稱（去掉開頭廠商）跟 Wiki 艦船相同的不補，以 Wiki 為主。
    - _id＝遊戲 uuid、_source='scunpacked'、game_version 留空（不影響「Wiki 主檔版本」的判斷）；數值欄位由後面的
      欄位合併從解包帶入。Wiki 之後用同一個 uuid 收錄時，Wiki 同步整筆覆蓋成 Wiki 的（_source 變 vehicles）。
    - 解包資料裡不見了、或 Wiki 用不同 uuid 收錄了同一艘（class_name 相同；不同的話名稱只對到一艘也算）→ 下架；
      後者記 superseded_by＝Wiki 那筆，把玩家的艦隊登記、願望清單一起轉過去（_move_vehicle_refs）。再出現時恢復。
    """
    from src.models.loadout import one_per_name
    from src.models.nav import _VARIANT_RE
    col = db['vehicle_master']
    wiki = list(col.find({'_source': {'$ne': 'scunpacked'}}, {'class_name': 1, 'name': 1, 'game_name': 1, 'is_current': 1}))
    wiki_ids = {d['_id'] for d in wiki}
    wiki_cls = {(d.get('class_name') or '').lower(): d['_id'] for d in wiki if d.get('class_name')}
    wiki_names = {norm_name(n) for d in wiki if d.get('is_current') is not False
                  for n in (d.get('name'), d.get('game_name')) if n}
    # 名稱 → Wiki 艦船（只對到一艘的才拿來轉移登記）
    by_name: dict = {}
    for d in wiki:
        if d.get('is_current') is False:
            continue
        for n in {norm_name(d.get('name')), norm_name(d.get('game_name'))} - {''}:
            by_name.setdefault(n, set()).add(d['_id'])
    wiki_by_name = {n: next(iter(ids)) for n, ids in by_name.items() if len(ids) == 1}
    rows = [r for r in db['ship_loadout_master'].find(
        {'is_current': {'$ne': False}},
        {'name': 1, 'class_name': 1, 'manufacturer': 1, 'manufacturer_name': 1, 'career': 1, 'role': 1,
         'is_spaceship': 1, 'size': 1})
        if r['_id'] not in wiki_ids and (r.get('class_name') or '').lower() not in wiki_cls
        and not _VARIANT_RE.search(r.get('class_name') or '')]
    existing = {d['_id']: d for d in col.find({'_source': 'scunpacked'},
                                               {'is_current': 1, 'class_name': 1, 'name': 1, 'game_name': 1})}
    inserted = revived = 0
    present = set()
    ops: list = []
    for r in one_per_name(rows):
        short = strip_manufacturer(r.get('name'), r.get('manufacturer'), r.get('manufacturer_name'))
        if not short or norm_name(short) in wiki_names or norm_name(r.get('name')) in wiki_names:
            continue
        present.add(r['_id'])
        doc = {'class_name': r.get('class_name'), 'name': short, 'name_lower': short.lower(), 'game_name': r.get('name'),
               'manufacturer_code': r.get('manufacturer'), 'manufacturer_name': r.get('manufacturer_name'),
               'career': r.get('career'), 'role': r.get('role'), 'is_spaceship': r.get('is_spaceship'),
               'is_current': True, 'retired_at': None, 'superseded_by': None}
        old = existing.get(r['_id'])
        if old is None:
            ops.append(InsertOne({'_id': r['_id'], '_source': 'scunpacked', 'game_version': None, 'first_seen_at': stamp,
                                  '_supplement_at': stamp, **doc}))
            inserted += 1
        else:
            if old.get('is_current') is False:
                revived += 1
            ops.append(UpdateOne({'_id': r['_id']}, {'$set': doc}))
    _flush(col, ops)
    moved = 0
    retired = 0
    for sid, old in existing.items():
        if sid in present or old.get('is_current') is False:
            continue
        target = wiki_cls.get((old.get('class_name') or '').lower()) \
            or wiki_by_name.get(norm_name(old.get('name'))) or wiki_by_name.get(norm_name(old.get('game_name')))
        col.update_one({'_id': sid}, {'$set': {'is_current': False, 'retired_at': stamp, 'superseded_by': target}})
        retired += 1
        if target:
            moved += _move_vehicle_refs(db, sid, target)
    return {'supplement_added': inserted, 'supplement_revived': revived, 'supplement_retired': retired,
            'supplement_current': len(present), 'refs_moved': moved}


def _move_vehicle_refs(db, old_id: str, new_id: str) -> int:
    """補充船被 Wiki 用不同 uuid 收錄：玩家的艦隊登記、願望清單轉到 Wiki 那筆。
    同一位玩家已經有 Wiki 那筆的就不動（兩筆都留著，玩家頁那筆舊的標「舊版資料」；不自動合併數量與每艘設定）。
    回傳轉了幾筆。"""
    moved = 0
    fleet = db['fleet']
    new = db['vehicle_master'].find_one({'_id': new_id}, {'name': 1}) or {}
    for d in fleet.find({'vehicle_uuid': old_id, 'deleted_at': None}, {'player_id': 1}):
        if fleet.find_one({'player_id': d.get('player_id'), 'vehicle_uuid': new_id, 'deleted_at': None}, {'_id': 1}):
            continue   # 已經有 Wiki 那筆：兩筆都留著，玩家頁標「舊版資料」（Fleet.find_for_player 的 superseded_by）
        sets = {'vehicle_uuid': new_id}
        if new.get('name'):
            sets.update(name=new['name'], name_lower=new['name'].lower())
        fleet.update_one({'_id': d['_id']}, {'$set': sets})
        moved += 1
    wl = db['wishlist']
    for d in wl.find({'kind': 'vehicle', 'ref_id': old_id}, {'player_id': 1}):
        if wl.find_one({'player_id': d.get('player_id'), 'kind': 'vehicle', 'ref_id': new_id}, {'_id': 1}):
            continue
        wl.update_one({'_id': d['_id']}, {'$set': {'ref_id': new_id, **({'name': new['name']} if new.get('name') else {})}})
        moved += 1
    if moved:
        logger.info('source_merge: 補充船 %s 已由 Wiki 收錄為 %s，轉移 %d 筆艦隊／願望清單', old_id, new_id, moved)
    return moved


def merge_vehicles(stamp: Optional[datetime] = None) -> dict:
    db = get_db()
    # 1. 補上 Wiki 還沒收錄的船（解包資料）
    supplement = _supplement_vehicles(db, stamp or datetime.utcnow())
    order = SourcePriority.get()
    sources = _vehicle_sources(db)
    groups = {k: (list(FIELD_GROUPS[k]['fields']), order[k], {s: sources[s] for s in order[k] if s != 'wiki'})
              for k in ('vehicle_msrp', 'vehicle_stats')}
    proj = {'raw.msrp': 1, 'raw.cargo_capacity': 1, 'raw.crew': 1, 'raw.mass_hull': 1, 'raw.size_class': 1,
            '_merge': 1, **{f: 1 for k in groups for f in FIELD_GROUPS[k]['fields']}}
    docs = list(db['vehicle_master'].find({}, proj))
    updated = _merge_docs(db['vehicle_master'], docs, groups, _vehicle_wiki)
    return {'vehicles': len(docs), 'updated': updated, **supplement}


def merge_items(stamp: Optional[datetime] = None) -> dict:
    from src.sc_zh import item_name_zh
    stamp = stamp or datetime.utcnow()
    db = get_db()
    col = db['item_master']
    order = SourcePriority.get()['item_basic']
    fields = list(FIELD_GROUPS['item_basic']['fields'])
    sources = _item_sources(db)
    groups = {'item_basic': (fields, order, {s: sources[s] for s in order if s != 'wiki'})}

    # 1. 補上缺少的物品（依優先順序，第一個有這筆的非 Wiki 來源當 _source）
    existing = {d['_id']: d for d in col.find({}, {'_source': 1, 'is_current': 1})}
    inserted = revived = 0
    present = set()
    supplement_order = [s for s in order if s in SUPPLEMENT_SOURCES]
    ops: list = []
    for src in supplement_order:
        for uuid, vals in sources[src].items():
            if not vals.get('name') or uuid in present:
                continue
            present.add(uuid)
            old = existing.get(uuid)
            if old is None:
                # name_zh 一起寫：中文關鍵字搜尋比對的是這個欄位（讀取時 _fill_zh 只補顯示）
                ops.append(InsertOne({'_id': uuid, '_source': src, 'is_current': True,
                                      'class_name': vals.get('_class_name'),
                                      'name': vals['name'], 'name_lower': vals['name'].lower(), 'tags': [],
                                      'name_zh': item_name_zh(vals['name'], vals.get('_class_name') or '') or None,
                                      'first_seen_at': stamp, '_supplement_at': stamp}))
                inserted += 1
            elif old.get('_source') in SUPPLEMENT_SOURCES and (old.get('_source') != src or not old.get('is_current')):
                ops.append(UpdateOne({'_id': uuid}, {'$set': {'_source': src, 'is_current': True, 'retired_at': None}}))
                revived += 1
    _flush(col, ops)   # 第一次補會有幾千筆：批次寫入
    # 來源裡都不見了的補充物品 → 下架
    retired = col.update_many({'_source': {'$in': list(SUPPLEMENT_SOURCES)}, '_id': {'$nin': list(present)},
                               'is_current': {'$ne': False}},
                              {'$set': {'is_current': False, 'retired_at': stamp}}).modified_count

    # 2. 欄位合併
    proj = {'_merge': 1, 'class_name': 1, 'name_lower': 1, 'name_zh': 1, '_source': 1, **{f: 1 for f in fields}}
    # Wiki 的值從上游原始資料（item_master_raw，src/models/item_raw.py）只取這幾個欄位
    from src.models import item_raw
    docs = list(item_raw.iter_docs({}, proj, ['name', 'type', 'sub_type', 'size', 'grade', 'manufacturer', 'mass']))

    def extra(doc, sets):
        if 'name' in sets:
            return {'name_lower': sets['name'].lower(), 'name_zh': item_name_zh(sets['name'], doc.get('class_name') or '')}
        # 補充物品（不是 Wiki 來的，沒有 mapper 寫的 name_zh）：中文是空的就補（翻譯後來才有的也會補上）
        if doc.get('_source') in SUPPLEMENT_SOURCES and not doc.get('name_zh') and doc.get('name'):
            zh = item_name_zh(doc['name'], doc.get('class_name') or '')
            return {'name_zh': zh} if zh else {}
        return {}
    updated = _merge_docs(col, docs, groups, _item_wiki, extra)
    return {'items': len(docs), 'updated': updated, 'supplement_added': inserted, 'supplement_revived': revived,
            'supplement_retired': retired, 'supplement_current': len(present)}


def _craft_label(seconds) -> Optional[str]:
    """540 → '9 分'、3725 → '1 小時 2 分'（跟 Wiki 的 craft_time_label 一樣給人看的）。"""
    s = _num(seconds)
    if not s:
        return None
    s = int(s)
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    parts = [f'{h} 小時' if h else '', f'{m} 分' if m else '', f'{sec} 秒' if sec and not h else '']
    return ' '.join(p for p in parts if p)


def supplement_blueprints(stamp: Optional[datetime] = None) -> dict:
    """Wiki 還沒收錄的藍圖（遊戲改版後的新藍圖）先用解包資料（blueprint_quality_master，scunpacked blueprints.json）
    補進 blueprint_master（_id＝遊戲藍圖 uuid，_source 'scunpacked'）：產出物品、各部位材料與數量、製作時間、
    預設可用、拆解回收（解包的 Dismantle.Returns）。解鎖任務數另外從任務資料庫算。Wiki 之後收錄同一個 uuid 時整筆換成 Wiki 的（Wiki 同步寫 _source
    'blueprints'）；解包裡不見了的補充藍圖下架，再出現時恢復。"""
    from src.sc_zh import item_name_zh
    stamp = stamp or datetime.utcnow()
    db = get_db()
    col = db['blueprint_master']
    wiki_ids = {d['_id'] for d in col.find({'_source': {'$ne': 'scunpacked'}}, {'_id': 1})}
    existing = {d['_id']: d for d in col.find({'_source': 'scunpacked'}, {'is_current': 1})}
    inserted = revived = 0
    present = set()
    ops: list = []
    for q in db['blueprint_quality_master'].find({'is_current': {'$ne': False}}):
        name = (q.get('output_name') or '').strip()
        if q['_id'] in wiki_ids or not name or '<=' in name:
            continue
        present.add(q['_id'])
        ingredients = [{'name': o.get('name'), 'kind': o.get('kind'),
                        'item_uuid': o.get('uuid') if o.get('kind') == 'item' else None,
                        'resource_type_uuid': o.get('uuid') if o.get('kind') == 'resource' else None,
                        'quantity': o.get('quantity'), 'quantity_scu': o.get('quantity_scu'),
                        'slot': s.get('name')}
                       for s in q.get('slots') or [] for o in s.get('options') or []]
        doc = {'key': q.get('key'), 'name': name, 'name_lower': name.lower(),
               'name_zh': item_name_zh(name, q.get('output_class') or '') or None,
               'category_uuid': q.get('category_uuid'), 'output_item_uuid': q.get('output_uuid'),
               'output_class': q.get('output_class'), 'output_type': q.get('output_type'),
               'output_sub_type': q.get('output_sub_type'), 'output_grade': q.get('output_grade'),
               'craft_time_seconds': q.get('craft_time_seconds'), 'craft_time_label': _craft_label(q.get('craft_time_seconds')),
               'is_available_by_default': q.get('available_by_default'),
               'ingredient_count': len(q.get('slots') or []), 'ingredients': ingredients,
               'dismantle_returns': q.get('dismantle_returns') or [],
               'is_current': True, 'retired_at': None}
        old = existing.get(q['_id'])
        if old is None:
            ops.append(InsertOne({'_id': q['_id'], '_source': 'scunpacked', 'game_version': None,
                                  'first_seen_at': stamp, '_supplement_at': stamp, **doc}))
            inserted += 1
        else:
            revived += old.get('is_current') is False
            ops.append(UpdateOne({'_id': q['_id']}, {'$set': doc}))
    _flush(col, ops)
    retired = col.update_many({'_source': 'scunpacked', '_id': {'$nin': list(present)}, 'is_current': {'$ne': False}},
                              {'$set': {'is_current': False, 'retired_at': stamp}}).modified_count
    return {'supplement_added': inserted, 'supplement_revived': int(revived), 'supplement_retired': retired,
            'supplement_current': len(present)}


#: 補充任務從合約搬過去的欄位（中文另外查）
_MISSION_FIELDS = ('title', 'title_lower', 'description', 'debug_name', 'mission_giver', 'faction_uuid', 'faction_name',
                   'reward_scope', 'illegal', 'rank_index', 'shareable', 'once_only', 'has_combat', 'has_hauling',
                   'has_prerequisites', 'reward_calculated', 'reputation_gained', 'min_standing_name',
                   'max_standing_name', 'available_in_prison', 'time_to_complete_minutes', 'cooldown_seconds',
                   'max_players_per_instance', 'work_in_progress', 'not_for_release', 'contract_type')


def _merge_contract_group(group: list) -> dict:
    """同一個任務的好幾個合約（標題與勢力相同，遊戲裡是同一個任務的不同地點／難度變體）→ 一筆任務：
    以 uuid 最小的為主，藍圖池、星系、地點取聯集，報酬取最小～最大。"""
    group = sorted(group, key=lambda d: (bool(d.get('work_in_progress')), d['_id']))
    base = group[0]
    doc = {f: base.get(f) for f in _MISSION_FIELDS}
    pools, seen_pool, uuids, systems, places = [], set(), [], [], []
    for d in group:
        for p in d.get('blueprint_pools') or []:
            key = p.get('pool_uuid') or tuple(i.get('blueprint_uuid') for i in p.get('items') or [])
            if key not in seen_pool:
                seen_pool.add(key)
                pools.append(p)
        for v, out in ((d.get('blueprint_uuids'), uuids), (d.get('star_systems'), systems), (d.get('locations'), places)):
            for x in v or []:
                if x not in out:
                    out.append(x)
    lows = [d['reward_min'] for d in group if d.get('reward_min')]
    highs = [d.get('reward_max') or d['reward_min'] for d in group if d.get('reward_min')]
    doc.update(blueprint_pools=pools, blueprint_uuids=uuids, has_blueprints=bool(uuids), star_systems=systems,
               locations=places[:60], variant_count=len(group), variant_ids=[d['_id'] for d in group[1:]],
               reward_min=min(lows) if lows else None, reward_max=max(highs) if highs else None,
               reward_currency=base.get('reward_currency') or ('UEC' if lows else None),
               reward_calculated=not lows and any(d.get('reward_calculated') for d in group))
    return base['_id'], doc


def supplement_missions(stamp: Optional[datetime] = None) -> dict:
    """Wiki 還沒收錄的任務（遊戲改版後的新任務）先用合約解包資料（contract_master，src/scdata_contracts.py）
    補進 mission_master（_id＝合約 uuid，_source 'scunpacked'）。

    Wiki 一個任務常是好幾個合約的合併（同一個任務在不同地點／難度的變體），合約這邊照「標題＋勢力（沒有就用發布者）」
    併成一筆。跟 Wiki 任務 uuid 相同、debug 名稱相同、或標題相同的整組都不補（以 Wiki 為主），所以只會補到
    真的是新的任務。藍圖池照搬（藍圖 uuid 已經在合約裡），任務列表的藍圖欄、藍圖的解鎖任務數因此一起連動。
    Wiki 之後收錄同一個 uuid 時整筆換成 Wiki 的；合約裡不見了、或 Wiki 收錄了同標題的，補充任務下架。"""
    from src.sc_zh import faction_name_zh, mission_giver_zh, mission_text_zh
    from src.scdata_contracts import systems_in
    stamp = stamp or datetime.utcnow()
    db = get_db()
    col = db['mission_master']
    wiki = list(col.find({'_source': {'$ne': 'scunpacked'}}, {'title_lower': 1, 'debug_name': 1}))
    wiki_ids = {d['_id'] for d in wiki}
    wiki_debug = {d['debug_name'] for d in wiki if d.get('debug_name')}
    wiki_titles = {d['title_lower'] for d in wiki if d.get('title_lower')}
    # 星系用星圖資料庫實際有的星系重新比對 debug 名稱（新星系不用改程式）；星圖還沒同步過用備援清單
    known = [n for n in db['starmap_master'].distinct('system_name') if n] or None
    groups: dict = {}
    for c in db['contract_master'].find({'is_current': {'$ne': False}}):
        if known and c.get('debug_name'):
            c['star_systems'] = systems_in(c['debug_name'], known)
        key = (c.get('title_lower'), c.get('faction_uuid') or (c.get('mission_giver') or '').lower())
        groups.setdefault(key, []).append(c)
    existing = {d['_id']: d for d in col.find({'_source': 'scunpacked'}, {'player_visible': 0, 'player_visible_auto': 0,
                                                                         'player_hidden_reason': 0,
                                                                         'player_visible_override': 0})}
    inserted = revived = 0
    present = set()
    ops: list = []
    for (title_lower, _), group in groups.items():
        if not title_lower or title_lower in wiki_titles or any(
                c['_id'] in wiki_ids or (c.get('debug_name') and c['debug_name'] in wiki_debug) for c in group):
            continue
        mid, doc = _merge_contract_group(group)
        texts = mission_text_zh(doc['title'] or '', doc.get('description') or '')
        doc.update(title_zh=texts['title_zh'], title_key=texts['title_key'], description_zh=texts['description_zh'],
                   mission_giver_zh=mission_giver_zh(doc['mission_giver']) if doc.get('mission_giver') else None,
                   faction_name_zh=faction_name_zh(doc['faction_name']) if doc.get('faction_name') else None,
                   is_current=True, retired_at=None)
        present.add(mid)
        old = existing.get(mid)
        if old is None:
            ops.append(InsertOne({'_id': mid, '_source': 'scunpacked', 'game_version': None, 'first_seen_at': stamp,
                                  '_supplement_at': stamp, **doc}))
            inserted += 1
        else:
            revived += old.get('is_current') is False
            if any(old.get(k) != v for k, v in doc.items()):   # 沒變的不寫
                ops.append(UpdateOne({'_id': mid}, {'$set': doc}))
    _flush(col, ops)
    retired = col.update_many({'_source': 'scunpacked', '_id': {'$nin': list(present)}, 'is_current': {'$ne': False}},
                              {'$set': {'is_current': False, 'retired_at': stamp}}).modified_count
    return {'supplement_added': inserted, 'supplement_revived': int(revived), 'supplement_retired': retired,
            'supplement_current': len(present), 'blueprint_counts': supplement_blueprint_mission_counts()}


def _fill_reputation(gained, contract: list) -> Optional[list]:
    """Wiki 任務的聲望異動缺數字（amount 是空的）時，用合約同勢力、同種類的補；Wiki 完全沒給就整份用合約的（有數字的）。
    沒有要補的回 None。勢力 uuid 兩邊可能不同，所以再比名稱，最後只剩一筆同種類的也算。"""
    rows = [r for r in contract or [] if r.get('amount')]
    if not rows:
        return None
    gained = [dict(r) for r in gained or [] if isinstance(r, dict)]
    if not gained:
        out: dict = {}
        for r in rows:   # 同一勢力同一種類列好幾次（不同結果）取最多的
            key = (r.get('faction_uuid') or r.get('faction'), r.get('scope'))
            if key not in out or abs(r['amount']) > abs(out[key]['amount']):
                out[key] = r
        return list(out.values())
    changed = False
    for g in gained:
        if g.get('amount') is not None:
            continue
        same = [r for r in rows if r.get('scope') == g.get('scope')]
        hit = next((r for r in same if r.get('faction_uuid') and r['faction_uuid'] == g.get('faction_uuid')), None) \
            or next((r for r in same if norm_name(r.get('faction')) == norm_name(g.get('faction'))), None) \
            or (same[0] if len(same) == 1 else None)
        if hit:
            g['amount'] = hit['amount']
            changed = True
    return gained if changed else None


def enrich_missions() -> int:
    """任務補上合約解包資料才有的欄位（contract_master，同 uuid）：合約範圍、公會、另外要求的聲望（公會階級）、
    Wiki 沒給的聲望數字與前置任務、類型只寫「Other」的改用遊戲的合約分類。Wiki 同步會把自己的欄位寫回原值，
    所以每次同步後重做。前置任務的 uuid 可能是某個變體：換成主檔裡代表它的那一筆，換完重複的合併。回傳更新筆數。"""
    from src.models.master_raw import MISSIONS
    from src.sc_zh import faction_name_zh
    db = get_db()
    col = db['mission_master']
    fields = {'contract_scope': 1, 'guild_uuid': 1, 'guild_name': 1, 'reputation_prerequisite': 1, 'prerequisite_groups': 1,
              'reputation_gained': 1, 'reward_scope': 1, 'title': 1, 'has_prerequisites': 1, 'reward_calculated': 1,
              'reward_min': 1, 'reward_max': 1}
    contracts = {c['_id']: c for c in db['contract_master'].find({'is_current': {'$ne': False}}, fields)}
    if not contracts:
        return 0
    docs, alias = [], {}
    for m in MISSIONS.iter_docs({'is_current': {'$ne': False}}, {**fields, '_source': 1, 'guild_name_zh': 1, 'prerequisite_uuids': 1,
                                                                 'variant_ids': 1}, ['variants']):
        docs.append(m)
        variants = [v.get('uuid') for v in (m.get('raw') or {}).get('variants') or [] if isinstance(v, dict)]
        for v in [*variants, *(m.get('variant_ids') or [])]:
            if v:
                alias.setdefault(v, m['_id'])
    titles = {m['_id']: m.get('title') or '' for m in docs}

    def resolve(groups) -> list:
        out = []
        for g in groups or []:
            missions: dict = {}
            for p in g.get('missions') or []:
                uid = p['uuid'] if p['uuid'] in titles else alias.get(p['uuid'], p['uuid'])
                title = titles.get(uid) or p.get('title') or (contracts.get(p['uuid']) or {}).get('title') or ''
                if title:
                    missions.setdefault(uid, {'uuid': uid, 'title': title})
            if missions:
                out.append({**g, 'missions': list(missions.values()), 'required_count': min(g['required_count'], len(missions))})
        return out

    zh: dict = {}
    ops: list = []
    updated = 0
    for m in docs:
        c = contracts.get(m['_id'])
        if not c:
            continue
        guild = c.get('guild_name')
        if guild and guild not in zh:
            zh[guild] = faction_name_zh(guild)
        new = {'contract_scope': c.get('contract_scope'), 'guild_uuid': c.get('guild_uuid'), 'guild_name': guild,
               'guild_name_zh': zh.get(guild), 'reputation_prerequisite': c.get('reputation_prerequisite')}
        rep = _fill_reputation(m.get('reputation_gained'), c.get('reputation_gained'))
        if rep is not None:
            new['reputation_gained'] = rep
        if m.get('reward_scope') == 'Other' and c.get('reward_scope'):
            new['reward_scope'] = c['reward_scope']
        if c.get('reward_calculated') and not (m.get('reward_min') or m.get('reward_max')):
            new['reward_calculated'] = True   # 沒有固定報酬：畫面寫「依情況計算」，不是沒有資料
        # Wiki 有前置任務的以 Wiki 為主；補充任務一律用合約的
        if m.get('_source') == 'scunpacked' or not m.get('prerequisite_groups'):
            groups = resolve(c.get('prerequisite_groups'))
            if groups:
                new.update(prerequisite_groups=groups, has_prerequisites=True,
                           prerequisite_uuids=list(dict.fromkeys(p['uuid'] for g in groups for p in g['missions'])))
        diff = {k: v for k, v in new.items() if m.get(k) != v}
        if diff:
            ops.append(UpdateOne({'_id': m['_id']}, {'$set': diff}))
            updated += 1
    _flush(col, ops)
    return updated


def supplement_blueprint_mission_counts() -> int:
    """補充藍圖（Wiki 沒有的）的「解鎖任務數」：Wiki 才有這個欄位，這裡用任務資料庫的藍圖池自己算
    （跟藍圖列表的任務數同一套，Mission.counts_for_blueprints）。回傳有變動的筆數。"""
    from src.models.mission import Mission
    col = get_db()['blueprint_master']
    docs = list(col.find({'_source': 'scunpacked'}, {'unlocking_missions_count': 1}))
    counts = Mission.counts_for_blueprints([d['_id'] for d in docs]) if docs else {}
    ops = [UpdateOne({'_id': d['_id']}, {'$set': {'unlocking_missions_count': counts.get(d['_id'], 0)}})
           for d in docs if d.get('unlocking_missions_count') != counts.get(d['_id'], 0)]
    _flush(col, ops)
    return len(ops)


#: 哪些同步項目跑完要重新合併哪些資料
MERGE_AFTER_JOBS = {
    'vehicles': ('vehicles',), 'ccu': ('vehicles',), 'openhangar': ('vehicles',),
    'loadout': ('vehicles', 'items'), 'uex': ('vehicles', 'items'), 'items': ('items',),
    'blueprints': ('blueprints',),
    'missions': ('missions',),
}
GROUP_TARGET = {'vehicle_msrp': 'vehicles', 'vehicle_stats': 'vehicles', 'item_basic': 'items'}


def run(targets) -> dict:
    """重新合併 targets（'vehicles'／'items'）。有補上或恢復物品時，順便重新判斷物品的「玩家可見」
    （補上的物品要套自動判斷與後台手動設定）——同步後與後台改優先順序兩個呼叫端都只呼叫這裡。"""
    out = {}
    if 'vehicles' in targets:
        out['vehicles'] = merge_vehicles()
        v = out['vehicles']
        if v.get('supplement_added') or v.get('supplement_revived') or v.get('supplement_retired'):
            from src.models import visibility
            v['visibility_updated'] = visibility.apply('vehicles')
    if 'items' in targets:
        out['items'] = merge_items()
        if out['items'].get('supplement_added') or out['items'].get('supplement_revived'):
            from src.models import visibility
            out['items']['visibility_updated'] = visibility.apply('items')
    if 'blueprints' in targets:
        out['blueprints'] = supplement_blueprints()
        b = out['blueprints']
        if b.get('supplement_added') or b.get('supplement_revived') or b.get('supplement_retired'):
            from src.models import visibility
            b['visibility_updated'] = visibility.apply('blueprints')
        b['mission_counts'] = supplement_blueprint_mission_counts()
    if 'missions' in targets:
        out['missions'] = supplement_missions()
        m = out['missions']
        m['enriched'] = enrich_missions()
        if m.get('supplement_added') or m.get('supplement_revived') or m.get('supplement_retired'):
            from src.models import visibility
            m['visibility_updated'] = visibility.apply('missions')
    return out


def _name_zh(collection: str, doc: dict):
    """「值不同」列表的中文名稱（主檔的 name_zh 快照是空的就讀取時查，跟其他列表一致）。"""
    from src.sc_zh import item_name_zh, vehicle_name_zh
    if collection == 'vehicle_master':
        return vehicle_name_zh(doc.get('class_name') or '', doc.get('name') or '', game_name=doc.get('game_name') or '')
    return doc.get('name_zh') or item_name_zh(doc.get('name') or '', doc.get('class_name') or '')


def conflicts(group: str, limit: int = 50) -> dict:
    """後台用：某欄位群組裡「各來源的值不一樣」的資料。

    回傳 {total, rows: [{_id, name, field, field_label, used, values: [{source, label, value}]}]}（rows 最多 limit 列）。
    """
    if group not in FIELD_GROUPS:
        raise ValueError(f'沒有這個欄位群組：{group}')
    g = FIELD_GROUPS[group]
    proj = {'name': 1, 'name_zh': 1, 'class_name': 1, 'game_name': 1, **{f'_merge.fields.{f}': 1 for f in g['fields']}, **{f'_merge.values.{f}': 1 for f in g['fields']}}
    rows, total = [], 0
    for doc in get_db()[g['collection']].find({'is_current': {'$ne': False}, '_merge': {'$exists': True}}, proj):
        merge = doc.get('_merge') or {}
        for f, label in g['fields'].items():
            per = (merge.get('values') or {}).get(f) or {}
            if len({repr(v) for v in per.values()}) < 2:
                continue
            total += 1
            if len(rows) < limit:
                rows.append({'_id': doc['_id'], 'name': doc.get('name'), 'name_zh': _name_zh(g['collection'], doc),
                             'field': f, 'field_label': label,
                             'used': (merge.get('fields') or {}).get(f),
                             'values': [{'source': s, 'label': SOURCE_LABELS.get(s, s), 'value': v} for s, v in per.items()]})
    return {'total': total, 'rows': rows}


# ── 玩家頁「其他來源資料」：衝突時畫面照優先順序（預設 Wiki 優先），其他來源的值留在 _merge.values ──

#: kind → (主檔, 欄位群組)
SOURCE_KINDS = {'item': ('item_master', ('item_basic',)), 'vehicle': ('vehicle_master', ('vehicle_msrp', 'vehicle_stats'))}
#: 「與 Wiki 同名」被藏起來的補充物品（src/models/visibility.py auto_reason）
SAME_NAME_REASON = '與 Wiki 同名'


def _differs(per: dict) -> bool:
    return len({repr(v) for v in (per or {}).values()}) > 1


def _same_name_supplements(names, exclude=()) -> list:
    """跟這些名稱（小寫、去空白）同名、因為「與 Wiki 同名」被藏起來的補充物品。"""
    names = name_lower_variants(names)
    if not names:
        return []
    # name_lower 有索引（is_current, name_lower）；補充物品合併時也會寫 name_lower
    rows = list(get_db()['item_master'].find(
        {'_source': {'$in': list(SUPPLEMENT_SOURCES)}, '_id': {'$nin': list(exclude)}, 'is_current': {'$ne': False},
         'player_hidden_reason': {'$regex': f'^{SAME_NAME_REASON}'}, 'name_lower': {'$in': names}},
        {'name': 1, 'name_zh': 1, 'class_name': 1, '_source': 1, 'type': 1, 'sub_type': 1, 'size': 1, 'grade': 1,
         'manufacturer_name': 1, 'manufacturer_code': 1, 'mass': 1}))
    from src.sc_zh import item_name_zh
    for r in rows:
        if not r.get('name_zh') and r.get('name'):
            r['name_zh'] = item_name_zh(r['name'], r.get('class_name') or '') or None
    return rows


def _new_same_name_cache():
    from src.sync_version import VersionedTtlCache
    return VersionedTtlCache(60)


_same_name_cache = _new_same_name_cache()


def _same_name_index() -> frozenset:
    """所有「與 Wiki 同名」被藏起來的補充物品名稱（小寫、去空白）。列表每次請求都要判斷 has_alt，
    先用這份（同步版本＋最多 60 秒的快取，後台改顯示最多 60 秒後反映）篩，對得到才真的查資料庫。"""
    from src.sync_version import run_ids

    def load():
        return frozenset(norm_name(d.get('name')) for d in get_db()['item_master'].find(
            {'_source': {'$in': list(SUPPLEMENT_SOURCES)}, 'is_current': {'$ne': False},
             'player_hidden_reason': {'$regex': f'^{SAME_NAME_REASON}'}}, {'name': 1}))
    return _same_name_cache.get('items', run_ids('items', 'loadout', 'uex'), load)


def attach_alt_flags(kind: str, rows: list) -> list:
    """列表每列加 has_alt：有其他來源的不同值（_merge.values），或（物品）有同名被藏起來的補充物品。
    玩家頁「更多」裡的「其他來源資料」按鈕看這個決定要不要出現。"""
    if kind not in SOURCE_KINDS or not rows:
        return rows
    collection, groups = SOURCE_KINDS[kind]
    fields = [f for g in groups for f in FIELD_GROUPS[g]['fields']]
    ids = [r['_id'] for r in rows if r.get('_id')]
    alt = set()
    for d in get_db()[collection].find({'_id': {'$in': ids}}, {f'_merge.values.{f}': 1 for f in fields}):
        values = (d.get('_merge') or {}).get('values') or {}
        if any(_differs(values.get(f)) for f in fields):
            alt.add(d['_id'])
    if kind == 'item':
        hidden_names = _same_name_index()
        by_name = {n: r['_id'] for r in rows if (n := norm_name(r.get('name'))) in hidden_names}
        for s in _same_name_supplements(by_name, exclude=ids):
            hit = by_name.get(norm_name(s.get('name')))
            if hit:
                alt.add(hit)
    for r in rows:
        r['has_alt'] = r.get('_id') in alt
    return rows


def sources_of(kind: str, doc_id: str) -> Optional[dict]:
    """玩家頁「其他來源資料」：{fields: [{field, label, used, values: [{source, label, value}]}]（只列各來源有值的欄位，
    differs＝來源之間不一樣）, same_name: [補充物品…]}；找不到回 None。"""
    if kind not in SOURCE_KINDS:
        return None
    collection, groups = SOURCE_KINDS[kind]
    doc = get_db()[collection].find_one({'_id': doc_id}, {'name': 1, '_merge': 1})
    if not doc:
        return None
    merge = doc.get('_merge') or {}
    out = []
    for g in groups:
        for f, label in FIELD_GROUPS[g]['fields'].items():
            per = (merge.get('values') or {}).get(f) or {}
            if not per:
                continue
            out.append({'field': f, 'label': label, 'used': (merge.get('fields') or {}).get(f), 'differs': _differs(per),
                        'values': [{'source': s, 'label': SOURCE_LABELS.get(s, s), 'value': v} for s, v in per.items()]})
    same = []
    if kind == 'item':
        from src.models import uex_item_price
        same = _same_name_supplements([doc.get('name')], exclude=[doc_id])
        uex_item_price.attach_summaries(same)
        for s in same:
            s['source_label'] = SOURCE_LABELS.get(s.get('_source'), s.get('_source'))
    return {'fields': out, 'same_name': same}
