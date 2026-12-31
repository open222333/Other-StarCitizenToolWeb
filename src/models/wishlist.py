"""願望清單（玩家自己想買的東西）：collection `wishlist`，每位玩家各自一份。

一筆 = 一樣東西：
    _id, player_id（players._id）, kind, ref_id, name（英文，取自主檔，不接受 client 傳的）,
    quantity（1～MAX_QUANTITY）, note（備註，最多 NOTE_MAX 字）, created_at, updated_at
    同一位玩家的 (kind, ref_id) 不重複（索引在 src/mongo.py ensure_indexes）。

kind：
    item       物品（item_master，含飛船組件；組件只在 scunpacked ship_item_master 的也收）→ UEX 物品最低買價
    vehicle    艦船／載具（vehicle_master）→ UEX 遊戲內最低買價＋官網美金價（msrp，多來源合併後 RSI 優先）
    commodity  商品（貨物、礦物；UEX 商品 id）→ UEX 商品最低買價（每 SCU）

已購買（purchase）：艦船登記進艦隊（可加標籤、備註）、物品登記進個人倉庫（選地點），清單扣掉買到的數量（買完就移出）。

讀取時（list_for_player）補上中文名稱與價格，價格每次即時查（UEX 同步後就是新的），清單底下算 aUEC／美金合計。
"""

from datetime import datetime
from typing import Optional

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from src.mongo import get_db

COLLECTION = 'wishlist'
KINDS = ('item', 'vehicle', 'commodity')
KIND_LABELS = {'item': '物品', 'vehicle': '艦船', 'commodity': '商品'}
#: 每位玩家最多幾筆、每筆數量上限、備註長度上限
MAX_ENTRIES = 300
MAX_QUANTITY = 9999
NOTE_MAX = 200


class WishlistError(ValueError):
    """使用者錯誤（訊息直接給玩家看）。"""


def _col():
    return get_db()[COLLECTION]


def _oid(value) -> Optional[ObjectId]:
    try:
        return ObjectId(str(value))
    except Exception:
        return None


def _quantity(value, default: int = 1) -> int:
    try:
        q = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(MAX_QUANTITY, q))


def _note(value) -> str:
    if value is None:
        return ''
    if not isinstance(value, str):
        raise WishlistError('備註必須是文字')
    text = value.strip()
    if len(text) > NOTE_MAX:
        raise WishlistError(f'備註最多 {NOTE_MAX} 字')
    return text


# ── 主檔名稱（加入時驗證存在、名稱一律取自主檔）──────────────────────────

def _lookup_name(kind: str, ref_id: str) -> Optional[str]:
    db = get_db()
    if kind == 'item':
        doc = db['item_master'].find_one({'_id': ref_id}, {'name': 1}) \
            or db['ship_item_master'].find_one({'_id': ref_id}, {'name': 1})
    elif kind == 'vehicle':
        doc = db['vehicle_master'].find_one({'_id': ref_id}, {'name': 1})
    else:
        doc = _commodity_docs([ref_id]).get(ref_id)
    return (doc or {}).get('name') or None


def _commodity_docs(ids) -> dict:
    """UEX 商品主檔：ref_id（字串）→ doc。_id 是同步時用 UEX id 組的，數字／字串都比對，也比對 id 欄位。"""
    from src.models.uex_commodity_price import _id_variants
    if not ids:
        return {}
    variants = [v for i in ids for v in _id_variants(i)]
    out = {}
    for d in get_db()['uex_commodities'].find({'$or': [{'_id': {'$in': variants}}, {'id': {'$in': variants}}]},
                                              {'name': 1, 'id': 1}):
        for key in (str(d.get('_id')), str(d.get('id'))):
            if key in ids and key not in out:
                out[key] = d
    return out


# ── 增刪改 ───────────────────────────────────────────────────────────

def add(player_id, kind: str, ref_id, quantity=1, note='') -> dict:
    """加入一筆；已經在清單裡回 WishlistError。回傳寫入的文件。"""
    pid = _oid(player_id)
    if pid is None:
        raise WishlistError('找不到玩家資料，請重新登入。')
    if kind not in KINDS:
        raise WishlistError('不支援的種類')
    ref = str(ref_id or '').strip()
    if not ref or len(ref) > 64:
        raise WishlistError('請從清單選擇要加入的項目')
    name = _lookup_name(kind, ref)
    if not name:
        raise WishlistError('找不到這個項目，請重新選擇')
    if _col().find_one({'player_id': pid, 'kind': kind, 'ref_id': ref}, {'_id': 1}):
        raise WishlistError('已經在願望清單裡了')
    if _col().count_documents({'player_id': pid}) >= MAX_ENTRIES:
        raise WishlistError(f'願望清單最多 {MAX_ENTRIES} 筆')
    now = datetime.utcnow()
    doc = {'player_id': pid, 'kind': kind, 'ref_id': ref, 'name': name,
           'quantity': _quantity(quantity), 'note': _note(note), 'created_at': now, 'updated_at': now}
    try:
        doc['_id'] = _col().insert_one(doc).inserted_id
    except DuplicateKeyError as err:
        raise WishlistError('已經在願望清單裡了') from err
    return doc


def update(player_id, entry_id, data: dict) -> Optional[dict]:
    """改數量／備註；只能改自己的。找不到回 None。"""
    pid, eid = _oid(player_id), _oid(entry_id)
    if pid is None or eid is None:
        return None
    fields = {}
    if 'quantity' in data:
        fields['quantity'] = _quantity(data.get('quantity'))
    if 'note' in data:
        fields['note'] = _note(data.get('note'))
    if not fields:
        raise WishlistError('沒有要更新的欄位')
    fields['updated_at'] = datetime.utcnow()
    res = _col().update_one({'_id': eid, 'player_id': pid}, {'$set': fields})
    if not res.matched_count:
        return None
    return _col().find_one({'_id': eid})


def remove(player_id, entry_id) -> bool:
    pid, eid = _oid(player_id), _oid(entry_id)
    if pid is None or eid is None:
        return False
    return _col().delete_one({'_id': eid, 'player_id': pid}).deleted_count > 0


# ── 已購買：登記到對應的地方，清單扣掉買到的數量 ───────────────────────────

#: 各種類買到後登記到哪裡：艦船 → 艦隊；物品（物品主檔有的）→ 個人倉庫；商品沒有對應的登記
REGISTER_TARGETS = {'vehicle': 'fleet', 'item': 'inventory'}


def purchase(player_id, entry_id, data: dict, *, scid: str = '', actor: str = '') -> Optional[dict]:
    """把一筆標成已購買。data：
        quantity  買到幾個（1～清單上的數量，預設全部）
        register  要不要登記（預設要）：艦船進艦隊（tags 每艘加的標籤、note 備註）；
                  物品進個人倉庫（location 地點必填、container、note）
    買完全部就從清單移出，否則清單數量扣掉。找不到回 None；格式不對丟 WishlistError。
    回傳 {registered: 'fleet'|'inventory'|None, removed, remaining, fleet: {...} | inventory: {...}}。
    """
    from src import WMS_SCOPE_ID
    from src.models.fleet import Fleet
    from src.models.inventory import OWNER_PLAYER, Inventory, StockError
    pid, eid = _oid(player_id), _oid(entry_id)
    if pid is None or eid is None:
        return None
    doc = _col().find_one({'_id': eid, 'player_id': pid})
    if not doc:
        return None
    data = data if isinstance(data, dict) else {}
    have = doc.get('quantity') or 1
    try:
        qty = int(data.get('quantity') if data.get('quantity') not in (None, '') else have)
    except (TypeError, ValueError):
        raise WishlistError('數量要是整數')
    if not 1 <= qty <= have:
        raise WishlistError(f'數量要在 1～{have} 之間')
    note = data.get('note')
    note = _note(note) if note is not None else (doc.get('note') or '')
    target = REGISTER_TARGETS.get(doc['kind']) if data.get('register', True) is not False else None
    # 只在解包組件主檔的飛船組件：倉庫收不了（倉庫只收物品主檔的），跟商品一樣只扣清單
    if target == 'inventory' and not get_db()['item_master'].find_one({'_id': doc['ref_id']}, {'_id': 1}):
        target = None
    # 先檢查完要用的資料，再「佔住」清單數量（數量跟剛讀到的一樣才扣，避免兩個分頁同時按、登記兩次），
    # 登記失敗把數量加回去；買完全部的最後再移出
    if target == 'fleet':
        master = get_db()['vehicle_master'].find_one({'_id': doc['ref_id']}, {'name': 1})
        if not master or not master.get('name'):
            raise WishlistError('艦船資料庫已經找不到這艘船，不能登記到艦隊')
    location = ' '.join(str(data.get('location') or '').split())
    if target == 'inventory':
        if not location:
            raise WishlistError('請選擇要放在哪個地點')
        if not scid:
            raise WishlistError('找不到玩家資料，請重新登入。')
    remaining = have - qty
    reserved = _col().update_one({'_id': eid, 'player_id': pid, 'quantity': doc.get('quantity')},
                                 {'$set': {'quantity': remaining, 'updated_at': datetime.utcnow()}})
    if not reserved.matched_count:
        raise WishlistError('這筆願望清單剛被改過，請重新整理後再試')

    def restore():
        _col().update_one({'_id': eid, 'player_id': pid}, {'$inc': {'quantity': qty}})

    out = {'registered': None}
    try:
        if target == 'fleet':
            res = Fleet.add_units_for_player(str(pid), doc['ref_id'], master['name'], qty,
                                             tags=data.get('tags') or None, note=note)
            out.update(registered='fleet', fleet=res)
        elif target == 'inventory':
            row = Inventory.adjust(WMS_SCOPE_ID, OWNER_PLAYER, scid, location=location,
                                   container=data.get('container'), item_id=doc['ref_id'], delta=qty,
                                   actor=actor or scid, actor_id=f'player:{scid}', note=note or '願望清單已購買')
            out.update(registered='inventory', inventory={'location': row['location'], 'container': row.get('container'),
                                                          'quantity': row['quantity']})
    except (ValueError, StockError) as exc:
        restore()
        raise WishlistError(str(exc)) from exc
    except Exception:
        restore()
        raise
    if remaining <= 0:
        _col().delete_one({'_id': eid, 'player_id': pid, 'quantity': {'$lte': 0}})
    out.update(removed=remaining <= 0, remaining=max(0, remaining), quantity=qty)
    return out


# ── 讀取：補中文、價格、合計 ─────────────────────────────────────────────

def _num(value) -> Optional[float]:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _commodity_prices(ids: list) -> dict:
    """{商品 id: {buy_min, buy_count}}（UEX 商品在各終端的買價，只算 > 0 的）。"""
    from src.models.uex_commodity_price import PRICES, _id_variants
    if not ids:
        return {}
    by_variant = {v: i for i in ids for v in _id_variants(i)}
    found: dict = {}
    for row in get_db()[PRICES].find({'id_commodity': {'$in': list(by_variant)}, 'price_buy': {'$gt': 0}},
                                     {'id_commodity': 1, 'price_buy': 1}):
        cid = by_variant.get(row.get('id_commodity'))
        price = _num(row.get('price_buy'))
        if cid and price:
            found.setdefault(cid, []).append(price)
    return {cid: {'buy_min': min(v), 'buy_count': len(v)} for cid, v in found.items()}


def list_for_player(player_id) -> dict:
    """{rows: [...], totals: {auec, auec_missing, usd, usd_missing}}；新加入的在前。

    每列：_id, kind, kind_label, ref_id, name, name_zh, quantity, note, created_at,
          price（{buy_min, buy_count}，遊戲內最低買價 aUEC；商品是每 SCU；艦船另有 buy_at＝最低價的地點）, usd（艦船官網價）,
          subtotal_auec, subtotal_usd, missing（主檔已經找不到）, register（已購買登記到 'fleet'／'inventory'／None）
    """
    from src.models import uex_item_price, uex_vehicle_price
    from src.sc_zh import item_name_zh, mining_resource_name_zh, vehicle_name_zh
    pid = _oid(player_id)
    if pid is None:
        return {'rows': [], 'totals': {'auec': 0, 'auec_missing': 0, 'usd': 0, 'usd_missing': 0}}
    db = get_db()
    docs = list(_col().find({'player_id': pid}).sort('created_at', -1))
    ids = {k: [d['ref_id'] for d in docs if d['kind'] == k] for k in KINDS}

    items = {d['_id']: d for d in db['item_master'].find({'_id': {'$in': ids['item']}},
                                                         {'name': 1, 'name_zh': 1, 'class_name': 1})}
    item_master_ids = set(items)
    for d in db['ship_item_master'].find({'_id': {'$in': [i for i in ids['item'] if i not in items]}},
                                         {'name': 1, 'name_zh': 1, 'class_name': 1}):
        items[d['_id']] = d
    item_prices = {r['_id']: r.get('uex_price') for r in uex_item_price.attach_summaries([{'_id': i} for i in ids['item']],
                                                                                              fallback=True)}
    vehicles = {d['_id']: d for d in db['vehicle_master'].find({'_id': {'$in': ids['vehicle']}},
                                                               {'name': 1, 'class_name': 1, 'game_name': 1, 'msrp': 1})}
    vehicle_prices = uex_vehicle_price.summary_map(ids['vehicle']) if ids['vehicle'] else {}
    commodities = _commodity_docs(ids['commodity'])
    commodity_prices = _commodity_prices(ids['commodity'])

    rows = []
    totals = {'auec': 0.0, 'auec_missing': 0, 'usd': 0.0, 'usd_missing': 0}
    for d in docs:
        kind, ref, qty = d['kind'], d['ref_id'], d.get('quantity') or 1
        name_zh, price, usd, master = None, None, None, None
        if kind == 'item':
            master = items.get(ref)
            if master:
                name_zh = master.get('name_zh') or item_name_zh(master.get('name') or '', master.get('class_name') or '')
            p = item_prices.get(ref)
            price = {'buy_min': p['buy_min'], 'buy_count': p['buy_count']} if p and p.get('buy_min') else None
        elif kind == 'vehicle':
            master = vehicles.get(ref)
            if master:
                name_zh = vehicle_name_zh(master.get('class_name') or '', master.get('name') or '',
                                          game_name=master.get('game_name') or '')
                usd = _num(master.get('msrp'))
            p = vehicle_prices.get(ref)
            price = {'buy_min': p['buy_min'], 'buy_count': p['buy_count'], 'buy_at': p['buy_at']} if p and p.get('buy_min') else None
        else:
            master = commodities.get(ref)
            if master:
                # 跟合約分配的貨物選單同一套（nav.commodities）：礦物名稱優先，再查物品翻譯
                name_zh = mining_resource_name_zh(name=master.get('name') or '') or item_name_zh(master.get('name') or '')
            price = commodity_prices.get(ref)
        name = (master or {}).get('name') or d.get('name')
        subtotal_auec = price['buy_min'] * qty if price else None
        subtotal_usd = usd * qty if usd else None
        if subtotal_auec is not None:
            totals['auec'] += subtotal_auec
        else:
            totals['auec_missing'] += 1
        if kind == 'vehicle':
            if subtotal_usd is not None:
                totals['usd'] += subtotal_usd
            else:
                totals['usd_missing'] += 1
        rows.append({
            '_id': str(d['_id']), 'kind': kind, 'kind_label': KIND_LABELS[kind], 'ref_id': ref,
            'name': name, 'name_zh': name_zh if name_zh and name_zh != name else None,
            'quantity': qty, 'note': d.get('note') or '', 'created_at': d.get('created_at'),
            'price': price, 'usd': usd, 'subtotal_auec': subtotal_auec, 'subtotal_usd': subtotal_usd,
            'missing': master is None,
            # 「已購買」可以登記到哪裡（艦隊／倉庫；飛船組件只在解包資料、商品沒有對應的 → None）
            'register': (REGISTER_TARGETS.get(kind) if master is not None
                         and (kind != 'item' or ref in item_master_ids) else None),
        })
    totals['auec'] = round(totals['auec'], 2)
    totals['usd'] = round(totals['usd'], 2)
    return {'rows': rows, 'totals': totals}


def keys_for_player(player_id) -> list:
    """[{_id, kind, ref_id}]：各頁的「加入願望清單」按鈕判斷是否已加入用（輕量，不查價格）。"""
    pid = _oid(player_id)
    if pid is None:
        return []
    return [{'_id': str(d['_id']), 'kind': d['kind'], 'ref_id': d['ref_id']}
            for d in _col().find({'player_id': pid}, {'kind': 1, 'ref_id': 1})]
