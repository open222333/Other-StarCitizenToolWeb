"""藍圖 API。這個藍圖底下有**兩組不同性質**的端點，別搞混：

  1. `/blueprint/master/*` —— 製造藍圖**主檔**（遊戲資料，1,600+ 筆配方）。
     唯讀，由 tasks/scdata_sync.py 從 Star Citizen Wiki API 同步進
     blueprint_master collection。就像 /item/* 對 item_master 那樣。

  2. `/blueprint/` 的 CRUD —— **玩家藍圖名冊**（誰擁有哪張藍圖）。
     資料在 blueprints collection，由人填寫。這裡是後台管理版本，
     可以操作任何玩家的藍圖；玩家自助版（只能動自己的）在
     app/player/view.py 的 `/player/blueprints`。

兩者靠 blueprints.blueprint_uuid → blueprint_master._id 連起來，
但那個欄位允許為空 —— 玩家仍可自由輸入名稱（主檔還沒同步、或遊戲版本
比主檔新的時候需要）。
"""

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from app._holders import holder_args, split_mine
from app._shared import multi_arg, paging
from src.models.blueprint import Blueprint as BlueprintModel
from src.limiter import HEAVY_LIMIT, SEARCH_LIMIT, limiter
from src.models.sorting import sort_args
from src.models.item import BlueprintMaster
from src.models.mission import Mission
from src.permissions import READ_ROLES, WRITE_ROLES, admin_api, viewer_sees_hidden, visibility_arg, public_api

app_blueprint = Blueprint('app_blueprint', __name__)

MAX_LIMIT = 200

_FORM_FIELDS = ('name', 'player_id', 'acquisition_method',
                'acquisition_location', 'unlock_status', 'notes',
                'blueprint_uuid')


def _serialize_form(data: dict, *, partial: bool = False) -> dict:
    """整理表單欄位。

    `partial=True`（PUT 用）只回傳 data 裡實際出現的 key。這很重要 ——
    否則沒傳的欄位會被當成空字串寫進資料庫：只送 {"notes": "x"} 會把 name
    清空、player_id 變 None（藍圖脫離擁有者）、unlock_status 靜默重設回
    'obtained'（把已解鎖狀態吃掉）。
    """
    if partial:
        return {k: (data.get(k) or '').strip() for k in _FORM_FIELDS if k in data}

    fields = {k: (data.get(k) or '').strip() for k in _FORM_FIELDS}
    fields['unlock_status'] = fields['unlock_status'] or 'obtained'
    return fields


@app_blueprint.route('/', methods=['GET'])
@admin_api(*READ_ROLES)
def list_blueprints():
    """列出藍圖名冊（不含已軟刪除）。

    `player_id` 用 getlist 讀 —— 單一值（PlayerDetailView 只查一位玩家）跟
    多選（藍圖登記管理列表的「取得玩家」篩選）共用同一個查詢參數，
    Flask 的 getlist 對單一值一樣能讀到一筆的 list，不用另外開分支。
    """
    player_ids           = request.args.getlist('player_id')
    acquisition_methods  = request.args.getlist('acquisition_method')
    unlock_statuses      = request.args.getlist('unlock_status')
    acquisition_location = (request.args.get('acquisition_location') or '').strip()
    keyword              = (request.args.get('q') or '').strip()

    sort_by  = request.args.get('sort_by', 'name')
    sort_dir = -1 if request.args.get('sort_dir') == 'desc' else 1
    limit, offset = paging(MAX_LIMIT)

    filters = dict(player_ids=player_ids, acquisition_methods=acquisition_methods,
                   acquisition_location=acquisition_location,
                   unlock_statuses=unlock_statuses, query=keyword)
    total = BlueprintModel.count(**filters)
    rows = BlueprintModel.find_all(limit=limit, offset=offset,
                                    sort_by=sort_by, sort_dir=sort_dir, **filters)
    return jsonify({'success': True, 'data': rows, 'total': total,
                    'limit': limit, 'offset': offset})


@app_blueprint.route('/<blueprint_id>', methods=['GET'])
@admin_api(*READ_ROLES)
def get_blueprint(blueprint_id):
    bp = BlueprintModel.find_by_id(blueprint_id)
    if not bp:
        return jsonify({'success': False, 'message': '找不到藍圖'}), 404
    return jsonify({'success': True, 'data': bp})


@app_blueprint.route('/', methods=['POST'])
@admin_api(*WRITE_ROLES)
def create_blueprint():
    data = request.get_json(silent=True) or {}
    fields = _serialize_form(data)
    if not fields['name']:
        return jsonify({'success': False, 'message': 'Blueprint 名稱不得為空'}), 400

    blueprint_id = BlueprintModel.create(**fields)
    return jsonify({'success': True, 'id': blueprint_id}), 201


@app_blueprint.route('/<blueprint_id>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def update_blueprint(blueprint_id):
    """更新藍圖（只更新有傳入的欄位）。"""
    data = request.get_json(silent=True) or {}
    fields = _serialize_form(data, partial=True)

    if not fields:
        return jsonify({'success': False, 'message': '沒有要更新的欄位'}), 400
    if 'name' in fields and not fields['name']:
        return jsonify({'success': False, 'message': 'Blueprint 名稱不得為空'}), 400

    ok = BlueprintModel.update(blueprint_id, **fields)
    if not ok:
        return jsonify({'success': False, 'message': '藍圖不存在或沒有變更'}), 404
    return jsonify({'success': True})


@app_blueprint.route('/<blueprint_id>', methods=['DELETE'])
@admin_api(*WRITE_ROLES)
def delete_blueprint(blueprint_id):
    if not BlueprintModel.soft_delete(blueprint_id):
        return jsonify({'success': False, 'message': '藍圖不存在'}), 404
    return jsonify({'success': True})


# ═══════════════════════════════════════════════════════════
#  製造藍圖主檔（唯讀，來自 API 同步）
#
#  這一段跟上面的玩家名冊 CRUD 是不同性質的資料 —— 見檔頭說明。
#  唯讀且內容是公開遊戲資料，所以只要求登入（比照 /item/*），
#  不限後台角色：玩家端的藍圖自動完成需要打這裡。
# ═══════════════════════════════════════════════════════════


def _my_registered_uuids() -> set:
    """玩家 token：這個玩家已登記的主檔 uuid；不是玩家 token（後台）回空集合。"""
    from flask_jwt_extended import get_jwt, get_jwt_identity

    from src.models.player import Player
    from src.permissions import PLAYER_CLAIM

    if not get_jwt().get(PLAYER_CLAIM):
        return set()
    identity = get_jwt_identity() or ''
    scid = identity.split(':', 1)[1] if identity.startswith('player:') else ''
    player = Player.find_by_star_citizen_id(scid) if scid else None
    if not player:
        return set()
    return BlueprintModel.registered_uuids_for_player(str(player['_id']))


@app_blueprint.route('/master', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)   # 列表帶 q 是名稱搜尋（邊打邊查）
def list_master():
    """製造藍圖主檔列表。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,           type: string, description: "名稱關鍵字（中英文都比對）"}
      - {in: query, name: output_type, type: string, description: "依產出物類型過濾（見 /blueprint/master/types），可重複帶多個"}
      - {in: query, name: available,   type: integer, description: "1 = 只看預設就能用的（不需解鎖任務）；0 = 不列預設就能用的"}
      - {in: query, name: missing_zh,  type: integer, description: "1 = 只看沒有中文名稱的"}
      - {in: query, name: has_missions, type: integer, description: "1 = 只看有任務會給的（需任務解鎖）"}
      - {in: query, name: player_visible, type: integer, description: "後台用：1 = 只看玩家頁面顯示的、0 = 只看不顯示的（玩家 token 一律只看得到顯示的）"}
      - {in: query, name: unregistered, type: integer, description: "玩家 token 用：1 = 不列自己已登記的藍圖（後台 token 忽略）"}
      - {in: query, name: limit,       type: integer, default: 50, description: "最多 200"}
      - {in: query, name: offset,      type: integer, default: 0}
    responses:
      200:
        description: 成功
    """
    limit, offset = paging(MAX_LIMIT)
    hide = not viewer_sees_hidden()
    sort_by, sort_dir = sort_args(request.args)
    meta: dict = {}
    rows, total = BlueprintMaster.list_all(
        limit=limit, offset=offset, sort_by=sort_by, sort_dir=sort_dir, meta=meta,
        output_type=[t.strip() for t in request.args.getlist('output_type') if t.strip()],
        available_only=request.args.get('available') == '1',
        exclude_available=request.args.get('available') == '0',
        query=(request.args.get('q') or '').strip(),
        missing_zh=request.args.get('missing_zh') == '1',
        only_ids=(Mission.blueprint_uuids_with_missions(visible_only=hide)
                  if request.args.get('has_missions') == '1' else None),
        exclude_ids=(_my_registered_uuids() if request.args.get('unregistered') == '1' else None),
        visible_only=hide,
        visibility=None if hide else visibility_arg(request.args),
    )
    # 每張藍圖有幾個任務會給（任務資料庫反查，見 src/models/mission.py）
    counts = Mission.counts_for_blueprints([r['_id'] for r in rows], visible_only=hide)
    for r in rows:
        r['mission_count'] = counts.get(r['_id'], 0)
    # match：loose＝照「字首」規則找不到，放寬成任意位置才找到的（前端會提示）
    return jsonify({'success': True, 'data': rows, 'total': total,
                    'limit': limit, 'offset': offset, 'match': meta.get('match', '')})


@app_blueprint.route('/master/dismantle-materials', methods=['GET'])
@public_api
def master_dismantle_materials():
    """拆解回收會拿到的所有材料名稱（倉庫「拆解材料」篩選的選項）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': BlueprintMaster.dismantle_materials(visible_only=not viewer_sees_hidden())})


@app_blueprint.route('/master/dismantle-items', methods=['GET'])
@public_api
def master_dismantle_items():
    """拆解後會回收所選材料的物品：`{物品 uuid: [符合的拆解回收]}`（倉庫「拆解材料」篩選物品庫存／庫存紀錄用）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: material, type: string, required: true, description: "材料名稱，可重複帶多個（取聯集）"}
    responses:
      200:
        description: 成功
    """
    materials = [m.strip() for m in request.args.getlist('material') if m.strip()][:50]
    return jsonify({'success': True, 'data': BlueprintMaster.dismantle_by_item(materials,
                                                                               visible_only=not viewer_sees_hidden())})


@app_blueprint.route('/master/by-material', methods=['GET'])
@public_api
def master_by_material():
    """用到這種材料（礦物）的藍圖（玩家頁「資料庫 › 礦物」展開的「用在哪些藍圖」）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: material, type: string, required: true, description: "材料名稱，可重複帶多個（取聯集）；Iron (Ore)、Raw Ice 這種礦物名稱也可以，會去掉後綴比對"}
    responses:
      200:
        description: 成功，每筆附 hits（符合的材料與用量）、mission_count
    """
    materials = [m.strip() for m in request.args.getlist('material') if m.strip()][:20]
    hide = not viewer_sees_hidden()
    rows = BlueprintMaster.by_material(materials, visible_only=hide)
    counts = Mission.counts_for_blueprints([r['_id'] for r in rows], visible_only=hide)
    for r in rows:
        r['mission_count'] = counts.get(r['_id'], 0)
    return jsonify({'success': True, 'data': rows})


@app_blueprint.route('/master/search', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)
def search_master():
    """藍圖名稱搜尋（給前端 autocomplete 用，中英文都比對）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,     type: string,  required: true}
      - {in: query, name: limit, type: integer, default: 25, description: "最多 50"}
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
    return jsonify({'success': True,
                    'data': BlueprintMaster.search(query, limit=min(limit, 50),
                                                   visible_only=not viewer_sees_hidden())})


@app_blueprint.route('/master/types', methods=['GET'])
@public_api
def master_output_types():
    """所有產出物類型（前端篩選下拉用）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: with_sub, type: integer, description: "1＝連子類型一起回：[{type, sub_types}]（output_type 篩選值可用「類型/子類型」）"}
    responses:
      200:
        description: 成功
    """
    if request.args.get('with_sub') == '1':
        return jsonify({'success': True, 'data': BlueprintMaster.output_type_tree(visible_only=not viewer_sees_hidden())})
    return jsonify({'success': True, 'data': BlueprintMaster.output_types(visible_only=not viewer_sees_hidden())})


@app_blueprint.route('/master/for-item/<item_uuid>', methods=['GET'])
@public_api
def master_for_item(item_uuid):
    """做出這個物品的所有配方（物品詳細頁的「怎麼做出來」）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: item_uuid, type: string, required: true, description: "item_master 的 uuid"}
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True,
                    'data': BlueprintMaster.for_output_item(item_uuid)})


@app_blueprint.route('/holders', methods=['GET'])
@jwt_required()
def blueprint_holders():
    """誰登記了這張藍圖（藍圖版的 /inventory/where）。

    這是**玩家名冊**的跨玩家查詢，不是主檔 —— 回傳的是「公會裡哪些人
    說自己有這張圖」。公會成員互查是刻意提供的功能，所以只要求登入。

    回應不含玩家的 `notes`（那是寫給自己的備註）。

    output_type／player_id 是「查詢 › 持有藍圖」分欄位自動完成版加的：
    「藍圖類型」欄位選了就換算成一組 blueprint_uuid（見
    BlueprintMaster.uuids_of_type()）；「玩家id」「玩家暱稱」欄位選了就是
    對方的遊戲ID，兩者都轉成 Blueprint.find_holders() 的參數、AND 篩選，
    q 不受影響、可以跟這兩個一起用（q 篩名稱，這兩個篩類型／持有者）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,           type: string,  description: "藍圖名稱的一部分；留空 = 全部"}
      - {in: query, name: output_type, type: string,  description: "精確藍圖類型，可重複帶多個（「藍圖類型」欄位多選）"}
      - {in: query, name: player_id,   type: array, items: {type: string}, description: "玩家遊戲ID，可重複帶多個（取聯集）"}
      - {in: query, name: material,    type: array, items: {type: string}, description: "用到這些材料的（取聯集，選項見 /blueprint/holders/facets）"}
      - {in: query, name: has_missions, type: integer, description: "1＝有任務可以解鎖、0＝沒有"}
      - {in: query, name: discord,     type: integer, description: "1＝只看有公開 Discord 的玩家"}
      - {in: query, name: mine,        type: integer, description: "1＝只看我有的、0＝只看我沒有的（玩家 token）"}
      - {in: query, name: holders_min, type: integer, description: "持有人數下限（holders_max 上限）"}
      - {in: query, name: limit,       type: integer, default: 50, description: "最多 200 組"}
    responses:
      200:
        description: 成功
    """
    limit, _ = paging(MAX_LIMIT)
    # 「藍圖類型」可多選：重複帶 output_type，取聯集
    output_types = [t.strip() for t in request.args.getlist('output_type') if t.strip()]

    blueprint_uuids = None
    if output_types:
        blueprint_uuids = BlueprintMaster.uuids_of_type(output_types)
    materials = multi_arg('material')[:50]
    has_missions = request.args.get('has_missions')
    if materials or has_missions in ('0', '1'):
        held = BlueprintModel.held_uuids()
        if materials:
            held = BlueprintMaster.uuids_using(held, materials)
        if has_missions in ('0', '1'):
            unlock = set(Mission.blueprint_uuids_with_missions(visible_only=not viewer_sees_hidden()))
            held = held & unlock if has_missions == '1' else held - unlock
        blueprint_uuids = [u for u in blueprint_uuids if u in held] if blueprint_uuids is not None else list(held)
    blueprint_uuids, exclude = split_mine(blueprint_uuids, _my_registered_uuids)
    who = holder_args()

    rows = BlueprintModel.find_holders(
        query=(request.args.get('q') or '').strip(), limit=limit,
        blueprint_uuids=blueprint_uuids, exclude_uuids=exclude,
        player_scid=who['player_scid'], holders=who['holders'])
    return jsonify({'success': True, 'data': rows, 'total': len(rows)})


@app_blueprint.route('/holders/facets', methods=['GET'])
@jwt_required()
def blueprint_holder_facets():
    """「查詢 › 持有藍圖」的篩選選項：有人登記的藍圖用到的材料。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {materials: [名稱]}"
    """
    return jsonify({'success': True, 'data': {'materials': BlueprintMaster.materials(BlueprintModel.held_uuids())}})


@app_blueprint.route('/master/<blueprint_uuid>/quality', methods=['GET'])
@public_api
@limiter.limit(HEAVY_LIMIT)
def get_master_quality(blueprint_uuid):
    """藍圖的品質試算資料：每個部位放什麼材料、最低品質、品質 0–1000 對哪些屬性加成多少。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: blueprint_uuid, type: string, required: true}
    responses:
      200:
        description: "data: {slots: [{key, name, name_zh, modifiers: [...], options: [...]}], craft_time_seconds}"
      404:
        description: 這張藍圖沒有品質資料（或還沒同步）
    """
    from src.models import blueprint_quality
    doc = blueprint_quality.get(blueprint_uuid)
    if not doc:
        return jsonify({'success': False, 'message': '這張藍圖還沒有品質資料（等下一次「藍圖」同步）'}), 404
    return jsonify({'success': True, 'data': doc})


@app_blueprint.route('/master/<blueprint_uuid>', methods=['GET'])
@public_api
def get_master(blueprint_uuid):
    """單一藍圖的完整配方（ingredients / dismantle_returns / 產出物）。
    ---
    tags: [Blueprint]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: blueprint_uuid, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到藍圖
    """
    doc = BlueprintMaster.get(blueprint_uuid)
    if not doc:
        return jsonify({'success': False, 'message': '找不到藍圖'}), 404
    return jsonify({'success': True, 'data': doc})
