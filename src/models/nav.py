"""量子航行航線規劃（唯讀，玩家頁「航線」分頁）。

資料：
  - starmap_master：地點的絕對座標 pos（公尺，星系座標系，星體自轉角度 0）、
    星體半徑 size、量子阻擋半徑 obstruction_radius、跨星系跳躍點 jump_links
    （地點同步項目，見 src/models/starmap.py 的 apply_positions）
  - ship_nav_master：艦船預設量子引擎的速度、啟動時間、油箱、可達距離
    （同上，見 src/scdata.py 的 map_ship_nav）

演算法：
  1. 航段：兩點走直線；直線穿過某顆星體的阻擋球（obstruction_radius）就改經過那顆星體的
     OM 點（北極、南極、赤道四方向，離中心＝星體半徑 × OM_RADIUS_RATIO），遞迴最多
     MAX_DETOUR_DEPTH 層。端點在星體表面（或阻擋球內）時，自己那顆星體只有「直線穿過星體本身」才算擋住。
  2. 多站點順序：自動排序用 Held-Karp 動態規劃（取貨一定在送貨前、載貨量不超過貨艙），
     事件數超過 EXACT_LIMIT 改用貪婪建構＋局部搜尋（搬移、區段反轉、交換，時間上限 HEURISTIC_SECONDS），
     結果接近最佳但不保證。
  3. 方案：最快（距離 ÷ 量子速度＋每段啟動時間）、最省油（距離 × 每公尺耗油 × 載重係數）、
     最順路（量子跳躍次數最少，其次距離最短）。
  4. 載重：載重係數＝1 + 貨重 ÷ 船重（每 SCU 以 KG_PER_SCU 估算），乘在油耗上，啟動時間乘它的平方根。
  5. 外掛貨櫃（Hull 系列）載貨時不能停地表站點，只能停太空站。

座標是自轉角度 0 時的位置，地表站點在遊戲裡會跟著星體自轉，距離是估算值。
"""

import math
import re
import threading
import time

from src.mongo import get_db
from src.scdata import grade_letter, item_class_of
from src.sc_zh import (fill_name_zh, item_class_zh, item_name_zh, manufacturer_names, mining_resource_name_zh,
                       vehicle_name_zh)

BODY_TYPES = ('Planet', 'Moon')
#: 不列入地點選單的類型（一般小行星群：數量多、不能量子定位）
PLACE_EXCLUDE_TYPES = ('Asteroid',)
#: 上層是這些類型的地點是「站內設施」（太空站／城市裡的診所、醫院、競技場、跳躍點閘門…），
#: 不能單獨量子定位，不列入地點選單（航線計算照樣用得到，例如跳躍點）
FACILITY_PARENT_TYPES = ('Manmade', 'Manmade_VisibleOnInteraction', 'LandingZone')
#: 暫時的特例：名稱是這些開頭的地點一律當成有補給（Vehicle Services）。
#: 尼克斯的人民服務站（People's Service Station Alpha／Delta／Lambda／Theta）遊戲裡可以補給、加油，
#: 但 scunpacked-data 的 starmap.json 設施清單（Amenities）是空的。之後來源資料補上了就把這裡拿掉。
SERVICE_NAME_PREFIXES = ("people's service station",)
#: 地表判定：離所屬星體中心 ≤ 半徑 × 這個倍數
SURFACE_RATIO = 1.06
#: 星體本身的實心半徑（判斷直線是否穿過星體）
SOLID_RATIO = 0.97
#: OM 點離星體中心的距離（星體半徑的倍數；Stanton 實測約 1.44–1.47）
OM_RADIUS_RATIO = 1.45
MAX_DETOUR_DEPTH = 3
EXACT_LIMIT = 11
#: 估算貨重：每 SCU 公斤數
KG_PER_SCU = 1000
#: 沒選船時用的預設量子引擎
DEFAULT_SHIP = {'id': None, 'name': '', 'name_zh': None, 'qt_speed': 2.0e8, 'qt_spool': 5.0,
                'qt_fuel_per_m': None, 'qt_fuel_capacity': None, 'qt_range': None, 'cargo_scu': None,
                'external_cargo': False, 'mass_total': None}
#: 途經站點上限（玩家頁可以依星系一次填入整個星系的站點）；超過 EXACT_LIMIT 的用近似排序
MAX_WAYPOINTS = 40
#: 近似排序每個方案的局部搜尋時間上限（秒）
HEURISTIC_SECONDS = 1.0
MAX_CARGO = 8
CACHE_TTL = 300
#: 事件帶到航段的額外欄位（合約分配用）
LEG_EXTRA = ('contract', 'contract_name', 'item', 'item_name', 'item_named', 'scu_unknown')

PLANS = (
    ('fastest', '最快'),
    ('fuel', '最省油'),
    ('simple', '最順路'),
)


class RouteError(ValueError):
    pass


def _dist(a, b) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _seg_point_distance(a, b, c):
    """點 c 到線段 ab 的最短距離與投影參數 t（0..1）。"""
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    ab2 = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2
    if ab2 == 0:
        return _dist(a, c), 0.0
    t = max(0.0, min(1.0, (ac[0] * ab[0] + ac[1] * ab[1] + ac[2] * ab[2]) / ab2))
    p = (a[0] + ab[0] * t, a[1] + ab[1] * t, a[2] + ab[2] * t)
    return _dist(p, c), t


# ── 地圖（快取） ─────────────────────────────────────────────

class World:
    """一次載入的地點、星體、OM 點、跳躍點。"""

    def external_ok(self, n: dict) -> bool:
        """外掛貨櫃（Hull 系列）能不能在這個站點裝卸：有外部貨運（裝卸碼頭）資料時看它，沒有就只擋地表。"""
        return n['loading_dock'] if self.has_dock_data else not n['surface']

    @property
    def external_rule(self) -> str:
        return '外掛貨櫃只能在有外部貨運（裝卸碼頭）的站點裝卸' if self.has_dock_data else '外掛貨櫃只能停太空站'

    def __init__(self, rows: list):
        self.nodes: dict = {}
        by_id = {r['_id']: r for r in rows}
        for r in rows:
            pos = r.get('pos') or {}
            if not all(isinstance(pos.get(k), (int, float)) for k in ('x', 'y', 'z')):
                continue
            qt = r.get('qt_valid')
            self.nodes[r['_id']] = {
                'id': r['_id'],
                'name': r.get('name') or '',
                'name_zh': r.get('name_zh'),
                'type': r.get('type') or '',
                'type_zh': r.get('type_zh'),
                'system': (r.get('pos_system') or r.get('system_name') or '').lower(),
                'system_name': r.get('system_name'),
                'system_name_zh': r.get('system_name_zh'),
                'path_zh': r.get('path_zh') or [],
                'p': (float(pos['x']), float(pos['y']), float(pos['z'])),
                'qt_valid': bool(r.get('quantum_travel') if qt is None else qt),
                'radius': float(r.get('size') or 0),
                'obstruction': float(r.get('obstruction_radius') or 0),
                'jump_links': r.get('jump_links') or [],
                'parent_uuid': r.get('parent_uuid'),
                'named': bool(r.get('is_named', bool(r.get('name')))),
                'facility': (by_id.get(r.get('parent_uuid')) or {}).get('type') in FACILITY_PARENT_TYPES,
                # 有「Vehicle Services」設施（可以補量子燃料）
                'services': bool(r.get('has_vehicle_services')) or _service_by_name(r.get('name')),
                # 外部貨運（裝卸碼頭）：外掛貨櫃（Hull 系列）只能在這種站點裝卸；
                # 星圖設施「Loading Dock」或 UEX 交易終端的 has_loading_dock（見 Starmap.apply_uex_terminals）
                'loading_dock': bool(r.get('has_loading_dock') or r.get('uex_has_loading_dock')),
                # 有特大（XL）機庫（星圖設施 Hangar (XL)）
                'xl_hangar': 'XL' in (r.get('hangar_sizes') or []),
                # 有對接口（星圖設施 Docking，或 UEX 交易終端的 has_docking_port）
                'docking': bool(r.get('has_docking') or r.get('uex_has_docking_port')),
                # 貨梯（貨物從機庫／貨運電梯進出）：UEX 交易終端的 has_freight_elevator，或星圖設施有商品交易
                'freight_elevator': bool(r.get('uex_has_freight_elevator') or r.get('has_commodity_trading')),
            }
        # 還沒有任何外部貨運資料（舊資料、還沒同步）時，外掛貨櫃退回「不能停地表」的判斷
        self.has_dock_data = any(n['loading_dock'] for n in self.nodes.values())
        # 星體（會擋航線）：有半徑的行星、衛星
        self.bodies = [n for n in self.nodes.values() if n['type'] in BODY_TYPES and n['radius'] > 0]
        for b in self.bodies:
            b['obstruction'] = max(b['obstruction'], b['radius'])
        bodies_by_id = {b['id']: b for b in self.bodies}
        # 每個地點所屬星體（上層鏈最近的行星／衛星）、是否在地表
        for n in self.nodes.values():
            body, cur, seen = None, n['parent_uuid'], set()
            while cur and cur not in seen:
                seen.add(cur)
                if cur in bodies_by_id:
                    body = bodies_by_id[cur]
                    break
                cur = (by_id.get(cur) or {}).get('parent_uuid')
            n['body'] = body['id'] if body else None
            # 選地點用的分組：星體本身算自己那一組，其他地點歸所屬星體，都不是的歸「太空」
            group = n if n['type'] in BODY_TYPES and n['radius'] > 0 else body
            n['group'] = group['id'] if group else None
            n['group_name'] = group['name'] if group else None
            n['group_name_zh'] = group.get('name_zh') if group else None
            n['group_type'] = group['type'] if group else None
            n['surface'] = bool(body and n['type'] not in BODY_TYPES
                                and _dist(n['p'], body['p']) <= body['radius'] * SURFACE_RATIO)
        # OM 點（每顆星體 6 個）
        self.oms: dict = {}
        for b in self.bodies:
            r = max(b['radius'] * OM_RADIUS_RATIO, b['obstruction'] * 1.1)
            x, y, z = b['p']
            offsets = ((0, 0, r), (0, 0, -r), (0, r, 0), (0, -r, 0), (r, 0, 0), (-r, 0, 0))
            items = []
            for i, (dx, dy, dz) in enumerate(offsets, start=1):
                om = {'id': f'om:{b["id"]}:{i}', 'name': f'{b["name"]} OM-{i}',
                      'name_zh': f'{b.get("name_zh") or b["name"]} OM-{i}',
                      'type': 'OrbitalMarker', 'type_zh': None, 'system': b['system'],
                      'system_name': b['system_name'], 'system_name_zh': b['system_name_zh'],
                      'path_zh': [*b['path_zh'], b.get('name_zh') or b['name']],
                      'p': (x + dx, y + dy, z + dz), 'qt_valid': True, 'radius': 0.0, 'obstruction': 0.0,
                      'jump_links': [], 'parent_uuid': b['id'], 'body': b['id'], 'surface': False,
                      'group': b['id'], 'group_name': b['name'], 'group_name_zh': b.get('name_zh'),
                      'group_type': b['type'],
                      'named': True, 'synthetic': True}
                self.nodes[om['id']] = om
                items.append(om)
            self.oms[b['id']] = items
        self.bodies_by_system: dict = {}
        for b in self.bodies:
            self.bodies_by_system.setdefault(b['system'], []).append(b)
        # 跳躍點：星系 → [(入口, 出口)]
        self.jump_points: dict = {}
        for n in list(self.nodes.values()):
            for link in n['jump_links']:
                exit_ = self.nodes.get(link.get('to'))
                if exit_ and exit_['system'] != n['system']:
                    self.jump_points.setdefault(n['system'], []).append((n, exit_))

    def blocker(self, a: dict, b: dict):
        """直線 a→b 第一個擋住的星體（離 a 最近的），沒有回 None。"""
        if a['system'] != b['system']:
            return None
        hit, best_t = None, 2.0
        for body in self.bodies_by_system.get(a['system'], []):
            if body['id'] in (a['id'], b['id']):
                continue
            radius = body['obstruction']
            # 端點就在這顆星體上或阻擋球內：只在穿過星體本身時算擋住
            for end in (a, b):
                if end.get('body') == body['id'] or _dist(end['p'], body['p']) < radius:
                    radius = body['radius'] * SOLID_RATIO
                    break
            d, t = _seg_point_distance(a['p'], b['p'], body['p'])
            if d < radius and 0.0 < t < 1.0 and t < best_t:
                hit, best_t = body, t
        return hit


_cache: dict = {}
_lock = threading.Lock()


def _service_by_name(name) -> bool:
    """SERVICE_NAME_PREFIXES 的特例（名稱裡的彎引號 ’ 當成直引號 ' 比對）。"""
    n = (name or '').strip().lower().replace('\u2019', "'")
    return any(n.startswith(p) for p in SERVICE_NAME_PREFIXES)


def world(visible_only: bool = False) -> World:
    key = bool(visible_only)
    with _lock:
        cached = _cache.get(key)
        if cached and time.time() - cached[0] < CACHE_TTL:
            return cached[1]
    filt = {'is_current': True, 'pos': {'$ne': None}}
    if visible_only:
        filt['player_visible'] = {'$ne': False}
    fields = {'name': 1, 'name_zh': 1, 'type': 1, 'type_zh': 1, 'pos_system': 1, 'system_name': 1,
              'system_name_zh': 1, 'path_zh': 1, 'pos': 1, 'qt_valid': 1, 'quantum_travel': 1,
              'size': 1, 'obstruction_radius': 1, 'jump_links': 1, 'parent_uuid': 1, 'is_named': 1,
              'has_vehicle_services': 1, 'has_loading_dock': 1, 'uex_has_loading_dock': 1, 'hangar_sizes': 1,
              'has_docking': 1, 'uex_has_docking_port': 1, 'uex_has_freight_elevator': 1, 'has_commodity_trading': 1}
    w = World(list(get_db()['starmap_master'].find(filt, fields)))
    with _lock:
        _cache[key] = (time.time(), w)
    return w


def clear_cache():
    with _lock:
        _cache.clear()


def commodities() -> list:
    """貨物（後台「商品資料庫」，UEX 商品 uex_commodities）[{id, code, name, name_zh}]，合約分配的貨物選單用；
    中文跟商品資料庫頁同一套（礦物／商品翻譯，查不到再用物品翻譯）。"""
    with _lock:
        cached = _cache.get('commodities')
        if cached and time.time() - cached[0] < CACHE_TTL:
            return cached[1]
    out, seen = [], set()
    # 後台設成「玩家頁面不顯示」的商品不列（src/models/visibility.py 的 commodities）
    for r in get_db()['uex_commodities'].find({'player_visible': {'$ne': False}}, {'id': 1, 'code': 1, 'name': 1}):
        name = (r.get('name') or '').strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append({'id': str(r.get('id', r['_id'])), 'code': r.get('code') or None, 'name': name,
                    'name_zh': mining_resource_name_zh(name=name) or item_name_zh(name)})
    out.sort(key=lambda c: c['name'].lower())
    with _lock:
        _cache['commodities'] = (time.time(), out)
    return out


def cargo_grids() -> list:
    """飛船貨物網格（cargo_grid_master，sc-cargo.space）給玩家頁「貨艙網格」與航線選船：每艘船的網格（位置、長寬高、
    箱子大小限制），中文名稱用對到的載具主檔查翻譯。"""
    with _lock:
        cached = _cache.get('cargo_grids')
        if cached and time.time() - cached[0] < CACHE_TTL:
            return cached[1]
    db = get_db()
    rows = list(db['cargo_grid_master'].find({'is_current': {'$ne': False}}, {
        'name': 1, 'manufacturer': 1, 'capacity_scu': 1, 'vehicle_uuids': 1, 'alternative_names': 1,
        'search_aliases': 1, 'official.grids': 1, 'official.capacity': 1, 'unofficial.grids': 1,
        'unofficial.capacity': 1}))
    uuids = {u for r in rows for u in r.get('vehicle_uuids') or []}
    vehicles = {v['_id']: v for v in db['vehicle_master'].find({'_id': {'$in': list(uuids)}},
                                                               {'name': 1, 'class_name': 1})}
    keep = ('x', 'y', 'z', 'width', 'height', 'length', 'max_size', 'min_size', 'unsecured', 'group', 'name')

    def layout(lay):
        if not isinstance(lay, dict) or not lay.get('grids'):
            return None
        return {'capacity': lay.get('capacity'), 'grids': [{k: g.get(k) for k in keep} for g in lay['grids']]}

    out = []
    for r in rows:
        v = next((vehicles[u] for u in r.get('vehicle_uuids') or [] if u in vehicles), None)
        zh = vehicle_name_zh(v.get('class_name') or '', v.get('name') or '') if v else None
        out.append({'id': r['_id'], 'name': r.get('name'), 'name_zh': zh, 'manufacturer': r.get('manufacturer'),
                    'capacity': r.get('capacity_scu'), 'vehicle_uuids': r.get('vehicle_uuids') or [],
                    'aliases': (r.get('alternative_names') or []) + (r.get('search_aliases') or []),
                    'official': layout(r.get('official')), 'unofficial': layout(r.get('unofficial'))})
    out = [o for o in out if o['official']]
    out.sort(key=lambda o: (o['name'] or '').lower())
    with _lock:
        _cache['cargo_grids'] = (time.time(), out)
    return out


def node_brief(n: dict, pos: bool = False) -> dict:
    """pos=True 時附上座標 p [x, y, z]（公尺，航線結果的 3D 星圖用）。"""
    out = {'id': n['id'], 'name': n['name'], 'name_zh': n.get('name_zh'), 'type': n['type'],
            'type_zh': n.get('type_zh'), 'system': n.get('system_name'),
            'system_zh': n.get('system_name_zh'), 'path_zh': n.get('path_zh') or [],
            'surface': bool(n.get('surface')), 'synthetic': bool(n.get('synthetic')),
            'group': n.get('group'), 'group_name': n.get('group_name'), 'group_name_zh': n.get('group_name_zh'),
            'group_type': n.get('group_type'), 'services': bool(n.get('services')),
            'loading_dock': bool(n.get('loading_dock')), 'xl_hangar': bool(n.get('xl_hangar')),
            'docking': bool(n.get('docking')), 'freight_elevator': bool(n.get('freight_elevator')),
            'jump': bool(n.get('jump_links'))}
    if pos:
        out['p'] = [round(v, 1) for v in n['p']]
        out['system_key'] = n.get('system')
    return out


def places(visible_only: bool = False) -> list:
    """可以當起點／站點的地點（有座標、有名稱）。"""
    w = world(visible_only)
    # 附座標（p、system_key）：前端算起點到各站的直線距離
    rows = [node_brief(n, True) for n in w.nodes.values()
            if not n.get('synthetic') and n['named'] and n['name'] and n['type'] not in PLACE_EXCLUDE_TYPES
            and not n.get('facility')]
    rows.sort(key=lambda r: (r['system'] or '', '/'.join(r['path_zh']), r['name']))
    return rows


#: 3D 星圖畫的背景天體
MAP_TYPES = ('Star', 'Planet', 'Moon', 'JumpPoint')


def star_map(w: World, systems=None) -> dict:
    """星系（systems；None＝全部，例如航線經過的）→ {name, name_zh, bodies: [{id, name, name_zh, type, p, radius, parent}]}，
    給 3D 星圖畫背景（恆星、行星、衛星、跳躍點）。"""
    out = {}
    for n in w.nodes.values():
        # 跳躍點：星圖類型是 JumpPoint，或實際連到別的星系的那個點（類型常是 Anomaly）
        is_jump = bool(n.get('jump_links'))
        if n.get('synthetic') or (systems is not None and n['system'] not in systems) or (n['type'] not in MAP_TYPES and not is_jump):
            continue
        entry = out.setdefault(n['system'], {'name': n.get('system_name') or n['system'],
                                             'name_zh': n.get('system_name_zh'), 'bodies': []})
        entry['bodies'].append({'id': n['id'], 'name': n['name'], 'name_zh': n.get('name_zh'),
                                'type': 'JumpPoint' if is_jump else n['type'],
                                'p': [round(v, 1) for v in n['p']], 'radius': n.get('radius') or 0,
                                'parent': n.get('body') if n['type'] == 'Moon' else None})
    return out


# ── 艦船 ─────────────────────────────────────────────────────

SHIP_FIELDS = {'name': 1, 'class_name': 1, 'size': 1, 'qt_speed': 1, 'qt_spool': 1, 'qt_fuel_capacity': 1,
               'qt_range': 1, 'qt_fuel_per_m': 1, 'cargo_scu': 1, 'external_cargo': 1, 'mass_total': 1,
               'qd_uuid': 1, 'qd_size': 1}
#: 量子引擎來自物品主檔（Wiki API /vehicle-items，見 src/scdata.py 的 _quantum_drive_fields）
QD_FIELDS = {'name': 1, 'name_zh': 1, 'class_name': 1, 'size': 1, 'grade': 1, 'manufacturer_name': 1, 'manufacturer_code': 1,
             'item_class': 1,
             'qd_speed': 1, 'qd_spool': 1, 'qd_cooldown': 1, 'qd_fuel_per_gm': 1}
#: 舊資料（還沒重新同步）缺 item_class／grade 時從上游原始資料補（src/models/item_raw.py），只查缺的那幾筆
QD_RAW_FIELDS = ['class', 'description_data', 'grade']


def _with_qd_raw(rows: list) -> list:
    need = [r['_id'] for r in rows if not r.get('item_class') or r.get('grade') in (None, '')]
    if need:
        from src.models import item_raw
        raws = item_raw.many(need, QD_RAW_FIELDS)
        for r in rows:
            if r['_id'] in raws:
                r['raw'] = raws[r['_id']]
    return rows
QD_FILTER = {'is_current': True, 'type': 'QuantumDrive', 'qd_speed': {'$gt': 0}, 'qd_fuel_per_gm': {'$gt': 0}}


def _qd_row(r: dict, mfr_zh: dict | None = None) -> dict:
    # 舊資料（還沒重新同步）沒有 item_class，從 raw 補
    cls = r.get('item_class') or item_class_of(r.get('raw'))
    code = (r.get('manufacturer_code') or '').upper()
    return {'id': r['_id'], 'name': r.get('name') or r.get('class_name'), 'name_zh': r.get('name_zh'),
            'size': r.get('size'), 'grade': grade_letter(r.get('grade')) or grade_letter((r.get('raw') or {}).get('grade')),
            'manufacturer': r.get('manufacturer_name'), 'manufacturer_zh': (mfr_zh or {}).get(code) if code else None,
            'item_class': cls, 'item_class_zh': item_class_zh(cls or ''),
            'speed': r.get('qd_speed'), 'spool': r.get('qd_spool'), 'cooldown': r.get('qd_cooldown'),
            'fuel_per_gm': r.get('qd_fuel_per_gm')}


def quantum_drives() -> list:
    """全部量子引擎（尺寸、速度、啟動時間、每 Gm 油耗），前端依船的引擎槽尺寸篩。"""
    rows = _with_qd_raw([r for r in get_db()['item_master'].find(QD_FILTER, QD_FIELDS)
                         if r.get('name') and '<=' not in r['name']])          # 遊戲資料裡的 <= PLACEHOLDER => 不列
    # 主檔的 name_zh 是同步當下的快照：空的讀取時再查翻譯（同資料庫 › 物品的 ItemMaster._fill_zh）；廠商中文查對照表（有快取）
    fill_name_zh(rows, class_key='class_name')
    mfr_zh = manufacturer_names()
    return sorted((_qd_row(r, mfr_zh) for r in rows), key=lambda r: (r.get('size') or 0, (r.get('name') or '').lower()))


def _ship_row(r: dict, name_zh) -> dict:
    out = {'id': r['_id'], 'name': r.get('name') or r.get('class_name') or '', 'name_zh': name_zh}
    for k in SHIP_FIELDS:
        if k != 'name':
            out[k] = r.get(k)
    return out


#: scunpacked 同一艘船的 NPC／任務／展示用變體（同名、class_name 多了這些尾巴），選單只留一筆
_VARIANT_RE = re.compile(r'_(tier_\d+|temp|boarded|display|collector|fw_\d+|tsg|bis\d+|pu_ai|ai|unmanned|'
                         r'wreck|template|stealth|military|indust|gs)(_|$)', re.I)


#: 模組船換上模組的變體（class_name 結尾 _TEMP_<模組>）；模組名稱的中文查翻譯資料庫的模組物品
#: （MODU_<船的 class_name>_<模組>_Module，例如 MODU_RSI_Galaxy_Cargo_Module「銀河貨運模組」）
_MODULE_RE = re.compile(r'_TEMP_([A-Za-z]+)$')
#: 模組版至少要比本體多這麼多貨艙才另外列（醫療模組只多 4 SCU，不列）
MODULE_MIN_EXTRA_SCU = 32


def _module_zh(ship_cls: str, module: str, ship_zh) -> str:
    """模組的中文（翻譯資料庫的模組物品名稱，去掉開頭跟船名重複的部分：「銀河貨運模組」→「貨運模組」）；
    查不到用英文（「Cargo Module」）。"""
    zh = item_name_zh('', f'MODU_{ship_cls}_{module}_Module') or ''
    if zh and ship_zh and zh.startswith(ship_zh):
        zh = zh[len(ship_zh):].strip() or zh
    return zh or f'{module} Module'


def _ship_zh(r: dict):
    return vehicle_name_zh(r.get('class_name') or '', r.get('name') or '')


def ships() -> list:
    """有量子引擎的太空船。同名的只留一筆：玩家載具主檔（vehicle_master）有的優先，再來是沒有變體尾巴、
    class_name 最短的（例如 RSI_Apollo_Medivac 而不是 RSI_Apollo_Medivac_Tier_1）。
    例外：模組船換上模組後貨艙比較大的（銀河的貨運模組）另外列，名稱加「（貨運模組）」。"""
    db = get_db()
    rows = list(db['ship_nav_master'].find({'is_current': {'$ne': False}}, SHIP_FIELDS))
    known_ids, known_cls = set(), set()
    for v in db['vehicle_master'].find({'is_current': {'$ne': False}}, {'class_name': 1}):
        known_ids.add(v['_id'])
        if v.get('class_name'):
            known_cls.add(v['class_name'].lower())

    def rank(r):
        cls = r.get('class_name') or ''
        known = r['_id'] in known_ids or cls.lower() in known_cls
        return (not known, bool(_VARIANT_RE.search(cls)), len(cls), cls)

    best, groups = {}, {}
    for r in sorted(rows, key=rank):
        key = (r.get('name') or r.get('class_name') or '').strip().lower()
        if key:
            best.setdefault(key, r)
            groups.setdefault(key, []).append(r)
    out = [_ship_row(r, _ship_zh(r)) for r in best.values()]
    # 模組船（例如銀河：RSI_Galaxy_TEMP_Cargo 換上貨運模組 720 SCU）跟本體同名，上面只留了本體；
    # 換了模組貨艙比本體大很多的（至少多 MODULE_MIN_EXTRA_SCU）另外列一筆，名稱加上模組
    for key, group in groups.items():
        base = best[key]
        for r in group:
            m = _MODULE_RE.search(r.get('class_name') or '')
            if r is base or not m or (r.get('cargo_scu') or 0) - (base.get('cargo_scu') or 0) < MODULE_MIN_EXTRA_SCU:
                continue
            module = m.group(1)
            zh = _ship_zh(r) or _ship_zh(base)
            module_zh = _module_zh((r.get('class_name') or '')[:m.start()], module, zh)
            row = _ship_row(r, f'{zh}（{module_zh}）' if zh else None)
            row['name'] = f"{row['name']} - {module} Module"
            out.append(row)
    out.sort(key=lambda r: r['name'].lower())
    return out


def ship(ship_id, qd_id: str = '') -> dict:
    """船的量子航行參數；qd_id 給了就換成那顆量子引擎的速度、啟動時間、油耗（油箱還是船的）。"""
    if not ship_id:
        return dict(DEFAULT_SHIP)
    db = get_db()
    r = db['ship_nav_master'].find_one({'_id': ship_id}, SHIP_FIELDS)
    if not r:
        raise RouteError('找不到這艘船的量子航行資料')
    row = _ship_row(r, _ship_zh(r))
    out = {**DEFAULT_SHIP, **{k: v for k, v in row.items() if v is not None}}
    qd_id = qd_id or out.get('qd_uuid')
    row_qd = db['item_master'].find_one({**QD_FILTER, '_id': qd_id}, QD_FIELDS) if qd_id else None
    qd = _qd_row(_with_qd_raw([row_qd])[0]) if row_qd else None
    if qd_id and not qd and qd_id != out.get('qd_uuid'):
        raise RouteError('找不到這顆量子引擎')
    if qd:
        if out.get('qd_size') and qd.get('size') and qd['size'] != out['qd_size']:
            raise RouteError(f'這艘船的量子引擎槽是 S{out["qd_size"]}，不能裝 S{qd["size"]} 的引擎')
        out['qd_uuid'] = qd['id']
        out['qd_name'] = qd.get('name')
        out['qt_speed'] = qd.get('speed') or out['qt_speed']
        out['qt_spool'] = qd.get('spool') if qd.get('spool') is not None else out['qt_spool']
        if qd.get('fuel_per_gm'):
            out['qt_fuel_per_m'] = qd['fuel_per_gm'] / 1e9
            cap = out.get('qt_fuel_capacity')
            out['qt_range'] = cap / out['qt_fuel_per_m'] if cap else None
    return out


# ── 規劃 ─────────────────────────────────────────────────────

class Planner:
    def __init__(self, w: World, ship_info: dict):
        self.w = w
        self.ship = ship_info
        self._paths: dict = {}
        self._routes: dict = {}

    def load_factor(self, load_scu: float) -> float:
        mass = self.ship.get('mass_total')
        if not load_scu or not mass:
            return 1.0
        return 1.0 + (load_scu * KG_PER_SCU) / mass

    def path(self, a: dict, b: dict, depth: int = 0) -> list:
        """a→b 的中繼點清單（含頭尾，同星系）。被擋住就經過擋住那顆星體的 OM 點。"""
        key = (a['id'], b['id'], depth)
        if key in self._paths:
            return self._paths[key]
        body = self.w.blocker(a, b)
        if body is None or depth >= MAX_DETOUR_DEPTH:
            result = [a, b]
        else:
            best, best_len = None, math.inf
            for om in self.w.oms.get(body['id'], []):
                if om['id'] in (a['id'], b['id']):
                    continue
                cand = self.path(a, om, depth + 1) + self.path(om, b, depth + 1)[1:]
                length = sum(_dist(cand[i]['p'], cand[i + 1]['p']) for i in range(len(cand) - 1)) \
                    + len(cand) * 1e6   # 距離差不多時少跳一次比較好
                if length < best_len:
                    best, best_len = cand, length
            result = best or [a, b]
        self._paths[key] = result
        return result

    def route(self, a: dict, b: dict) -> list:
        """a→b 的步驟 [{from, to, kind: qt|jump, distance}]，跨星系經過跳躍點。"""
        key = (a['id'], b['id'])
        if key in self._routes:
            return self._routes[key]
        if a['id'] == b['id']:
            steps = []
        elif a['system'] == b['system']:
            pts = self.path(a, b)
            steps = [{'from': pts[i], 'to': pts[i + 1], 'kind': 'qt',
                      'distance': _dist(pts[i]['p'], pts[i + 1]['p'])} for i in range(len(pts) - 1)]
        else:
            chain = self._system_chain(a['system'], b['system'])
            if not chain:
                raise RouteError(f'找不到從 {a.get("system_name_zh") or a.get("system_name") or a["system"]} 到 '
                                 f'{b.get("system_name_zh") or b.get("system_name") or b["system"]} 的跳躍點')
            steps, cur = [], a
            for entry, exit_ in chain:
                steps += self.route(cur, entry)
                steps.append({'from': entry, 'to': exit_, 'kind': 'jump', 'distance': 0.0})
                cur = exit_
            steps += self.route(cur, b)
        self._routes[key] = steps
        return steps

    def _system_chain(self, src: str, dst: str) -> list:
        """星系之間經過的跳躍點 [(入口, 出口)]（BFS，跳躍次數最少）。"""
        prev = {src: None}
        queue = [src]
        while queue:
            sys_ = queue.pop(0)
            if sys_ == dst:
                break
            for entry, exit_ in self.w.jump_points.get(sys_, []):
                if exit_['system'] not in prev:
                    prev[exit_['system']] = (sys_, entry, exit_)
                    queue.append(exit_['system'])
        if dst not in prev:
            return []
        chain, cur = [], dst
        while prev[cur]:
            sys_, entry, exit_ = prev[cur]
            chain.append((entry, exit_))
            cur = sys_
        return list(reversed(chain))

    def step_metrics(self, step: dict, load: float) -> dict:
        if step['kind'] == 'jump':
            return {'time': 0.0, 'fuel': 0.0, 'jumps': 0}
        lf = self.load_factor(load)
        d = step['distance']
        speed = self.ship.get('qt_speed') or DEFAULT_SHIP['qt_speed']
        spool = (self.ship.get('qt_spool') or 0) * math.sqrt(lf)
        per_m = self.ship.get('qt_fuel_per_m')
        return {'time': d / speed + spool, 'fuel': d * per_m * lf if per_m else None, 'jumps': 1}

    def leg_cost(self, a: dict, b: dict, load: float, plan: str) -> float:
        steps = self.route(a, b)
        if not steps:
            return 0.0
        total_d = sum(s['distance'] for s in steps)
        if plan == 'distance':      # 純距離（合約分配的「站點平均」方案）
            return total_d
        if plan == 'simple':
            jumps = sum(1 for s in steps if s['kind'] == 'qt')
            return jumps * 1e15 + total_d
        ms = [self.step_metrics(s, load) for s in steps]
        if plan == 'fuel':
            if self.ship.get('qt_fuel_per_m'):
                return sum(m['fuel'] or 0 for m in ms) + len(steps) * 1e-6
            return total_d
        return sum(m['time'] for m in ms)


def _hub_due(hub, every: int, done: int, a: dict, b: dict) -> bool:
    """「每 every 站回指定站」：已經完成 done 站、要從 a 去 b 時，是不是要先繞回指定站 hub
    （a 或 b 本身就是指定站時不用繞）。"""
    return bool(hub and every and done and done % every == 0 and a['id'] != hub['id'] and b['id'] != hub['id'])


def _order(planner: Planner, start: dict, events: list, end, plan: str, auto: bool, capacity,
           base_load: float = 0.0, hub=None, every: int = 0) -> list:
    """事件順序（events 的 index）。事件：{node, delta（+取貨／−送貨／0 途經）, need（要先完成的事件 index）}
    base_load：出發時貨艙裡已經有的貨（中途重新規劃時）。
    hub／every：每完成 every 站要先回 hub 一次（見 _hub_due），排序時把繞回去的成本算進去。"""
    n = len(events)
    if not auto or n <= 1:
        return list(range(n))

    memo = {}

    def leg(a, b, load):
        key = (a['id'], b['id'], load)
        if key not in memo:
            memo[key] = planner.leg_cost(a, b, load, plan)
        return memo[key]

    def cost(a, b, load, done=0):
        if _hub_due(hub, every, done, a, b):
            return leg(a, hub, load) + leg(hub, b, load)
        return leg(a, b, load)

    def feasible(i, mask, load):
        e = events[i]
        if e['need'] is not None and not (mask >> e['need']) & 1:
            return False
        return capacity is None or load + e['delta'] <= capacity + 1e-9

    def load_of(mask):
        return base_load + sum(events[i]['delta'] for i in range(n) if (mask >> i) & 1)

    def tail(k, load):
        return cost(events[k]['node'], end, load) if end else 0.0

    if n <= EXACT_LIMIT:
        full = (1 << n) - 1
        dp = [dict() for _ in range(1 << n)]          # dp[mask][last] = (成本, 上一個)
        for i in range(n):
            if feasible(i, 0, base_load):
                dp[1 << i][i] = (cost(start, events[i]['node'], base_load), None)
        for mask in range(1, full + 1):
            if not dp[mask]:
                continue
            load = load_of(mask)
            for last, (c, _) in dp[mask].items():
                for j in range(n):
                    if (mask >> j) & 1 or not feasible(j, mask, load):
                        continue
                    nc = c + cost(events[last]['node'], events[j]['node'], load, mask.bit_count())
                    nm = mask | (1 << j)
                    if j not in dp[nm] or nc < dp[nm][j][0]:
                        dp[nm][j] = (nc, last)
        if not dp[full]:
            raise RouteError('貨艙容量不足，排不出可行的取送順序')
        final_load = load_of(full)
        best_last = min(dp[full], key=lambda k: dp[full][k][0] + tail(k, final_load))
        order, mask, last = [], full, best_last
        while last is not None:
            order.append(last)
            prev = dp[mask][last][1]
            mask &= ~(1 << last)
            last = prev
        return list(reversed(order))

    # 事件太多：貪婪（每次挑成本最低的可行事件）建構，再做局部搜尋改良
    order, mask, cur, load = [], 0, start, base_load
    while len(order) < n:
        cands = [i for i in range(n) if not (mask >> i) & 1 and feasible(i, mask, load)]
        if not cands:
            raise RouteError('貨艙容量不足，排不出可行的取送順序')
        i = min(cands, key=lambda k: cost(cur, events[k]['node'], load, len(order)))
        order.append(i)
        mask |= 1 << i
        load += events[i]['delta']
        cur = events[i]['node']
    return _improve_order(order, start, events, end, base_load, cost, feasible)


def _improve_order(order: list, start: dict, events: list, end, base_load: float, cost, feasible) -> list:
    """局部搜尋：搬移一個事件到別的位置、反轉一段、兩兩交換，有變好就接受，直到沒有改良或超過 HEURISTIC_SECONDS。
    不可行的順序（取貨在送貨後、超過貨艙）成本是無限大，自然不會被接受。"""
    n = len(order)

    def total(seq):
        c, cur_, ld, done = 0.0, start, base_load, 0
        for k, i in enumerate(seq):
            if not feasible(i, done, ld):
                return math.inf
            c += cost(cur_, events[i]['node'], ld, k)
            ld += events[i]['delta']
            done |= 1 << i
            cur_ = events[i]['node']
        return c + (cost(cur_, end, ld) if end else 0.0)

    def moves(seq):
        for i in range(n):                       # 搬移
            rest = seq[:i] + seq[i + 1:]
            for j in range(n):
                if j != i:
                    yield rest[:j] + [seq[i]] + rest[j:]
        for i in range(n - 1):                   # 區段反轉（2-opt）
            for j in range(i + 2, n + 1):
                yield seq[:i] + seq[i:j][::-1] + seq[j:]
        for i in range(n - 1):                   # 交換
            for j in range(i + 1, n):
                cand = seq[:]
                cand[i], cand[j] = cand[j], cand[i]
                yield cand

    deadline = time.monotonic() + HEURISTIC_SECONDS
    best = total(order)
    improved = True
    while improved and time.monotonic() < deadline:
        improved = False
        for k, cand in enumerate(moves(order)):
            if k % 256 == 0 and time.monotonic() >= deadline:
                break
            c = total(cand)
            if c < best - 1e-9:
                order, best, improved = cand, c, True
                break
    return order


def start_fuel_amount(spec, capacity):
    """起始油量設定 {mode: pct（百分比）／amount（油量）, value} → 實際油量（不超過油箱）；沒設定＝滿油。"""
    if not capacity:
        return None
    capacity = float(capacity)
    if not isinstance(spec, dict) or spec.get('value') in (None, ''):
        return capacity
    try:
        value = float(spec.get('value'))
    except (TypeError, ValueError):
        raise RouteError('起始油量格式錯誤')
    if value < 0:
        raise RouteError('起始油量不能是負的')
    amount = capacity * value / 100 if spec.get('mode') == 'pct' else value
    return min(amount, capacity)


def _build_plan(planner: Planner, start, events, order, end, key, label, start_fuel=None,
                initial_load: float = 0.0, hub=None, every: int = 0) -> dict:
    legs = []
    cur, load = start, initial_load
    targets, prev = [], start
    for k, i in enumerate(order):
        node = events[i]['node']
        if _hub_due(hub, every, k, prev, node):
            targets.append((hub, {'kind': 'hub', 'delta': 0.0}))
        targets.append((node, events[i]))
        prev = node
    if end:
        targets.append((end, None))
    totals = {'distance': 0.0, 'time': 0.0, 'fuel': 0.0, 'jumps': 0}
    has_fuel = True
    for target, event in targets:
        leg = {'distance': 0.0, 'time': 0.0, 'fuel': 0.0, 'jumps': 0}
        out_steps = []
        for s in planner.route(cur, target):
            m = planner.step_metrics(s, load)
            out_steps.append({'from': node_brief(s['from'], True), 'to': node_brief(s['to'], True), 'kind': s['kind'],
                              'distance': s['distance'], 'time': m['time'], 'fuel': m['fuel']})
            leg['distance'] += s['distance']
            leg['time'] += m['time']
            leg['jumps'] += m['jumps']
            if m['fuel'] is None:
                has_fuel = False
            else:
                leg['fuel'] += m['fuel']
        load_before = load
        if event:
            load += event['delta']
        legs.append({
            'to': node_brief(target, True),
            'action': event['kind'] if event else 'end',
            'cargo': event.get('cargo') if event else None,
            'scu': event.get('scu') if event else None,
            # 合約分配（src/models/haul.py）帶的：哪份合約、哪項貨物
            **({k: event[k] for k in LEG_EXTRA if k in event} if event else {}),
            'load_before': load_before,
            'load_after': load,
            'steps': out_steps,
            **leg,
        })
        for k in totals:
            totals[k] += leg[k]
        cur = target
    if not has_fuel:
        totals['fuel'] = None
        for leg in legs:
            leg['fuel'] = None
    plan = {'key': key, 'label': label, 'start': node_brief(start, True), 'legs': legs, 'totals': totals,
            'warnings': [], 'refuel_stops': []}
    capacity = planner.ship.get('qt_fuel_capacity')
    plan['start_fuel'] = start_fuel_amount(start_fuel, capacity)
    _plan_refuel(plan, capacity, [start] + [t for t, _ in targets], plan['start_fuel'])
    return plan


def _plan_refuel(plan: dict, capacity, stops: list, start_fuel=None) -> None:
    """從起始油量（start_fuel，沒給＝滿油）出發，算每一段跑完剩多少量子燃料（leg['fuel_after']）。
    剩的油不夠跑下一段時，在那一站標「需補充燃料」並當作補滿再出發（plan['refuel_stops'] 是站點序號：
    0＝起點、i＝第 i 段的目的地）。補滿也跑不完的段落（單段超過油箱）標 leg['fuel_short']。

    stops：[起點, 第 1 段目的地, …]（節點），stops[i] 是第 i 段（0 起算）的出發點。
    """
    legs = plan['legs']
    if not capacity or any(leg.get('fuel') is None for leg in legs):
        return
    capacity = float(capacity)
    remaining = capacity if start_fuel is None else min(float(start_fuel), capacity)
    for i, leg in enumerate(legs):
        need = leg['fuel'] or 0.0
        if need > remaining + 1e-9 and remaining < capacity:
            plan['refuel_stops'].append(i)
            remaining = capacity
        if need > capacity + 1e-9:
            leg['fuel_short'] = True
            if 'fuel_short' not in plan['warnings']:
                plan['warnings'].append('fuel_short')
        remaining = max(0.0, remaining - need)
        leg['fuel_after'] = remaining
    for k in plan['refuel_stops']:
        if k > 0:
            legs[k - 1]['refuel_here'] = True


def plan_route(*, start_id: str, waypoints: list, cargo: list, end_mode: str = 'none', end_id: str = '',
               auto_order: bool = True, ship_id: str = '', qd_id: str = '', external_cargo=None,
               visible_only: bool = False, start_fuel=None, hub_id: str = '', hub_every=None) -> dict:
    """規劃航線，回傳三種方案。

    hub_id／hub_every：每跑 hub_every 站要回指定站 hub_id 一次（航段的 action 是 hub，不算在站數裡）。

    start_fuel：起始油量 {mode: pct／amount, value}（見 start_fuel_amount），沒給＝滿油。

    waypoints：[地點 id]；cargo：[{pickup, dropoff, scu}]；end_mode：none／start（回到起點）／fixed（end_id）。
    external_cargo：None = 依船自動判斷（Hull 系列）。
    """
    w = world(visible_only)
    ship_info = ship(ship_id, qd_id)
    if external_cargo is None:
        external_cargo = bool(ship_info.get('external_cargo'))

    def node(nid, label):
        n = w.nodes.get(nid) if isinstance(nid, str) and nid else None
        if not n or n.get('synthetic'):
            raise RouteError(f'{label}：找不到地點或沒有座標')
        return n

    if len(waypoints) > MAX_WAYPOINTS:
        raise RouteError(f'途經站點最多 {MAX_WAYPOINTS} 個')
    if len(cargo) > MAX_CARGO:
        raise RouteError(f'貨運最多 {MAX_CARGO} 筆')
    start = node(start_id, '起點')
    hub, every = None, 0
    if hub_id:
        hub = node(hub_id, '指定站')
        try:
            every = int(hub_every)
        except (TypeError, ValueError):
            raise RouteError('回指定站：站數格式錯誤')
        if not 1 <= every <= MAX_WAYPOINTS:
            raise RouteError(f'回指定站：站數要在 1～{MAX_WAYPOINTS} 之間')
    events = []
    for i, wid in enumerate(waypoints, start=1):
        events.append({'node': node(wid, f'站點 {i}'), 'delta': 0.0, 'need': None, 'kind': 'stop'})
    total_cargo = 0.0
    for i, c in enumerate(cargo, start=1):
        c = c if isinstance(c, dict) else {}
        try:
            scu = float(c.get('scu') or 0)
        except (TypeError, ValueError):
            raise RouteError(f'貨運 {i}：SCU 格式錯誤')
        if scu <= 0:
            raise RouteError(f'貨運 {i}：SCU 要大於 0')
        total_cargo += scu
        pick = len(events)
        events.append({'node': node(c.get('pickup'), f'貨運 {i} 取貨'), 'delta': scu, 'need': None,
                       'kind': 'pickup', 'cargo': i, 'scu': scu})
        events.append({'node': node(c.get('dropoff'), f'貨運 {i} 送貨'), 'delta': -scu, 'need': pick,
                       'kind': 'dropoff', 'cargo': i, 'scu': scu})
    end = None
    if end_mode == 'start':
        end = start
    elif end_mode == 'fixed':
        end = node(end_id, '終點')
    if not events and end is None:
        raise RouteError('請至少加一個站點、貨運或終點')

    capacity = ship_info.get('cargo_scu') if ship_info.get('id') else None
    if capacity is not None and cargo:
        biggest = max(e['scu'] for e in events if e['kind'] == 'pickup')
        if biggest > capacity:
            raise RouteError(f'單筆貨運 {biggest:g} SCU 超過貨艙容量 {capacity:g} SCU')
    if external_cargo and cargo:
        bad = [e['node'] for e in events if e['kind'] in ('pickup', 'dropoff') and not w.external_ok(e['node'])]
        if bad:
            names = '、'.join(dict.fromkeys(n.get('name_zh') or n['name'] for n in bad))
            raise RouteError(f'{w.external_rule}：{names}')

    planner = Planner(w, ship_info)
    plans, seen = [], {}
    for key, label in PLANS:
        order = _order(planner, start, events, end, key, auto_order, capacity, hub=hub, every=every)
        plan = _build_plan(planner, start, events, order, end, key, label, start_fuel, hub=hub, every=every)
        sig = tuple((leg['to']['id'], leg['action'], leg['cargo']) for leg in plan['legs']) + \
            tuple(s['to']['id'] for leg in plan['legs'] for s in leg['steps'])
        plan['same_as'] = seen.get(sig)
        seen.setdefault(sig, key)
        # 油箱不夠時要在哪補油、補了也到不了的段落，見 _plan_refuel（fuel_short）
        rng = ship_info.get('qt_range')
        if rng and any(s['distance'] > rng for leg in plan['legs'] for s in leg['steps']):
            plan['warnings'].append('step_over_range')
        plans.append(plan)
    systems = {start['system']} | {s['to']['system_key'] for p in plans for leg in p['legs'] for s in leg['steps']}
    return {
        'map': star_map(w, systems),
        'ship': {k: ship_info.get(k) for k in ('id', 'name', 'name_zh', 'qt_speed', 'qt_spool',
                                               'qt_fuel_capacity', 'qt_range', 'qt_fuel_per_m', 'cargo_scu',
                                               'mass_total', 'qd_uuid', 'qd_name', 'qd_size')},
        'external_cargo': bool(external_cargo),
        'total_cargo_scu': total_cargo,
        'plans': plans,
    }


def compare_places(*, start_id: str, place_ids: list, ship_id: str = '', qd_id: str = '', start_fuel=None,
                   visible_only: bool = False) -> list:
    """從起點各自直接去每個地點要多久（購買地點比較用）：[{id, time, distance, fuel, jumps, fuel_short}]，照 place_ids 的順序。
    用「最快」方案；找不到或到不了的地點數字是 None。"""
    if len(place_ids) > MAX_WAYPOINTS:
        raise RouteError(f'一次最多比較 {MAX_WAYPOINTS} 個地點')
    w = world(visible_only)
    planner = Planner(w, ship(ship_id, qd_id))
    start = w.nodes.get(start_id)
    if not start or start.get('synthetic'):
        raise RouteError('起點：找不到地點或沒有座標')
    key, label = PLANS[0]
    out = []
    for pid in place_ids:
        row = {'id': pid, 'time': None, 'distance': None, 'fuel': None, 'jumps': None, 'fuel_short': False}
        node = w.nodes.get(pid)
        if node and not node.get('synthetic'):
            events = [{'node': node, 'delta': 0.0, 'need': None, 'kind': 'stop'}]
            try:
                order = _order(planner, start, events, None, key, True, None)
                plan = _build_plan(planner, start, events, order, None, key, label, start_fuel)
                row.update({k: plan['totals'].get(k) for k in ('time', 'distance', 'fuel', 'jumps')},
                           fuel_short=bool(plan.get('fuel_short')))
            except RouteError:
                pass
        out.append(row)
    return out
