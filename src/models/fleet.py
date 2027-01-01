"""艦隊（玩家擁有的船／載具）名冊模型。

跟藍圖名冊（src/models/blueprint.py）同一套設計：每筆是「某位玩家有某款
載具」，`vehicle_uuid` 指向 `vehicle_master`（API 同步的遊戲主檔），
`player_id` 指向 `players._id`。

跟藍圖不同的是多了 `quantity` —— 同一款船可能買了好幾艘（例如兩台
Cyclone 當地面接駁），所以一款一筆、另外記數量，而不是一艘一筆（那樣
「誰有這艘船」的統計會把同一個人算好幾次）。
"""

import re
from datetime import datetime

from bson import ObjectId
from pymongo import UpdateOne
from pymongo.errors import BulkWriteError, DuplicateKeyError

from src.models.blueprint import _redact_contact
from src.models import name_search
from src.models.item import VehicleMaster
from src.models.holder_query import count_match, scid_condition
from src.mongo import get_db

#: 單款船最多登記幾艘。遊戲裡沒有真的上限，但數字欄位沒有上限的話，
#: 打錯一個 0 就會讓「艦隊總數」之類的統計失真，99 對公會用途已經很寬鬆。
MAX_QUANTITY = 99

#: 「查詢 › 持有船艦」每一款船最多列出幾位持有者（總數另外用 holder_count 帶出去），
#: 理由同 src/models/blueprint.py 的 HOLDERS_PER_GROUP。
HOLDERS_PER_GROUP = 50

#: 玩家名冊一個人最多能有幾筆艦隊登記（查「我的艦隊」時的上限），
#: 比 vehicle_master 全部筆數（約 300）高就不會截斷。
PLAYER_MAX = 1000

#: 配件連結（例如 erkul.games 的分享連結）：玩家在自己的艦隊登記上填，公開給其他玩家看
LOADOUT_MAX_LINKS = 10
LOADOUT_LABEL_MAX = 50
#: 配件網址上限（本站「配裝模擬」的分享連結把換過的格子編在網址裡，換很多格時會比較長）
LOADOUT_URL_MAX = 2000
#: 每艘船自己看的區別名稱（同一款船有好幾艘時用），只回給登記者本人
UNIT_NAME_MAX = 50
#: 每艘船的標籤（只有登記者本人看得到，「我的艦隊」可以用標籤篩選）：內建兩個，也可以自己打
TAG_PRESETS = ('遊戲幣', '現金')
TAG_MAX_LEN = 20
TAGS_PER_UNIT = 8
_URL_RE = re.compile(r'^https?://[^\s/]+\.[^\s]+$', re.IGNORECASE)
#: 只填分享代碼（https://erkul.games/s/abcd1234 後面那段）時補成完整網址
ERKUL_SHARE_BASE = 'https://erkul.games/s/'
_SHARE_CODE_RE = re.compile(r'^[A-Za-z0-9_-]{4,64}$')
_BARE_HOST_RE = re.compile(r'^[a-z0-9-]+(\.[a-z0-9-]+)+/\S*$', re.IGNORECASE)


def normalize_loadout_url(value: str) -> str:
    """配件網址：完整網址照用；只填 erkul 分享代碼（例如 abcd1234）補成
    https://erkul.games/s/<代碼>；少了 https:// 的（erkul.games/s/xxx）補上。"""
    text = (value or '').strip()
    if _SHARE_CODE_RE.match(text):
        return ERKUL_SHARE_BASE + text
    if _BARE_HOST_RE.match(text):
        return 'https://' + text
    return text


def clean_loadout_links(links, previous=None) -> list:
    """驗證並整理配件連結 [{label, url, private}]，回傳 [{label, url, added_at[, private]}]（空清單＝清掉）。

    private＝true 的不公開：只有本人（我的艦隊）和後台看得到，查詢持有資訊不列（見 find_holders）；
    預設公開，公開的不存 private 欄位。

    網址沒變的保留原本的 added_at——外部配裝計算器的分享連結是當時遊戲版本的配置，
    看加入時間才知道多舊。格式不對丟 ValueError（訊息直接給玩家看）。
    """
    if not isinstance(links, list):
        raise ValueError('配件連結格式錯誤')
    if len(links) > LOADOUT_MAX_LINKS:
        raise ValueError(f'配件網址最多 {LOADOUT_MAX_LINKS} 條')
    added = {l.get('url'): l.get('added_at') for l in previous or [] if isinstance(l, dict)}
    now = datetime.utcnow()
    out, seen = [], set()
    for i, link in enumerate(links, 1):
        if not isinstance(link, dict):
            raise ValueError(f'第 {i} 條配件連結格式錯誤')
        url = normalize_loadout_url(link.get('url')) if isinstance(link.get('url'), str) else ''
        label = link.get('label').strip() if isinstance(link.get('label'), str) else ''
        if not url:
            raise ValueError(f'第 {i} 條配件網址是空的')
        if not _URL_RE.match(url):
            raise ValueError(f'第 {i} 條配件網址格式不對（填 erkul 分享代碼或完整網址）')
        if len(url) > LOADOUT_URL_MAX:
            raise ValueError(f'第 {i} 條配件網址太長')
        if len(label) > LOADOUT_LABEL_MAX:
            raise ValueError(f'第 {i} 條配件網址標籤最多 {LOADOUT_LABEL_MAX} 字')
        if url in seen:
            continue
        seen.add(url)
        row = {'label': label or None, 'url': url, 'added_at': added.get(url) or now}
        if link.get('private') is True:
            row['private'] = True
        out.append(row)
    return out


def public_links(links) -> list:
    """拿掉不公開的配件連結（給其他玩家看的）。"""
    return [l for l in links or [] if isinstance(l, dict) and not l.get('private')]


def clean_unit_names(names, quantity: int) -> list:
    """整理每艘船的區別名稱：第 i 個對應第 i 艘，空字串＝沒取名；
    超過數量的截掉、結尾的空白名稱去掉。格式不對丟 ValueError。"""
    if not isinstance(names, list):
        raise ValueError('區別名稱格式錯誤')
    out = []
    for i, name in enumerate(names[:max(0, int(quantity))], 1):
        if name is None:
            name = ''
        if not isinstance(name, str):
            raise ValueError(f'第 {i} 艘的區別名稱格式錯誤')
        name = name.strip()
        if len(name) > UNIT_NAME_MAX:
            raise ValueError(f'第 {i} 艘的區別名稱最多 {UNIT_NAME_MAX} 字')
        out.append(name)
    while out and not out[-1]:
        out.pop()
    return out


def clean_unit_tags(tags, quantity: int) -> list:
    """整理每艘船的標籤：第 i 個對應第 i 艘（[] ＝沒有標籤）；同一艘重複的去掉、超過數量的截掉、結尾空的去掉。
    格式不對丟 ValueError。"""
    if not isinstance(tags, list):
        raise ValueError('標籤格式錯誤')
    out = []
    for i, unit in enumerate(tags[:max(0, int(quantity))], 1):
        if unit is None:
            unit = []
        if not isinstance(unit, list):
            raise ValueError(f'第 {i} 艘的標籤格式錯誤')
        clean = []
        for tag in unit:
            if not isinstance(tag, str):
                raise ValueError(f'第 {i} 艘的標籤格式錯誤')
            tag = ' '.join(tag.split())
            if not tag or tag in clean:
                continue
            if len(tag) > TAG_MAX_LEN:
                raise ValueError(f'標籤最多 {TAG_MAX_LEN} 字')
            clean.append(tag)
        if len(clean) > TAGS_PER_UNIT:
            raise ValueError(f'每艘最多 {TAGS_PER_UNIT} 個標籤')
        out.append(clean)
    while out and not out[-1]:
        out.pop()
    return out


def unit_loadouts_of(doc: dict) -> list:
    """每艘船各自的配件網址 [[{label, url, added_at}], ...]（第 i 個對應第 i 艘）。

    舊資料只有整筆的 loadout_links（還沒分艘）：當作第 1 艘的。"""
    units = doc.get('unit_loadouts')
    if isinstance(units, list) and units:
        return [u if isinstance(u, list) else [] for u in units]
    legacy = doc.get('loadout_links') or []
    return [legacy] if legacy else []


def merge_unit_loadouts(units: list) -> list:
    """所有艘的配件網址合併（同網址只留一次）——存回整筆的 loadout_links，
    給「查詢 › 持有船艦」與後台列表用（那邊不分艘）。"""
    out, seen = [], set()
    for links in units:
        for link in links or []:
            if link.get('url') and link['url'] not in seen:
                seen.add(link['url'])
                out.append(link)
    return out


def _trim_units(units: list, quantity: int) -> list:
    units = [list(u or []) for u in units[:max(0, int(quantity))]]
    while units and not units[-1]:
        units.pop()
    return units


def clamp_quantity(value, default: int = 1) -> int:
    """把 client 傳來的數量轉成 1..MAX_QUANTITY 的整數；轉不了就用 default。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(n, MAX_QUANTITY))


def _vehicle_summary(master: dict | None) -> dict | None:
    if not master:
        return None
    return {
        'name': master.get('name'),
        'name_zh': master.get('name_zh'),
        'size_class': master.get('size_class'),
        'vehicle_type': master.get('vehicle_type'),
        'manufacturer_code': master.get('manufacturer_code'),
        'manufacturer_name': master.get('manufacturer_name'),
        'role': master.get('role'),
        'role_zh': master.get('role_zh'),
        'career': master.get('career'),
        'cargo_capacity_scu': master.get('cargo_capacity_scu'),   # 貨艙（SCU）
        'crew_max': master.get('crew_max'),   # 建議乘員（戰術小隊顯示「3 / 6 人」）
        'msrp': master.get('msrp'),   # 官網現金價（美金）
        'is_current': master.get('is_current'),
        'note': master.get('note'),   # 後台手寫的說明
        'system_note': master.get('system_note'),   # 同名變體的區別（自動產生）
        'image': master.get('image'),   # 艦船圖片（src/ship_images.py）
    }


class Fleet:
    COLLECTION = 'fleet'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc = dict(doc)
        doc['_id'] = str(doc['_id'])
        if doc.get('player_id'):
            doc['player_id'] = str(doc['player_id'])
        return doc

    # ── 自己的艦隊 ─────────────────────────────────────────────────

    @classmethod
    def find_for_player(cls, player_id: str) -> list:
        """某位玩家的艦隊（不含已刪除），每筆補上 `vehicle`（主檔摘要）。"""
        try:
            query = {'player_id': ObjectId(player_id), 'deleted_at': None}
        except Exception:
            return []
        rows = [cls._serialize(r) for r in
                cls._col().find(query).sort('name', 1).limit(PLAYER_MAX)]
        masters = VehicleMaster.by_ids(r.get('vehicle_uuid') for r in rows)
        # 補充船被 Wiki 用另一個 uuid 收錄（source_merge 記 superseded_by），而這位玩家兩筆都有：舊的那筆標「舊版資料」
        mine = {r.get('vehicle_uuid') for r in rows}
        superseded = {d['_id']: d['superseded_by'] for d in VehicleMaster._col().find(
            {'_id': {'$in': list(mine)}, 'superseded_by': {'$nin': [None, '']}}, {'superseded_by': 1})}
        for row in rows:
            row['vehicle'] = _vehicle_summary(masters.get(row.get('vehicle_uuid')))
            target = superseded.get(row.get('vehicle_uuid'))
            row['superseded_by'] = target if target in mine else None
            row['unit_loadouts'] = unit_loadouts_of(row)   # 每艘各自的配件網址（舊資料算第 1 艘的）
            # 每艘的標籤（只回給本人）；匯入把數量改少時可能還留著多的，這裡照數量截
            row['unit_tags'] = (row.get('unit_tags') or [])[:clamp_quantity(row.get('quantity'))]
        return rows

    @classmethod
    def registered_uuids_for_player(cls, player_id: str, uuids=None) -> set:
        """這位玩家已經登記過哪些載具 uuid（批量登記頁標「已登記」、送出時再擋一次）。"""
        try:
            query = {'player_id': ObjectId(player_id), 'deleted_at': None}
        except Exception:
            return set()
        if uuids is not None:
            wanted = [u for u in {str(u) for u in uuids if u} if u]
            if not wanted:
                return set()
            query['vehicle_uuid'] = {'$in': wanted}
        return {row['vehicle_uuid'] for row in
                cls._col().find(query, {'vehicle_uuid': 1, '_id': 0})
                if row.get('vehicle_uuid')}

    @classmethod
    def bulk_create_for_player(cls, player_id: str, items, quantity: int = 1, tags=None) -> dict:
        """一次登記多款載具，回傳 `{'added': [...], 'skipped': [...]}`。

        `items` 是 `[{'uuid':…, 'name':…}, …]`，名稱由呼叫端從主檔取。
        tags：登記時每一艘都加上的標籤（規則同 clean_unit_tags，格式不對丟 ValueError；只套在這次新增的）。
        已經登記過的款式**跳過**（要加艘數請到「我的艦隊」改數量），理由跟
        藍圖批量登記一樣：手滑按兩下不該多出一整批重複資料。並發重複由
        src/mongo.py 的 (player_id, vehicle_uuid) partial 唯一索引擋下，撞到的
        歸類成 skipped。
        """
        pairs = [(str(item.get('uuid') or '').strip(), item.get('name') or '')
                 for item in (items or [])]
        pairs = [(uuid, name) for uuid, name in pairs if uuid and name]
        if not pairs:
            return {'added': [], 'skipped': []}
        qty = clamp_quantity(quantity)
        unit_tags = []
        if tags:
            if not isinstance(tags, list):
                raise ValueError('標籤格式錯誤')
            one = clean_unit_tags([tags], 1)
            unit_tags = [list(one[0]) for _ in range(qty)] if one else []

        already = cls.registered_uuids_for_player(player_id, [u for u, _ in pairs])
        seen = set()
        fresh = []
        for uuid, name in pairs:
            if uuid in already or uuid in seen:
                continue
            seen.add(uuid)
            fresh.append((uuid, name))
        if not fresh:
            return {'added': [], 'skipped': sorted({u for u, _ in pairs})}

        now = datetime.utcnow()
        docs = [{
            'player_id':    ObjectId(player_id),
            'vehicle_uuid': uuid,
            'name':         name,
            'quantity':     qty,
            'notes':        '',
            'created_at':   now,
            'updated_at':   now,
            'deleted_at':   None,
            **({'unit_tags': [list(t) for t in unit_tags]} if unit_tags else {}),
        } for uuid, name in fresh]

        added = [uuid for uuid, _ in fresh]
        try:
            cls._col().insert_many(docs, ordered=False)
        except BulkWriteError as err:
            write_errors = err.details.get('writeErrors', [])
            if any(e.get('code') != 11000 for e in write_errors):
                raise
            # 用 index 回推是哪一筆撞到，理由見 Blueprint.bulk_create_for_player
            duplicated = set()
            for e in write_errors:
                pos = e.get('index')
                if isinstance(pos, int) and 0 <= pos < len(docs):
                    duplicated.add(docs[pos]['vehicle_uuid'])
                else:
                    uuid = (e.get('keyValue') or {}).get('vehicle_uuid')
                    if uuid:
                        duplicated.add(uuid)
            added = [uuid for uuid in added if uuid not in duplicated]
            already = set(already) | duplicated

        return {'added': added, 'skipped': sorted(already)}

    @classmethod
    def add_units_for_player(cls, player_id: str, uuid: str, name: str, count: int = 1,
                             tags=None, note: str = '') -> dict:
        """買到了：把 count 艘登記進艦隊（願望清單的「已購買」用）。

        還沒登記這款 → 新增一筆；已經有 → 艘數加上去（新的這幾艘排在最後）。tags＝新的每一艘都加上的標籤
        （規則同 clean_unit_tags），note 寫進備註（原本有備註就換行接在後面）。超過每款上限丟 ValueError。
        回傳 {fleet_id, quantity（登記後的總艘數）, added（這次加了幾艘）, created（是不是新的一筆）}。
        """
        try:
            pid = ObjectId(player_id)
        except Exception:
            raise ValueError('找不到玩家資料')
        try:
            count = int(count)
        except (TypeError, ValueError):
            raise ValueError('艘數要是整數')
        if count < 1:
            raise ValueError('艘數要大於 0')
        one = clean_unit_tags([tags], 1) if tags else []
        new_tags = list(one[0]) if one else []
        note = ' '.join(str(note or '').split())[:200]
        now = datetime.utcnow()
        query = {'player_id': pid, 'vehicle_uuid': uuid, 'deleted_at': None}
        for _ in range(2):
            current = cls._col().find_one(query, {'quantity': 1, 'unit_tags': 1, 'notes': 1})
            if not current:
                if count > MAX_QUANTITY:
                    raise ValueError(f'每款最多登記 {MAX_QUANTITY} 艘')
                doc = {'player_id': pid, 'vehicle_uuid': uuid, 'name': name, 'quantity': count,
                       'notes': note, 'created_at': now, 'updated_at': now, 'deleted_at': None}
                if new_tags:
                    doc['unit_tags'] = [list(new_tags) for _ in range(count)]
                try:
                    fid = cls._col().insert_one(doc).inserted_id
                except DuplicateKeyError:
                    continue      # 同時有人新增了同一款：改走「加艘數」
                return {'fleet_id': str(fid), 'quantity': count, 'added': count, 'created': True}
            old = clamp_quantity(current.get('quantity'))
            total = old + count
            if total > MAX_QUANTITY:
                raise ValueError(f'每款最多登記 {MAX_QUANTITY} 艘（已經有 {old} 艘）')
            sets = {'quantity': total, 'updated_at': now}
            if new_tags:
                units = [list(t) for t in (current.get('unit_tags') or [])[:old]]
                units += [[] for _ in range(old - len(units))]
                sets['unit_tags'] = clean_unit_tags(units + [list(new_tags) for _ in range(count)], total)
            if note:
                sets['notes'] = '\n'.join(x for x in (current.get('notes') or '', note) if x)[:500]
            res = cls._col().update_one({**query, '_id': current['_id'], 'quantity': current.get('quantity')},
                                        {'$set': sets})
            if res.matched_count:
                return {'fleet_id': str(current['_id']), 'quantity': total, 'added': count, 'created': False}
        raise ValueError('登記時資料剛好被改動，請再試一次')

    @classmethod
    def update_for_player(cls, fleet_id: str, player_id: str, *,
                          quantity=None, notes=None, loadout_links=None,
                          unit_names=None, unit_loadout=None, unit_tags=None, auec_terminal=None) -> bool:
        """改自己名下某筆登記的數量／備註／配件連結／每艘的區別名稱（只能改自己的）。

        unit_loadout＝{unit: 第幾艘（1 起算）, links: [...]}：只改那一艘的配件網址
        （存在 unit_loadouts，整筆的 loadout_links 跟著重算成所有艘的合併）。
        loadout_links、unit_names 格式不對丟 ValueError（見 clean_loadout_links、
        clean_unit_names）。數量改少時，多出來那幾艘的區別名稱、配件網址、標籤一起截掉。
        unit_tags＝每艘的標籤（整份取代，見 clean_unit_tags）。
        auec_terminal＝遊戲幣總價用哪個購買地點的價格（UEX 終端 id；'' ＝用最低價）。
        """
        try:
            query = {'_id': ObjectId(fleet_id), 'player_id': ObjectId(player_id),
                     'deleted_at': None}
        except Exception:
            return False
        set_fields: dict = {}
        current = None
        if (loadout_links is not None or unit_names is not None or quantity is not None
                or unit_loadout is not None or unit_tags is not None):
            current = cls._col().find_one(
                query, {'loadout_links': 1, 'unit_names': 1, 'quantity': 1, 'unit_loadouts': 1, 'unit_tags': 1})
            if not current:
                return False
        if quantity is not None:
            set_fields['quantity'] = clamp_quantity(quantity)
        if notes is not None:
            set_fields['notes'] = str(notes)[:500]
        if auec_terminal is not None:
            set_fields['auec_terminal'] = str(auec_terminal).strip()[:40] or None
        if loadout_links is not None:
            set_fields['loadout_links'] = clean_loadout_links(loadout_links, current.get('loadout_links'))
        if current is not None:
            qty = set_fields.get('quantity') or clamp_quantity(current.get('quantity'))
            if unit_names is not None:
                set_fields['unit_names'] = clean_unit_names(unit_names, qty)
            elif current.get('unit_names') and len(current['unit_names']) > qty:
                set_fields['unit_names'] = clean_unit_names(current['unit_names'], qty)
            if unit_tags is not None:
                set_fields['unit_tags'] = clean_unit_tags(unit_tags, qty)
            elif current.get('unit_tags') and len(current['unit_tags']) > qty:
                set_fields['unit_tags'] = clean_unit_tags(current['unit_tags'], qty)
            # 舊 API 的 loadout_links（整筆取代）＝全部算第 1 艘的
            units = [set_fields['loadout_links']] if loadout_links is not None else unit_loadouts_of(current)
            if unit_loadout is not None:
                if not isinstance(unit_loadout, dict):
                    raise ValueError('配件網址格式錯誤')
                try:
                    idx = int(unit_loadout.get('unit')) - 1
                except (TypeError, ValueError):
                    raise ValueError('要設定第幾艘的配件網址？')
                if not 0 <= idx < qty:
                    raise ValueError(f'只有 {qty} 艘，沒有第 {idx + 1} 艘')
                units += [[] for _ in range(idx + 1 - len(units))]
                units[idx] = clean_loadout_links(unit_loadout.get('links'), units[idx])
            if (unit_loadout is not None or loadout_links is not None or len(units) > qty
                    or ('unit_loadouts' not in current and units)):
                units = _trim_units(units, qty)
                set_fields['unit_loadouts'] = units
                set_fields['loadout_links'] = merge_unit_loadouts(units)
        if not set_fields:
            return False
        set_fields['updated_at'] = datetime.utcnow()
        return cls._col().update_one(query, {'$set': set_fields}).matched_count > 0

    @classmethod
    def batch_tag_for_player(cls, player_id: str, fleet_ids, tag, action: str) -> dict:
        """艦長室「勾選設定標籤」：勾選的幾筆登記，每一艘都加上（add）或拿掉（remove）同一個標籤，其他標籤不動。

        只動自己名下、沒刪除的；加上時已經有 TAGS_PER_UNIT 個標籤的那艘跳過（算在 full）。
        回 {updated: 有改到的筆數, full: 因為標籤滿了沒加上的艘數, unit_tags: {登記 id: 改完的每艘標籤}}。
        格式不對丟 ValueError。"""
        if action not in ('add', 'remove'):
            raise ValueError('要加上還是移除標籤？')
        if not isinstance(tag, str) or not ' '.join(tag.split()):
            raise ValueError('請選擇或輸入標籤')
        tag = ' '.join(tag.split())
        if len(tag) > TAG_MAX_LEN:
            raise ValueError(f'標籤最多 {TAG_MAX_LEN} 字')
        if not isinstance(fleet_ids, list) or not fleet_ids:
            raise ValueError('請先勾選要設定的船')
        if len(fleet_ids) > PLAYER_MAX:
            raise ValueError(f'一次最多 {PLAYER_MAX} 筆')
        try:
            pid = ObjectId(player_id)
            oids = list({ObjectId(str(i)) for i in fleet_ids})
        except Exception:
            raise ValueError('勾選的資料格式錯誤')
        full, out, ops = 0, {}, []
        now = datetime.utcnow()
        for doc in cls._col().find({'_id': {'$in': oids}, 'player_id': pid, 'deleted_at': None},
                                   {'quantity': 1, 'unit_tags': 1}):
            qty = clamp_quantity(doc.get('quantity'))
            tags = [list(t or []) for t in (doc.get('unit_tags') or [])[:qty]]
            tags += [[] for _ in range(qty - len(tags))]
            changed = False
            for unit in tags:
                if action == 'add' and tag not in unit:
                    if len(unit) >= TAGS_PER_UNIT:
                        full += 1
                        continue
                    unit.append(tag)
                    changed = True
                elif action == 'remove' and tag in unit:
                    unit.remove(tag)
                    changed = True
            tags = clean_unit_tags(tags, qty)
            out[str(doc['_id'])] = tags
            if changed:
                ops.append(UpdateOne({'_id': doc['_id']}, {'$set': {'unit_tags': tags, 'updated_at': now}}))
        if ops:   # 一次寫回（最多 PLAYER_MAX 筆）
            cls._col().bulk_write(ops, ordered=False)
        return {'updated': len(ops), 'full': full, 'unit_tags': out}

    @classmethod
    def remove_unit(cls, fleet_id: str, player_id: str, unit) -> bool:
        """同款船有好幾艘時，刪掉其中一艘（第 unit 艘，1 起算）：數量減 1，
        那一艘的區別名稱、配件網址一起拿掉，後面的往前補。只剩 1 艘時請刪整筆，丟 ValueError。"""
        try:
            query = {'_id': ObjectId(fleet_id), 'player_id': ObjectId(player_id), 'deleted_at': None}
        except Exception:
            return False
        current = cls._col().find_one(
            query, {'loadout_links': 1, 'unit_names': 1, 'quantity': 1, 'unit_loadouts': 1, 'unit_tags': 1})
        if not current:
            return False
        qty = clamp_quantity(current.get('quantity'))
        try:
            idx = int(unit) - 1
        except (TypeError, ValueError):
            raise ValueError('要刪第幾艘？')
        if qty <= 1:
            raise ValueError('只剩 1 艘，請刪除整筆登記')
        if not 0 <= idx < qty:
            raise ValueError(f'只有 {qty} 艘，沒有第 {idx + 1} 艘')
        names = list(current.get('unit_names') or [])
        units = unit_loadouts_of(current)
        tags = list(current.get('unit_tags') or [])
        if idx < len(tags):
            tags.pop(idx)
        if idx < len(names):
            names.pop(idx)
        if idx < len(units):
            units.pop(idx)
        units = _trim_units(units, qty - 1)
        cls._col().update_one(query, {'$set': {
            'quantity': qty - 1,
            'unit_names': clean_unit_names(names, qty - 1),
            'unit_tags': clean_unit_tags(tags, qty - 1),
            'unit_loadouts': units,
            'loadout_links': merge_unit_loadouts(units),
            'updated_at': datetime.utcnow(),
        }})
        return True

    @classmethod
    def soft_delete(cls, fleet_id: str, player_id: str) -> bool:
        """軟刪除自己名下的一筆登記（開發原則：重要資料不永久刪除）。"""
        try:
            query = {'_id': ObjectId(fleet_id), 'player_id': ObjectId(player_id),
                     'deleted_at': None}
        except Exception:
            return False
        result = cls._col().update_one(
            query, {'$set': {'deleted_at': datetime.utcnow()}})
        return result.matched_count > 0

    # ── 後台：玩家擁有艦船（唯讀列表）─────────────────────────────────

    ADMIN_SORTS = {'name': [('name_lower', 1), ('player_key', 1)],
                   'player': [('player_key', 1), ('name_lower', 1)],
                   'quantity': [('quantity', -1), ('name_lower', 1)],
                   'updated': [('updated_at', -1)],
                   'manufacturer': [('manufacturer_code', 1), ('name_lower', 1)],
                   'role': [('role', 1), ('name_lower', 1)],
                   'size': [('size_class', 1), ('name_lower', 1)]}

    @classmethod
    def _admin_sort(cls, sort: str, sort_dir: str = '') -> list:
        """ADMIN_SORTS 的排序；sort_dir 給了（點表頭）就用它決定第一個欄位的方向，後面的欄位照舊。"""
        spec = list(cls.ADMIN_SORTS.get(sort) or cls.ADMIN_SORTS['name'])
        if sort_dir in ('asc', 'desc'):
            spec[0] = (spec[0][0], -1 if sort_dir == 'desc' else 1)
        return spec + [('_id', 1)]

    @classmethod
    def admin_list(cls, *, query: str = '', player: str = '', vehicle_uuids=None,
                   sort: str = 'name', sort_dir: str = '', limit: int = 50, offset: int = 0) -> tuple:
        """後台「艦船 › 玩家擁有艦船」：每一筆登記一列（玩家、船、數量），分頁。

        query：船名（英文，部分比對）；vehicle_uuids 不是 None 時改用這些 uuid（中文船名
        由呼叫端先查成 uuid）。player：遊戲ID／暱稱／玩家名稱（部分比對）。
        已軟刪除的登記、已軟刪除的玩家都不列；不回傳玩家自己寫的備註 notes。
        回傳 (rows, total)。
        """
        rows, total = cls._admin_page(query, player, vehicle_uuids, sort, sort_dir, limit, offset)
        if not total and vehicle_uuids is None and name_search.tokens(query):
            # 名稱搜尋規則（見 src/models/name_search.py）：字首比對找不到才退回任意位置
            rows, total = cls._admin_page(query, player, vehicle_uuids, sort, sort_dir, limit, offset, loose=True)
        masters = VehicleMaster.by_ids(r.get('vehicle_uuid') for r in rows)
        out = []
        for r in rows:
            p = r.get('player') or {}
            out.append({
                '_id': str(r['_id']),
                'vehicle_uuid': r.get('vehicle_uuid'),
                'name': r.get('name'),
                'quantity': r.get('quantity'),
                'loadout_links': r.get('loadout_links') or [],
                'created_at': r.get('created_at'),
                'updated_at': r.get('updated_at'),
                'player': {'_id': str(p['_id']) if p.get('_id') else None,
                           'star_citizen_id': p.get('star_citizen_id'),
                           'nickname': p.get('nickname'),
                           'player_name': p.get('player_name')} if p else None,
                'vehicle': _vehicle_summary(masters.get(r.get('vehicle_uuid'))),
            })
        return out, total

    @classmethod
    def summary_for_player(cls, player_id: str):
        """某位玩家的艦隊合計（後台玩家詳細）：{models 款數, ships 艘數, usd 官網價合計, usd_missing 沒有官網價的款數}。

        用玩家 _id 精確比對、不分頁（不受列表 200 筆上限影響）；官網價是載具主檔的 msrp（多來源合併後，RSI 優先），
        × 艘數，跟玩家頁「我的艦隊」的官網價同一個算法（沒填數量當 0）。玩家 id 格式不對回 None。
        """
        try:
            pid = ObjectId(player_id)
        except Exception:
            return None
        rows = list(cls._col().find({'player_id': pid, 'deleted_at': None}, {'vehicle_uuid': 1, 'quantity': 1}))
        # 只要官網價：直接查 msrp，不走 by_ids（它會順便查中文名稱、角色、圖片）
        uuids = list({r.get('vehicle_uuid') for r in rows if r.get('vehicle_uuid')})
        masters = {d['_id']: d for d in VehicleMaster._col().find({'_id': {'$in': uuids}}, {'msrp': 1})} if uuids else {}
        ships, usd, missing = 0, 0.0, 0
        for r in rows:
            qty = int(r.get('quantity') or 0)
            msrp = (masters.get(r.get('vehicle_uuid')) or {}).get('msrp')
            ships += qty
            if isinstance(msrp, (int, float)) and msrp > 0:
                usd += msrp * qty
            else:
                missing += 1
        return {'models': len(rows), 'ships': ships, 'usd': round(usd, 2), 'usd_missing': missing}

    @classmethod
    def _admin_page(cls, query, player, vehicle_uuids, sort, sort_dir, limit, offset, loose=False) -> tuple:
        match: dict = {'deleted_at': None}
        if vehicle_uuids is not None:
            match['vehicle_uuid'] = {'$in': list(vehicle_uuids)}
        else:
            match = name_search.merge(match, name_search.text_fields_filter(query, ['name'], loose=loose))

        pipeline: list = [
            {'$match': match},
            {'$lookup': {'from': 'players', 'localField': 'player_id',
                         'foreignField': '_id', 'as': 'player'}},
            {'$unwind': {'path': '$player', 'preserveNullAndEmptyArrays': True}},
            {'$match': {'$or': [{'player': {'$exists': False}}, {'player.deleted_at': None}]}},
        ]
        if (player or '').strip():
            pattern = {'$regex': re.escape(player.strip()), '$options': 'i'}
            pipeline.append({'$match': {'$or': [{'player.star_citizen_id': pattern},
                                                {'player.nickname': pattern},
                                                {'player.player_name': pattern}]}})
        pipeline += [
            {'$addFields': {'name_lower': {'$toLower': '$name'},
                            'player_key': {'$toLower': {'$ifNull': ['$player.star_citizen_id', '']}}}},
            {'$sort': dict(cls._admin_sort(sort, sort_dir))},
            {'$facet': {
                'rows': [{'$skip': max(0, int(offset))}, {'$limit': max(1, min(int(limit), 200))},
                         {'$project': {'notes': 0, 'unit_names': 0, 'unit_tags': 0, 'name_lower': 0, 'player_key': 0,
                                       'player.password': 0, 'player.password_hash': 0}}],
                'total': [{'$count': 'n'}],
            }},
        ]
        result = next(iter(cls._col().aggregate(pipeline, allowDiskUse=True)), {}) or {}
        rows = result.get('rows') or []
        total = (result.get('total') or [{}])[0].get('n', 0)
        return rows, total

    # ── 公會互查：誰有這款船 ────────────────────────────────────────

    @classmethod
    def find_holders(cls, vehicle_uuids=None, player_scid='', limit: int = 100, *, exclude_uuids=None,
                     holders=(None, None), qty=(None, None), unit_name: str = '', has_loadout: bool = False) -> list:
        """「查詢 › 持有船艦」：同一款船的持有者聚成一組。

        vehicle_uuids：呼叫端用尺寸／類型／廠商／角色／名稱先解析出來的載具
        uuid（見 VehicleMaster.ids_matching_filter）。None 代表不篩載具；
        空陣列代表篩了但沒有載具符合，直接回空。

        player_scid：只看這個人的（比對 players.star_citizen_id）；也可以給清單（取聯集，空清單＝沒有人符合）。
        exclude_uuids：不列這些船（「我沒有的」）；holders／qty＝持有人數、總艘數範圍 (下限, 上限)；
        unit_name：識別名稱關鍵字；has_loadout：只看有公開配件網址的登記。

        回傳欄位不含 notes（那是玩家寫給自己的備註）；每一艘的識別名稱（unit_names）與配件網址（unit_loadouts）
        公開給其他玩家看。Discord 只有本人勾了公開才給，見 src/models/blueprint.py 的 _redact_contact。
        """
        match: dict = {'deleted_at': None}
        if vehicle_uuids is not None:
            if not vehicle_uuids:
                return []
            match['vehicle_uuid'] = {'$in': list(vehicle_uuids)}
        if exclude_uuids:
            match['$nor'] = [{'vehicle_uuid': {'$in': list(exclude_uuids)}}]
        if (unit_name or '').strip():
            match['unit_names'] = {'$regex': re.escape(unit_name.strip()), '$options': 'i'}
        if has_loadout:
            # 不公開的網址不能算（不然查得出誰有私人網址），公開與否在 Python 判斷
            match['_id'] = {'$in': [d['_id'] for d in cls._col().find(match, {'loadout_links': 1, 'unit_loadouts': 1})
                                    if public_links(d.get('loadout_links')) or any(public_links(u) for u in d.get('unit_loadouts') or [])]}

        pipeline: list = [
            {'$match': match},
            {'$lookup': {'from': 'players', 'localField': 'player_id',
                         'foreignField': '_id', 'as': 'player'}},
            {'$unwind': {'path': '$player', 'preserveNullAndEmptyArrays': True}},
            # 已軟刪除的玩家不該出現在別人的查詢結果裡
            {'$match': {'$or': [{'player': {'$exists': False}},
                                {'player.deleted_at': None}]}},
        ]
        who = scid_condition(player_scid)
        if who is not None:
            pipeline.append({'$match': {'player.star_citizen_id': who}})

        pipeline += [
            {'$group': {
                '_id': '$vehicle_uuid',
                'name': {'$first': '$name'},
                'holders': {'$push': {
                    'nickname': '$player.nickname',
                    'player_name': '$player.player_name',
                    'star_citizen_id': '$player.star_citizen_id',
                    'quantity': '$quantity',
                    'discord_name': '$player.discord_name',
                    'discord_id': '$player.discord_id',
                    'discord_public': '$player.discord_public',
                    # 玩家自己填的配件連結（公開）；沒填過的舊登記給空陣列
                    'loadout_links': {'$ifNull': ['$loadout_links', []]},
                    # 每一艘的識別名稱與配件網址（公開；查詢持有資訊列成「玩家 · 識別名稱 · 配件碼」）
                    'unit_names': {'$ifNull': ['$unit_names', []]},
                    'unit_loadouts': {'$ifNull': ['$unit_loadouts', []]},
                }},
                'holder_count': {'$sum': 1},
                'total_quantity': {'$sum': '$quantity'},
            }},
            *count_match({'holder_count': holders, 'total_quantity': qty}),
            {'$sort': {'holder_count': -1, 'name': 1}},
            {'$limit': max(1, min(limit, 300))},
            {'$addFields': {'holders': {'$slice': ['$holders', HOLDERS_PER_GROUP]}}},
        ]
        groups = list(cls._col().aggregate(pipeline, allowDiskUse=True))
        masters = VehicleMaster.by_ids(g['_id'] for g in groups)
        for group in groups:
            group['vehicle_uuid'] = group['_id']
            group['holders'] = [_redact_contact(h) for h in group.get('holders') or []]
            # 不公開的配件網址不給其他玩家看
            for h in group['holders']:
                h['loadout_links'] = public_links(h.get('loadout_links'))
                h['unit_loadouts'] = [public_links(u) for u in h.get('unit_loadouts') or []]
            group['vehicle'] = _vehicle_summary(masters.get(group['_id']))
        return groups
