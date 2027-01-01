"""遊戲主檔的唯讀模型（物品 / 載具 / 商品 / 製造藍圖）。

這四個 collection 由 tasks/scdata_sync.py 單向寫入，應用層只讀。
要新增欄位就改 src/scdata.py 的 mapper 再重跑同步，不要在這裡補資料。

重要：查詢一律加 is_current=True。舊 patch 移除的物品仍留在 DB（is_current=False），
      這樣庫存紀錄的 item_id 外鍵不會斷。
"""

import re
from datetime import datetime
from typing import Optional

from bson import ObjectId
from pymongo import ASCENDING, UpdateOne

from src.mongo import get_db
from src.models import name_search
from src.sync_version import LatestCache, VersionedTtlCache, run_ids
from src.models.visibility import STATE_FIELDS as _VIS_FIELDS

#: game_versions() 的快取（主檔 collection → LatestCache），key＝這幾個同步項目最後的 run_id
_GAME_VERSION_CACHES: dict = {}
_MASTER_JOBS = ('items', 'vehicles', 'commodities', 'blueprints', 'missions')
from src.models.visibility import add_filter as add_visibility_filter

#: 列表要帶出「玩家頁面顯示」欄位（後台要顯示、切換）
VISIBILITY_PROJECTION = {f: 1 for f in _VIS_FIELDS}
from src.sc_zh import vehicle_name_zh, vehicle_role_zh


def escape_regex(text: str) -> str:
    """使用者輸入的 . * ( 不該被當成 regex 語法。"""
    return re.escape((text or '').strip())


class _MasterBase:
    """主檔共用的查詢邏輯。子類別只要覆寫 COLLECTION 與 PROJECTION。"""

    COLLECTION = ''
    PROJECTION: dict = {'name': 1}

    @classmethod
    def _fill_zh(cls, rows):
        """name_zh 是空的列，讀取時用英文名稱再查一次翻譯（主檔的 name_zh 是同步當下的快照；CLAUDE.md「有中文優先顯示中文」）。
        子類別覆寫；預設不做事。rows 可以是一筆 dict 或清單，原地修改並回傳。"""
        return rows

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @classmethod
    def get(cls, doc_id: str, with_raw: bool = False) -> Optional[dict]:
        """按 uuid 取單筆。不過濾 is_current —— 庫存可能指向已下架的物品。
        預設不含 raw（整包上游原始資料，常比其他欄位加起來還大；待辦 2-2），要的話 with_raw=True。"""
        doc = cls._col().find_one({'_id': doc_id}, None if with_raw else {'raw': 0})
        if doc and with_raw and cls.COLLECTION == 'item_master' and 'raw' not in doc:
            # 物品的 raw 另外存（src/models/item_raw.py）
            from src.models import item_raw
            doc['raw'] = item_raw.get(doc_id)
        return cls._fill_zh(doc)

    @classmethod
    def names_by_ids(cls, doc_ids) -> dict:
        """一次查多個 uuid 的顯示名稱，回傳 `{uuid: {'name':…, 'name_zh':…}}`。

        給「異動紀錄要補上物品名稱」這類清單用。原本兩支 /history 端點是
        逐筆 `find_one`（一頁最多 200 筆就是最多 200 次往返），而且
        `get()` 沒有 projection —— 每次把完整文件連 `raw`（整包 API 原始
        JSON）撈回來，只為了取兩個字串。這裡改成單一 `$in` + projection：
        往返從 N 次變 1 次，傳輸量少一到兩個數量級。

        不過濾 is_current：紀錄可能指向舊 patch 移除的物品，藏起來會讓
        使用者以為紀錄壞了（跟 get() / ids_matching() 的理由一致）。
        """
        ids = [i for i in {str(i) for i in doc_ids if i} if i]
        if not ids:
            return {}
        rows = cls._col().find({'_id': {'$in': ids}},
                               {'_id': 1, 'name': 1, 'name_zh': 1, 'type': 1, 'sub_type': 1, 'output_type': 1,
                                'is_available_by_default': 1, 'class_name': 1, 'output_class': 1})
        rows = cls._fill_zh(list(rows))
        return {r['_id']: {'name': r.get('name'), 'name_zh': r.get('name_zh'), 'type': r.get('type'),
                           'sub_type': r.get('sub_type'),
                           'output_type': r.get('output_type'),
                           'is_available_by_default': r.get('is_available_by_default')}
                for r in rows}

    @classmethod
    def ids_matching(cls, query: str, limit: int = 300) -> list:
        """名稱（英文或中文）含 query 的所有 uuid，給複合搜尋當 join key 用。

        跟 search() 的差別有兩個，所以沒有共用：
        - search() 是 autocomplete 用的，前綴優先、只要 25 筆就夠；這支是
          「把這串字能對到的物品全撈出來」，所以直接用中綴、上限拉高。
        - 這支**不過濾 is_current**：庫存裡可能還放著舊 patch 移除的物品，
          搜尋時把它們藏起來會讓人以為東西不見了（列表上另有 item_retired 標記）。
        """
        q = (query or '').strip()
        if not q:
            return []
        pattern = escape_regex(q)
        rows = cls._col().find(
            {'$or': [
                {'name_lower': {'$regex': pattern.lower()}},
                {'name_zh':    {'$regex': pattern}},
            ]},
            {'_id': 1},
        ).limit(max(1, min(limit, 1000)))
        return [r['_id'] for r in rows]

    @classmethod
    def search(cls, query: str = '', limit: int = 25, include_retired: bool = False,
               visible_only: bool = False) -> list:
        """名稱前綴搜尋，給 autocomplete 用。找不到才退回中綴搜尋。

        visible_only：只列玩家頁面顯示的（見 src/models/visibility.py）。
        """
        filt: dict = {} if include_retired else {'is_current': True}
        add_visibility_filter(filt, visible_only=visible_only)

        if (query or '').strip():
            prefix = escape_regex(query).lower()
            filt['$or'] = [
                {'name_lower': {'$regex': f'^{prefix}'}},
                {'class_name': {'$regex': escape_regex(query), '$options': 'i'}},
            ]

        rows = list(cls._col().find(filt, cls.PROJECTION)
                    .sort('name', ASCENDING).limit(limit))

        if not rows and (query or '').strip():
            fallback: dict = {} if include_retired else {'is_current': True}
            add_visibility_filter(fallback, visible_only=visible_only)
            fallback['name_lower'] = {'$regex': escape_regex(query).lower()}
            rows = list(cls._col().find(fallback, cls.PROJECTION)
                        .sort('name', ASCENDING).limit(limit))
        return rows

    @classmethod
    def find_by_name(cls, name: str) -> Optional[dict]:
        """完整名稱比對（大小寫不敏感）。不含 raw（同 get()）。"""
        return cls._col().find_one({
            'is_current': True,
            'name_lower': (name or '').strip().lower(),
        }, {'raw': 0})

    @classmethod
    def resolve(cls, value: str) -> Optional[dict]:
        """把使用者輸入解析成單一文件。

        優先序：uuid 直接命中 → 完整名稱 → 唯一的搜尋結果。
        對到多筆或找不到都回 None，由呼叫端決定要怎麼回報。
        """
        value = (value or '').strip()
        if not value:
            return None

        doc = cls.get(value)
        if doc:
            return doc

        doc = cls.find_by_name(value)
        if doc:
            return cls._fill_zh(doc)

        candidates = cls.search(value, limit=2)
        if len(candidates) == 1:
            return cls.get(candidates[0]['_id'])
        return None

    @classmethod
    def game_versions(cls) -> list:
        """目前在架上的資料有哪些遊戲版本。只會在同步後變，依同步 run_id 快取（每個主檔一份），
        不用每次（後台同步狀態頁）都對整個主檔跑 distinct。"""
        cache = _GAME_VERSION_CACHES.setdefault(cls.COLLECTION, LatestCache(
            lambda: sorted(v for v in cls._col().distinct('game_version', {'is_current': True}) if v)))
        return cache.get(run_ids(*_MASTER_JOBS))

    @classmethod
    def count_current(cls) -> int:
        return cls._col().count_documents({'is_current': True})


#: 物品資料「來源」篩選 → _source 條件（飛船組件是 Wiki /vehicle-items，見 src/scdata.py 的 WIKI_SCOPES）
SOURCE_FILTERS = {'vehicle': 'vehicle-items', 'personal': {'$ne': 'vehicle-items'}}


class ItemMaster(_MasterBase):
    COLLECTION = 'item_master'

    @classmethod
    def _fill_zh(cls, rows):
        from src.sc_zh import fill_name_zh
        return fill_name_zh(rows, class_key='class_name')
    PROJECTION = {
        'name': 1, 'name_zh': 1, 'class_name': 1, 'type': 1, 'sub_type': 1,
        'size': 1, 'grade': 1, 'volume_uscu': 1, 'manufacturer_code': 1,
        'is_current': 1,
    }
    #: 「物品資料」列表（後台、玩家頁）多帶的欄位
    LIST_PROJECTION = {
        **PROJECTION, 'manufacturer_name': 1, 'classification': 1, 'mass': 1, 'item_class': 1, '_source': 1,
        'is_craftable': 1, 'is_lootable': 1, 'event_source': 1, **VISIBILITY_PROJECTION,
    }
    #: 依拆解回收量排序時一次最多撈幾筆在記憶體裡排（可拆解的物品約一千多種）
    DISMANTLE_SORT_MAX = 5000
    #: list_all 可以排序的欄位（白名單）
    SORTABLE_FIELDS = ('name', 'type', 'size', 'grade', 'volume_uscu', 'mass', 'manufacturer_name')
    #: 列表的名稱搜尋欄位（規則見 src/models/name_search.py）
    NAME_FIELDS = name_search.NameFields(en=['name_lower'], zh=['name_zh'], code=['class_name'], sort_field='name')

    @classmethod
    def list_all(cls, *, query: str = '', types=None, sub_types=None, manufacturer_codes=None,
                 sizes=None, grades=None, item_classes=None, source: str = '', ids=None,
                 visible_only: bool = False, visibility=None, sort_by: str = 'name', sort_dir: int = 1, limit: int = 50, offset: int = 0,
                 relevance: bool = False, meta: Optional[dict] = None, sort_values: Optional[dict] = None) -> tuple:
        """「物品資料」列表：名稱＋多選篩選，回傳 (該頁資料, 總筆數)。
        名稱搜尋規則見 src/models/name_search.py（多個關鍵字、英文比字首、中文任意位置、class name 比每段開頭）；
        relevance＝有關鍵字時依相符程度排（沒有指定排序時）；meta 給了就填 meta['match']（''／strict／loose）。
        sort_values＝{物品 id: 數字}：依它排序（例如最低價，不是主檔的欄位），沒有值的排最後。
        ids 傳 None 代表不限；傳清單（例如「買得到」的物品）就只看這些。
        source：vehicle＝只看飛船組件（Wiki /vehicle-items）、personal＝只看其他物品，其他值不限。"""
        filt: dict = {'is_current': True}
        # 類型可以帶「類型/子類型」（例如 WeaponAttachment/IronSight＝附件裡的瞄具），跟整個類型混著多選、取聯集
        tf = _type_filter(types)
        if tf:
            filt.setdefault('$and', []).append(tf)
        for field, values in (('sub_type', sub_types),
                              ('manufacturer_code', manufacturer_codes), ('item_class', item_classes)):
            values = _clean_list(values)
            if values:
                filt[field] = {'$in': values}
        for field, values in (('size', sizes), ('grade', grades)):
            nums = []
            for v in _clean_list(values):
                try:
                    nums.append(int(v))
                except (TypeError, ValueError):
                    nums.append(v)
            if nums:
                filt[field] = {'$in': nums}
        if source in SOURCE_FILTERS:
            filt['_source'] = SOURCE_FILTERS[source]
        if ids is not None:
            filt['_id'] = {'$in': list(ids)}
        add_visibility_filter(filt, visible_only=visible_only, visibility=visibility)

        field = sort_by if sort_by in cls.SORTABLE_FIELDS else 'name'
        order = [(field, -1 if sort_dir == -1 else 1)]
        if field != 'name':
            order.append(('name', ASCENDING))
        rows, total, match = name_search.find(cls._col(), filt, query, cls.NAME_FIELDS, cls.LIST_PROJECTION,
                                              sort=order, offset=offset, limit=limit, relevance=relevance,
                                              values=sort_values, desc=sort_dir == -1)
        if meta is not None:
            meta['match'] = match
        cls._attach_same_name(rows, visible_only=visible_only, visibility=visibility)
        return cls._fill_zh(rows), total

    @classmethod
    def _attach_same_name(cls, rows: list, visible_only: bool = False, visibility=None) -> list:
        """每列加 same_name＝同名（照同一個顯示篩選）的現行物品有幾筆。列表只在 > 1 時顯示代碼、尺寸、等級分辨。"""
        names = list({r.get('name') for r in rows if r.get('name')})
        if not names:
            return rows
        match = add_visibility_filter({'is_current': True, 'name': {'$in': names}},
                                      visible_only=visible_only, visibility=visibility)
        counts = {g['_id']: g['n'] for g in cls._col().aggregate([
            {'$match': match}, {'$group': {'_id': '$name', 'n': {'$sum': 1}}}])}
        for r in rows:
            r['same_name'] = counts.get(r.get('name'), 1)
        return rows

    @classmethod
    def facets(cls, visible_only: bool = False, source: str = '') -> dict:
        """篩選選單的選項（快取：物品同步版本＋翻譯版本，最多 60 秒，見 src/sync_version.py 的 VersionedTtlCache）。"""
        from src.models import translation as _T
        return _item_facets_cache.get((visible_only, source), (run_ids('items'), _T.cache_version()),
                                      lambda: cls._facets(visible_only=visible_only, source=source))

    @classmethod
    def _facets(cls, visible_only: bool = False, source: str = '') -> dict:
        """篩選選單的選項：類型、子類型、製造商、尺寸、等級（source：只算飛船組件／其他物品）。

        只掃一次：用 projection 只取這幾個欄位，在 Python 彙整。原本是 6 次 distinct＋1 次 aggregate，
        每次都把整份 item_master（每筆帶很大的 raw）從頭讀一遍，快取過期時要 0.3～0.75 秒。"""
        filt = add_visibility_filter({'is_current': True}, visible_only=visible_only)
        if source in SOURCE_FILTERS:
            filt['_source'] = SOURCE_FILTERS[source]
        fields = ('type', 'sub_type', 'manufacturer_code', 'manufacturer_name', 'size', 'grade', 'item_class')
        types, sub_types, item_classes, sizes, grades_num, grades_str = set(), set(), set(), set(), set(), set()
        manufacturers: dict = {}
        for row in cls._col().find(filt, {f: 1 for f in fields} | {'_id': 0}):
            for value, bucket in ((row.get('type'), types), (row.get('sub_type'), sub_types),
                                  (row.get('item_class'), item_classes)):
                if value and isinstance(value, str):
                    bucket.add(value)
            code = row.get('manufacturer_code')
            if code and code not in manufacturers:
                manufacturers[code] = row.get('manufacturer_name') or code
            size, grade = row.get('size'), row.get('grade')
            if isinstance(size, (int, float)) and not isinstance(size, bool):
                sizes.add(size)
            if isinstance(grade, (int, float)) and not isinstance(grade, bool):
                grades_num.add(grade)
            elif isinstance(grade, str) and grade:
                grades_str.add(grade)
        if visible_only:
            # 玩家端：名稱或代碼是佔位文字（<= PLACEHOLDER =>）的廠商不列（跟艦船、任務勢力同一個規則）
            from src.models.visibility import option_visible
            manufacturers = {c: n for c, n in manufacturers.items() if option_visible(n, c)}
        return {
            'types': sorted(types),
            'sub_types': sorted(sub_types),
            'manufacturers': sorted(({'value': code, 'label': f'{name}（{code}）' if name != code else code}
                                     for code, name in manufacturers.items()), key=lambda o: o['label'].lower()),
            'sizes': sorted(sizes),
            # 飛船組件的等級是字母（A–D），其他物品是數字
            'grades': sorted(grades_num) + sorted(grades_str),
            'item_classes': sorted(item_classes),
        }

    @classmethod
    def search(cls, query: str = '', limit: int = 25, include_retired: bool = False, source: str = '',
               visible_only: bool = False, types=None) -> list:
        """名稱前綴搜尋，給 autocomplete 用。source：vehicle＝只找飛船組件、personal＝只找其他物品，其他值不限。

        覆寫 _MasterBase 的版本，多比對 name_zh —— 原本只比對英文
        name_lower／class_name，打中文名（例如「鋁礦石」）搜尋物品會是空的，
        跟 BlueprintMaster.search() 已經在比對 name_zh 不一致（見那邊的說明，
        「查詢」頁的物品名稱自動完成欄位需要中英文都找得到）。
        """
        filt: dict = {} if include_retired else {'is_current': True}
        if source in SOURCE_FILTERS:
            filt['_source'] = SOURCE_FILTERS[source]
        tf = _type_filter(types)
        if tf:
            filt['$and'] = [tf]
        add_visibility_filter(filt, visible_only=visible_only)

        if (query or '').strip():
            escaped = escape_regex(query)
            filt['$or'] = [
                {'name_lower': {'$regex': f'^{escaped.lower()}'}},
                {'class_name': {'$regex': escaped, '$options': 'i'}},
                {'name_zh': {'$regex': escaped}},
            ]

        rows = list(cls._col().find(filt, cls.PROJECTION)
                    .sort('name', ASCENDING).limit(limit))

        if not rows and (query or '').strip():
            fallback: dict = {} if include_retired else {'is_current': True}
            if source in SOURCE_FILTERS:
                fallback['_source'] = SOURCE_FILTERS[source]
            add_visibility_filter(fallback, visible_only=visible_only)
            if tf:
                fallback['$and'] = [tf]
            fallback['name_lower'] = {'$regex': escape_regex(query).lower()}
            rows = list(cls._col().find(fallback, cls.PROJECTION)
                        .sort('name', ASCENDING).limit(limit))
        return cls._fill_zh(rows)

    #: 「貼上清單」一次最多比對幾行
    MATCH_MAX_LINES = 50
    #: 每行最多回幾個候選
    MATCH_CANDIDATES = 6

    @classmethod
    def match_names(cls, names: list, source: str = '', visible_only: bool = False, types=None) -> list:
        """玩家頁倉庫「貼上清單」：每行的物品名稱（中英文都可以）→ {query, item（有把握的那一個，沒有就 None）, candidates}。

        有把握＝英文或中文名稱完全一樣（大小寫不計），或搜尋結果只有一筆；其餘列出候選讓玩家挑。
        """
        lines = [(raw or '').strip() for raw in names[:cls.MATCH_MAX_LINES]]
        wanted = [q for q in dict.fromkeys(lines) if q]
        # 名稱完全一樣的一次查完全部行（原本每行各查一次）；候選清單仍然每行搜尋
        by_en, by_zh = {}, {}
        if wanted:
            filt = {'is_current': True, '$or': [{'name_lower': {'$in': [q.lower() for q in wanted]}},
                                                {'name_zh': {'$in': wanted}}]}
            if source in SOURCE_FILTERS:
                filt['_source'] = SOURCE_FILTERS[source]
            add_visibility_filter(filt, visible_only=visible_only)
            if _clean_list(types):
                filt['$and'] = [*filt.get('$and', []), _type_filter(types)]
            for row in cls._col().find(filt, {**cls.PROJECTION, 'name_lower': 1}):
                by_en.setdefault(row.pop('name_lower', None), row)
                by_zh.setdefault(row.get('name_zh'), row)
        out = []
        for q in lines:
            if not q:
                out.append({'query': q, 'item': None, 'candidates': []})
                continue
            rows = cls.search(q, limit=cls.MATCH_CANDIDATES, source=source, visible_only=visible_only, types=types)
            exact = by_en.get(q.lower()) or by_zh.get(q)
            if exact and not any(r['_id'] == exact['_id'] for r in rows):
                rows = [exact, *rows][:cls.MATCH_CANDIDATES]
            item = exact or (rows[0] if len(rows) == 1 else None)
            out.append({'query': q, 'item': item, 'candidates': rows})
        return out

    @classmethod
    def types(cls, visible_only: bool = False) -> list:
        """有資料的類型（visible_only：只算玩家頁面顯示的物品）。"""
        filt = add_visibility_filter({'is_current': True}, visible_only=visible_only)
        return sorted(t for t in cls._col().distinct('type', filt) if t)

    @classmethod
    def type_tree(cls, visible_only: bool = False) -> list:
        """類型＋底下有資料的子類型：[{type, sub_types: [...]}]（子類型 UNDEFINED／空的不列）。
        給「物品資料」的類型多選細分（例如 個人武器 › 附件 › 瞄具）。"""
        filt = add_visibility_filter({'is_current': True, 'type': {'$nin': [None, '']}}, visible_only=visible_only)
        tree: dict = {}
        for row in cls._col().aggregate([{'$match': filt},
                                         {'$group': {'_id': {'t': '$type', 's': '$sub_type'}}}]):
            t, st = row['_id'].get('t'), row['_id'].get('s')
            subs = tree.setdefault(t, set())
            if st and st != 'UNDEFINED' and TYPE_SEP not in str(st):
                subs.add(st)
        return [{'type': t, 'sub_types': sorted(tree[t])} for t in sorted(tree)]

    @classmethod
    def ids_of_type(cls, item_type, limit: int = 1000) -> list:
        """某個類型底下所有現行物品的 uuid，給「查詢 › 物品庫存」的
        「物品類型」欄位篩選當 join key 用（先解析成一組 item_id，
        再跟位置／持有者條件一起做 AND 篩選，見 Inventory.search_filtered）。

        跟 ids_matching() 一樣不需要顯示欄位，只回 id；不分頁 —— 呼叫端要的是
        「這個類型全部的 id」拿去比對，不是要分頁瀏覽。

        item_type 可以是單一類型或多個類型（「物品類型」欄位可多選，取聯集），也可以帶「類型/子類型」
        （跟資料庫 › 物品同一套，見 _type_filter）；上限依類型數放大（每個類型各 limit 筆）。
        """
        types = _clean_list(item_type)
        if not types:
            return []
        rows = cls._col().find(
            {'is_current': True, **_type_filter(types)},
            {'_id': 1},
        ).limit(max(1, min(limit, 2000)) * len(types))
        return [r['_id'] for r in rows]

    @classmethod
    def held_attrs(cls, item_ids) -> list:
        """這些物品的篩選用欄位（尺寸、等級、廠商、組件類別）；不過濾 is_current（庫存裡可能有舊版物品）。"""
        return list(cls._col().find({'_id': {'$in': list(item_ids)}}, {
            'size': 1, 'grade': 1, 'manufacturer_code': 1, 'manufacturer_name': 1, 'item_class': 1}))

    @classmethod
    def prices(cls, item: dict, limit: int = 10) -> list:
        """物品在哪買賣。

        先查 uex_items_prices（需 UEX token），沒有就退回 Wiki API 內嵌的 uex_prices（物品原始資料
        item_master_raw）—— 所以沒設 UEX_API_TOKEN 也還是查得到一部分價格。
        """
        db = get_db()
        uex_item = db['uex_items'].find_one({'wiki_uuid': item['_id']})

        if uex_item and uex_item.get('id') is not None:
            pipeline = [
                {'$match': {'id_item': uex_item['id']}},
                {'$lookup': {'from': 'uex_terminals', 'localField': 'id_terminal',
                             'foreignField': 'id', 'as': 'terminal'}},
                {'$unwind': {'path': '$terminal', 'preserveNullAndEmptyArrays': True}},
                {'$sort': {'price_buy': ASCENDING}},
                {'$limit': limit},
            ]
            rows = list(db['uex_items_prices'].aggregate(pipeline))
            if rows:
                return [{
                    'price_buy': row.get('price_buy'),
                    'price_sell': row.get('price_sell'),
                    'terminal_name': (row.get('terminal') or {}).get('name')
                                     or row.get('terminal_name'),
                    'location': (row.get('terminal') or {}).get('star_system_name'),
                    'source': 'uex',
                } for row in rows]

        # get() 預設不帶 raw：只撈內嵌價格這一段
        from src.models import item_raw
        from src.models.uex_item_price import embedded_purchase
        raw = item.get('raw') if 'raw' in item else item_raw.get(item['_id'], ['uex_prices'])
        embedded = embedded_purchase(raw)   # 0 元的不列（跟物品頁、配裝模擬同一套）
        return [{
            'price_buy': row.get('price_buy'),
            'price_sell': row.get('price_sell'),
            'terminal_name': row.get('terminal_name'),
            'location': (row.get('starmap_location') or {}).get('name'),
            'game_version': row.get('game_version'),
            'source': 'wiki',
        } for row in embedded[:limit]]


#: 「類型/子類型」篩選值的分隔字元（見 ItemMaster.list_all）
TYPE_SEP = '/'


def _type_filter(values, type_field: str = 'type', sub_field: str = 'sub_type') -> dict:
    """物品類型篩選（多選取聯集）：值是「類型」或「類型/子類型」（例如 WeaponAttachment/IronSight＝附件裡的瞄具）。
    物品列表、搜尋、貼上清單、查詢持有資訊共用，類型選項才會一樣；藍圖用 output_type／output_sub_type。"""
    values = _clean_list(values)
    whole = [t for t in values if TYPE_SEP not in t]
    pairs = [t.split(TYPE_SEP, 1) for t in values if TYPE_SEP in t]
    if pairs:
        ors = [{type_field: {'$in': whole}}] if whole else []
        ors += [{type_field: t, sub_field: st} for t, st in pairs]
        return {'$or': ors}
    if whole:
        return {type_field: whole[0] if len(whole) == 1 else {'$in': whole}}
    return {}


def _clean_list(value) -> list:
    """單一字串或字串清單 → 去空白、去重、去空值後的清單（保留順序）。"""
    values = [value] if isinstance(value, str) else list(value or [])
    return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip()))


_CJK = re.compile(r'[\u4e00-\u9fff]')

#: 載具「類型」：太空船／地面載具／懸浮載具。上游沒有單一的「類型」欄位，
#: 是從 is_spaceship／is_gravlev 兩個布林值推出來的——懸浮載具（Nox、
#: Dragonfly、X1…）在資料裡 is_spaceship 是 false，所以先判斷 is_gravlev。
VEHICLE_TYPES = {
    'ship':    '太空船',
    'ground':  '地面載具',
    'gravlev': '懸浮載具',
}


def vehicle_type_of(doc: dict) -> str:
    """單筆載具文件屬於哪個 VEHICLE_TYPES（給回傳結果加 vehicle_type 欄位用）。"""
    if doc.get('is_gravlev'):
        return 'gravlev'
    if doc.get('is_spaceship'):
        return 'ship'
    return 'ground'


def _vehicle_type_condition(vehicle_type: str) -> Optional[dict]:
    """vehicle_type_of() 的 Mongo 查詢版本；不認得的類型回 None（呼叫端略過）。"""
    if vehicle_type == 'gravlev':
        return {'is_gravlev': True}
    if vehicle_type == 'ship':
        return {'is_gravlev': {'$ne': True}, 'is_spaceship': True}
    if vehicle_type == 'ground':
        return {'is_gravlev': {'$ne': True}, 'is_spaceship': {'$ne': True}}
    return None


def _fill_names_zh(row: dict) -> dict:
    """載具列補上 name_zh（統一名稱）、name_zh_auto（自動產生的）、name_zh_pack（翻譯包原本的）。"""
    from src.sc_zh import vehicle_auto_name
    cls, name, game = row.get('class_name'), row.get('name'), row.get('game_name')
    row['name_zh_pack'] = vehicle_name_zh(cls, name, game_name=game, use_display=False)
    row['name_zh_auto'] = vehicle_auto_name(row.get('_id'))
    row['name_zh'] = ((row.get('display_name') or '').strip() or row['name_zh_auto']
                      or vehicle_name_zh(cls, name, game_name=game))
    return row


class VehicleMaster(_MasterBase):
    COLLECTION = 'vehicle_master'
    PROJECTION = {
        'name': 1, 'class_name': 1, 'game_name': 1, 'cargo_capacity_scu': 1,
        'vehicle_inventory_uscu': 1, 'manufacturer_code': 1, 'manufacturer_name': 1,
        'size_class': 1, 'career': 1, 'role': 1, 'crew_min': 1, 'crew_max': 1,
        'mass_hull': 1, 'msrp': 1, 'is_current': 1, 'production_status': 1,
        'is_spaceship': 1, 'is_gravlev': 1,
        'note': 1, 'system_note': 1, 'display_name': 1,
        **VISIBILITY_PROJECTION,
    }

    #: 後台手寫說明的長度上限
    NOTE_MAX_LENGTH = 1000
    #: 統一名稱（「船廠 船名 其他」）的長度上限
    DISPLAY_NAME_MAX_LENGTH = 60

    # 管理後台艦船列表可點擊排序的欄位（全站搜尋優化計畫，比照
    # BlueprintMaster.SORTABLE_FIELDS 的白名單作法，避免把任意欄位名稱
    # 直接丟給 $sort）。
    SORTABLE_FIELDS = {'name', 'crew_max', 'cargo_capacity_scu', 'mass_hull', 'msrp', 'size_class'}

    @classmethod
    def _build_query(cls, *, careers=None, roles=None, manufacturer_codes=None,
                      size_classes=None, query: str = '', types=None,
                      visible_only: bool = False, visibility=None, ids=None, ranges=None,
                      skip_name: bool = False) -> dict:
        """skip_name：名稱條件交給 name_search.find（list_all 用，才能在字首找不到時放寬）。"""
        filt: dict = {'is_current': True}
        # 數值範圍（官網售價 msrp、貨艙 cargo_capacity_scu）：{欄位: (下限, 上限)}，None 表示不限
        for field, (low, high) in (ranges or {}).items():
            cond = {}
            if low is not None:
                cond['$gte'] = low
            if high is not None:
                cond['$lte'] = high
            if cond:
                filt[field] = cond
        add_visibility_filter(filt, visible_only=visible_only, visibility=visibility)
        # 類型（太空船／地面載具／懸浮載具）：玩家頁「艦隊」「查詢 › 持有船艦」用，
        # 多選時是 OR（選了太空船＋地面載具就兩種都要）
        type_conds = [c for c in (_vehicle_type_condition(t) for t in (types or [])) if c]
        if len(type_conds) == 1:
            filt.update(type_conds[0])
        elif type_conds:
            filt['$or'] = type_conds
        if careers:
            filt['career'] = {'$in': list(careers)}
        if roles:
            filt['role'] = {'$in': list(roles)}
        if manufacturer_codes:
            filt['manufacturer_code'] = {'$in': list(manufacturer_codes)}
        if size_classes:
            # size_class 存的是數字，query string 進來一律是字串，這裡轉型
            # 失敗的值直接丟掉（不讓整個查詢因為一個壞值而 500）。
            sizes = []
            for s in size_classes:
                try:
                    sizes.append(int(s))
                except (TypeError, ValueError):
                    continue
            if sizes:
                filt['size_class'] = {'$in': sizes}
        if ids is not None:
            # 限定在這些 uuid 裡（例如「只看可租船／可用遊戲幣購買」，見 uex_vehicle_price.vehicle_ids_with）
            filt['_id'] = {'$in': sorted(set(ids))}
        # 名稱關鍵字（規則見 src/models/name_search.py；中文名稱不在 DB，用 ids_matching_zh 查表）
        if (query or '').strip() and not skip_name:
            filt = name_search.merge(filt, name_search.strict_filter(query, cls.name_fields()))
        return filt

    @classmethod
    def name_fields(cls):
        """艦船的名稱搜尋欄位：英文名稱、class name，中文名稱讀取時才查表（見 ids_matching_zh）。"""
        return name_search.NameFields(
            en=['name_lower'], code=['class_name'], zh_ids=cls.ids_matching_zh,
            zh_of=lambda d: vehicle_name_zh(d.get('class_name'), d.get('name'), game_name=d.get('game_name')) or '',
            sort_field='name')

    @classmethod
    def list_all(cls, limit: int = 50, offset: int = 0, careers=None, roles=None,
                 manufacturer_codes=None, size_classes=None, query: str = '',
                 sort_by: str = 'name', sort_dir: int = 1, types=None,
                 visible_only: bool = False, visibility=None, ids=None, ranges=None,
                 relevance: bool = False, meta: Optional[dict] = None) -> tuple:
        """名稱搜尋規則見 src/models/name_search.py；relevance＝有關鍵字時依相符程度排；meta 填 meta['match']。"""
        filt = cls._build_query(careers=careers, roles=roles,
                                 manufacturer_codes=manufacturer_codes,
                                 size_classes=size_classes, query=query, types=types,
                                 visible_only=visible_only, visibility=visibility, ids=ids, ranges=ranges,
                                 skip_name=True)
        sort_field = sort_by if sort_by in cls.SORTABLE_FIELDS else 'name'
        rows, total, match = name_search.find(cls._col(), filt, query, cls.name_fields(), cls.PROJECTION,
                                              sort=[(sort_field, sort_dir)], offset=offset, limit=limit,
                                              relevance=relevance)
        if meta is not None:
            meta['match'] = match
        return cls.with_type(rows), total

    @classmethod
    def count(cls, careers=None, roles=None, manufacturer_codes=None,
              size_classes=None, query: str = '', types=None,
              visible_only: bool = False, visibility=None) -> int:
        filt = cls._build_query(careers=careers, roles=roles,
                                 manufacturer_codes=manufacturer_codes,
                                 size_classes=size_classes, query=query, types=types,
                                 visible_only=visible_only, visibility=visibility)
        return cls._col().count_documents(filt)

    @staticmethod
    def with_type(rows: list) -> list:
        """幫每筆載具補上 vehicle_type（ship／ground／gravlev）與中文名稱／角色。

        image：艦船圖片網址（src/ship_images.py，排程「艦船圖片」下載到本機）。
        中文（name_zh／role_zh）是讀取時查表補上的（見 src/sc_zh.py），不存進
        vehicle_master——翻譯表更新不用重新同步就會生效，查不到就是 None。
        """
        from src import ship_images
        try:
            images = ship_images.infos_for([r.get('_id') for r in rows])
        except Exception:
            images = {}
        for row in rows:
            row['vehicle_type'] = vehicle_type_of(row)
            # name_zh：統一名稱（手填 display_name，否則自動產生「廠商 船名」）；
            # name_zh_auto／name_zh_pack：自動產生的、翻譯包原本的（後台編輯時參考）
            _fill_names_zh(row)
            row['role_zh'] = vehicle_role_zh(row.get('role'))
            # 艦船圖片（src/ship_images.py）：{thumb, medium, credit, source_url}，沒有就 None
            row['image'] = images.get(row.get('_id'))
        return rows

    @classmethod
    def set_note(cls, vehicle_id: str, note, username: str = '') -> Optional[dict]:
        """後台手寫的說明（玩家頁會顯示）。空字串＝清掉。找不到載具回 None。

        存在主檔同一筆文件的 note 欄位：mapper（src/scdata.py 的 map_vehicle）不輸出
        這個欄位、同步用 $set 寫回，所以重新同步不會蓋掉。
        """
        if note is not None and not isinstance(note, str):
            raise ValueError('說明必須是文字')
        text = (note or '').strip()
        if len(text) > cls.NOTE_MAX_LENGTH:
            raise ValueError(f'說明最多 {cls.NOTE_MAX_LENGTH} 字')
        result = cls._col().update_one({'_id': vehicle_id}, {'$set': {
            'note': text or None,
            'note_updated_by': (username or None) if text else None,
            'note_updated_at': datetime.utcnow() if text else None,
        }})
        if not result.matched_count:
            return None
        return cls._col().find_one({'_id': vehicle_id}, {'note': 1, 'note_updated_by': 1, 'note_updated_at': 1})

    @classmethod
    def set_display_name(cls, vehicle_id: str, value, username: str = '') -> Optional[dict]:
        """後台手填的統一名稱（格式「船廠 船名 其他」，例如「十字軍 大力神 C2」），全站顯示艦船
        中文名稱時優先用它（src/sc_zh.py vehicle_name_zh）。空字串＝清掉、改回自動產生的。
        找不到載具回 None。跟 note 一樣 mapper 不輸出這個欄位，重新同步不會蓋掉。
        """
        if value is not None and not isinstance(value, str):
            raise ValueError('統一名稱必須是文字')
        text = ' '.join((value or '').split())
        if len(text) > cls.DISPLAY_NAME_MAX_LENGTH:
            raise ValueError(f'統一名稱最多 {cls.DISPLAY_NAME_MAX_LENGTH} 字')
        result = cls._col().update_one({'_id': vehicle_id}, {'$set': {
            'display_name': text or None,
            'display_name_updated_by': (username or None) if text else None,
            'display_name_updated_at': datetime.utcnow() if text else None,
        }})
        if not result.matched_count:
            return None
        from src.sc_zh import bump_display_names
        bump_display_names()
        doc = cls._col().find_one({'_id': vehicle_id}, {'display_name': 1, 'display_name_updated_by': 1,
                                                        'display_name_updated_at': 1, 'class_name': 1,
                                                        'name': 1, 'game_name': 1})
        return _fill_names_zh(doc)

    @classmethod
    def apply_system_notes(cls) -> int:
        """系統說明 system_note：同名的現行載具（遊戲檔裡同一艘船的變體——塗裝版、任務用、
        醫療床等級…，名稱一樣、只有 class_name 不同）各自標上 class_name 多出來的部分，
        玩家才分得出來。例如 ANVL_Lightning_F8C／ANVL_Lightning_F8C_Plat → 前者沒有、後者
        「Plat」；DRAK_Cutlass_Black_Exec_Military／_Exec_Stealth → 「Military」「Stealth」。

        同步完自動跑（tasks/scdata_sync.py），不是手寫的 note。回傳變動筆數。
        """
        rows = list(cls._col().find({}, {'name': 1, 'class_name': 1, 'is_current': 1, 'system_note': 1}))
        groups: dict = {}
        for row in rows:
            name = (row.get('name') or '').strip().lower()
            if row.get('is_current') and name and row.get('class_name'):
                groups.setdefault(name, []).append(row)
        notes = {}
        for members in groups.values():
            if len(members) < 2:
                continue
            tokens = [m['class_name'].split('_') for m in members]
            common = 0   # 開頭共同的段數（不分大小寫）
            while all(len(t) > common for t in tokens) and len({t[common].lower() for t in tokens}) == 1:
                common += 1
            for member, parts in zip(members, tokens):
                notes[member['_id']] = ' '.join(p for p in parts[common:] if p) or None
        ops = [UpdateOne({'_id': row['_id']}, {'$set': {'system_note': notes.get(row['_id'])}})
               for row in rows if row.get('system_note') != notes.get(row['_id'])]
        for i in range(0, len(ops), 1000):
            cls._col().bulk_write(ops[i:i + 1000], ordered=False)
        return len(ops)

    @classmethod
    def ids_matching_zh(cls, query: str) -> list:
        """中文名稱含 query 的現行載具 uuid（中文名稱不在 DB 裡，只能在這裡查表比對，
        現行載具只有約 300 筆，整批掃一次成本可忽略）。"""
        q = (query or '').strip()
        if not q:
            return []
        rows = cls._col().find({'is_current': True}, {'class_name': 1, 'name': 1, 'game_name': 1})
        return [r['_id'] for r in rows
                if q in (vehicle_name_zh(r.get('class_name'), r.get('name'), game_name=r.get('game_name')) or '')]

    @classmethod
    def search(cls, query: str = '', limit: int = 25, include_retired: bool = False,
               visible_only: bool = False) -> list:
        """名稱搜尋（autocomplete 用）。打中文時改用中文名稱比對，英文照舊前綴搜尋。"""
        if _CJK.search(query or ''):
            filt = {'_id': {'$in': cls.ids_matching_zh(query)}}
            if not include_retired:
                filt['is_current'] = True
            add_visibility_filter(filt, visible_only=visible_only)
            return list(cls._col().find(filt, cls.PROJECTION).sort('name', ASCENDING).limit(limit))
        return super().search(query, limit=limit, include_retired=include_retired,
                              visible_only=visible_only)

    @classmethod
    def _base_filter(cls, visible_only: bool = False) -> dict:
        """選項清單的範圍：現役的；visible_only（玩家）再排除後台設成不顯示的艦船。"""
        return add_visibility_filter({'is_current': True}, visible_only=visible_only)

    @classmethod
    def types(cls, visible_only: bool = False) -> list:
        """目前資料裡實際出現的類型，[{value, label}]，順序固定為 VEHICLE_TYPES 的順序。"""
        present = {vehicle_type_of(row) for row in cls._col().find(
            cls._base_filter(visible_only), {'is_spaceship': 1, 'is_gravlev': 1, '_id': 0})}
        return [{'value': k, 'label': v} for k, v in VEHICLE_TYPES.items() if k in present]

    @classmethod
    def role_options(cls, visible_only: bool = False) -> list:
        """角色選項 [{value: 英文, label: 顯示文字}]，有中文就顯示「中文（English）」。"""
        options = []
        for role in cls.roles(visible_only):
            zh = vehicle_role_zh(role)
            options.append({'value': role, 'label': f'{zh}（{role}）' if zh else role})
        return options

    @classmethod
    def facets(cls, visible_only: bool = False) -> dict:
        """篩選選單一次拿齊：類型、尺寸、廠商、角色、career（玩家頁用，省四次往返）。

        roles 是 [{value, label}]（label 含中文），跟 /item/vehicles/roles 回的
        純字串清單不同。

        結果快取一份（優化檢查 E4）：key＝載具同步的 run_id＋翻譯版本，載具重新同步或
        翻譯更新才重算；用到的欄位（類型、尺寸、廠商、角色、career）後台不會改。
        沒有同步紀錄（測試、剛裝好）時不快取。
        """
        from src.models import translation as T
        version = run_ids('vehicles', 'loadout')   # loadout：多來源合併會補上 Wiki 還沒收錄的船
        if visible_only:
            # 玩家：不列只出現在「不顯示」艦船上的選項；後台會改顯示設定，用最多 60 秒的快取
            return _vehicle_player_facets_cache.get('player', (version, T.cache_version()),
                                                    lambda: cls._facets(visible_only=True))
        if not version.strip('|'):
            return cls._facets()
        return _vehicle_facets_cache.get((version, T.cache_version()))

    @classmethod
    def _facets(cls, visible_only: bool = False) -> dict:
        mfrs = cls.manufacturers(visible_only)
        if visible_only:
            from src.models.visibility import option_visible
            mfrs = [m for m in mfrs if option_visible(m['label'], m['value'])]
        return {
            'types': cls.types(visible_only),
            'size_classes': cls.size_classes(visible_only),
            'manufacturers': mfrs,
            'roles': cls.role_options(visible_only),
            'careers': cls.careers(visible_only),
        }

    @classmethod
    def ids_matching_filter(cls, *, query: str = '', types=None, size_classes=None,
                            manufacturer_codes=None, roles=None, careers=None, ids=None, ranges=None,
                            limit: int = 2000) -> Optional[list]:
        """符合篩選條件的所有載具 uuid，給「查詢 › 持有船艦」當 join key 用。

        沒給任何條件回 None（代表「不篩載具」）；給了但沒有任何載具符合回
        空陣列——跟 Inventory.search_filtered() 的 item_ids 同一套 None/[]
        約定，呼叫端要把兩者分開處理。
        """
        if not ((query or '').strip() or types or size_classes or manufacturer_codes
                or roles or careers or ids is not None
                or any(v is not None for span in (ranges or {}).values() for v in span)):
            return None
        filt = cls._build_query(careers=careers, roles=roles,
                                manufacturer_codes=manufacturer_codes,
                                size_classes=size_classes, query=query, types=types, ids=ids, ranges=ranges)
        rows = cls._col().find(filt, {'_id': 1}).limit(max(1, min(limit, 5000)))
        return [r['_id'] for r in rows]

    @classmethod
    def by_ids(cls, doc_ids) -> dict:
        """一次查多個 uuid 的顯示用欄位，回傳 `{uuid: doc}`（含 vehicle_type）。

        不過濾 is_current：艦隊裡可能還登記著舊 patch 移除的船，藏起來會讓
        玩家以為自己的登記不見了。
        """
        ids = [i for i in {str(i) for i in (doc_ids or []) if i} if i]
        if not ids:
            return {}
        rows = cls.with_type(list(cls._col().find({'_id': {'$in': ids}}, cls.PROJECTION)))
        return {r['_id']: r for r in rows}

    @classmethod
    def careers(cls, visible_only: bool = False) -> list:
        return sorted(v for v in cls._col().distinct('career', cls._base_filter(visible_only)) if v)

    @classmethod
    def roles(cls, visible_only: bool = False) -> list:
        return sorted(v for v in cls._col().distinct('role', cls._base_filter(visible_only)) if v)

    @classmethod
    def size_classes(cls, visible_only: bool = False) -> list:
        return sorted(v for v in cls._col().distinct('size_class', cls._base_filter(visible_only))
                      if v is not None)

    @classmethod
    def manufacturers(cls, visible_only: bool = False) -> list:
        """{value: 廠商代碼, label: 廠商全名} —— 篩選用代碼，畫面顯示全名。"""
        pipeline = [
            {'$match': {**cls._base_filter(visible_only), 'manufacturer_code': {'$ne': None}}},
            {'$group': {'_id': '$manufacturer_code',
                        'name': {'$first': '$manufacturer_name'}}},
            {'$sort': {'_id': 1}},
        ]
        return [{'value': row['_id'], 'label': row.get('name') or row['_id']}
                for row in cls._col().aggregate(pipeline)]


#: VehicleMaster.facets() 的快取（只留最新一份，見 src/sync_version.py）
_vehicle_facets_cache = LatestCache(lambda: VehicleMaster._facets())
#: 玩家版（排除不顯示的艦船），60 秒上限（後台改顯示後最多 60 秒反映）
_vehicle_player_facets_cache = VersionedTtlCache(60)
# 物品篩選選項：跟「玩家頁面顯示」有關（後台會改），用 60 秒上限的快取（ItemMaster.facets）
_item_facets_cache = VersionedTtlCache(60)


class CommodityMaster(_MasterBase):
    COLLECTION = 'commodity_master'
    PROJECTION = {
        'name': 1, 'key': 1, 'display_name': 1, 'commodity_groups': 1,
        'box_sizes_scu': 1, 'is_mineable': 1, 'is_current': 1,
    }

    @classmethod
    def list_all(cls, limit: int = 100, offset: int = 0) -> tuple:
        filt = {'is_current': True}
        total = cls._col().count_documents(filt)
        rows = list(cls._col().find(filt, cls.PROJECTION)
                    .sort('name', ASCENDING).skip(offset).limit(limit))
        return rows, total


class BlueprintMaster(_MasterBase):
    """製造藍圖主檔（Star Citizen 4.10 的 crafting 配方，1,600+ 筆）。

    ⚠️ 跟 src/models/blueprint.py 的 `blueprints` 是**兩個不同的東西**：
      - blueprint_master（這裡）＝ 遊戲裡存在哪些配方，API 同步、唯讀
      - blueprints                ＝ 某位玩家擁有哪張藍圖，玩家自己登記

    兩者靠 blueprints.blueprint_uuid 連起來（可為空，仍允許自由輸入名稱）。
    """

    COLLECTION = 'blueprint_master'

    @classmethod
    def _fill_zh(cls, rows):
        from src.sc_zh import fill_name_zh
        return fill_name_zh(rows, class_key='output_class')
    #: 列表的名稱搜尋欄位（規則見 src/models/name_search.py）
    NAME_FIELDS = name_search.NameFields(en=['name_lower'], zh=['name_zh'], code=['key'], sort_field='name')
    PROJECTION = {
        'name': 1, 'name_zh': 1, 'key': 1, 'output_item_uuid': 1,
        'output_type': 1, 'output_type_label': 1, 'output_grade': 1,
        'craft_time_seconds': 1, 'craft_time_label': 1,
        'ingredient_count': 1, 'is_available_by_default': 1,
        'is_current': 1,
        **VISIBILITY_PROJECTION,
    }

    @classmethod
    def by_ids(cls, doc_ids) -> dict:
        """一次查多個 uuid 的列表欄位（PROJECTION），回傳 `{uuid: doc}`；name_zh 空的讀取時補查（_fill_zh）。
        不過濾 is_current（玩家可能登記著舊 patch 移除的藍圖）。"""
        ids = [i for i in {str(i) for i in (doc_ids or []) if i} if i]
        if not ids:
            return {}
        rows = cls._fill_zh(list(cls._col().find({'_id': {'$in': ids}}, {**cls.PROJECTION, 'output_class': 1})))
        return {r['_id']: r for r in rows}

    # 含配方明細的完整投影（單筆查詢用）。一律排除 raw ——
    # 那是整包 API 原始 JSON，前端不需要，而且會讓回應大好幾倍。
    DETAIL_PROJECTION = {'raw': 0}

    @classmethod
    def get(cls, doc_id: str) -> Optional[dict]:
        """按 uuid 取單筆（含 ingredients / dismantle_returns，但不含 raw）。"""
        return cls._fill_zh(cls._col().find_one({'_id': doc_id}, cls.DETAIL_PROJECTION))

    @classmethod
    def search(cls, query: str = '', limit: int = 25, include_retired: bool = False,
               visible_only: bool = False) -> list:
        """名稱前綴搜尋。

        覆寫 _MasterBase 的版本 —— 它比對 class_name，但藍圖主檔沒有那個欄位
        （對應的是 key，例如 BP_CRAFT_AMRS_LaserCannon_S1）。不覆寫的話那個
        $or 分支永遠不會命中，等於白做一次索引查詢。
        中文名也一併比對，這樣打「雷射」也找得到。
        """
        filt: dict = {} if include_retired else {'is_current': True}
        add_visibility_filter(filt, visible_only=visible_only)

        if (query or '').strip():
            escaped = escape_regex(query)
            filt['$or'] = [
                {'name_lower': {'$regex': f'^{escaped.lower()}'}},
                {'key': {'$regex': escaped, '$options': 'i'}},
                {'name_zh': {'$regex': escaped}},
            ]

        rows = list(cls._col().find(filt, cls.PROJECTION)
                    .sort('name', ASCENDING).limit(limit))

        if not rows and (query or '').strip():
            fallback: dict = {} if include_retired else {'is_current': True}
            add_visibility_filter(fallback, visible_only=visible_only)
            fallback['name_lower'] = {'$regex': escape_regex(query).lower()}
            rows = list(cls._col().find(fallback, cls.PROJECTION)
                        .sort('name', ASCENDING).limit(limit))
        return cls._fill_zh(rows)

    @classmethod
    def list_all(cls, limit: int = 50, offset: int = 0,
                 output_type='', available_only: bool = False, exclude_available: bool = False,
                 query: str = '', missing_zh: bool = False, only_ids=None, exclude_ids=None,
                 visible_only: bool = False, visibility=None,
                 sort_by: str = '', sort_dir: str = 'asc', meta: Optional[dict] = None) -> tuple:
        """分頁列出藍圖主檔。

        名稱搜尋規則見 src/models/name_search.py（多個關鍵字、英文比字首、中文任意位置、key 比每段開頭）；
        沒有指定排序（sort_by 空）時依相符程度排；meta 給了就填 meta['match']。

        `query` 是名稱關鍵字（中英文都比對）。有這個參數，前端「瀏覽整份清單
        並勾選」才能一邊篩名稱一邊翻頁 —— search() 只回前 25 筆、沒有分頁，
        當清單有 1,600 筆時不夠用。

        `output_type` 可以是單一類型或多個類型（多選取聯集）。
        `missing_zh` 只列沒有中文名稱的（後台檢查翻譯缺漏用）。
        `only_ids` 不是 None 時只列這些 uuid（「只看需任務解鎖」用）。
        `exclude_available` 不列預設可用的（玩家頁「登記藍圖資料」）。
        `exclude_ids` 不列這些 uuid（玩家頁「只顯示未登記」：自己已登記的）。
        `visible_only`（玩家端）／`visibility`（後台篩選）：玩家頁面顯示，見 src/models/visibility.py。
        """
        filt: dict = {'is_current': True}
        add_visibility_filter(filt, visible_only=visible_only, visibility=visibility)
        if only_ids is not None:
            filt['_id'] = {'$in': list(only_ids)}
        if exclude_ids:
            filt.setdefault('_id', {})['$nin'] = list(exclude_ids)
        tf = _type_filter(output_type, 'output_type', 'output_sub_type')
        if tf:
            filt['$and'] = [*filt.get('$and', []), tf]
        if available_only:
            filt['is_available_by_default'] = True
        elif exclude_available:
            # 玩家頁：預設可用的藍圖每個人本來就有（視同已登記），不列出來
            filt['is_available_by_default'] = {'$ne': True}
        if missing_zh:
            filt['name_zh'] = {'$in': [None, '']}

        rows, total, match = name_search.find(cls._col(), filt, query, cls.NAME_FIELDS, cls.PROJECTION,
                                              sort=[('name', ASCENDING)], offset=offset, limit=limit,
                                              relevance=not sort_by)
        if meta is not None:
            meta['match'] = match
        return cls._fill_zh(rows), total

    @classmethod
    def for_output_item(cls, item_uuid: str) -> list:
        """做出這個物品的所有配方（給物品詳細頁「怎麼做出來」用）。"""
        if not (item_uuid or '').strip():
            return []
        return list(cls._col().find(
            {'output_item_uuid': item_uuid.strip(), 'is_current': True},
            cls.DETAIL_PROJECTION).sort('name', ASCENDING))

    @classmethod
    def materials(cls, blueprint_uuids) -> list:
        """這些藍圖用到的所有材料名稱。"""
        values = cls._col().distinct('ingredients.name', {'_id': {'$in': list(blueprint_uuids)}})
        return sorted((v for v in values if v), key=str.lower)

    @classmethod
    def uuids_using(cls, blueprint_uuids, materials) -> set:
        """這些藍圖裡，用到任一種材料的。"""
        return {d['_id'] for d in cls._col().find(
            {'_id': {'$in': list(blueprint_uuids)}, 'ingredients.name': {'$in': list(materials)}}, {'_id': 1})}

    @classmethod
    def dismantle_materials(cls, visible_only: bool = False) -> list:
        """拆解回收會拿到的所有材料名稱（給倉庫「拆解材料」篩選的下拉）；visible_only＝只看玩家看得到的藍圖。"""
        values = cls._col().distinct('dismantle_returns.name',
                                     add_visibility_filter({'is_current': True}, visible_only=visible_only))
        return sorted((v for v in values if v), key=str.lower)

    @classmethod
    def dismantlable_items(cls, item_ids=None, visible_only: bool = False) -> dict:
        """可拆解的物品（有藍圖、而且藍圖有拆解回收）：`{物品 uuid: [拆解回收…]}`。

        item_ids 給定時只查這幾個物品（列表頁附上每筆的拆解回收）；None＝全部（「只看可拆解」篩選）。
        同一個物品有好幾張藍圖時合併、同名材料只留一筆。
        """
        filt = {'is_current': True, 'output_item_uuid': {'$nin': [None, '']}, 'dismantle_returns.0': {'$exists': True}}
        add_visibility_filter(filt, visible_only=visible_only)
        if item_ids is not None:
            filt['output_item_uuid'] = {'$in': [i for i in item_ids if i]}
        out: dict = {}
        for row in cls._col().find(filt, {'output_item_uuid': 1, 'dismantle_returns': 1}):
            hits = out.setdefault(row['output_item_uuid'], [])
            seen = {h.get('name') for h in hits}
            for ret in row.get('dismantle_returns') or []:
                if ret.get('name') and ret.get('name') not in seen:
                    hits.append({'name': ret.get('name'), 'resource_type_uuid': ret.get('resource_type_uuid'),
                                 'quantity_scu': ret.get('quantity_scu'),
                                 # 物品類材料（解包補充的藍圖才有）是個數
                                 **({'quantity': ret['quantity']} if ret.get('quantity') is not None else {})})
                    seen.add(ret.get('name'))
        return out

    @classmethod
    def dismantle_by_item(cls, materials, visible_only: bool = False) -> dict:
        """拆解後會回收所選材料（多選取聯集）的物品：`{物品 uuid: [符合的拆解回收…]}`。

        物品主檔（item_master）本身沒有拆解資訊——拆解回收記在「做出這個物品的藍圖」上
        （blueprint_master.dismantle_returns，靠 output_item_uuid 對到物品），
        所以只有可製造的物品查得到。同一個物品有好幾張藍圖時合併、同名材料只留一筆。
        """
        names = _clean_list(materials)
        if not names:
            return {}
        wanted = set(names)
        out: dict = {}
        for row in cls._col().find(
                add_visibility_filter({'is_current': True, 'output_item_uuid': {'$nin': [None, '']},
                                       'dismantle_returns.name': {'$in': names}}, visible_only=visible_only),
                {'output_item_uuid': 1, 'dismantle_returns': 1}):
            hits = out.setdefault(row['output_item_uuid'], [])
            seen = {h.get('name') for h in hits}
            for ret in row.get('dismantle_returns') or []:
                if ret.get('name') in wanted and ret.get('name') not in seen:
                    hits.append({'name': ret.get('name'), 'resource_type_uuid': ret.get('resource_type_uuid'),
                                 'quantity_scu': ret.get('quantity_scu'),
                                 # 物品類材料（解包補充的藍圖才有）是個數
                                 **({'quantity': ret['quantity']} if ret.get('quantity') is not None else {})})
                    seen.add(ret.get('name'))
        return out

    #: 礦物名稱 → 藍圖材料名稱的特例（礦床裡是 Raw Ice，藍圖材料是 Pressurized Ice）
    _MATERIAL_ALIASES = {'ice': ['pressurized ice']}

    @classmethod
    def by_material(cls, materials, visible_only: bool = False) -> list:
        """用到這些材料（礦物）的藍圖，依名稱排序；每筆附 `hits`（符合的材料與用量）。

        礦物資料庫的名稱有 (Ore)／(Raw)／(Pure)／(R) 後綴或 Raw 前綴（Iron (Ore)、Raw Ice），
        藍圖材料用的是精煉後的名稱（Iron、Pressurized Ice），比對時兩邊都去掉後綴、不分大小寫
        （規則同 src/models/uex_commodity.base_name）。
        """
        from src.models.uex_commodity import base_name

        wanted = set()
        for m in _clean_list(materials):
            b = base_name(m)
            if b:
                wanted.add(b)
                wanted.update(cls._MATERIAL_ALIASES.get(b, []))
        if not wanted:
            return []
        filt: dict = {'is_current': True}
        names = [n for n in cls._col().distinct('ingredients.name', filt) if n and base_name(n) in wanted]
        if not names:
            return []
        filt['ingredients.name'] = {'$in': names}
        add_visibility_filter(filt, visible_only=visible_only)
        hit_names = set(names)
        out = []
        for row in cls._col().find(filt, {**cls.PROJECTION, 'ingredients': 1}).sort('name', ASCENDING):
            ings = row.pop('ingredients', None) or []
            row['hits'] = [{'name': i.get('name'), 'kind': i.get('kind'), 'quantity': i.get('quantity'),
                            'quantity_scu': i.get('quantity_scu')}
                           for i in ings if i.get('name') in hit_names]
            out.append(row)
        return out

    @classmethod
    def output_types(cls, visible_only: bool = False) -> list:
        """所有產出物類型（給前端做篩選下拉）；visible_only＝只看玩家看得到的藍圖。"""
        values = cls._col().distinct('output_type', add_visibility_filter({'is_current': True}, visible_only=visible_only))
        return sorted(v for v in values if v)

    @classmethod
    def output_type_tree(cls, visible_only: bool = False) -> list:
        """產出物類型＋底下的子類型：[{type, sub_types}]（篩選值可用「類型/子類型」，跟 ItemMaster.type_tree 一樣）。
        只有一種子類型的不列（例如 WeaponGun 全部是 Gun，細分沒有意義）。"""
        filt = add_visibility_filter({'is_current': True, 'output_type': {'$nin': [None, '']}}, visible_only=visible_only)
        tree: dict = {}
        for row in cls._col().aggregate([{'$match': filt},
                                         {'$group': {'_id': {'t': '$output_type', 's': '$output_sub_type'}}}]):
            subs = tree.setdefault(row['_id'].get('t'), set())
            st = row['_id'].get('s')
            if st and st != 'UNDEFINED' and TYPE_SEP not in str(st):
                subs.add(st)
        return [{'type': t, 'sub_types': sorted(tree[t]) if len(tree[t]) > 1 else []} for t in sorted(tree)]

    @classmethod
    def resolve_ids(cls, ids) -> dict:
        """一堆 uuid（可能是藍圖本身，也可能是產出物品）→ `{輸入的 uuid: 藍圖 uuid}`。

        給任務的獎勵藍圖用：上游有時只給產出物品的 uuid（見 src/scdata.py 的
        parse_blueprint_pools）。同一個物品有好幾張配方時取第一張現行的。
        """
        ids = [i for i in {str(i) for i in (ids or []) if i} if i]
        if not ids:
            return {}
        out = {}
        for row in cls._col().find(
                {'$or': [{'_id': {'$in': ids}}, {'output_item_uuid': {'$in': ids}}]},
                {'_id': 1, 'output_item_uuid': 1, 'is_current': 1}).sort('is_current', -1):
            if row['_id'] in ids:
                out.setdefault(row['_id'], row['_id'])
            if row.get('output_item_uuid') in ids:
                out.setdefault(row['output_item_uuid'], row['_id'])
        return out

    @classmethod
    def uuids_of_type(cls, output_type, limit: int = 2000) -> list:
        """某個產出類型底下所有現行藍圖的 uuid，給「查詢 › 持有藍圖」的
        「藍圖類型」欄位篩選當 join key 用（見 Blueprint.find_holders 的
        blueprint_uuids 參數）。

        玩家自由輸入、沒有對到主檔的登記天生沒有 blueprint_uuid，篩類型時
        本來就篩不到那些——是預期行為，不是這支的責任。

        output_type 可以是單一類型或多個類型（「藍圖類型」欄位可多選，取聯集）。
        """
        types = _clean_list(output_type)
        if not types:
            return []
        rows = cls._col().find(
            {'is_current': True, **_type_filter(types, 'output_type', 'output_sub_type')}, {'_id': 1},
        ).limit(max(1, min(limit, 5000)))
        return [r['_id'] for r in rows]

    @classmethod
    def count_current(cls) -> int:
        return cls._col().count_documents({'is_current': True})


class SyncRun:
    """同步批次紀錄，用來讓前端顯示「資料更新到哪個版本」。"""

    COLLECTION = 'sync_runs'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @classmethod
    def latest(cls) -> Optional[dict]:
        return cls._col().find_one(sort=[('started_at', -1)])

    @classmethod
    def _filter(cls, ok: Optional[bool] = None, jobs: Optional[list] = None) -> dict:
        """同步紀錄的篩選條件：ok＝只看成功／失敗；jobs＝含任一個同步項目（新版紀錄的 jobs 欄位）。"""
        query: dict = {}
        if ok is not None:
            query['ok'] = ok
        if jobs:
            query['jobs'] = {'$in': list(jobs)}
        return query

    @classmethod
    def recent(cls, limit: int = 10, offset: int = 0, ok: Optional[bool] = None,
               jobs: Optional[list] = None) -> list:
        cursor = cls._col().find(cls._filter(ok, jobs), {'stats': 0}).sort('started_at', -1)
        if offset:
            cursor = cursor.skip(offset)
        return list(cursor.limit(limit))

    @classmethod
    def count(cls, ok: Optional[bool] = None, jobs: Optional[list] = None) -> int:
        return cls._col().count_documents(cls._filter(ok, jobs))

    #: 逐資源明細回給前端的欄位（stats 每筆還可能有其他內部欄位，只挑顯示用的）
    STAT_FIELDS = ('resource', 'collection', 'seen', 'written', 'skipped', 'retired')

    @classmethod
    def get(cls, run_id: str) -> Optional[dict]:
        """單筆同步紀錄（含 stats 逐資源明細與完整 errors），找不到回 None。

        新版紀錄的 _id 是 uuid 字串；很舊的紀錄可能是 ObjectId，兩種都試。
        """
        doc = cls._col().find_one({'_id': run_id})
        if doc is None and ObjectId.is_valid(run_id):
            doc = cls._col().find_one({'_id': ObjectId(run_id)})
        if doc is None:
            return None
        doc['_id'] = str(doc['_id'])
        doc['stats'] = [{k: s[k] for k in cls.STAT_FIELDS if k in s}
                        for s in (doc.get('stats') or []) if isinstance(s, dict)]
        return doc
