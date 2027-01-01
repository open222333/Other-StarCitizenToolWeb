"""遊戲主檔查詢（唯讀）。

資料由 tasks/scdata_sync.py 從社群 API 同步而來，本藍圖只讀不寫。

查詢一律只回 is_current=True 的資料；已被遊戲移除的物品仍留在 DB
（庫存外鍵需要），要查到它們得用 include_retired=1。
"""

import re

import hashlib

from flask import Blueprint, current_app, g, jsonify, make_response, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app._shared import multi_arg, paging
from src.limiter import HEAVY_LIMIT, SEARCH_LIMIT, limiter
from src.models import name_search
from src.models.item import BlueprintMaster, CommodityMaster, ItemMaster, SyncRun, VehicleMaster
from src.models import buy_area, uex_item_price, uex_vehicle_price
from src.models.item_stats import describe as describe_item
from src.models.mission import Faction, Mission
from src.models.inventory import uscu_to_scu
from src.models.app_setting import ItemTypeGroups, ManufacturerColors
from src.models import api_key
from src.models.log import Log
from src.models.sync_schedule import (JOB_KEYS, SCHEDULE_TZ, SyncJobs, SyncScheduleError,
                                      order_jobs)
from src.permissions import (READ_ROLES, WRITE_ROLES, admin_api, public_api, require_role, viewer_sees_hidden,
                             visibility_arg)
from src.models.translation import DEFAULT_LANG
from src.sync_version import VersionedTtlCache, run_ids
from src.sc_zh import LOOKUPS, blueprint_type_names, known_location_names, manufacturer_names

app_item = Blueprint('app_item', __name__)

MAX_LIMIT = 200


def _bought_here(prices):
    """列表的購買地點條件（buy_area.PARAMS、buy_only）→ 那裡買得到的 {id: 價格}；沒選地點回 None。
    prices＝uex_item_price 或 uex_vehicle_price。"""
    area = [multi_arg(k)[:100] for k in buy_area.PARAMS]
    return prices.bought_in(*area, only=request.args.get('buy_only') == '1') if any(area) else None


@app_item.route('/', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)   # 列表帶 q 是名稱搜尋（邊打邊查）
def list_items():
    """物品主檔列表（後台「物品」、玩家頁「倉庫 › 物品資料」）。

    多選篩選用 getlist（可重複帶同一個 key）；玩家 token 只看得到「玩家頁面顯示」的。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,                 type: string,  description: "名稱（中英文）或 class name 的一部分"}
      - {in: query, name: type,              type: array, items: {type: string}, description: "類型，可重複帶多個（見 /item/facets）；也可以帶「類型/子類型」只看某個子類型（例如 WeaponAttachment/IronSight），跟整個類型混著帶取聯集"}
      - {in: query, name: sub_type,          type: array, items: {type: string}, description: "子類型，可重複帶多個"}
      - {in: query, name: manufacturer_code, type: array, items: {type: string}, description: "製造商代碼，可重複帶多個"}
      - {in: query, name: size,              type: array, items: {type: integer}, description: "尺寸，可重複帶多個"}
      - {in: query, name: grade,             type: array, items: {type: integer}, description: "等級，可重複帶多個"}
      - {in: query, name: item_class,        type: array, items: {type: string}, description: "組件類別（Civilian／Industrial／Military／Stealth／Competition），可重複帶多個"}
      - {in: query, name: source,            type: string,  description: "vehicle＝只看飛船組件、personal＝只看其他物品"}
      - {in: query, name: acquire,           type: array, items: {type: string}, description: "buy（UEX 有地方買得到）／sell（有地方收），可重複帶多個（取聯集）"}
      - {in: query, name: buy_system,        type: array, items: {type: string}, description: "只看在這些星系買得到的，可重複帶多個（選項見 /item/buy-areas）；有帶購買地點條件時 uex_price 的購買價只算那裡的"}
      - {in: query, name: buy_planet,        type: array, items: {type: string}, description: "只看在這些行星買得到的，可重複帶多個"}
      - {in: query, name: buy_place,         type: array, items: {type: string}, description: "只看在這些地點買得到的，可重複帶多個"}
      - {in: query, name: buy_only,          type: integer, description: "1＝只看其他地方都沒賣的（要有帶購買地點條件）；有帶地點時 uex_price.cheaper＝其他地方更便宜的 {buy_min, buy_at}"}
      - {in: query, name: dismantlable,      type: integer, description: "1 = 只看可拆解的物品（有藍圖且藍圖有拆解回收），每筆附 dismantle_hits（全部拆解回收）"}
      - {in: query, name: dismantle,         type: array, items: {type: string}, description: "拆解後會回收這些材料的物品（取聯集；見 /blueprint/master/dismantle-materials），每筆附 dismantle_hits"}
      - {in: query, name: player_visible,    type: integer, description: "後台用：1 = 只看玩家頁面顯示的、0 = 只看不顯示的"}
      - {in: query, name: with_prices,       type: integer, description: "1 = 每筆附 uex_price（最低購買價／最高收購價與地點數）"}
      - {in: query, name: sort_by,           type: string,  description: "name（預設）／type／size／grade／volume_uscu／mass／manufacturer_name／buy_min（最低購買價，有帶購買地點時是那裡的；沒有價格的排最後）／dismantle_scu（拆解回收量，要搭配 dismantle 或 dismantlable）"}
      - {in: query, name: sort_dir,          type: string,  description: "asc（預設）／desc"}
      - {in: query, name: limit,             type: integer, default: 50, description: "最多 200"}
      - {in: query, name: offset,            type: integer, default: 0}
    responses:
      200:
        description: 成功
    """
    limit, offset = paging(MAX_LIMIT)
    hide = not viewer_sees_hidden()
    acquire = [a for a in request.args.getlist('acquire') if a in uex_item_price.ACQUIRE_FIELDS]
    ids = set(uex_item_price.item_ids_with(acquire)) if acquire else None
    # 購買地點（星系／行星／地點，要在同一個終端符合）
    bought = _bought_here(uex_item_price)
    if bought is not None:
        ids = set(bought) if ids is None else ids & set(bought)
    # 依拆解材料找物品：拆解回收記在藍圖上（blueprint_master.dismantle_returns → output_item_uuid）
    dismantle = [m.strip() for m in request.args.getlist('dismantle') if m.strip()][:50]
    hits = BlueprintMaster.dismantle_by_item(dismantle, visible_only=hide) if dismantle else {}
    if dismantle:
        ids = set(hits) if ids is None else ids & set(hits)
    # 只看可拆解：有藍圖、而且藍圖有拆解回收的物品
    dismantlable = request.args.get('dismantlable') == '1'
    if dismantlable and not dismantle:
        able = set(BlueprintMaster.dismantlable_items(visible_only=hide))
        ids = able if ids is None else ids & able
    sort_by = request.args.get('sort_by', 'name')
    sort_dir = -1 if request.args.get('sort_dir') == 'desc' else 1
    # 依拆解回收量排序（所選材料的 SCU 加總；只勾「只看可拆解」時是全部拆解回收的加總）：
    # 這不是 item_master 的欄位，先把符合條件的全部撈出來在這裡排，再切出這一頁
    by_dismantle = sort_by == 'dismantle_scu' and (dismantle or dismantlable)
    # 依最低價排序：有選購買地點時用那裡的價格（跟列表顯示的一樣）
    by_price = None
    if sort_by == 'buy_min':
        by_price = uex_item_price.buy_mins() if bought is None else {k: v['buy_min'] for k, v in bought.items()}
    meta: dict = {}
    rows, total = ItemMaster.list_all(
        query=(request.args.get('q') or '').strip(),
        types=request.args.getlist('type'),
        sub_types=request.args.getlist('sub_type'),
        manufacturer_codes=request.args.getlist('manufacturer_code'),
        sizes=request.args.getlist('size'),
        grades=request.args.getlist('grade'),
        item_classes=request.args.getlist('item_class'),
        source=request.args.get('source', ''),
        ids=ids,
        visible_only=hide, visibility=None if hide else visibility_arg(request.args),
        sort_by='name' if by_dismantle else sort_by,
        sort_dir=1 if by_dismantle else sort_dir,
        sort_values=by_price,
        limit=ItemMaster.DISMANTLE_SORT_MAX if by_dismantle else limit, offset=0 if by_dismantle else offset,
        # 沒有指定排序時，有關鍵字就依相符程度排（見 src/models/name_search.py）
        relevance=not request.args.get('sort_by'), meta=meta,
    )
    if by_dismantle:
        returns = hits if dismantle else BlueprintMaster.dismantlable_items([r['_id'] for r in rows], visible_only=hide)
        scu = {k: sum((h.get('quantity_scu') or 0) for h in v) for k, v in returns.items()}
        rows.sort(key=lambda r: scu.get(r['_id'], 0), reverse=sort_dir == -1)
        rows = rows[offset:offset + limit]
    for row in rows:
        row['volume_scu'] = uscu_to_scu(row.get('volume_uscu'))
        if dismantle:
            row['dismantle_hits'] = hits.get(row['_id'], [])
    if dismantlable and not dismantle:
        returns = BlueprintMaster.dismantlable_items([r['_id'] for r in rows], visible_only=hide)
        for row in rows:
            row['dismantle_hits'] = returns.get(row['_id'], [])
    if request.args.get('with_prices') == '1':
        # 購買價 UEX 價格表沒有的再看 Wiki 內嵌的（uex_price.buy_source 'wiki'；收購價只有價格表有）
        uex_item_price.attach_summaries(rows, fallback=True)
        buy_area.override_prices(rows, bought, {'sell_max': None, 'sell_count': 0})
    # has_alt：有其他來源的不同值或同名的其他來源物品（玩家頁「更多 › 其他來源資料」，src/source_merge.py）
    from src import source_merge
    source_merge.attach_alt_flags('item', rows)
    # match：loose＝照「字首」規則找不到，放寬成任意位置才找到的（前端會提示）
    return jsonify({'success': True, 'data': rows, 'total': total,
                    'limit': limit, 'offset': offset, 'match': meta.get('match', '')})


@app_item.route('/facets', methods=['GET'])
@public_api
@limiter.limit(HEAVY_LIMIT)
def item_facets():
    """物品篩選選單的選項一次拿齊：類型、子類型、製造商、尺寸、等級。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: source, type: string, description: "vehicle＝只算飛船組件、personal＝只算其他物品"}
    responses:
      200:
        description: 成功（data 含 types／sub_types／manufacturers（[{value, label}]）／sizes／grades）
    """
    return jsonify({'success': True, 'data': ItemMaster.facets(visible_only=not viewer_sees_hidden(),
                                                                source=request.args.get('source', ''))})


@app_item.route('/buy-areas', methods=['GET'])
@public_api
@limiter.limit(HEAVY_LIMIT)
def item_buy_areas():
    """買得到物品的「星系／行星／地點」（物品列表「購買地點」篩選的選項）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{system, planet, place}]"
    """
    return jsonify({'success': True, 'data': uex_item_price.buy_areas(visible_only=not viewer_sees_hidden())})


@app_item.route('/search', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)
def search_items():
    """物品名稱搜尋（供前端 autocomplete 使用）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,     type: string,  required: true, description: "名稱或 class name 的一部分"}
      - {in: query, name: limit, type: integer, default: 25, description: "最多 200"}
      - {in: query, name: source, type: string, description: "vehicle＝只找飛船組件、personal＝只找其他物品"}
    responses:
      200:
        description: 成功
      400:
        description: q 不得為空
    """
    query = (request.args.get('q') or '').strip()
    if not query:
        return jsonify({'success': False, 'message': 'q 不得為空'}), 400

    limit, _ = paging(MAX_LIMIT)
    rows = ItemMaster.search(query, limit=min(limit, 50), source=request.args.get('source', ''),
                             visible_only=not viewer_sees_hidden())
    for row in rows:
        row['volume_scu'] = uscu_to_scu(row.get('volume_uscu'))
    return jsonify({'success': True, 'data': rows})


@app_item.route('/match', methods=['POST'])
@jwt_required()
def match_items():
    """一次比對多個物品名稱（玩家頁倉庫「貼上清單」用）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [names]
          properties:
            names: {type: array, items: {type: string}, description: "物品名稱（中英文），最多 50 個"}
            source: {type: string, description: "vehicle＝只找飛船組件、personal＝只找其他物品"}
            types: {type: array, items: {type: string}, description: "只找這些物品類型（空＝不限）"}
    responses:
      200:
        description: 成功，data 每個名稱一筆 {query, item, candidates}
      400:
        description: names 格式錯誤或超過上限
    """
    body = request.get_json(silent=True) or {}
    names = body.get('names')
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return jsonify({'success': False, 'message': 'names 必須是字串陣列'}), 400
    if len(names) > ItemMaster.MATCH_MAX_LINES:
        return jsonify({'success': False, 'message': f'一次最多 {ItemMaster.MATCH_MAX_LINES} 行'}), 400
    source = body.get('source') if isinstance(body.get('source'), str) else ''
    raw_types = body.get('types') if isinstance(body.get('types'), list) else []
    types = [t for t in raw_types if isinstance(t, str)][:100]
    return jsonify({'success': True, 'data': ItemMaster.match_names([n[:200] for n in names], source=source, types=types,
                                                                         visible_only=not viewer_sees_hidden())})


@app_item.route('/types', methods=['GET'])
@public_api
def list_types():
    """有資料的物品類型（玩家只算玩家頁面顯示的物品）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: with_sub, type: integer, description: "1＝連子類型一起回：[{type, sub_types}]（篩選值可用「類型/子類型」）"}
    responses:
      200:
        description: 成功
    """
    hide = not viewer_sees_hidden()
    if request.args.get('with_sub') == '1':
        return jsonify({'success': True, 'data': ItemMaster.type_tree(visible_only=hide)})
    return jsonify({'success': True, 'data': ItemMaster.types(visible_only=hide)})


@app_item.route('/type-groups', methods=['GET'])
@limiter.limit('120 per minute')
def get_type_groups():
    """物品類型分組（類型多選篩選的分段；沒對到的類型歸「其他」）。公開，跟翻譯查詢一樣不用登入。
    ---
    tags: [Item]
    responses:
      200:
        description: 成功，data.groups [{label, types, prefixes}]、data.custom（false＝程式預設）
    """
    return jsonify({'success': True, 'data': ItemTypeGroups.get()})


@app_item.route('/type-groups', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_type_groups():
    """設定物品類型分組（後台「系統設定」）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            groups: {type: array, items: {type: object}, description: "[{label, types: [類型代碼], prefixes: [代碼前綴]}]，由上到下；空陣列＝恢復預設"}
    responses:
      200:
        description: 成功，data.groups、data.custom
      400:
        description: 格式錯誤
    """
    data = request.get_json(silent=True) or {}
    username = get_jwt_identity()
    try:
        result = ItemTypeGroups.set(data.get('groups'), updated_by=username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    Log.create(username, 'set_item_type_groups', '物品類型分組：' + (
        '、'.join(f"{g['label']}（{len(g['types']) + len(g['prefixes'])}）" for g in result['groups'])
        if result['custom'] else '恢復預設'), success=True)
    return jsonify({'success': True, 'data': result})


@app_item.route('/manufacturer-colors', methods=['GET'])
@limiter.limit('120 per minute')
def get_manufacturer_colors():
    """船廠代表色（列表、配裝等顯示廠商的地方用）。公開，跟物品類型分組一樣是顯示設定，不用登入。
    ---
    tags: [Item]
    responses:
      200:
        description: 成功，data.colors [{code, names, label, hex, role}]、data.custom（false＝程式預設）
    """
    return jsonify({'success': True, 'data': ManufacturerColors.get()})


@app_item.route('/manufacturer-colors', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_manufacturer_colors():
    """設定船廠代表色（後台「系統設定」）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            colors: {type: array, items: {type: object}, description: "[{code, names, label, hex, role}]；空陣列＝恢復預設"}
    responses:
      200:
        description: 成功
      400:
        description: 格式錯誤
    """
    data = request.get_json(silent=True) or {}
    username = get_jwt_identity()
    try:
        result = ManufacturerColors.set(data.get('colors'), updated_by=username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    Log.create(username, 'set_manufacturer_colors',
               f"船廠代表色：{len(result['colors'])} 家" if result['custom'] else '船廠代表色：恢復預設', success=True)
    return jsonify({'success': True, 'data': result})


@app_item.route('/<item_id>', methods=['GET'])
@public_api
def get_item(item_id):
    """單一物品完整資料（含 raw 原始 API 回應）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path,  name: item_id,  type: string,  required: true, description: "遊戲 uuid"}
      - {in: query, name: with_raw, type: integer, default: 0, description: "1 = 一併回傳 raw"}
      - {in: query, name: with_stats, type: integer, default: 0, description: "1 = 附 description（中文說明，沒有就英文）、description_en（英文原文）、description_zh_source（中文來源：wiki_cn＝簡體轉繁體）與 stats（遊戲內說明列出的數值 [{name, value}]）"}
    responses:
      200:
        description: 成功
      404:
        description: 找不到物品
    """
    item = ItemMaster.get(item_id, with_raw=request.args.get('with_raw') == '1')
    if not item:
        return jsonify({'success': False, 'message': '找不到物品'}), 404

    item['volume_scu'] = uscu_to_scu(item.get('volume_uscu'))
    if request.args.get('with_stats') == '1':
        item.update(describe_item(item_id) or {})
    return jsonify({'success': True, 'data': item})


@app_item.route('/<item_id>/uex-prices', methods=['GET'])
@public_api
def get_item_uex_prices(item_id):
    """物品在哪買得到／哪裡收（UEX，aUEC），附交易終端（地點路徑、星系、行星）與回報時間。

    UEX 沒有這個物品時退回 Wiki API 內嵌的購買價（source=wiki）。舊的 /<item_id>/prices
    （平的清單，Discord bot 也用同一套）保留不動。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: item_id, type: string, required: true}
    responses:
      200:
        description: "data: {buy: [{terminal, price, date_modified}]（由便宜到貴）, sell: [...]（由高到低）}, source"
    """
    data = uex_item_price.prices_for(item_id)
    return jsonify({'success': True, 'data': {'buy': data['buy'], 'sell': data['sell']},
                    'source': data['source']})


@app_item.route('/<item_id>/prices', methods=['GET'])
@public_api
def get_item_prices(item_id):
    """物品在哪買賣、價格多少。

    優先用 UEX 資料（需 UEX_API_TOKEN），沒有就退回 Wiki API 內嵌的價格。
    兩者都是社群眾包，與實際伺服器可能有落差。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: item_id, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到物品
    """
    item = ItemMaster.get(item_id)
    if not item:
        return jsonify({'success': False, 'message': '找不到物品'}), 404

    rows = ItemMaster.prices(item, limit=20)
    return jsonify({'success': True, 'data': rows,
                    'source': rows[0]['source'] if rows else None})


def _num_arg(name):
    """數字查詢參數（範圍篩選用）；沒帶或格式不對回 None（不篩）。"""
    try:
        value = float(request.args.get(name, ''))
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def _concept_rows(query: str, manufacturer_codes, usd_range) -> list:
    """RSI 商店的概念／製作中船（src/models/ccu.py 的 concept_ships），套名稱、廠商、美金範圍。
    名稱照 name_search 的規則（英文比字首、中文任意位置）；一艘都對不到才放寬成任意位置。"""
    from src.models import ccu
    lo, hi = usd_range
    base = []
    for r in ccu.concept_ships():
        if manufacturer_codes and r.get('manufacturer_code') not in manufacturer_codes:
            continue
        if (lo is not None or hi is not None) and (r.get('msrp') is None or (lo is not None and r['msrp'] < lo)
                                                   or (hi is not None and r['msrp'] > hi)):
            continue
        base.append(r)
    if not (query or '').strip():
        return base
    texts = lambda r: (r['name'], r.get('name_zh'), r.get('manufacturer_name'))   # noqa: E731
    hits = [r for r in base if name_search.text_matches(texts(r), query)]
    return hits or [r for r in base if name_search.text_matches(texts(r), query, loose=True)]


#: 取得方式（acquire，多選取聯集）：buy／rent 看 UEX 價格，wikelo／store 看 src/models/vehicle_features.py
VEHICLE_ACQUIRE = ('buy', 'rent', 'wikelo', 'store')
#: 其他資料（feature，多選取聯集）：src/models/vehicle_features.py
VEHICLE_DATA_FEATURES = ('loaner', 'cargo_grid', 'loadout')


def _owned_vehicle_ids():
    """帶玩家 token 時：自己艦隊登記過的載具 uuid；沒登入（或後台 token）回 None。"""
    from flask_jwt_extended import get_jwt, verify_jwt_in_request
    from src.models.fleet import Fleet
    from src.models.player import Player
    from src.permissions import PLAYER_CLAIM
    prefix = 'player:'   # 玩家 token 的 identity（app/player/view.py 的 PLAYER_IDENTITY_PREFIX）
    try:
        verify_jwt_in_request(optional=True)
        identity = get_jwt_identity() or ''
        if not identity or not get_jwt().get(PLAYER_CLAIM) or not identity.startswith(prefix):
            return None
    except Exception:
        return None
    player = Player.find_by_star_citizen_id(identity[len(prefix):])
    return Fleet.registered_uuids_for_player(player['_id']) if player else None


def _vehicle_id_limits(acquire, auec_range, rent_range=(None, None), features=(), owned=None, bought=None):
    """「取得方式」「其他資料」「我已擁有／未擁有」與「遊戲幣購買價／租船價範圍」先算出符合的 vehicle uuid
    （欄位之間取交集，同一欄位多選取聯集）；都沒有回 None。
    owned＝(True／False, 我的艦隊 uuid)：False 是「未擁有」，用「全部載具 − 我的艦隊」算。
    bought＝所選購買地點買得到的 {uuid: {buy_min}}（None＝沒選地點）；有選時購買價範圍比那裡的價格。"""
    from src.models import vehicle_features
    ids = None
    if acquire:
        ids = uex_vehicle_price.vehicle_ids_with([a for a in acquire if a in ('buy', 'rent')])
        ids |= vehicle_features.ids_with_any([a for a in acquire if a in ('wikelo', 'store')])
    if features:
        got = vehicle_features.ids_with_any(features)
        ids = got if ids is None else ids & got
    if owned is not None:
        want, mine = owned
        if want:
            ids = set(mine) if ids is None else ids & set(mine)
        else:
            from src.mongo import get_db
            rest = {v['_id'] for v in get_db()['vehicle_master'].find({}, {'_id': 1})} - set(mine)
            ids = rest if ids is None else ids & rest
    if bought is not None:
        low, high = auec_range
        got = {u for u, s in bought.items() if (low is None or s['buy_min'] >= low) and (high is None or s['buy_min'] <= high)}
        ids = got if ids is None else ids & got
        auec_range = (None, None)
    for field, (low, high) in (('buy_min', auec_range), ('rent_min', rent_range)):
        if low is None and high is None:
            continue
        in_range = uex_vehicle_price.vehicle_ids_in_buy_range(low, high, field=field)
        ids = in_range if ids is None else ids & in_range
    return ids


#: 要在 Python 裡排序的欄位（價格掛在 UEX 價格表、或是算出來的）：sort_by → 取值函式。
#: 載具只有三百多筆，整份撈出來排完再分頁；沒有值的一律排最後（不管升冪降冪）。
def _auec_per_usd(row):
    buy = (row.get('uex_price') or {}).get('buy_min')
    usd = row.get('msrp')
    return buy / usd if buy and usd else None


PRICE_SORTS = {
    'msrp': lambda r: r.get('msrp') or None,
    'auec': lambda r: (r.get('uex_price') or {}).get('buy_min'),
    'rent': lambda r: (r.get('uex_price') or {}).get('rent_min'),
    'auec_per_usd': _auec_per_usd,
}


@app_item.route('/vehicles', methods=['GET'])
@public_api
@limiter.limit('120 per minute')
def list_vehicles():
    """載具主檔列表（太空船＋地面載具＋懸浮載具，含 SCU 貨艙容量）。

    上游 Wiki API 的 vehicles 本來就同時包含太空船與地面載具，用 `type`
    分開（由 is_spaceship／is_gravlev 推出來，見 src/models/item.py 的
    VEHICLE_TYPES），每筆回傳也帶 `vehicle_type`。

    篩選/排序/分頁比照全站搜尋優化計畫（藍圖登記管理／操作紀錄那批）的
    做法：多選用 getlist（可重複帶同一個 key），排序欄位在 model 端有
    白名單擋著。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,                 type: string, description: "名稱關鍵字（空白分開都要符合；英文比字首、中文任意位置，見 src/models/name_search.py）"}
      - {in: query, name: career,             type: array, items: {type: string}, description: "可重複帶多個（見 /item/vehicles/careers）"}
      - {in: query, name: role,               type: array, items: {type: string}, description: "可重複帶多個（見 /item/vehicles/roles）"}
      - {in: query, name: manufacturer_code,  type: array, items: {type: string}, description: "可重複帶多個（見 /item/vehicles/manufacturers）"}
      - {in: query, name: size_class,         type: array, items: {type: integer}, description: "可重複帶多個（見 /item/vehicles/size-classes）"}
      - {in: query, name: type,               type: array, items: {type: string}, description: "ship（太空船）／ground（地面載具）／gravlev（懸浮載具），可重複帶多個"}
      - {in: query, name: player_visible,     type: integer, description: "後台用：1 = 只看玩家頁面顯示的、0 = 只看不顯示的（玩家 token 一律只看得到顯示的）"}
      - {in: query, name: sort_by,            type: string, description: "name（預設）／crew_max／cargo_capacity_scu／mass_hull／msrp／size_class"}
      - {in: query, name: sort_dir,           type: string, description: "asc（預設）／desc"}
      - {in: query, name: acquire,            type: array, items: {type: string}, description: "取得方式：buy（遊戲幣可買，UEX）／rent（可租，UEX）／wikelo（維克洛可換）／store（官網商店販售中），可重複帶多個（取聯集）"}
      - {in: query, name: buy_system,         type: array, items: {type: string}, description: "只看在這些星系買得到的（遊戲幣），可重複帶多個（選項見 /item/vehicles/facets 的 buy_areas）；有帶購買地點條件時購買價只算那裡的"}
      - {in: query, name: buy_planet,         type: array, items: {type: string}, description: "只看在這些行星買得到的，可重複帶多個"}
      - {in: query, name: buy_place,          type: array, items: {type: string}, description: "只看在這些地點買得到的，可重複帶多個"}
      - {in: query, name: buy_only,          type: integer, description: "1＝只看其他地方都沒賣的（要有帶購買地點條件）；有帶地點時 uex_price.cheaper＝其他地方更便宜的 {buy_min, buy_at}"}
      - {in: query, name: feature,            type: array, items: {type: string}, description: "其他資料：loaner（有借用船）／cargo_grid（有貨物網格）／loadout（有配裝資料），可重複帶多個（取聯集）"}
      - {in: query, name: owned,              type: integer, description: "帶玩家 token 時：1＝只看我的艦隊有的、0＝只看沒有的（沒登入忽略）"}
      - {in: query, name: with_prices,        type: integer, description: "1 = 每筆附 uex_price（遊戲內最低購買價／租船價與地點數，見 src/models/uex_vehicle_price.py）"}
      - {in: query, name: usd_min,  type: number, description: "官網售價（美金）下限"}
      - {in: query, name: usd_max,  type: number, description: "官網售價（美金）上限"}
      - {in: query, name: auec_min, type: number, description: "遊戲內最低購買價（aUEC）下限；沒有遊戲內售價的不列"}
      - {in: query, name: auec_max, type: number, description: "遊戲內最低購買價（aUEC）上限"}
      - {in: query, name: rent_min, type: number, description: "遊戲內最低租船價（aUEC）下限；不能租的不列"}
      - {in: query, name: rent_max, type: number, description: "遊戲內最低租船價（aUEC）上限"}
      - {in: query, name: scu_min,  type: number, description: "貨艙（SCU）下限"}
      - {in: query, name: scu_max,  type: number, description: "貨艙（SCU）上限"}
      - {in: query, name: concept,  type: string, description: "only＝只列 RSI 商店的概念／製作中船（只套名稱、廠商、美金範圍）"}
      - {in: query, name: limit,              type: integer, default: 50}
      - {in: query, name: offset,             type: integer, default: 0}
    responses:
      200:
        description: 成功
    """
    limit, offset = paging(MAX_LIMIT)
    query = (request.args.get('q') or '').strip()
    careers = request.args.getlist('career')
    roles = request.args.getlist('role')
    manufacturer_codes = request.args.getlist('manufacturer_code')
    size_classes = request.args.getlist('size_class')
    types = request.args.getlist('type')
    acquire = [a for a in request.args.getlist('acquire') if a in VEHICLE_ACQUIRE]
    features = [f for f in request.args.getlist('feature') if f in VEHICLE_DATA_FEATURES]
    owned = None
    if request.args.get('owned') in ('0', '1'):
        mine = _owned_vehicle_ids()
        if mine is not None:
            owned = (request.args.get('owned') == '1', mine)
    sort_by = request.args.get('sort_by', 'name')
    sort_dir = -1 if request.args.get('sort_dir') == 'desc' else 1
    # 價格（usd＝官網 msrp、auec＝遊戲內最低購買價）與貨艙（SCU）範圍
    usd_range = (_num_arg('usd_min'), _num_arg('usd_max'))
    auec_range = (_num_arg('auec_min'), _num_arg('auec_max'))
    rent_range = (_num_arg('rent_min'), _num_arg('rent_max'))
    scu_range = (_num_arg('scu_min'), _num_arg('scu_max'))
    ranges = {'msrp': usd_range, 'cargo_capacity_scu': scu_range}

    hide = not viewer_sees_hidden()
    visibility = None if hide else visibility_arg(request.args)
    # concept=only：只列概念／製作中的船（遊戲內數值的條件對它們沒意義，不套）
    if request.args.get('concept') == 'only':
        concepts = _concept_rows(query, manufacturer_codes, usd_range)
        return jsonify({'success': True, 'data': concepts[offset:offset + limit], 'total': len(concepts),
                        'limit': limit, 'offset': offset, 'match': ''})

    # 購買地點（星系／行星／地點，要在同一個終端符合）；購買價改成那裡的最低價
    bought = _bought_here(uex_vehicle_price)

    def attach_prices(items):
        uex_vehicle_price.attach_summaries(items)
        buy_area.override_prices(items, bought, {'rent_min': None, 'rent_count': 0})

    # 名稱搜尋規則見 src/models/name_search.py（多個關鍵字、英文比字首、中文任意位置；沒指定排序時依相符程度排）
    meta: dict = {}
    # 概念船（RSI 商店有、遊戲裡還沒有）：只在條件它們也可能符合時（沒有遊戲內數值的條件）才列
    with_concepts = not (careers or roles or size_classes or acquire or features or owned or visibility is not None or bought is not None
                         or any(v is not None for v in (*auec_range, *rent_range, *scu_range))
                         or (types and 'ship' not in types))
    concepts = _concept_rows(query, manufacturer_codes, usd_range) if with_concepts else []
    merged = False
    if sort_by in PRICE_SORTS:
        all_rows, total = VehicleMaster.list_all(
            limit=0, offset=0, careers=careers, roles=roles,
            manufacturer_codes=manufacturer_codes, size_classes=size_classes,
            query=query, sort_by='name', sort_dir=1, types=types,
            visible_only=hide, visibility=visibility, ranges=ranges,
            ids=_vehicle_id_limits(acquire, auec_range, rent_range, features, owned, bought), meta=meta)
        attach_prices(all_rows)
        key = PRICE_SORTS[sort_by]
        # 依美金價排序：有美金價的概念船一起排進去（其他排序概念船沒有值，接在最後）
        if sort_by == 'msrp' and concepts:
            all_rows = all_rows + concepts
            total = (total or 0) + len(concepts)
            merged = True
        with_value = [r for r in all_rows if key(r) is not None]
        without = [r for r in all_rows if key(r) is None]
        with_value.sort(key=key, reverse=sort_dir == -1)
        rows = (with_value + without)[offset:offset + limit]
    else:
        rows, total = VehicleMaster.list_all(
            limit=limit, offset=offset, careers=careers, roles=roles,
            manufacturer_codes=manufacturer_codes, size_classes=size_classes,
            query=query, sort_by=sort_by, sort_dir=sort_dir, types=types,
            visible_only=hide, visibility=visibility, ranges=ranges,
            ids=_vehicle_id_limits(acquire, auec_range, rent_range, features, owned, bought),
            relevance=not request.args.get('sort_by'), meta=meta)

    for row in rows:
        row['vehicle_inventory_scu'] = uscu_to_scu(row.get('vehicle_inventory_uscu'))
    if request.args.get('with_prices') == '1' and not any('uex_price' in r for r in rows):
        attach_prices(rows)
    from src import source_merge
    source_merge.attach_alt_flags('vehicle', rows)   # has_alt（玩家頁「更多 › 其他來源資料」）
    # 其他排序：概念船接在列表最後
    if concepts and not merged:
        if total is None:
            if len(rows) < limit:
                rows = rows + concepts[:limit - len(rows)]
        elif concepts:
            start = max(0, offset - total)
            if offset + limit > total:
                rows = rows + concepts[start:offset + limit - total]
            total += len(concepts)
    return jsonify({'success': True, 'data': rows, 'total': total,
                    'limit': limit, 'offset': offset, 'match': meta.get('match', '')})


@app_item.route('/sources/<kind>/<path:doc_id>', methods=['GET'])
@public_api
def item_other_sources(kind, doc_id):
    """玩家頁「其他來源資料」：多來源合併時沒採用的值（畫面照來源優先順序，預設 Wiki 優先），
    物品另外列出同名、被藏起來的其他來源物品（砲塔版、測試版…）。
    ---
    tags: [Item]
    parameters:
      - {in: path, name: kind, type: string, enum: [item, vehicle], required: true}
      - {in: path, name: doc_id, type: string, required: true}
    responses:
      200:
        description: "{fields: [{field, label, used, differs, values: [{source, label, value}]}], same_name: [...]}"
      404:
        description: 找不到
    """
    from src import source_merge
    data = source_merge.sources_of(kind, doc_id)
    if data is None:
        return jsonify({'success': False, 'message': '找不到這筆資料'}), 404
    return jsonify({'success': True, 'data': data})


@app_item.route('/vehicles/<vehicle_id>/stats', methods=['GET'])
@public_api
@limiter.limit('120 per minute')
def get_vehicle_stats(vehicle_id):
    """載具的解包船體數值（同步項目「配裝」的 scunpacked-data）：尺寸、質量、船體／裝甲 HP、各部位 HP、
    偏轉門檻、裝甲減傷、穿透倍率、護盾、飛行、燃料、預設火力、常用配件尺寸。沒有解包資料時 data 是 null。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {loadout_id, dimensions, mass, cargo, crew, hull: {hp, armor_hp, parts, deflection, armor_damage, pen_multiplier}, shield_face, shield_slots, cross_section, flight, fuel, baseline, component_sizes: [{key, label, sizes: [{size, count}]}]} 或 null"
    """
    from src.models import loadout
    res = make_response(jsonify({'success': True, 'data': loadout.ship_stats(vehicle_id)}))
    res.headers['Cache-Control'] = 'public, max-age=300'
    return res


@app_item.route('/ship-images/<rsi_id>/<size>', methods=['GET'])
@public_api
def get_ship_image(rsi_id, size):
    """艦船圖片（排程「艦船圖片」從 RSI Ship Matrix 下載到本機，見 src/ship_images.py）。
    rsi_id：Ship Matrix 的 id（載具列表的 image.thumb／medium 已經組好網址；好幾艘變體共用同一張）。
    size：thumb（列表縮圖、卡片，約 350×210）／medium（詳細資料用的大圖）。網址帶 ?v=<checksum> 時快取一年。
    ---
    tags: [Item]
    parameters:
      - {in: path, name: rsi_id, type: string}
      - {in: path, name: size, type: string, enum: [thumb, medium]}
    responses:
      200:
        description: JPEG 圖片
      404:
        description: 沒有這張圖
    """
    from flask import send_file
    from src import ship_images
    path = ship_images.file_path(rsi_id, size)
    if path is None or not path.is_file():
        return jsonify({'success': False, 'message': '沒有這張圖'}), 404
    res = send_file(path, mimetype='image/jpeg', conditional=True, max_age=0)
    res.headers['Cache-Control'] = 'public, max-age=31536000, immutable' if request.args.get('v') else 'public, max-age=86400'
    return res


@app_item.route('/vehicles/<vehicle_id>/prices', methods=['GET'])
@public_api
def get_vehicle_prices(vehicle_id):
    """載具的遊戲內購買價／租船價（UEX，aUEC），各自依價格由低到高，附交易終端與回報時間。

    官網現金價（美金）是載具本身的 msrp 欄位，不在這裡。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {purchase: [{terminal, price, date_modified}], rental: [...]}"
    """
    return jsonify({'success': True, 'data': uex_vehicle_price.prices_for(vehicle_id)})


@app_item.route('/uex-vehicle-prices', methods=['GET'])
@admin_api(*READ_ROLES)
def list_uex_vehicle_prices():
    """後台「艦船 › 購買價格／租船價格」：UEX 載具價格表原始內容（分頁），附對應到的載具主檔。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: kind, type: string, required: true, description: "purchase（購買）／rental（租船）"}
      - {in: query, name: q, type: string, description: "載具或終端名稱"}
      - {in: query, name: star_system, type: string}
      - {in: query, name: limit, type: integer, default: 50}
      - {in: query, name: offset, type: integer, default: 0}
    responses:
      200:
        description: "data: [{id, uex_vehicle, vehicle, terminal, price, date_modified}]、total、star_systems"
      400:
        description: kind 不對
    """
    from src.models.uex_commodity_price import UexCommodityPrice
    args = request.args
    try:
        rows, total = uex_vehicle_price.admin_list(
            args.get('kind') or '', q=args.get('q') or '', star_system=args.get('star_system') or '',
            limit=int(args.get('limit') or 50), offset=int(args.get('offset') or 0),
            sort_by=args.get('sort_by') or '', sort_dir=args.get('sort_dir') or 'asc')
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    return jsonify({'success': True, 'data': rows, 'total': total,
                    'star_systems': UexCommodityPrice.star_systems()})


@app_item.route('/vehicles/<vehicle_id>/note', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_vehicle_note(vehicle_id):
    """後台手寫的艦船說明（玩家頁的艦隊、持有船艦、船艦資料都會顯示）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: vehicle_id, type: string, required: true}
      - in: body
        name: body
        schema:
          type: object
          properties:
            note: {type: string, description: "空字串 = 清掉；最多 1000 字"}
    responses:
      200:
        description: 成功
      400:
        description: 格式錯誤或太長
      404:
        description: 找不到艦船
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or 'note' not in body:
        return jsonify({'success': False, 'message': '缺少 note'}), 400
    username = get_jwt_identity()
    try:
        doc = VehicleMaster.set_note(vehicle_id, body['note'], username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    if doc is None:
        return jsonify({'success': False, 'message': '找不到艦船'}), 404
    Log.create(username, 'set_vehicle_note',
               f'艦船 {vehicle_id} 說明{"更新" if doc.get("note") else "清除"}', success=True)
    return jsonify({'success': True, 'data': doc})


@app_item.route('/vehicles/<vehicle_id>/display-name', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_vehicle_display_name(vehicle_id):
    """後台手填的艦船統一名稱（「船廠 船名 其他」），全站顯示艦船中文名稱時優先用它。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: vehicle_id, type: string, required: true}
      - in: body
        name: body
        schema:
          type: object
          properties:
            display_name: {type: string, description: "空字串 = 清掉、改回翻譯包；最多 60 字"}
    responses:
      200:
        description: 成功
      400:
        description: 格式錯誤或太長
      404:
        description: 找不到艦船
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or 'display_name' not in body:
        return jsonify({'success': False, 'message': '缺少 display_name'}), 400
    username = get_jwt_identity()
    try:
        doc = VehicleMaster.set_display_name(vehicle_id, body['display_name'], username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    if doc is None:
        return jsonify({'success': False, 'message': '找不到艦船'}), 404
    Log.create(username, 'set_vehicle_display_name',
               f'艦船 {vehicle_id} 統一名稱{"設為 " + doc["display_name"] if doc.get("display_name") else "清除"}',
               success=True)
    return jsonify({'success': True, 'data': doc})


@app_item.route('/fleet/summary', methods=['GET'])
@admin_api(*READ_ROLES)
def player_fleet_summary():
    """後台玩家詳細：某位玩家的艦隊合計（款數、艘數、官網價合計、沒有官網價的款數），用玩家 _id 精確比對。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: player_id, type: string, required: true}
    responses:
      200:
        description: "{models, ships, usd, usd_missing}"
      400:
        description: 缺少或格式不對的 player_id
    """
    from src.models.fleet import Fleet
    data = Fleet.summary_for_player((request.args.get('player_id') or '').strip())
    if data is None:
        return jsonify({'success': False, 'message': 'player_id 格式不對'}), 400
    return jsonify({'success': True, 'data': data})


@app_item.route('/fleet', methods=['GET'])
@admin_api(*READ_ROLES)
def list_player_fleet():
    """後台「艦船 › 玩家擁有艦船」：玩家登記的船／載具（每筆登記一列，唯讀）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,      type: string,  description: "船名（中英文）"}
      - {in: query, name: player, type: string,  description: "遊戲ID／暱稱／玩家名稱"}
      - {in: query, name: sort,   type: string,  description: "name（預設）／player／quantity／updated"}
      - {in: query, name: limit,  type: integer, default: 50, description: "最多 200"}
      - {in: query, name: offset, type: integer, default: 0}
    responses:
      200:
        description: 成功
    """
    from src.models.fleet import Fleet
    limit, offset = paging(MAX_LIMIT)
    query = (request.args.get('q') or '').strip()
    vehicle_uuids = None
    if query and re.search(r'[\u3400-\u9fff]', query):
        # 中文船名不在登記資料裡，先用主檔的中文對照查成 uuid
        vehicle_uuids = VehicleMaster.ids_matching_zh(query)
    rows, total = Fleet.admin_list(
        query=query, player=(request.args.get('player') or '').strip(),
        vehicle_uuids=vehicle_uuids, sort=(request.args.get('sort_by') or request.args.get('sort') or 'name').strip(),
        sort_dir=(request.args.get('sort_dir') or '').strip(), limit=limit, offset=offset)
    return jsonify({'success': True, 'data': rows, 'total': total, 'limit': limit, 'offset': offset})


@app_item.route('/vehicles/careers', methods=['GET'])
@public_api
def list_vehicle_careers():
    """所有載具 career 值（後台篩選下拉用）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': VehicleMaster.careers()})


@app_item.route('/vehicles/roles', methods=['GET'])
@public_api
def list_vehicle_roles():
    """所有載具 role 值（後台篩選下拉用）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': VehicleMaster.roles()})


@app_item.route('/vehicles/manufacturers', methods=['GET'])
@public_api
def list_vehicle_manufacturers():
    """所有載具製造商（代碼＋全名，後台篩選下拉用）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': VehicleMaster.manufacturers()})


@app_item.route('/vehicles/size-classes', methods=['GET'])
@public_api
def list_vehicle_size_classes():
    """所有載具尺寸等級（後台篩選下拉用）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': VehicleMaster.size_classes()})


@app_item.route('/vehicles/brief', methods=['GET'])
@public_api
@limiter.limit('60 per minute')
def vehicles_brief():
    """全部載具的精簡資料（一次全拿，不分頁）：小工具（航線規劃、合約分配、貨艙網格、配裝模擬）的選船篩選用，
    條件跟「資料庫 › 艦船」一樣（類型、尺寸、廠商、角色、價格、貨物量）。各工具的船用 uuid／class_name／名稱對到這裡。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, class_name, name, name_zh, vehicle_type, size_class, manufacturer_code, manufacturer_name, role, role_zh, cargo_capacity_scu, msrp, buy_min, rent_min}]"
    """
    visible_only = not viewer_sees_hidden()
    data = _VEHICLES_BRIEF_CACHE.get(visible_only, _vehicles_brief_version(), lambda: _build_vehicles_brief(visible_only))
    return jsonify({'success': True, 'data': data})


# /vehicles/brief 的結果：只在載具、UEX 價格、翻譯同步或手填船名改了才重算（W4）；
# 後台改「玩家頁面顯示」不經過同步，最慢 60 秒反映（VersionedTtlCache）
_VEHICLES_BRIEF_CACHE = VersionedTtlCache(ttl=60)


def _vehicles_brief_version():
    """沒同步過（測試、剛裝好）回空字串＝不快取。"""
    from src.sc_zh import _display_version
    runs = run_ids('vehicles', 'uex')
    return (runs, *_display_version()) if runs.strip('|') else ''


def _build_vehicles_brief(visible_only: bool) -> list:
    rows, _ = VehicleMaster.list_all(limit=0, offset=0, visible_only=visible_only)
    uex_vehicle_price.attach_summaries(rows)
    keys = ('class_name', 'name', 'name_zh', 'vehicle_type', 'size_class', 'manufacturer_code', 'manufacturer_name',
            'role', 'role_zh', 'cargo_capacity_scu', 'msrp')
    return [{'id': r['_id'], **{k: r.get(k) for k in keys},
             'buy_min': (r.get('uex_price') or {}).get('buy_min'),
             'rent_min': (r.get('uex_price') or {}).get('rent_min')} for r in rows]


@app_item.route('/vehicles/facets', methods=['GET'])
@public_api
def vehicle_facets():
    """載具篩選選單的選項一次拿齊：類型、尺寸、廠商、角色、career。

    跟上面四支 distinct 清單是同樣的資料，只是合成一次回應 —— 玩家頁
    「艦隊」「查詢 › 持有船艦」一進去就要全部用到，省四次往返；多出來的
    「類型」（太空船／地面載具／懸浮載具）只有這支有。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功（data 含 types／size_classes／manufacturers／roles／careers／buy_areas（購買地點 [{system, planet, place}]）；玩家不列只出現在不顯示艦船上的選項）
    """
    visible_only = not viewer_sees_hidden()
    return jsonify({'success': True, 'data': {
        **VehicleMaster.facets(visible_only=visible_only), 'buy_areas': uex_vehicle_price.buy_areas(visible_only)}})


#: 船價（列表、明細）的瀏覽器快取秒數：資料最快 6 小時同步一次
SHIP_PRICE_MAX_AGE = 300


@app_item.route('/game-version', methods=['GET'])
@public_api
def get_game_version():
    """遊戲版本：本站資料的版本，以及遊戲目前的 LIVE／PTU 版本號（src/game_version.py）。
    ---
    tags: [Item]
    responses:
      200:
        description: "{data: '4.10.3', data_full, live: '5.0.0', live_since, ptu: null, ptu_since, fetched_at, data_outdated}"
    """
    from src import game_version
    return jsonify({'success': True, 'data': game_version.status()})


@app_item.route('/ship-prices', methods=['GET'])
@public_api
def ship_prices():
    """船的商店價（美金）與上架狀況：RSI 官方商店＋Open Hangar 歷史合併，每艘一列。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    from src.models import ccu
    from src import openhangar
    # 資料只在同步後才變：用三個同步項目的 run_id 當 ETag，瀏覽器帶 If-None-Match 一樣就回 304（待辦 A2）
    version = ccu.price_list_version()
    # hashlib 而不是 hash()：hash() 每個行程不同，多個 worker 給的 ETag 會不一樣
    etag = f'"sp-{hashlib.md5(version.encode()).hexdigest()[:16]}"' if version.strip('|') else ''
    if etag and request.headers.get('If-None-Match') == etag:
        resp = make_response('', 304)
    else:
        resp = jsonify({'success': True, 'data': ccu.ship_price_list(), 'attribution': openhangar.ATTRIBUTION})
    if etag:
        resp.headers['ETag'] = etag
    resp.headers['Cache-Control'] = f'public, max-age={SHIP_PRICE_MAX_AGE}'
    return resp


@app_item.route('/ship-prices/detail', methods=['GET'])
@public_api
def ship_price_detail():
    """一艘船的每段上架期間（key＝/item/ship-prices 回的 key）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: key, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到
    """
    from src.models import ccu
    row = ccu.ship_price_detail(request.args.get('key', ''))
    if not row:
        return jsonify({'success': False, 'message': '找不到這艘船'}), 404
    resp = jsonify({'success': True, 'data': row})
    resp.headers['Cache-Control'] = f'public, max-age={SHIP_PRICE_MAX_AGE}'   # 待辦 A4
    return resp


#: /item/translations 一次最多查幾段文字、每段最長幾個字
MAX_TRANSLATION_TEXTS = 300
MAX_TRANSLATION_TEXT_LEN = 200


@app_item.route('/translations', methods=['GET'])
@limiter.limit('120 per minute')
def lookup_translations():
    """遊戲文字翻譯查詢（給前端用；翻譯存在 sc_translations，見 src/models/translation.py）。

    公開、不需要 token：內容是公開的遊戲在地化文字與社群翻譯包，後台與玩家站
    （還沒登入的頁面也一樣）都會用到。
    ---
    tags: [Item]
    parameters:
      - {in: query, name: domain, type: string, required: true,
         description: "location／item／vehicle／vehicle_role／mining_resource／mining_deposit／blueprint_type／manufacturer…（見 src/sc_zh.py 的 LOOKUPS）"}
      - {in: query, name: text, type: array, items: {type: string},
         description: "要翻譯的英文（可重複帶多個）；domain=blueprint_type／location／manufacturer 時可省略，回傳整份清單（manufacturer：{代碼: 翻譯}）"}
      - {in: query, name: lang, type: string, default: zh-TW}
    responses:
      200:
        description: "成功，data 是 {英文: 翻譯}，查不到的不會出現"
      400:
        description: domain 不認得、沒帶 text、或 text 太多
    """
    domain = (request.args.get('domain') or '').strip()
    lang = (request.args.get('lang') or DEFAULT_LANG).strip()
    lookup = LOOKUPS.get(domain)
    if lookup is None:
        return jsonify({'success': False, 'message': f'不支援的 domain：{domain}'}), 400

    texts = [t.strip() for t in request.args.getlist('text') if t and t.strip()]
    if not texts:
        # 兩個封閉的小清單可以不帶 text 整份拿：藍圖類型、遊戲已知地點名稱
        #（地點回傳 {英文: 翻譯或 null}，沒有翻譯的也列出來，給地點下拉選單用）
        if domain == 'blueprint_type':
            return jsonify({'success': True, 'data': blueprint_type_names(lang)})
        if domain == 'location':
            return jsonify({'success': True, 'data': known_location_names(lang)})
        if domain == 'manufacturer':
            return jsonify({'success': True, 'data': manufacturer_names(lang)})
        return jsonify({'success': False, 'message': '請帶 text 參數'}), 400
    if len(texts) > MAX_TRANSLATION_TEXTS:
        return jsonify({'success': False,
                        'message': f'一次最多 {MAX_TRANSLATION_TEXTS} 段文字'}), 400

    data = {}
    for text in dict.fromkeys(t[:MAX_TRANSLATION_TEXT_LEN] for t in texts):
        value = lookup(text, lang=lang)
        if value:
            data[text] = value
    return jsonify({'success': True, 'data': data})


@app_item.route('/commodities', methods=['GET'])
@public_api
def list_commodities():
    """商品主檔列表（含可用箱體規格）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,      type: string,  description: "名稱前綴搜尋"}
      - {in: query, name: limit,  type: integer, default: 100}
      - {in: query, name: offset, type: integer, default: 0}
    responses:
      200:
        description: 成功
    """
    limit, offset = paging(MAX_LIMIT)
    query = (request.args.get('q') or '').strip()

    if query:
        # 同上：搜尋模式沒有總數，回 None 而不是騙人的 len(rows)
        rows = CommodityMaster.search(query, limit=limit)
        total = None
    else:
        rows, total = CommodityMaster.list_all(limit=limit, offset=offset)

    return jsonify({'success': True, 'data': rows, 'total': total,
                    'limit': limit, 'offset': offset})


@app_item.route('/sync-status', methods=['GET'])
@admin_api(*READ_ROLES)
def sync_status():
    """遊戲資料同步狀態（前端顯示「資料更新到哪個版本」用）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    from tasks.scdata_sync import is_sync_running

    run = SyncRun.latest()
    if run:
        run.pop('stats', None)

    return jsonify({'success': True, 'data': {
        'latest_run': run,
        # 真正決定「現在是否有一輪在跑」的是 Redis 鎖，不是 latest_run——
        # worker 沒開的話任務只是卡在佇列裡，鎖根本沒被拿到，latest_run
        # 也不會變，畫面上得靠這個欄位才看得出「其實沒有在跑」。
        'is_running': is_sync_running(),
        'game_versions': ItemMaster.game_versions(),
        'counts': {
            'items': ItemMaster.count_current(),
            'vehicles': VehicleMaster.count_current(),
            'commodities': CommodityMaster.count_current(),
            'missions': Mission.count_current(),
            'factions': Faction.count_current(),
        },
    }})


@app_item.route('/sync-runs', methods=['GET'])
@admin_api(*READ_ROLES)
def sync_runs():
    """最近幾輪同步的執行紀錄（給「同步排程」頁面顯示歷史用）。

    刻意不含 stats 逐資源明細（跟 /sync-status 的 latest_run 一樣），
    列表只需要看得出「這輪跑了多久、成功了沒、涵蓋哪些資源」。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: query
        name: limit
        type: integer
        default: 20
      - in: query
        name: offset
        type: integer
        default: 0
      - in: query
        name: ok
        type: string
        description: 1＝只看成功、0＝只看失敗；不給＝全部
      - in: query
        name: job
        type: string
        description: 同步項目 key，逗號分隔（含任一個即列出）
    responses:
      200:
        description: 成功（data 為紀錄陣列；total 為符合條件的總筆數）
    """
    limit = request.args.get('limit', 20, type=int)
    limit = max(1, min(limit, 100))
    offset = max(0, request.args.get('offset', 0, type=int))
    ok_arg = (request.args.get('ok') or '').strip()
    ok = True if ok_arg == '1' else False if ok_arg == '0' else None
    jobs = [j.strip() for j in (request.args.get('job') or '').split(',') if j.strip()][:50]
    return jsonify({
        'success': True,
        'data': SyncRun.recent(limit=limit, offset=offset, ok=ok, jobs=jobs),
        'total': SyncRun.count(ok=ok, jobs=jobs),
    })


@app_item.route('/sync-runs/<run_id>', methods=['GET'])
@admin_api(*READ_ROLES)
def sync_run_detail(run_id):
    """單輪同步的完整紀錄（同步排程頁「詳細」展開用）。

    跟列表不同，這裡帶 stats 逐資源明細（資源、讀到、寫入、跳過、下架）與完整 errors。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: path
        name: run_id
        type: string
        required: true
    responses:
      200:
        description: 成功（data 為單筆紀錄，含 stats、errors、skipped_jobs、busy_jobs）
      404:
        description: 找不到這輪紀錄
    """
    run = SyncRun.get(run_id)
    if run is None:
        return jsonify({'success': False, 'message': '找不到這筆同步紀錄'}), 404
    return jsonify({'success': True, 'data': run})


#: _job_counts() 的快取：筆數只在同步後才變（排程頁同步中每 3 秒輪詢，原本每次 9 個 count_documents）
_COUNT_JOBS = ('translations', 'items', 'vehicles', 'commodities', 'blueprints', 'factions', 'missions',
               'mining', 'locations', 'uex')


def _job_counts() -> dict:
    """各同步項目目前在資料庫裡的筆數（排程頁顯示用），依這幾個項目最後的 run_id 快取。"""
    return _job_counts_cache.get(run_ids(*_COUNT_JOBS))


def _count_jobs_now() -> dict:
    from src.models import translation as T
    from src.models.item import BlueprintMaster
    from src.models.mining import MiningDeposit
    from src.models.starmap import Starmap
    from src.mongo import get_db

    return {
        'translations': T.count(T.SOURCE_GAME),
        'items': ItemMaster.count_current(),
        'vehicles': VehicleMaster.count_current(),
        'commodities': CommodityMaster.count_current(),
        'blueprints': BlueprintMaster.count_current(),
        'factions': Faction.count_current(),
        'missions': Mission.count_current(),
        'mining': MiningDeposit.count_current(),
        'locations': Starmap.count_current(),
        'uex': get_db()['uex_items'].estimated_document_count(),
    }


from src.sync_version import LatestCache as _LatestCache  # noqa: E402
_job_counts_cache = _LatestCache(_count_jobs_now)


def _serialize_job(job: dict, running: set, counts: dict) -> dict:
    is_running = job['key'] in running
    return {
        'key': job['key'],
        'label': job['label'],
        'cron': job.get('cron'),
        'enabled': job.get('enabled', True),
        'next_run': SyncJobs.next_run(job),
        # 「正在跑」以該項的 Redis 鎖為準：worker 被砍掉時 DB 的 running 標記不會自己清掉
        'running': is_running,
        'running_since': job.get('running_since') if is_running else None,
        'progress': (job.get('progress') or {}) if is_running else {},
        'progress_at': job.get('progress_at') if is_running else None,
        'queued': not is_running and SyncJobs.is_queued(job),
        'queued_at': job.get('queued_at'),
        'queued_by': job.get('queued_by'),
        'count': counts.get(job['key']),
        'last_started_at': job.get('last_started_at'),
        'last_finished_at': job.get('last_finished_at'),
        'last_duration_s': job.get('last_duration_s'),
        'last_ok': job.get('last_ok'),
        'last_error': job.get('last_error'),
        'last_stats': job.get('last_stats') or {},
        'last_requests': job.get('last_requests') or {},
        'consecutive_failures': job.get('consecutive_failures') or 0,
        'last_cancelled': bool(job.get('last_cancelled')),
        'cancel_requested': is_running and bool(job.get('cancel_requested')),
        'updated_at': job.get('updated_at'),
        'updated_by': job.get('updated_by'),
    }


@app_item.route('/source-priority', methods=['GET'])
@admin_api(*READ_ROLES)
def get_source_priority():
    """多來源合併的來源優先順序（各欄位群組），見 src/source_merge.py。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "[{key, label, fields, order: [{key, label}], default}]"
    """
    from src.source_merge import SourcePriority
    return jsonify({'success': True, 'data': SourcePriority.describe()})


@app_item.route('/source-priority/<group>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_source_priority(group):
    """改某個欄位群組的來源順序，存完立刻重新合併那份資料。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: group, type: string, required: true}
      - in: body
        name: body
        schema:
          type: object
          properties:
            order: {type: array, items: {type: string}, description: "來源 key，要剛好包含該群組的全部來源"}
    responses:
      200:
        description: "{order, merged}"
      400:
        description: 群組或順序不對
    """
    from src import source_merge
    body = request.get_json(silent=True) or {}
    username = get_jwt_identity()
    try:
        order = source_merge.SourcePriority.set(group, body.get('order'), username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    merged = source_merge.run([source_merge.GROUP_TARGET[group]])   # 補上物品時會順便套「玩家可見」
    Log.create(username, 'set_source_priority',
               f"來源優先順序 {source_merge.FIELD_GROUPS[group]['label']}：{' → '.join(order)}", success=True)
    return jsonify({'success': True, 'data': {'order': order, 'merged': merged}})


@app_item.route('/source-priority/<group>/conflicts', methods=['GET'])
@admin_api(*READ_ROLES)
def list_source_conflicts(group):
    """某欄位群組裡各來源的值不一樣的資料（最多 limit 列）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: group, type: string, required: true}
      - {in: query, name: limit, type: integer}
    responses:
      200:
        description: "{total, rows}"
    """
    from src import source_merge
    try:
        limit = max(1, min(int(request.args.get('limit') or 50), 200))
        data = source_merge.conflicts(group, limit)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': data})


@app_item.route('/source-watch', methods=['GET'])
@admin_api(*READ_ROLES)
def get_source_watch():
    """對接來源檢查：每個上游來源最近一次同步的欄位變動（留 30 天）與有給但沒讀的欄位，見 src/source_watch.py。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "[{key, source, resource, at, count, version, urgent, changes: [{kind, label, field, detail, at, urgent}], unread: [{field, filled}]}]"
    """
    from src import source_watch
    return jsonify({'success': True, 'data': source_watch.report()})


@app_item.route('/uex-check', methods=['GET'])
@admin_api(*READ_ROLES)
def get_uex_check():
    """UEX 對應檢查的最近一次結果（「UEX 價格」同步後產生，src/uex_check.py）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "{at, groups: [{key: lost／shared／mismatch／unlinked, label, total, rows（最多 200）}]}；還沒檢查過 at 是 null"
    """
    from src import uex_check
    return jsonify({'success': True, 'data': uex_check.latest()})


@app_item.route('/scunpacked-source', methods=['GET'])
@admin_api(*READ_ROLES)
def get_scunpacked_source():
    """scunpacked 解包資料的來源（官方或同格式鏡像）與最近一次選擇，見 src/scunpacked_source.py。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "{settings: {mode, prefer_newer}, mirrors, last_choice, newer_than_wiki, wiki_version}"
    """
    from src import scunpacked_source
    return jsonify({'success': True, 'data': scunpacked_source.describe()})


@app_item.route('/scunpacked-source', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_scunpacked_source():
    """改 scunpacked 來源設定：mode（auto＝挑遊戲版本最新的／鏡像 key）、prefer_newer（解包較新時合併先用解包）。
    改完重新合併艦船、物品（「新版本優先」會影響來源順序）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            mode: {type: string}
            prefer_newer: {type: boolean}
    responses:
      200:
        description: 新的設定
      400:
        description: 格式錯誤
    """
    from src import scunpacked_source, source_merge
    body = request.get_json(silent=True) or {}
    username = get_jwt_identity()
    try:
        data = scunpacked_source.save_settings(body, username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    if 'prefer_newer' in body:
        try:
            source_merge.run(list(dict.fromkeys(source_merge.GROUP_TARGET.values())))
        except Exception:  # noqa: BLE001 — 合併失敗不影響設定
            current_app.logger.exception('scunpacked-source: 重新合併失敗')
    Log.create(username, 'set_scunpacked_source', f"scunpacked 來源：{data['mode']}，新版本優先：{data['prefer_newer']}",
               success=True)
    return jsonify({'success': True, 'data': data})


@app_item.route('/scunpacked-source/check', methods=['POST'])
@admin_api(*WRITE_ROLES)
@limiter.limit('10 per minute')
def check_scunpacked_source():
    """立刻重新讀各鏡像的版本、重新選擇（下一次同步就用新的）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 同 GET
    """
    import httpx
    from src import scunpacked_source
    with httpx.Client(follow_redirects=True) as client:
        scunpacked_source.choose(client, force=True)
    return jsonify({'success': True, 'data': scunpacked_source.describe()})


# ── 自己解包的資料（src/scdump.py）：桌機跑解包助手上傳，當成一個解包資料來源 ──

@app_item.route('/scdump', methods=['GET'])
@admin_api(*READ_ROLES)
def get_scdump():
    """自己解包的資料目前那一份：版本、上傳時間、檔案、缺哪些檔。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "{uploaded, version, patch, uploaded_at, uploaded_by, files: [{path, size}], missing, needed, sync_jobs}"
    """
    from src import scdump
    return jsonify({'success': True, 'data': {**scdump.status(), 'needed': scdump.needed_files(),
                                              'sync_jobs': scdump.sync_jobs()}})


@app_item.route('/scdump', methods=['DELETE'])
@admin_api(*WRITE_ROLES)
def delete_scdump():
    """刪掉自己解包的那一份（之後的同步改用其他來源）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 已刪除
      404:
        description: 本來就沒有
    """
    from src import scdump
    if not scdump.delete():
        return jsonify({'success': False, 'message': '還沒有上傳過'}), 404
    Log.create(get_jwt_identity(), 'delete_scdump', '刪除自己解包的資料', success=True)
    return jsonify({'success': True, 'data': scdump.status()})


@app_item.route('/scdump/upload', methods=['POST'])
@limiter.limit('10 per hour')
@api_key.api_key_required('scdump:write')
def upload_scdump():
    """解包助手上傳：標頭 `X-API-Key: sct_…`（權限 scdump:write），multipart 欄位 file＝zip
    （ScDataDumper 輸出的 JSON＋`_version.json`）。sync＝1 時收完順便派送用到解包資料的同步項目。
    ---
    tags: [Item]
    consumes: [multipart/form-data]
    parameters:
      - {in: formData, name: file, type: file, required: true}
      - {in: formData, name: sync, type: string, description: "1＝收完馬上同步"}
    responses:
      200:
        description: "{data: 狀態（同 GET /item/scdump）, dispatched, skipped}"
      400:
        description: 檔案格式不對
      401:
        description: 沒帶金鑰
      403:
        description: 金鑰無效或沒有 scdump:write 權限
    """
    from src import scdump
    request.max_content_length = scdump.MAX_UPLOAD_BYTES + 1024 * 1024
    upload = request.files.get('file')
    if not upload or not upload.filename:
        return jsonify({'success': False, 'message': '請用 file 欄位上傳 zip'}), 400
    by = f'api:{g.api_key.get("name")}'
    try:
        data = scdump.save_upload(upload.stream, by)
    except scdump.ScdumpError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    sent, skipped = [], []
    if request.form.get('sync') in ('1', 'true', 'yes'):
        from tasks.scdata_sync import dispatch_jobs
        try:
            sent, skipped = dispatch_jobs(scdump.sync_jobs(), by=by)
        except Exception:  # noqa: BLE001 — 派送失敗不影響上傳
            current_app.logger.exception('scdump: 派送同步失敗')
    Log.create(by, 'upload_scdump', f"上傳自己解包的資料 {data['version']}（{len(data['files'])} 個檔案）"
               + (f"，同步：{'、'.join(sent)}" if sent else ''), success=True)
    return jsonify({'success': True, 'data': data, 'dispatched': sent, 'skipped': skipped})


@app_item.route('/scdump/helper', methods=['GET'])
@admin_api(*READ_ROLES)
def download_scdump_helper():
    """下載解包助手（Windows PowerShell 腳本），網站網址與要打包的檔案清單已經填好。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: server, type: string, description: "網站網址（例如 https://example.com），預設是這次請求的網址"}
    responses:
      200:
        description: sc-dump.ps1
      400:
        description: 網址格式不對
    """
    from src import scdump
    server = (request.args.get('server') or request.host_url).strip().rstrip('/')
    try:
        body = scdump.helper_script(server)
    except scdump.ScdumpError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    resp = make_response(body)
    resp.headers['Content-Type'] = 'application/octet-stream'
    resp.headers['Content-Disposition'] = 'attachment; filename="sc-dump.ps1"'
    return resp


def _provider_versions() -> dict:
    """上游 API 表的「資料版本」欄：遊戲目前版本（CargoDeck 的 LIVE／PTU）、Wiki 主檔、解包資料（目前用的鏡像）。
    {provider: {text, note, patch, live}}；patch 比遊戲 LIVE 舊時前端標「落後」。讀不到的不列。"""
    from src import game_version, scunpacked_source
    out = {}
    try:
        st = game_version.status()
        live = st.get('live')
        if live:
            out['cargodeck'] = {'text': f"LIVE {live}" + (f"・PTU {st['ptu']}" if st.get('ptu') else ''),
                                'note': '遊戲目前版本', 'patch': scunpacked_source.patch_tuple(live), 'live': True}
        if st.get('data_full'):
            out['wiki'] = {'text': st['data_full'], 'note': '物品／載具主檔',
                           'patch': scunpacked_source.patch_tuple(st['data_full'])}
        choice = scunpacked_source.last_choice()
        if choice and choice.get('version'):
            out['github'] = {'text': choice['version'], 'note': f"scunpacked：{choice.get('label')}",
                             'patch': scunpacked_source.patch_tuple(choice.get('patch') or choice['version'])}
        live_patch = scunpacked_source.patch_tuple(live)
        for v in out.values():
            v['outdated'] = bool(live_patch and v['patch'] and v['patch'] < live_patch)
            v['patch'] = '.'.join(map(str, v['patch'])) if v['patch'] else None
    except Exception:  # noqa: BLE001 — 版本只是參考，讀不到不影響排程頁
        current_app.logger.exception('sync-jobs: 讀資料版本失敗')
    return out


def _jobs_setup_missing() -> dict:
    """要先設定才會真的跑的項目：沒設定時排程會略過（ok=None），後台要看得出來是「未設定」而不是成功。"""
    from src import cloud_backup
    from src.models.app_setting import UexToken
    out = {}
    if not UexToken.get():
        for key in ('uex', 'uex_refinery'):
            out[key] = {'label': '未設定', 'message': '沒有 UEX token，排程會略過'}
    from src import ship_images, storage_check
    if err := storage_check.check(ship_images.base_dir()):
        out['ship_images'] = {'label': '無法寫入', 'message': err}
    if not cloud_backup.configured():
        out['cloud_backup'] = {'label': '未連結', 'message': '還沒連結 Google 帳號（系統設定 › 備份），排程會略過'}
    return out


@app_item.route('/sync-jobs', methods=['GET'])
@admin_api(*READ_ROLES)
def list_sync_jobs():
    """各同步項目（每個資料庫一筆）的排程、下次執行時間、上次結果與目前筆數，
    以及各項目打的上游端點（upstreams）、上游次數限制（providers）、上次請求數（last_requests）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    from datetime import datetime

    from tasks.scdata_sync import running_jobs

    from src.scdata import UPSTREAM_PROVIDERS, job_upstreams

    running = set(running_jobs())
    counts = _job_counts()
    jobs = [_serialize_job(j, running, counts) for j in SyncJobs.all()]
    # 各項目打哪些上游端點、各上游的次數限制（src/scdata.py）
    upstreams = job_upstreams()
    missing = _jobs_setup_missing()
    for job in jobs:
        job['upstreams'] = upstreams.get(job['key'], [])
        job['setup_missing'] = missing.get(job['key'])
    versions = _provider_versions()
    return jsonify({'success': True, 'data': {
        'providers': [{'key': k, **v, 'data_version': versions.get(k)} for k, v in UPSTREAM_PROVIDERS.items()],
        'is_running': bool(running),
        'running': [j['key'] for j in jobs if j['running']],
        'queued': [j['key'] for j in jobs if j['queued']],
        # 前端算「已經跑了多久」用伺服器時間，不受使用者電腦時鐘誤差影響
        'server_time': datetime.utcnow(),
        'timezone': str(SCHEDULE_TZ),
        'jobs': jobs,
    }})


@app_item.route('/sync-jobs', methods=['PUT'])
@jwt_required()
@require_role(*WRITE_ROLES)
def update_sync_jobs():
    """一次修改好幾個同步項目的排程（後台「全部儲存」）。全部驗證通過才寫入，任何一項錯誤整批不存。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            jobs: {type: object, description: "{key: {cron, enabled}}，只放有改的項目"}
    responses:
      200:
        description: "成功：data 是更新後的各項"
      400:
        description: "有項目不對：errors 是 {key: 訊息}，整批沒有寫入"
    """
    from tasks.scdata_sync import running_jobs

    changes = (request.get_json(silent=True) or {}).get('jobs')
    try:
        jobs = SyncJobs.update_many(changes, updated_by=get_jwt_identity())
    except SyncScheduleError as err:
        return jsonify({'success': False, 'message': str(err), 'errors': getattr(err, 'errors', {})}), 400
    Log.create(get_jwt_identity(), 'update_sync_job',
               '批次修改同步排程：' + '、'.join(f'{j["_id"]}（cron={j.get("cron")} 啟用={j.get("enabled")}）' for j in jobs))
    running, counts = set(running_jobs()), _job_counts()
    return jsonify({'success': True, 'data': [_serialize_job(j, running, counts) for j in jobs]})


@app_item.route('/sync-jobs/<key>', methods=['PUT'])
@jwt_required()
@require_role(*WRITE_ROLES)
def update_sync_job(key):
    """修改某個同步項目的排程（cron／啟用）。

    排程實際生效方式：tasks/celeryconfig.py 有一個每 5 分鐘的心跳任務
    （check-sync-schedule），每次都會讀這裡存的設定判斷哪幾項到期，
    所以存檔後不需要重啟 worker/beat。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: key, type: string, required: true, description: "同步項目，例如 items、missions"}
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            cron:    {type: string,  description: "標準 5 欄位 cron，例如 '30 4 * * 1'"}
            enabled: {type: boolean}
    responses:
      200:
        description: 成功
      400:
        description: cron 表達式無效
      404:
        description: 沒有這個同步項目
    """
    from tasks.scdata_sync import running_jobs

    if key not in JOB_KEYS:
        return jsonify({'success': False, 'message': f'沒有這個同步項目：{key}'}), 404
    data = request.get_json(silent=True) or {}
    try:
        job = SyncJobs.update(key, cron=data.get('cron'), enabled=data.get('enabled'),
                              updated_by=get_jwt_identity())
    except SyncScheduleError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    Log.create(get_jwt_identity(), 'update_sync_job',
               f'修改同步排程 {key}：cron={job.get("cron")} 啟用={job.get("enabled")}')
    return jsonify({'success': True,
                    'data': _serialize_job(job, set(running_jobs()), _job_counts())})


@app_item.route('/sync-uex-token', methods=['GET'])
@admin_api('admin')
def get_uex_token():
    """UEX API token 的設定狀態（只回有沒有設定、來源、末 4 碼，不回完整 token）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {configured, source: admin|env|null, masked, updated_at, updated_by}"
    """
    from src.models.app_setting import UexToken
    return jsonify({'success': True, 'data': UexToken.status()})


@app_item.route('/sync-uex-token', methods=['PUT'])
@admin_api('admin')
def set_uex_token():
    """設定 UEX API token（只有 admin）。存檔後下一次 UEX 同步就會用，不用重啟容器。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            token: {type: string, description: "UEX 的 access token；空字串 = 清掉後台設定（改回用環境變數 UEX_API_TOKEN）"}
    responses:
      200:
        description: 成功，回傳新的設定狀態
      400:
        description: 格式錯誤
    """
    from src.models.app_setting import UexToken
    data = request.get_json(silent=True) or {}
    if 'token' not in data:
        return jsonify({'success': False, 'message': '沒有要更新的 token'}), 400
    try:
        status = UexToken.set(data.get('token'), updated_by=get_jwt_identity())
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    # 操作紀錄只記「改了」，不記 token 內容
    Log.create(get_jwt_identity(), 'update_uex_token',
               '設定 UEX API token' if status['source'] == 'admin' else '清除後台設定的 UEX API token')
    return jsonify({'success': True, 'data': status})


@app_item.route('/sync', methods=['POST'])
@jwt_required()
@require_role(*WRITE_ROLES)
@limiter.limit('30 per hour')
def trigger_sync():
    """手動同步（全部，或指定幾個同步項目）。

    每一項各自派成一個 Celery 任務，不同項目可以同時跑（同時跑幾個看 worker 的
    concurrency，超過的會排隊）。正在跑或已在排隊的項目不重複派送；全部都在跑
    就回 409。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: false
        schema:
          type: object
          properties:
            jobs: {type: array, items: {type: string}, description: "同步項目 key，省略 = 全部（見 /item/sync-jobs）"}
    responses:
      202:
        description: 已派送（dispatched）；正在跑／排隊中而略過的在 skipped
      400:
        description: 有不認得的同步項目
      409:
        description: 指定的項目都已經在同步或排隊中
      429:
        description: 觸發過於頻繁
    """
    from tasks.scdata_sync import dispatch_jobs

    data = request.get_json(silent=True) or {}
    jobs = data.get('jobs')
    if jobs is not None:
        if not isinstance(jobs, list) or not jobs:
            return jsonify({'success': False, 'message': 'jobs 必須是非空陣列'}), 400
        unknown = [j for j in jobs if j not in JOB_KEYS]
        if unknown:
            return jsonify({'success': False,
                            'message': f'沒有這個同步項目：{"、".join(map(str, unknown))}'}), 400
    keys = order_jobs(jobs or JOB_KEYS)

    sent, skipped = dispatch_jobs(keys, by=get_jwt_identity())
    if not sent:
        return jsonify({'success': False, 'skipped': skipped,
                        'message': '這些項目都已經在同步或排隊中'}), 409
    Log.create(get_jwt_identity(), 'trigger_sync', f'手動同步：{"、".join(sent)}')
    return jsonify({'success': True, 'dispatched': sent, 'skipped': skipped,
                    'message': '已排入同步佇列'}), 202


@app_item.route('/sync-jobs/<key>/cancel', methods=['POST'])
@jwt_required()
@require_role(*WRITE_ROLES)
def cancel_sync_job(key):
    """終止同步：正在跑的會在下次回報進度時停下（已寫入的保留，這輪不下架）；排隊中的直接取消。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: key, type: string, required: true}
    responses:
      200:
        description: "已終止（state: running＝已要求停止、queued＝已取消排隊）"
      404:
        description: 沒有這個同步項目
      409:
        description: 這一項沒有在跑也沒有在排隊
    """
    from tasks.scdata_sync import cancel_job

    if key not in JOB_KEYS:
        return jsonify({'success': False, 'message': f'沒有這個同步項目：{key}'}), 404
    state = cancel_job(key, by=get_jwt_identity())
    if not state:
        return jsonify({'success': False, 'message': '這一項沒有在同步或排隊中'}), 409
    Log.create(get_jwt_identity(), 'cancel_sync', f'終止同步：{key}（{"執行中" if state == "running" else "排隊中"}）')
    return jsonify({'success': True, 'state': state,
                    'message': '已要求停止，跑到下一個進度點就會停下' if state == 'running' else '已取消排隊'})


# ── 玩家頁面顯示（藍圖、任務、礦床、礦物、採礦地點、艦船、地點、物品、勢力、商品共用，見 src/models/visibility.py）──

@app_item.route('/visibility/<dataset>/<path:doc_id>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_player_visibility(dataset, doc_id):
    """手動設定某筆遊戲資料要不要在玩家頁面顯示（null = 回到依名稱自動判斷）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: dataset, type: string, required: true,
         description: "blueprints／missions／mining_deposits／minerals／mining_locations／vehicles／locations／items／factions／commodities"}
      - {in: path, name: doc_id, type: string, required: true, description: "uuid（礦物是 resource_key）"}
      - in: body
        name: body
        schema:
          type: object
          properties:
            player_visible: {type: boolean, description: "true／false；null = 自動判斷"}
    responses:
      200:
        description: 成功，data 是新的顯示欄位
      400:
        description: 格式錯誤或不支援的資料庫
      404:
        description: 找不到資料
    """
    from src.models import visibility
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or 'player_visible' not in body:
        return jsonify({'success': False, 'message': '缺少 player_visible'}), 400
    username = get_jwt_identity()
    try:
        state = visibility.set_override(dataset, doc_id, body['player_visible'], username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    if state is None:
        return jsonify({'success': False, 'message': '找不到資料'}), 404
    label = {True: '顯示', False: '不顯示', None: '自動'}[body['player_visible']]
    Log.create(username, 'set_player_visibility',
               f'{visibility.DATASETS[dataset][0]} {doc_id} 玩家頁面設為{label}', success=True)
    return jsonify({'success': True, 'data': state})


@app_item.route('/visibility/minerals', methods=['GET'])
@admin_api(*READ_ROLES)
def mineral_visibility():
    """礦物的玩家頁面顯示狀態 {resource_key: 顯示欄位}（礦物從礦床成分彙整，沒有自己的文件）。
    ---
    tags: [Item]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    from src.models import visibility
    from src.models.mining import MiningDeposit
    return jsonify({'success': True, 'data': visibility.minerals_state(MiningDeposit.list_all())})
