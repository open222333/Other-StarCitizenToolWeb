"""星圖地點資料庫（後台檢視用）。

資料由 tasks/scdata_sync.py 的「地點」同步項目從 scunpacked-data starmap.json 同步
（starmap_master），詳見 src/models/starmap.py。唯一可寫的是「可存放」的手動設定
（can_store_override，同步不會蓋掉）。
"""

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity

from app._shared import paging, multi_arg
from src.limiter import limiter
from src.models.log import Log
from src.models.sorting import sort_args
from src.models.starmap import FEATURE_KEYS, MAX_LIMIT, Starmap
from src.models import haul, nav
from src.permissions import READ_ROLES, WRITE_ROLES, admin_api, viewer_sees_hidden, visibility_arg, public_api

app_starmap = Blueprint('app_starmap', __name__)


@app_starmap.route('/', methods=['GET'])
@admin_api(*READ_ROLES)
def list_locations():
    """星圖地點列表（分頁）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,            type: string,  description: "名稱（中英文）／上層名稱關鍵字"}
      - {in: query, name: type,         type: string,  description: "類型，可重複帶多個（Planet、Outpost…）"}
      - {in: query, name: system,       type: string,  description: "所屬星系，可重複帶多個"}
      - {in: query, name: jurisdiction, type: string,  description: "管轄，可重複帶多個"}
      - {in: query, name: amenity,      type: string,  description: "設施，可重複帶多個（有其中任一個）"}
      - {in: query, name: feature,      type: string,  description: "屬性欄位（has_hangar、shop_weapons…），可重複帶多個（全部都要有）"}
      - {in: query, name: can_store,    type: integer, description: "1 = 只看可存放、0 = 只看不可存放"}
      - {in: query, name: home,         type: integer, description: "1 = 只看可選居住地、0 = 只看不是的"}
      - {in: query, name: player_visible, type: integer, description: "1 = 只看玩家頁面顯示的、0 = 只看不顯示的"}
      - {in: query, name: include_unnamed, type: integer, description: "1 = 也列出沒有名稱的（遊戲內部用的點）"}
      - {in: query, name: missing_zh,   type: integer, description: "1 = 只看沒有中文名稱的"}
      - {in: query, name: id,           type: string,  description: "指定單一地點"}
      - {in: query, name: parent,       type: string,  description: "只看某個地點底下的"}
      - {in: query, name: sort_by,      type: string,  description: "name／name_zh／type／system／parent／jurisdiction／can_store／is_home／amenity_count／player_visible"}
      - {in: query, name: sort_dir,     type: string,  description: "asc（預設）／desc"}
      - {in: query, name: limit,        type: integer, default: 50, description: "最多 200"}
      - {in: query, name: offset,       type: integer, default: 0}
    responses:
      200:
        description: 成功
    """
    limit, offset = paging(MAX_LIMIT)
    sort_by, sort_dir = sort_args(request.args)
    rows, total = Starmap.list_all(
        limit=limit, offset=offset, sort_by=sort_by, sort_dir=sort_dir,
        query=(request.args.get('q') or '').strip(),
        types=multi_arg('type'), systems=multi_arg('system'),
        jurisdictions=multi_arg('jurisdiction'), amenities=multi_arg('amenity'),
        features=[f for f in multi_arg('feature') if f in FEATURE_KEYS],
        can_store={'1': True, '0': False}.get(request.args.get('can_store')),
        is_home={'1': True, '0': False}.get(request.args.get('home')),
        visibility=visibility_arg(request.args),
        named_only=request.args.get('include_unnamed') != '1',
        missing_zh=request.args.get('missing_zh') == '1',
        location_id=(request.args.get('id') or '').strip(),
        parent_id=(request.args.get('parent') or '').strip(),
    )
    return jsonify({'success': True, 'data': rows, 'total': total, 'limit': limit, 'offset': offset})


@app_starmap.route('/storage-locations', methods=['GET'])
@limiter.limit('60 per minute')
def storage_locations():
    """可存放的地點（玩家站／後台的庫存地點下拉用）。

    公開、不需要 token：內容是公開的遊戲星圖資料（同 /item/translations）。
    ---
    tags: [Starmap]
    responses:
      200:
        description: 成功，data 是 [{name, name_zh, type, type_zh, system, system_zh, parent, parent_zh}]
    """
    return jsonify({'success': True, 'data': Starmap.storage_locations()})


@app_starmap.route('/home-locations', methods=['GET'])
@limiter.limit('60 per minute')
def home_locations():
    """可選居住地（公開、不需要 token，跟 /storage-locations 一樣是公開的遊戲星圖資料）。
    預設清單 src/data/home_locations.json，後台可以個別修正（PUT /starmap/<id>/home）。
    ---
    tags: [Starmap]
    responses:
      200:
        description: 成功，data 是 [{id, name, name_zh, type, type_zh, system, system_zh, planet, planet_zh, parent, parent_zh}]
    """
    return jsonify({'success': True, 'data': Starmap.home_locations()})


@app_starmap.route('/nav/places', methods=['GET'])
@public_api
def nav_places():
    """航線規劃可選的地點（有座標、有名稱，玩家看不到後台設為不顯示的）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功，data 是 [{id, name, name_zh, type, type_zh, system, system_zh, path_zh, surface}]
    """
    return jsonify({'success': True, 'data': nav.places(visible_only=not viewer_sees_hidden())})


@app_starmap.route('/nav/map', methods=['GET'])
@public_api
def nav_map():
    """3D 星圖的底圖：全部星系的恆星、行星、衛星、跳躍點（座標公尺，星系座標系）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {星系代號: {name, name_zh, bodies: [{id, name, name_zh, type, p, radius, parent}]}}"
    """
    return jsonify({'success': True, 'data': nav.star_map(nav.world(not viewer_sees_hidden()))})


@app_starmap.route('/nav/ships', methods=['GET'])
@public_api
def nav_ships():
    """有量子引擎的太空船（量子速度、啟動時間、油箱、可達距離、貨艙）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': nav.ships()})


@app_starmap.route('/nav/quantum-drives', methods=['GET'])
@public_api
def nav_quantum_drives():
    """量子引擎清單（尺寸、速度、啟動時間、每 Gm 油耗），航線規劃換引擎用。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': nav.quantum_drives()})


@app_starmap.route('/nav/route', methods=['POST'])
@public_api
@limiter.limit('30 per minute')
def nav_route():
    """規劃量子航線（最快／最省油／最順路三種方案），見 src/models/nav.py。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            start: {type: string, description: "起點地點 id"}
            waypoints: {type: array, items: {type: string}, description: "途經站點 id"}
            cargo: {type: array, items: {type: object}, description: "[{pickup, dropoff, scu}]"}
            end_mode: {type: string, description: "none／start（回到起點）／fixed"}
            end: {type: string, description: "end_mode=fixed 時的終點 id"}
            auto_order: {type: boolean, description: "true = 自動排序站點"}
            ship: {type: string, description: "船的 UUID（ship_nav_master）"}
            quantum_drive: {type: string, description: "換裝的量子引擎 UUID（物品主檔裡的量子引擎，要跟船的引擎槽同尺寸）；不帶＝預設配備"}
            external_cargo: {type: boolean, description: "外掛貨櫃；不帶 = 依船自動判斷"}
            start_fuel: {type: object, description: "起始油量 {mode: pct（百分比）／amount（油量）, value}；不帶＝滿油"}
            hub: {type: string, description: "每 hub_every 站要回一次的指定站 id；不帶＝不用回"}
            hub_every: {type: integer, description: "幾站回指定站一次（1～40）"}
    responses:
      200:
        description: 成功
      400:
        description: 參數錯誤或排不出路線
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    waypoints = body.get('waypoints') or []
    cargo = body.get('cargo') or []
    if not isinstance(waypoints, list) or not isinstance(cargo, list):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    external = body.get('external_cargo')
    try:
        data = nav.plan_route(
            start_id=str(body.get('start') or ''),
            waypoints=[str(w) for w in waypoints],
            cargo=cargo,
            end_mode=body.get('end_mode') if body.get('end_mode') in ('none', 'start', 'fixed') else 'none',
            end_id=str(body.get('end') or ''),
            auto_order=body.get('auto_order', True) is not False,
            ship_id=str(body.get('ship') or ''),
            qd_id=str(body.get('quantum_drive') or ''),
            external_cargo=external if isinstance(external, bool) else None,
            visible_only=not viewer_sees_hidden(),
            start_fuel=body.get('start_fuel'),
            hub_id=str(body.get('hub') or ''),
            hub_every=body.get('hub_every'),
        )
    except nav.RouteError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': data})


@app_starmap.route('/nav/compare', methods=['POST'])
@public_api
@limiter.limit('30 per minute')
def nav_compare():
    """從起點各自直接去每個地點的時間、距離、燃料（航線規劃「購買地點比較」用）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            start: {type: string, description: "起點地點 id"}
            places: {type: array, items: {type: string}, description: "要比較的地點 id（最多 40 個）"}
            ship: {type: string, description: "船的 UUID；不帶＝預設"}
            quantum_drive: {type: string, description: "換裝的量子引擎 UUID"}
            start_fuel: {type: object, description: "起始油量，同 /nav/route"}
    responses:
      200:
        description: "data: [{id, time, distance, fuel, jumps, fuel_short}]，到不了的數字是 null"
      400:
        description: 參數錯誤
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get('places'), list):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    try:
        data = nav.compare_places(
            start_id=str(body.get('start') or ''), place_ids=[str(p) for p in body['places']],
            ship_id=str(body.get('ship') or ''), qd_id=str(body.get('quantum_drive') or ''),
            start_fuel=body.get('start_fuel'), visible_only=not viewer_sees_hidden())
    except nav.RouteError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': data})


@app_starmap.route('/nav/share', methods=['POST'])
@public_api
@limiter.limit('20 per minute')
def nav_share_create():
    """分享航線規劃表單：存一份快照，回傳短代碼（src/models/route_share.py）。不用登入。
    ---
    tags: [Starmap]
    parameters:
      - in: body
        name: body
        schema: {type: object, description: "航線表單（start、stops、end、endMode、shipId…）"}
    responses:
      200:
        description: "{code}"
      400:
        description: 格式錯誤、沒有起點或太大
    """
    from src.models import route_share
    try:
        code = route_share.create(request.get_json(silent=True))
    except route_share.RouteShareError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': {'code': code}})


@app_starmap.route('/nav/share/<code>', methods=['GET'])
@public_api
@limiter.limit('60 per minute')
def nav_share_get(code):
    """讀分享的航線表單（網址 ?r=<代碼>）。不用登入。
    ---
    tags: [Starmap]
    parameters:
      - {in: path, name: code, type: string, required: true}
    responses:
      200:
        description: 表單快照
      404:
        description: 找不到
    """
    from src.models import route_share
    data = route_share.get(code)
    if data is None:
        return jsonify({'success': False, 'message': '找不到這條分享的路線'}), 404
    return jsonify({'success': True, 'data': data})


@app_starmap.route('/nav/commodities', methods=['GET'])
@public_api
def nav_commodities():
    """合約分配的貨物選單：商品資料庫（UEX 商品）的商品（含縮寫、中文名稱）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, code, name, name_zh}]"
    """
    return jsonify({'success': True, 'data': nav.commodities()})


@app_starmap.route('/nav/cargo-grids', methods=['GET'])
@public_api
def nav_cargo_grids():
    """玩家頁「貨艙網格」、航線選船時的貨櫃最大量：每艘船的貨物網格（sc-cargo.space，「貨物網格」同步項目），見 src/models/nav.py 的 cargo_grids。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, name, name_zh, manufacturer, capacity, vehicle_uuids, official: {capacity, grids}, unofficial}]"
    """
    return jsonify({'success': True, 'data': nav.cargo_grids()})


@app_starmap.route('/nav/contracts', methods=['POST'])
@public_api
@limiter.limit('10 per minute')
def nav_contracts():
    """合約分配：多份運貨合約分給多個小隊，各隊的航線（最快完成／總時間最少／總油量最少），見 src/models/haul.py。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            start: {type: string, description: "共同起點地點 id（小隊沒填起點時用）"}
            squads: {type: array, items: {type: object}, description: "[{name, ship, quantum_drive, start}]，最多 6 隊"}
            contracts: {type: array, items: {type: object}, description: "[{name, items: [{cargo, pickup, dropoff, scu}]}]，最多 10 份、每份 10 項"}
            end_mode: {type: string, description: "none（停在最後一站）／start（各隊回到自己的起點）"}
            start_fuel: {type: object, description: "起始油量 {mode: pct（百分比）／amount（油量）, value}；不帶＝滿油"}
    responses:
      200:
        description: 成功
      400:
        description: 參數錯誤或排不出分配
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    try:
        data = haul.plan_contracts(
            start_id=str(body.get('start') or ''),
            squads=body.get('squads'),
            contracts=body.get('contracts'),
            end_mode='start' if body.get('end_mode') == 'start' else 'none',
            visible_only=not viewer_sees_hidden(),
            start_fuel=body.get('start_fuel'),
        )
    except nav.RouteError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': data})


@app_starmap.route('/nav/sequence', methods=['POST'])
@public_api
@limiter.limit('60 per minute')
def nav_sequence():
    """照給定的順序重算一個小隊的航線（合約分配結果拖拉調整順序後），見 src/models/haul.py 的 evaluate_sequence。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            start: {type: string, description: "起點地點 id"}
            ship: {type: string}
            quantum_drive: {type: string}
            end_mode: {type: string, description: "none／start"}
            name: {type: string}
            start_fuel: {type: object, description: "起始油量 {mode: pct（百分比）／amount（油量）, value}；不帶＝滿油"}
            steps: {type: array, items: {type: object}, description: "[{place, kind: pickup／dropoff, scu, contract, contract_name, item, item_name, item_named}]"}
            end: {type: string, description: "最後要回去的地點（有帶就不看 end_mode）"}
            onboard: {type: array, items: {type: object}, description: "出發時貨艙裡已經有的貨 [{contract, item, item_name, scu}]"}
    responses:
      200:
        description: "data: {plan, ship}"
      400:
        description: 順序不合法（先送後取、超過貨艙…）
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    try:
        data = haul.evaluate_sequence(
            start_id=str(body.get('start') or ''), ship_id=str(body.get('ship') or ''),
            qd_id=str(body.get('quantum_drive') or ''), steps=body.get('steps'),
            end_mode='start' if body.get('end_mode') == 'start' else 'none',
            name=str(body.get('name') or '')[:30], visible_only=not viewer_sees_hidden(),
            start_fuel=body.get('start_fuel'), end_id=str(body.get('end') or ''),
            onboard=body.get('onboard') if isinstance(body.get('onboard'), list) else [])
    except nav.RouteError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': data})


@app_starmap.route('/nav/replan', methods=['POST'])
@public_api
@limiter.limit('30 per minute')
def nav_replan():
    """中途重新規劃一個小隊還沒跑完的行程（可插入站點），見 src/models/haul.py 的 replan_squad。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            start: {type: string, description: "目前位置（最後一個已去過的站）"}
            ship: {type: string}
            quantum_drive: {type: string}
            end: {type: string, description: "最後要回去的地點（不帶＝停在最後一站）"}
            name: {type: string}
            steps: {type: array, items: {type: object}, description: "還沒做的取貨／送貨 [{place, kind, scu, cargo, contract, contract_name, item, item_name, item_named}]"}
            onboard: {type: array, items: {type: string}, description: "已經取了、還沒送的趟（cargo 號碼）"}
            stops: {type: array, items: {type: string}, description: "要插入的途經站點 id"}
            start_fuel: {type: object, description: "目前油量 {mode: pct／amount, value}"}
    responses:
      200:
        description: "data: {plan, ship}"
      400:
        description: 參數錯誤或排不出路線
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    stops = body.get('stops') or []
    if not isinstance(stops, list):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    try:
        data = haul.replan_squad(
            start_id=str(body.get('start') or ''), ship_id=str(body.get('ship') or ''),
            qd_id=str(body.get('quantum_drive') or ''), steps=body.get('steps'),
            onboard=[str(c) for c in body.get('onboard') or []], stops=[str(s) for s in stops],
            end_id=str(body.get('end') or ''), name=str(body.get('name') or '')[:30],
            visible_only=not viewer_sees_hidden(), start_fuel=body.get('start_fuel'))
    except nav.RouteError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': data})


@app_starmap.route('/facets', methods=['GET'])
@admin_api(*READ_ROLES)
def location_facets():
    """篩選下拉的選項：類型、星系、管轄、設施（含筆數）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': Starmap.facets()})


@app_starmap.route('/<location_id>', methods=['GET'])
@admin_api(*READ_ROLES)
def get_location(location_id):
    """單一地點＋它底下的地點。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: location_id, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到地點
    """
    doc = Starmap.get(location_id)
    if not doc:
        return jsonify({'success': False, 'message': '找不到地點'}), 404
    return jsonify({'success': True, 'data': doc})


@app_starmap.route('/<location_id>/storage', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_location_storage(location_id):
    """手動設定地點「可存放」（null = 回到自動判斷）。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: location_id, type: string, required: true}
      - in: body
        name: body
        schema:
          type: object
          properties:
            can_store: {type: boolean, description: "true／false；null = 依設施自動判斷"}
    responses:
      200:
        description: 成功
      400:
        description: 格式錯誤
      404:
        description: 找不到地點
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or 'can_store' not in body:
        return jsonify({'success': False, 'message': '缺少 can_store'}), 400
    username = get_jwt_identity()
    try:
        doc = Starmap.set_storage_override(location_id, body['can_store'], username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    if not doc:
        return jsonify({'success': False, 'message': '找不到地點'}), 404
    label = {True: '可存放', False: '不可存放', None: '自動'}[body['can_store']]
    Log.create(username, 'set_location_storage', f'地點 {location_id} 可存放設為{label}', success=True)
    return jsonify({'success': True, 'data': doc})


@app_starmap.route('/<location_id>/amenities', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_location_amenities(location_id):
    """手動設定地點的設施（完整清單；null = 回到同步的資料）。屬性、自動「可存放」跟著重算。
    存成 amenities_override（跟同步來的比較的增減），重新同步不會蓋掉。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: location_id, type: string, required: true}
      - in: body
        name: body
        schema:
          type: object
          properties:
            amenities: {type: array, items: {type: string}, description: "設施英文名稱（例如 Hangar (L)）；null = 回到同步的資料"}
    responses:
      200:
        description: 成功
      400:
        description: 格式錯誤
      404:
        description: 找不到地點
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or 'amenities' not in body:
        return jsonify({'success': False, 'message': '缺少 amenities'}), 400
    username = get_jwt_identity()
    try:
        doc = Starmap.set_amenities(location_id, body['amenities'], username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    if not doc:
        return jsonify({'success': False, 'message': '找不到地點'}), 404
    override = doc.get('amenities_override') or {}
    detail = '回到同步的資料' if not override else \
        f"新增 {'、'.join(override.get('add') or []) or '—'}；移除 {'、'.join(override.get('remove') or []) or '—'}"
    Log.create(username, 'set_location_amenities', f'地點 {location_id} 設施：{detail}', success=True)
    return jsonify({'success': True, 'data': doc})


@app_starmap.route('/<location_id>/home', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_location_home(location_id):
    """手動設定地點「可選居住地」（null = 回到預設清單判斷）。
    存在 home_override，重新同步不會蓋掉。
    ---
    tags: [Starmap]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: location_id, type: string, required: true}
      - in: body
        name: body
        schema:
          type: object
          properties:
            is_home: {type: boolean, description: "true／false；null = 依預設清單（src/data/home_locations.json）"}
    responses:
      200:
        description: 成功
      400:
        description: 格式錯誤
      404:
        description: 找不到地點
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or 'is_home' not in body:
        return jsonify({'success': False, 'message': '缺少 is_home'}), 400
    username = get_jwt_identity()
    try:
        doc = Starmap.set_home_override(location_id, body['is_home'], username)
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    if not doc:
        return jsonify({'success': False, 'message': '找不到地點'}), 404
    label = {True: '是可選居住地', False: '不是可選居住地', None: '自動'}[body['is_home']]
    Log.create(username, 'set_location_home', f'地點 {location_id} 設為{label}', success=True)
    return jsonify({'success': True, 'data': doc})
