"""任務／勢力資料庫（唯讀）。

資料由 tasks/scdata_sync.py 從 Star Citizen Wiki API 同步而來（mission_master／
faction_master），本藍圖只讀不寫，詳見 src/models/mission.py。

跟 /blueprint/master、/mining/* 一樣是公開遊戲資料，只要求登入（後台與玩家
token 都可以）：玩家頁點藍圖名稱看「解鎖任務」要打 /mission/for-blueprint/<uuid>。
"""

from flask import Blueprint, jsonify, request

from app._holders import saved_only
from app._shared import paging, multi_arg
from src.limiter import HEAVY_LIMIT, SEARCH_LIMIT, limiter
from src.permissions import viewer_sees_hidden, visibility_arg, public_api

from src.models.follow import FOLLOWS
from src.models.sorting import sort_args
from src.models.mission import MAX_LIMIT, Faction, Mission

app_mission = Blueprint('app_mission', __name__)


@app_mission.route('/', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)   # 列表帶 q 是名稱搜尋（邊打邊查）
def list_missions():
    """任務列表（分頁）。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,             type: string,  description: "標題（中英文）／debug_name／發布者關鍵字"}
      - {in: query, name: reward_scope,  type: string,  description: "類型，可重複帶多個"}
      - {in: query, name: star_system,   type: string,  description: "星系，可重複帶多個"}
      - {in: query, name: faction_uuid,  type: string,  description: "勢力 uuid，可重複帶多個"}
      - {in: query, name: contract_scope, type: string, description: "任務板的合約範圍 Local／Regional／Global／Intra-System，可重複帶多個"}
      - {in: query, name: guild,         type: string,  description: "公會（勢力 uuid），可重複帶多個"}
      - {in: query, name: legality,      type: string,  description: "legal／illegal，可重複帶"}
      - {in: query, name: released,      type: string,  description: "發佈狀態：0 = 只看 Wiki 標記未發佈的、1 = 只看已發佈的（空＝全部）"}
      - {in: query, name: has_blueprints, type: integer, description: "1 = 只看會給藍圖的"}
      - {in: query, name: has_reward,    type: integer, description: "1 = 只看有固定報酬金額的"}
      - {in: query, name: rep_scope,     type: string,  description: "完成後給的聲望種類（reputation_gained.scope），可重複帶多個"}
      - {in: query, name: rep_min,       type: number,  description: "得到的聲望數量下限"}
      - {in: query, name: rep_max,       type: number,  description: "得到的聲望數量上限"}
      - {in: query, name: standing,      type: string,  description: "聲望門檻（階級名稱），可重複帶；__none__ = 沒有門檻"}
      - {in: query, name: followed,      type: integer, description: "玩家 token 用：1 = 只看自己關注的（後台 token、沒登入時忽略）"}
      - {in: query, name: missing_zh,    type: integer, description: "1 = 只看沒有中文標題的"}
      - {in: query, name: id,            type: string,  description: "指定單一任務 uuid（從別頁跳過來用）"}
      - {in: query, name: blueprint_uuid, type: string, description: "只看會給這張藍圖的任務"}
      - {in: query, name: player_visible, type: integer, description: "後台用：1 = 只看玩家頁面顯示的、0 = 只看不顯示的（玩家 token 一律只看得到顯示的）"}
      - {in: query, name: limit,         type: integer, default: 50, description: "最多 200"}
      - {in: query, name: offset,        type: integer, default: 0}
    responses:
      200:
        description: 成功
    """
    limit, offset = paging(MAX_LIMIT)
    sees_hidden = viewer_sees_hidden()
    sort_by, sort_dir = sort_args(request.args)
    meta: dict = {}
    rows, total = Mission.list_all(
        limit=limit, offset=offset, sort_by=sort_by, sort_dir=sort_dir, meta=meta,
        query=(request.args.get('q') or '').strip(),
        reward_scopes=multi_arg('reward_scope'),
        star_systems=multi_arg('star_system'),
        faction_uuids=multi_arg('faction_uuid'),
        contract_scopes=multi_arg('contract_scope'),
        guilds=multi_arg('guild'),
        legality=multi_arg('legality'),
        released=request.args.get('released') or '',
        has_blueprints=request.args.get('has_blueprints') == '1',
        has_reward=request.args.get('has_reward') == '1',
        rep_scopes=multi_arg('rep_scope'),
        rep_min=request.args.get('rep_min'),
        rep_max=request.args.get('rep_max'),
        standings=multi_arg('standing'),
        missing_zh=request.args.get('missing_zh') == '1',
        mission_id=(request.args.get('id') or '').strip(),
        blueprint_uuid=(request.args.get('blueprint_uuid') or '').strip(),
        only_ids=saved_only('followed', FOLLOWS, 'mission'),
        visible_only=not sees_hidden,
        visibility=visibility_arg(request.args) if sees_hidden else None,
    )
    # match：loose＝照「字首」規則找不到，放寬成任意位置才找到的（前端會提示）
    return jsonify({'success': True, 'data': rows, 'total': total,
                    'limit': limit, 'offset': offset, 'match': meta.get('match', '')})


@app_mission.route('/facets', methods=['GET'])
@public_api
@limiter.limit(HEAVY_LIMIT)
def mission_facets():
    """任務篩選下拉的選項：類型、星系、勢力（含任務數）。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': Mission.facets(visible_only=not viewer_sees_hidden())})


@app_mission.route('/for-blueprint/<blueprint_uuid>', methods=['GET'])
@public_api
def missions_for_blueprint(blueprint_uuid):
    """會給這張藍圖的任務（含掉落機率），玩家頁點藍圖名稱用。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: blueprint_uuid, type: string, required: true, description: "blueprint_master 的 uuid"}
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True,
                    'data': Mission.for_blueprint(blueprint_uuid, visible_only=not viewer_sees_hidden())})


@app_mission.route('/by-commodity', methods=['GET'])
@public_api
@limiter.limit('120 per minute')
def missions_for_commodity():
    """要運送這種商品／礦物的任務（礦物頁「用在哪些任務」）。
    ---
    tags: [Mission]
    parameters:
      - {in: query, name: name, type: string, required: true, description: "商品英文名稱，例如 Agricium"}
    responses:
      200:
        description: "data：任務簡要（同 /for-blueprint，沒有獎勵池），每筆多 haul：{name, min_amount, max_amount}"
    """
    return jsonify({'success': True, 'data': Mission.for_commodity(request.args.get('name', ''),
                                                                   visible_only=not viewer_sees_hidden())})


@app_mission.route('/factions', methods=['GET'])
@public_api
def list_factions():
    """全部勢力（不分頁，附任務數）。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': Faction.list_all(visible_only=not viewer_sees_hidden())})


@app_mission.route('/factions/ladders', methods=['GET'])
@public_api
def faction_ladders():
    """每個勢力的聲望階級（名稱＋門檻），玩家頁任務說明顯示「聲望門檻」用。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {faction_uuid: [{name, min_reputation}]}"
    """
    return jsonify({'success': True, 'data': Faction.ladders()})


@app_mission.route('/factions/<faction_id>/reputation', methods=['GET'])
@public_api
def faction_reputation(faction_id):
    """勢力的聲望階級，每一階要這個階級才能接的任務（玩家頁「任務 › 勢力聲望」）。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: faction_id, type: string, required: true}
    responses:
      200:
        description: "data: {faction, ranks: [{name, min_reputation, missions}], open, unmatched}"
      404:
        description: 找不到勢力
    """
    data = Faction.reputation(faction_id, visible_only=not viewer_sees_hidden())
    if not data:
        return jsonify({'success': False, 'message': '找不到勢力'}), 404
    return jsonify({'success': True, 'data': data})


@app_mission.route('/factions/<faction_id>', methods=['GET'])
@public_api
def get_faction(faction_id):
    """單一勢力＋它發布的任務。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: faction_id, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到勢力
    """
    doc = Faction.get(faction_id, visible_only=not viewer_sees_hidden())
    if not doc:
        return jsonify({'success': False, 'message': '找不到勢力'}), 404
    return jsonify({'success': True, 'data': doc})


@app_mission.route('/wikelo', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)
def list_wikelo_trades():
    """維克洛（Wikelo Emporium）的交易：需求物品與數量、獎勵、前置任務（同步項目「維克洛」）。
    ---
    tags: [Mission]
    parameters:
      - {in: query, name: q, type: string, description: 標題、需求或獎勵物品名稱（中英文）}
    responses:
      200:
        description: 成功
    """
    from src.models import wikelo
    rows = wikelo.list_all(request.args.get('q', '')[:100], visible_only=not viewer_sees_hidden())
    return jsonify({'success': True, 'data': rows, 'total': len(rows)})


@app_mission.route('/wikelo/index', methods=['GET'])
@public_api
def wikelo_index():
    """維克洛交易用到的物品 uuid 與獎勵名稱（物品／藍圖／艦船列決定要不要顯示「維克洛」按鈕）。
    ---
    tags: [Mission]
    responses:
      200:
        description: "{uuids: {uuid: {reward, requirement}}, names: {小寫獎勵名稱: 筆數}}"
    """
    from src.models import wikelo
    return jsonify({'success': True, 'data': wikelo.index(visible_only=not viewer_sees_hidden())})


@app_mission.route('/wikelo/by-item', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)
def wikelo_by_item():
    """某個物品（或藍圖產物、艦船）相關的維克洛交易：換得到它的、要交它的。
    ---
    tags: [Mission]
    parameters:
      - {in: query, name: uuid, type: string, description: 物品 uuid（可重複）}
      - {in: query, name: name, type: string, description: 獎勵名稱（艦船用，可重複）}
    responses:
      200:
        description: "{reward: [...], requirement: [...]}"
    """
    from src.models import wikelo
    uuids = [u.strip() for u in request.args.getlist('uuid') if u.strip()][:10]
    names = [n.strip() for n in request.args.getlist('name') if n.strip()][:10]
    return jsonify({'success': True, 'data': wikelo.for_item(uuids, names, visible_only=not viewer_sees_hidden())})


@app_mission.route('/wikelo/<trade_id>', methods=['GET'])
@public_api
@limiter.limit(SEARCH_LIMIT)
def get_wikelo_trade(trade_id):
    """單一維克洛交易。
    ---
    tags: [Mission]
    parameters:
      - {in: path, name: trade_id, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到
    """
    from src.models import wikelo
    doc = wikelo.get(trade_id, visible_only=not viewer_sees_hidden())
    if not doc:
        return jsonify({'success': False, 'message': '找不到維克洛交易'}), 404
    return jsonify({'success': True, 'data': doc})


@app_mission.route('/<mission_id>', methods=['GET'])
@public_api
def get_mission(mission_id):
    """單一任務。
    ---
    tags: [Mission]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: mission_id, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到任務
    """
    doc = Mission.get(mission_id, visible_only=not viewer_sees_hidden())
    if not doc:
        return jsonify({'success': False, 'message': '找不到任務'}), 404
    return jsonify({'success': True, 'data': doc})
