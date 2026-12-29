"""AI 可以呼叫的查詢工具（唯讀）。

公會資料：持有者（物品、藍圖、船艦）、玩家摘要。
遊戲資料庫：物品分類清單、物品／商品哪裡買、船艦價格與規格、物品規格、藍圖配方、任務、礦物在哪挖、地點、維克洛交易。
遊戲資料只回玩家頁面有顯示的（visible_only）。

只回玩家頁本來就看得到的資料：持有者的暱稱／遊戲ID、數量、地點、識別名稱；
Discord 走 Player.display_names_by_scid 的公開設定；不公開的配件網址、密碼、token 一律不給。
每個工具的結果都截短（MAX_ROWS），免得吃光 AI 的 token。
網路搜尋（web_search）只在後台設定了搜尋服務時提供，見 src/ai/websearch.py。
"""

import json
from typing import Optional

from src import WMS_SCOPE_ID
from src.models.blueprint import Blueprint
from src.models.fleet import Fleet
from src.models.inventory import Inventory
from src.models.item import ItemMaster, VehicleMaster
from src.models.player import Player
from src.models import nav
from src.models.uex_commodity_price import UexCommodityPrice
from src.sc_zh import location_name_zh, manufacturer_zh
from src.models import uex_vehicle_price
from src.models.item_stats import describe as describe_item

MAX_ROWS = 30
MAX_PLAYERS = 5


def _fn(name, description, props, required=()):
    return {'type': 'function', 'function': {
        'name': name, 'description': description,
        'parameters': {'type': 'object', 'properties': props, 'required': list(required)}}}


_NAME = {'type': 'string', 'description': '名稱關鍵字（英文或中文，可以是部分名稱）'}
_PLAYER = {'type': 'string', 'description': '只看這位玩家（遊戲ID或暱稱，可以是部分）；不限定就不要給'}

#: item_search 的類別 → (中文, 類型代碼, 類型前綴)
CATEGORIES = {
    'personal_weapon': ('個人武器（FPS 槍械、近戰、投擲）', ['WeaponPersonal', 'Grenade'], []),
    'weapon_attachment': ('武器配件（瞄具、槍口、彈匣…）', ['WeaponAttachment'], []),
    'armor': ('個人護甲', ['Suit'], ['Char_Armor_']),
    'clothing': ('服飾', [], ['Char_Clothing_', 'Char_Accessory_']),
    'consumable': ('消耗品（食物、飲料、醫療）', ['Food', 'Drink', 'Bottle', 'FPS_Consumable'], []),
    'ship_weapon': ('艦船武器（機炮、飛彈、砲塔）', ['WeaponGun', 'Missile', 'MissileLauncher', 'Bomb',
                                          'BombLauncher', 'WeaponDefensive', 'Turret'], []),
    'ship_component': ('艦船組件（護盾、發電機、冷卻器、量子引擎…）',
                       ['QuantumDrive', 'Shield', 'Radar', 'Cooler', 'PowerPlant', 'JumpDrive',
                        'QuantumInterdictionGenerator', 'LifeSupportGenerator', 'EMP', 'ExternalFuelTank'], []),
    'mining_salvage': ('採礦／打撈／牽引', ['WeaponMining', 'MiningModifier', 'SalvageHead', 'SalvageModifier',
                                     'TractorBeam', 'TowingBeam'], []),
}

TOOLS = [
    _fn('find_item_holders', '查公會裡誰有某個物品、放在哪裡、幾個（倉庫庫存，含公會共享庫）。',
        {'name': _NAME, 'player': _PLAYER}, ['name']),
    _fn('find_blueprint_holders', '查公會裡誰登記了某張藍圖。',
        {'name': _NAME, 'player': _PLAYER}, ['name']),
    _fn('find_ship_holders', '查公會裡誰有某款船／載具、幾艘、每艘的識別名稱。',
        {'name': _NAME, 'player': _PLAYER}, ['name']),
    _fn('player_summary', '查某位玩家有哪些物品、藍圖、船艦。',
        {'player': {'type': 'string', 'description': '玩家的遊戲ID或暱稱（可以是部分）'}}, ['player']),
    _fn('where_to_buy', '查物品或商品（貨物、礦物）在哪裡買得到、價格（UEX 玩家回報的資料）。船艦價格用 ship_price。',
        {'name': _NAME}, ['name']),
    _fn('ship_price', '查船艦／載具的價格：遊戲內購買價、租船價（aUEC，各地點由便宜到貴）與官網現金價（美金）。',
        {'name': _NAME}, ['name']),
    _fn('ship_info', '查船艦／載具的規格：廠商、角色、尺寸、載員、貨艙 SCU、官網價。',
        {'name': _NAME}, ['name']),
    _fn('item_info', '查物品（武器、護甲、飛船組件、消耗品…）的規格：類型、尺寸、等級、廠商、體積、能不能製作。',
        {'name': _NAME}, ['name']),
    _fn('blueprint_info', '查製造藍圖的配方：產物、需要的材料與數量、製作時間。',
        {'name': _NAME}, ['name']),
    _fn('mission_search', '查任務：名稱、任務發布者、勢力、星系、報酬、聲望、能不能分享、合法與否、是否 Wiki 標記未發佈（unreleased）或開發中（work_in_progress）。',
        {'query': {'type': 'string', 'description': '任務名稱、發布者或勢力的關鍵字（英文或中文）'}}, ['query']),
    _fn('mineral_info', '查礦物在哪裡挖得到：含這種礦物的礦床（比例、機率）與出現的地點。',
        {'name': {'type': 'string', 'description': '礦物名稱（英文或中文，例如 Quantainium、量子礦）'}}, ['name']),
    _fn('location_info', '查地點（星球、衛星、太空站、城市、前哨站）：所在星系、上層位置、轄區、設施。',
        {'name': _NAME}, ['name']),
    _fn('item_search', '列出某一類物品（例如所有 FPS 個人武器、某尺寸的護盾）：名稱、子類型、尺寸、等級、廠商。'
        '要「列出有哪些」時一定用這個，不要自己列。',
        {'category': {'type': 'string', 'enum': list(CATEGORIES), 'description': '類別：' + '、'.join(
            f'{k}＝{v[0]}' for k, v in CATEGORIES.items())},
         'keyword': {'type': 'string', 'description': '名稱或子類型關鍵字（可省略，例如 Sniper、狙擊、S3）'},
         'size': {'type': 'string', 'description': '尺寸數字（可省略）'}}, ['category']),
    _fn('wikelo_trades', '查維克洛（Wikelo）的交易：要交哪些東西、換得到什麼、聲望。可以用物品名稱或交易名稱查。',
        {'name': _NAME}, ['name']),
]


def _label(nickname, player_name, scid) -> str:
    name = (nickname or '').strip() or (player_name or '').strip()
    scid = (scid or '').strip()
    if not scid:
        return name or '—'
    return f'{name}（{scid}）' if name else scid


def _players(query: str) -> list:
    """玩家關鍵字 → 遊戲ID 清單（最多 MAX_PLAYERS 位）。"""
    return Player.scids_matching(query or '', limit=MAX_PLAYERS) if (query or '').strip() else []


def find_item_holders(name: str, player: str = '') -> dict:
    ids = ItemMaster.ids_matching(name, limit=1000)
    if not ids:
        return {'found': False, 'message': f'物品資料庫找不到「{name}」'}
    scids = _players(player) if player else ['']
    if player and not scids:
        return {'found': False, 'message': f'找不到玩家「{player}」'}
    rows = []
    for scid in scids:
        rows += Inventory.search_filtered(WMS_SCOPE_ID, item_ids=ids, player_scid=scid, limit=300)
    names = Player.display_names_by_scid(r.get('player') for r in rows)
    items: dict = {}
    for r in rows:
        item = items.setdefault(r.get('item_id'), {
            'item': r.get('item_name_zh') or r.get('item_name'), 'item_en': r.get('item_name'),
            'total': 0, 'holders': []})
        item['total'] += r.get('quantity') or 0
        if r.get('owner_type') == 'guild':
            holder = '公會共享庫'
        else:
            info = names.get(r.get('player')) or {}
            holder = _label(info.get('nickname'), info.get('player_name'), r.get('player'))
        item['holders'].append({'holder': holder, 'location': r.get('location'),
                                'container': r.get('container') or None, 'quantity': r.get('quantity')})
    out = sorted(items.values(), key=lambda x: -x['total'])[:MAX_ROWS]
    for x in out:
        x['holders'] = x['holders'][:MAX_ROWS]
    return {'found': bool(out), 'items': out}


def find_blueprint_holders(name: str, player: str = '') -> dict:
    scids = _players(player) if player else ['']
    if player and not scids:
        return {'found': False, 'message': f'找不到玩家「{player}」'}
    groups = []
    for scid in scids:
        groups += Blueprint.find_holders(query=name, limit=MAX_ROWS, player_scid=scid)
    out = [{'blueprint': g.get('name_zh') or g.get('name'), 'blueprint_en': g.get('name'),
            'holder_count': g.get('holder_count'),
            'holders': [_label(h.get('nickname'), h.get('player_name'), h.get('star_citizen_id'))
                        for h in (g.get('holders') or [])][:MAX_ROWS]}
           for g in groups][:MAX_ROWS]
    return {'found': bool(out), 'blueprints': out}


def find_ship_holders(name: str, player: str = '') -> dict:
    uuids = VehicleMaster.ids_matching_filter(query=name)
    if uuids is not None and not uuids:
        return {'found': False, 'message': f'船艦資料庫找不到「{name}」'}
    scids = _players(player) if player else ['']
    if player and not scids:
        return {'found': False, 'message': f'找不到玩家「{player}」'}
    groups = []
    for scid in scids:
        groups += Fleet.find_holders(vehicle_uuids=uuids, player_scid=scid, limit=MAX_ROWS)
    out = []
    for g in groups[:MAX_ROWS]:
        v = g.get('vehicle') or {}
        out.append({
            'ship': v.get('name_zh') or v.get('name') or g.get('name'), 'ship_en': v.get('name') or g.get('name'),
            'cargo_scu': v.get('cargo_capacity_scu'), 'total': g.get('total_quantity'),
            'holders': [{'holder': _label(h.get('nickname'), h.get('player_name'), h.get('star_citizen_id')),
                         'quantity': h.get('quantity'),
                         'unit_names': [n for n in (h.get('unit_names') or []) if n]}
                        for h in (g.get('holders') or [])][:MAX_ROWS],
        })
    return {'found': bool(out), 'ships': out}


def player_summary(player: str) -> dict:
    scids = _players(player)
    if not scids:
        return {'found': False, 'message': f'找不到玩家「{player}」'}
    if len(scids) > 1:
        names = Player.display_names_by_scid(scids)
        return {'found': False, 'message': '符合的玩家不只一位，請講清楚是哪一位',
                'candidates': [_label((names.get(s) or {}).get('nickname'), (names.get(s) or {}).get('player_name'), s)
                               for s in scids]}
    scid = scids[0]
    info = Player.display_names_by_scid([scid]).get(scid) or {}
    stock = Inventory.search_filtered(WMS_SCOPE_ID, player_scid=scid, limit=300)
    items: dict = {}
    for r in stock:
        name = r.get('item_name_zh') or r.get('item_name')
        items[name] = items.get(name, 0) + (r.get('quantity') or 0)
    bps = Blueprint.find_holders(limit=200, player_scid=scid)
    ships = Fleet.find_holders(player_scid=scid, limit=200)
    return {
        'found': True,
        'player': _label(info.get('nickname'), info.get('player_name'), scid),
        'items': [{'item': k, 'quantity': v} for k, v in sorted(items.items(), key=lambda kv: -kv[1])][:MAX_ROWS],
        'item_kinds': len(items),
        'blueprints': [g.get('name_zh') or g.get('name') for g in bps][:MAX_ROWS],
        'blueprint_count': len(bps),
        'ships': [{'ship': (g.get('vehicle') or {}).get('name_zh') or g.get('name'), 'quantity': g.get('total_quantity')}
                  for g in ships][:MAX_ROWS],
        'ship_kinds': len(ships),
    }


def where_to_buy(name: str) -> dict:
    out: dict = {'found': False}
    # 只挑玩家看得到的（同名的隱藏版，例如點防禦、船專用的 CF-227，常常查不到價格）
    item = _pick_item(name)
    if item:
        rows = [r for r in ItemMaster.prices(item, limit=20) if r.get('price_buy')]
        out['item'] = {
            'name': item.get('name_zh') or item.get('name'), 'name_en': item.get('name'),
            'buy': [{'price_auec': r['price_buy'], 'terminal': _loc(r.get('terminal_name')), 'location': _path(r.get('location'))}
                    for r in sorted(rows, key=lambda r: r['price_buy'])[:10]],
        }
        out['found'] = bool(rows)
    q = (name or '').strip().lower()
    cands = nav.commodities() if q else []
    def _names(c):
        return [(c.get('name') or '').lower(), (c.get('code') or '').lower(), (c.get('name_zh') or '').lower()]
    commodity = (next((c for c in cands if q in _names(c)), None)
                 or next((c for c in cands if any(q in n for n in _names(c) if n)), None))
    if commodity:
        locs = UexCommodityPrice.buy_locations([commodity['id']]).get('locations') or []
        buys = []
        for loc in locs:
            row = (loc.get('items') or [{}])[0]
            term = loc.get('terminal') or {}
            buys.append({'price_auec_per_scu': row.get('price_buy'), 'terminal': _loc(term.get('name')),
                         'location': _path(term.get('location'))})
        buys.sort(key=lambda r: r['price_auec_per_scu'] or 0)
        out['commodity'] = {'name': commodity.get('name_zh') or commodity.get('name'), 'name_en': commodity.get('name'),
                            'buy': buys[:10]}
        out['found'] = out['found'] or bool(buys)
    if not item and not commodity:
        out['message'] = f'找不到叫「{name}」的物品或商品'
    return out


# ── 中文名稱（W1）：地點、站點、廠商、星系有翻譯就給「中文（英文）」，AI 回答才不會夾英文地名 ──

def _zh_en(en, zh) -> Optional[str]:
    en = (en or '').strip()
    if not en:
        return None
    return f'{zh}（{en}）' if zh and zh != en else en


def _loc(name) -> Optional[str]:
    return _zh_en(name, location_name_zh(name or '')) if name else None


def _path(parts) -> Optional[str]:
    if isinstance(parts, str):
        return _loc(parts)
    return ' › '.join(_loc(x) for x in (parts or []) if x) or None


def _mfr(row: dict) -> Optional[str]:
    name = row.get('manufacturer_name') or row.get('manufacturer')
    zh = manufacturer_zh(row.get('manufacturer_code') or '') or manufacturer_zh(name or '')
    return _zh_en(name, zh)


# ── 遊戲資料庫 ──────────────────────────────────────────────

def _vehicle(name: str):
    """名稱（中英文、部分）→ 一艘載具主檔（完全相同的名稱優先）；找不到回 None。比對方式同 find_ship_holders。"""
    uuids = VehicleMaster.ids_matching_filter(query=name) or []
    if not uuids:
        return None
    rows = list(VehicleMaster.by_ids(uuids[:50]).values())
    q = (name or '').strip().lower()
    rows.sort(key=lambda v: (not ((v.get('name') or '').lower() == q or (v.get('name_zh') or '').lower() == q),
                             not v.get('is_current', True), len(v.get('name') or '')))
    return rows[0] if rows else None


def _vehicle_names(v: dict) -> dict:
    return {'ship': v.get('name_zh') or v.get('name'), 'ship_en': v.get('name')}


def _terminal(t: dict) -> dict:
    """uex_commodity_price.terminal_summary 的結果 → 站點名稱與地點路徑。"""
    t = t or {}
    loc = t.get('location')
    return {'terminal': _loc(t.get('name')),
            'location': _path(loc) if isinstance(loc, list) else _loc(loc or t.get('star_system'))}


def ship_price(name: str) -> dict:
    v = _vehicle(name)
    if not v:
        return {'found': False, 'message': f'船艦資料庫找不到「{name}」'}
    prices = uex_vehicle_price.prices_for(v['_id'])
    buy = [{'price_auec': r['price'], **_terminal(r.get('terminal'))} for r in prices.get('purchase') or []][:10]
    rent = [{'price_auec': r['price'], **_terminal(r.get('terminal'))} for r in prices.get('rental') or []][:10]
    out = {**_vehicle_names(v),
           # 兩種價格分開：遊戲內（aUEC）跟官網現金價（美金）不能混在一起
           'ingame_buy_auec': buy, 'ingame_rent_auec': rent,
           'pledge_usd': v.get('msrp') or None}
    if not buy and not rent:
        out['found'] = bool(out['pledge_usd'])
        out['message'] = '這艘船沒有遊戲內購買／租船價格資料（UEX）' + ('' if out['pledge_usd'] else '，也沒有官網價')
        return out
    out['found'] = True
    return out


def ship_info(name: str) -> dict:
    v = _vehicle(name)
    if not v:
        return {'found': False, 'message': f'船艦資料庫找不到「{name}」'}
    return {'found': True, **_vehicle_names(v),
            'manufacturer': _mfr(v), 'role': v.get('role_zh') or v.get('role'),
            'career': v.get('career'), 'size_class': v.get('size_class'), 'type': v.get('vehicle_type'),
            'crew_min': v.get('crew_min'), 'crew_max': v.get('crew_max'),
            'cargo_scu': v.get('cargo_capacity_scu'), 'pledge_usd': v.get('msrp') or None,
            'in_game': bool(v.get('is_current', True))}


def _pick_item(name: str):
    """名稱 → 物品，只挑玩家看得到的：resolve 對到隱藏的（player_visible=False）時改找同名的可見版本。"""
    item = ItemMaster.resolve(name)
    if item and item.get('player_visible') is False:
        item = None
    if not item:
        hits = ItemMaster.search(name, limit=5, visible_only=True)
        q = (name or '').strip().lower()
        hits.sort(key=lambda r: not ((r.get('name') or '').lower() == q or (r.get('name_zh') or '') == name.strip()))
        item = ItemMaster.get(hits[0]['_id']) if hits else None
    return item


def item_info(name: str) -> dict:
    item = _pick_item(name)
    if not item:
        return {'found': False, 'message': f'物品資料庫找不到「{name}」'}
    vol = item.get('volume_uscu')
    return {'found': True, 'item': item.get('name_zh') or item.get('name'), 'item_en': item.get('name'),
            'type': item.get('type'), 'sub_type': item.get('sub_type'), 'class': item.get('item_class'),
            'size': item.get('size'), 'grade': item.get('grade'), 'manufacturer': _mfr(item),
            'mass': item.get('mass'), 'volume_scu': vol / 1e6 if isinstance(vol, (int, float)) else None,
            'craftable': item.get('is_craftable'), 'lootable': item.get('is_lootable'),
            # 跟網站物品詳細同一套（翻譯包 → Wiki 簡體轉繁體 → 英文，src/models/item_stats.py describe；AC1）
            'description': (((describe_item(item.get('_id')) or {}).get('description') or item.get('description_en') or '')[:400]
                            or None)}


def blueprint_info(name: str) -> dict:
    from src.models.item import BlueprintMaster
    hits = BlueprintMaster.search(name, limit=5, visible_only=True)
    if not hits:
        return {'found': False, 'message': f'藍圖資料庫找不到「{name}」'}
    q = (name or '').strip().lower()
    hits.sort(key=lambda r: not ((r.get('name') or '').lower() == q or (r.get('name_zh') or '') == name.strip()))
    bp = BlueprintMaster.get(hits[0]['_id']) or hits[0]
    ingredients = [{'name': i.get('name_zh') or i.get('name'), 'name_en': i.get('name'),
                    'quantity': i.get('quantity'), 'scu': i.get('quantity_scu')}
                   for i in (bp.get('ingredients') or [])][:MAX_ROWS]
    return {'found': True, 'blueprint': bp.get('name_zh') or bp.get('name'), 'blueprint_en': bp.get('name'),
            'output_type': bp.get('output_type_label') or bp.get('output_type'), 'grade': bp.get('output_grade'),
            'craft_time': bp.get('craft_time_label'), 'default_unlocked': bp.get('is_available_by_default'),
            'ingredients': ingredients, 'other_matches': [h.get('name_zh') or h.get('name') for h in hits[1:]]}


def mission_search(query: str) -> dict:
    from src.models.mission import Mission, is_unreleased
    rows, total = Mission.list_all(limit=10, query=query, visible_only=True)
    if not rows:
        return {'found': False, 'message': f'找不到跟「{query}」有關的任務'}
    out = []
    for m in rows:
        out.append({'title': m.get('title_zh') or m.get('title'), 'title_en': m.get('title'),
                    'giver': m.get('mission_giver_zh') or m.get('mission_giver'),
                    'faction': m.get('faction_name_zh') or m.get('faction_name'),
                    'systems': m.get('star_systems'), 'reward_min': m.get('reward_min'), 'reward_max': m.get('reward_max'),
                    'reward_currency': m.get('reward_currency'), 'reputation': m.get('reputation_amount'),
                    'illegal': m.get('illegal'), 'shareable': m.get('shareable'), 'once_only': m.get('once_only'),
                    'cooldown': m.get('cooldown_label'), 'has_blueprints': m.get('has_blueprints'),
                    # Wiki 標記未發佈：遊戲裡不一定接得到，回答時要說明
                    'unreleased': is_unreleased(m), 'work_in_progress': m.get('work_in_progress') is True})
    return {'found': True, 'total': total, 'missions': out}


def mineral_info(name: str) -> dict:
    from src.models.mining import MiningDeposit, MiningLocation
    q = (name or '').strip().lower()
    if not q:
        return {'found': False, 'message': '沒有給礦物名稱'}
    deposits = []
    mineral = None
    for d in MiningDeposit.list_all(visible_only=True):
        for p in d.get('parts') or []:
            names = [(p.get('resource_name') or '').lower(), (p.get('resource_name_zh') or '').lower(),
                     (p.get('resource_key') or '').lower()]
            if any(q == n for n in names if n) or any(q in n for n in names if n):
                mineral = mineral or {'name': p.get('resource_name_zh') or p.get('resource_name'), 'name_en': p.get('resource_name')}
                deposits.append({'id': d['_id'], 'deposit': d.get('deposit_name_zh') or d.get('deposit_name'),
                                  'tier': d.get('tier'), 'min_pct': p.get('min_percentage'),
                                  'max_pct': p.get('max_percentage'), 'probability': p.get('probability')})
                break
    if not deposits:
        return {'found': False, 'message': f'礦物資料找不到「{name}」'}
    ids = {d['id'] for d in deposits}
    places = []
    for loc in MiningLocation.list_all(visible_only=True):
        best = 0
        for g in loc.get('groups') or []:
            for dep in g.get('deposits') or []:
                if dep.get('resource_uuid') in ids:
                    best = max(best, (g.get('group_probability') or 0) * (dep.get('relative_probability') or 0))
        if best:
            places.append({'location': loc.get('location_name_zh') or loc.get('location_name'),
                           'system': _loc(loc.get('system')), 'type': loc.get('location_type'), 'score': round(best, 4)})
    places.sort(key=lambda x: -x['score'])
    deposits.sort(key=lambda x: -(x['max_pct'] or 0))
    for d in deposits:
        d.pop('id', None)
    return {'found': True, 'mineral': mineral, 'deposits': deposits[:10],
            'locations': places[:10], 'note': 'score 是相對機率，數字越大越常見'}


def location_info(name: str) -> dict:
    from src.models.starmap import Starmap
    rows, total = Starmap.list_all(limit=5, query=name)
    if not rows:
        return {'found': False, 'message': f'地點資料找不到「{name}」'}
    q = (name or '').strip().lower()
    rows.sort(key=lambda r: not ((r.get('name') or '').lower() == q or (r.get('name_zh') or '') == name.strip()))
    out = [{'name': r.get('name_zh') or r.get('name'), 'name_en': r.get('name'), 'type': r.get('type_zh') or r.get('type'),
            'system': r.get('system_name_zh') or r.get('system_name'),
            'path': ' › '.join(r.get('path_zh') or r.get('path') or []) or None,
            'jurisdiction': r.get('jurisdiction_zh') or r.get('jurisdiction'),
            'amenities': (r.get('amenities') or [])[:20],
            'description': (r.get('description_zh') or r.get('description') or '')[:300] or None} for r in rows]
    return {'found': True, 'total': total, 'locations': out}


def wikelo_trades(name: str) -> dict:
    from src.models import wikelo
    rows = wikelo.list_all(query=name, visible_only=True)
    if not rows:
        return {'found': False, 'message': f'維克洛交易裡找不到「{name}」'}

    def ent(e):
        amount = e.get('amount')
        return {'name': e.get('name_zh') or e.get('name'), 'name_en': e.get('name'),
                'amount': amount if amount is not None else None,
                'scu': e.get('min_scu') if amount is None else None}
    out = [{'trade': r.get('title_zh') or r.get('title'), 'trade_en': r.get('title'),
            'requirements': [ent(e) for e in r.get('requirements') or []],
            'rewards': [ent(e) for e in r.get('rewards') or []],
            'reputation': r.get('reputation_amount')} for r in rows[:10]]
    return {'found': True, 'total': len(rows), 'trades': out}


def item_search(category: str, keyword: str = '', size: str = '') -> dict:
    from src.sc_zh import item_sub_type_zh, item_type_zh
    if category not in CATEGORIES:
        return {'found': False, 'message': '類別不對，可用：' + '、'.join(CATEGORIES)}
    label, types, prefixes = CATEGORIES[category]
    types = list(types)
    if prefixes:
        types += [t for t in ItemMaster.types(visible_only=True) if any(t.startswith(p) for p in prefixes)]
    kw = (keyword or '').strip()
    # 關鍵字先當子類型比（代碼或中文，例如 Sniper／狙擊），對不到才當名稱
    sub_types = []
    if kw:
        low = kw.lower()
        for t in ItemMaster.type_tree(visible_only=True):
            if t['type'] not in types:
                continue
            for st in t['sub_types']:
                if low == st.lower() or low in (item_sub_type_zh(st) or ''):
                    sub_types.append(st)
    sizes = [size.strip()] if (size or '').strip() else None
    rows, total = ItemMaster.list_all(query='' if sub_types else kw, types=types, sub_types=sub_types or None,
                                      sizes=sizes, visible_only=True, limit=MAX_ROWS)
    if not total:
        return {'found': False, 'message': f'物品資料庫的「{label}」裡找不到符合「{kw or size}」的物品'}
    out = [{'name': r.get('name_zh') or r.get('name'), 'name_en': r.get('name'),
            'type': item_type_zh(r.get('type')) or r.get('type'),
            'sub_type': item_sub_type_zh(r.get('sub_type')) or (r.get('sub_type') if r.get('sub_type') != 'UNDEFINED' else None),
            'size': r.get('size'), 'grade': r.get('grade'), 'manufacturer': _mfr(r)} for r in rows]
    return {'found': True, 'category': label, 'total': total, 'shown': len(out), 'items': out}


def web_search(query: str, scope: str = 'all') -> dict:
    from src.ai import websearch
    try:
        return websearch.search(query, scope)
    except websearch.SearchError as exc:
        return {'found': False, 'message': f'網路搜尋失敗：{exc}'}


WEB_SEARCH_TOOL = _fn(
    'web_search', '資料庫工具都查不到時才用：搜尋網路上的公開資訊（只回標題、網址、摘要）。'
    '依序試 official（官方網站、官方支援）→ forum（Reddit、Spectrum、星際公民 Wiki）→ video（YouTube、bilibili）；'
    '回答時附上來源網址。',
    {'query': {'type': 'string', 'description': '搜尋關鍵字（英文通常比較準）'},
     'scope': {'type': 'string', 'enum': ['official', 'forum', 'video', 'all'], 'description': '搜尋範圍'}},
    ['query'])


def available() -> list:
    """這次問答可以用的工具：資料庫工具＋（後台設定了網路搜尋、而且本月還沒用到上限才有）web_search。"""
    from src.ai import websearch
    return TOOLS + ([WEB_SEARCH_TOOL] if websearch.usable() else [])


_IMPL = {
    'find_item_holders': find_item_holders,
    'find_blueprint_holders': find_blueprint_holders,
    'find_ship_holders': find_ship_holders,
    'player_summary': player_summary,
    'where_to_buy': where_to_buy,
    'ship_price': ship_price,
    'ship_info': ship_info,
    'item_info': item_info,
    'blueprint_info': blueprint_info,
    'mission_search': mission_search,
    'mineral_info': mineral_info,
    'location_info': location_info,
    'wikelo_trades': wikelo_trades,
    'item_search': item_search,
    'web_search': web_search,
}


def run(name: str, arguments) -> str:
    """執行工具，回傳給 AI 的 JSON 字串（錯誤也包成 JSON，讓 AI 自己解釋）。"""
    fn = _IMPL.get(name)
    if not fn:
        return json.dumps({'error': f'沒有這個工具：{name}'}, ensure_ascii=False)
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else (arguments or {})
        if not isinstance(args, dict):
            raise ValueError
        allowed = fn.__code__.co_varnames[:fn.__code__.co_argcount]
        args = {k: str(v) for k, v in args.items() if k in allowed and v not in (None, '')}
        result = fn(**args)
    except TypeError:
        return json.dumps({'error': '參數不完整'}, ensure_ascii=False)
    except ValueError:
        return json.dumps({'error': '參數格式錯誤'}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False, default=str)
