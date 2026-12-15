"""玩家自助藍圖名冊：/player/blueprints、/player/blueprints/bulk、/player/blueprints/<id>。

從 app/player/view.py 拆出來（優化檢查 C5），路由仍然掛在同一個 Blueprint `app_player` 上：
網址、端點名稱（app_player.<函式名>）、權限都跟原本一樣。由 view.py 最後面 import 進來註冊。
"""

from flask import jsonify, request

from src.limiter import limiter
from src.models.blueprint import (ACQUISITION_METHODS, DEFAULT_UNLOCK_STATUS,
                                  UNLOCK_STATUSES, Blueprint as BlueprintModel)
from src.models.inventory import StockError
from src.models.item import BlueprintMaster
from src.models.log import Log
from src.models.mission import Mission

from app.player.view import (  # noqa: E402
    app_player, player_required, _self_player_doc,
)


# ═══════════════════════════════════════════
#  玩家自助藍圖名冊（需玩家登入，只能動自己的藍圖）
#  跟 app/blueprint/view.py 共用 src/models/blueprint.py，差別是這裡
#  player_id 一律強制是呼叫者自己，不用 player_id 參數讓玩家亂填。
# ═══════════════════════════════════════════

@app_player.route('/blueprints', methods=['GET'])
@player_required
def list_my_blueprints():
    """我擁有的藍圖清單。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    player = _self_player_doc()
    # limit 要蓋過 find_all 的預設 500：那個上限是為了「列出全部玩家的藍圖」
    # 才存在的，套到「單一玩家自己的清單」上會出事 —— 遊戲主檔有 1,600+ 張，
    # 登記超過 500 張的玩家會拿到被截斷的清單，而批量登記頁靠這支端點判斷
    # 「哪些已登記」，於是已登記的圖會顯示成可勾選（畫面說謊）。
    rows = BlueprintModel.find_all(player_id=player['_id'],
                                   limit=BlueprintModel.PLAYER_MAX)

    # 有連到主檔的補上遊戲資料（產出物、製作時間、材料數）。
    # 一次 $in 批次查，不要逐筆 find_one —— 玩家可能登記幾十張藍圖。
    uuids = [r['blueprint_uuid'] for r in rows if r.get('blueprint_uuid')]
    masters = {}
    if uuids:
        for doc in BlueprintMaster._col().find(
                {'_id': {'$in': uuids}}, BlueprintMaster.PROJECTION):
            masters[doc['_id']] = doc
    # 會給這張藍圖的任務數（玩家頁藍圖名稱可以點開看解鎖任務，0 就不做成連結）
    mission_counts = Mission.counts_for_blueprints(uuids)

    for row in rows:
        master = masters.get(row.get('blueprint_uuid'))
        row['master'] = {
            'name': master.get('name'),
            'name_zh': master.get('name_zh'),
            'output_type': master.get('output_type'),
            'output_type_label': master.get('output_type_label'),
            'craft_time_label': master.get('craft_time_label'),
            'craft_time_seconds': master.get('craft_time_seconds'),
            'ingredient_count': master.get('ingredient_count'),
            'is_available_by_default': master.get('is_available_by_default'),
            'is_current': master.get('is_current'),
            'mission_count': mission_counts.get(row.get('blueprint_uuid'), 0),
        } if master else None

    return jsonify({
        'success': True,
        'data': rows,
        'acquisition_methods': ACQUISITION_METHODS,
        'unlock_statuses': UNLOCK_STATUSES,
    })


@app_player.route('/blueprints', methods=['POST'])
@player_required
def add_my_blueprint():
    """登記自己擁有／解鎖的一張藍圖。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [blueprint_uuid]
          properties:
            blueprint_uuid:         {type: string, description: "藍圖主檔 uuid，從 /blueprint/master/search 選出來的。必填"}
            notes:                  {type: string}
            acquisition_method:     {type: string}
            acquisition_location:   {type: string}
    responses:
      200:
        description: 成功
      400:
        description: 參數錯誤（沒帶 blueprint_uuid，或該 uuid 不在主檔裡）
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    blueprint_uuid = (data.get('blueprint_uuid') or '').strip()

    # 玩家端**只能**登記主檔裡存在的藍圖，不接受自由輸入的名稱。
    #
    # 為什麼要這樣限制：同一張藍圖如果每個人自己打字，就會出現
    # 「Omnisky III」「omnisky 3」「奧姆尼斯基3」好幾種寫法，
    # 「誰有這張圖」（/blueprint/holders）就分不成同一組，整個查詢功能失效。
    #
    # ⚠️ 這讓藍圖主檔變成硬依賴 —— 主檔沒同步過的話玩家什麼都登記不了。
    #    前端會在主檔為空時顯示提示，而不是給一個永遠搜不到東西的輸入框。
    #    後台（app/blueprint/view.py）仍可自由輸入，當作例外處理的逃生門。
    if not blueprint_uuid:
        raise StockError('請從清單中選擇藍圖（不接受自行輸入名稱）。')

    master = BlueprintMaster.get(blueprint_uuid)
    if not master:
        raise StockError('找不到這張藍圖，請重新從清單選擇。')

    # 名稱一律以主檔為準，不看 client 傳什麼
    name = master.get('name') or ''
    if not name:
        raise StockError('這張藍圖在主檔裡沒有名稱，請聯絡管理員。')

    blueprint_id = BlueprintModel.create(
        name=name,
        player_id=player['_id'],
        acquisition_method=(data.get('acquisition_method') or '').strip(),
        acquisition_location=(data.get('acquisition_location') or '').strip(),
        # 狀態刻意**不看** client 傳什麼，一律寫死。
        #
        # 玩家端「登記」的語意就是「我有這張圖」，所以沒有其他狀態可選 ——
        # 前端也已經不顯示狀態欄位。但只做在前端等於沒做：直接打 API 帶
        # {"unlock_status": "locked"} 就能讓自己從「誰有這張藍圖」的結果裡
        # 消失（HOLDER_HIDDEN_STATUSES 會濾掉 locked），或帶 "unlocked"
        # 誤導別人來問。要改狀態一律走後台 PUT /blueprint/<id>。
        unlock_status=DEFAULT_UNLOCK_STATUS,
        notes=(data.get('notes') or '').strip(),
        blueprint_uuid=blueprint_uuid,
    )
    return jsonify({'success': True, 'id': blueprint_id}), 201


#: 一次批量登記的上限。
#
#  1,600+ 張主檔全勾起來送出並不是合理操作（畫面一頁最多 200 筆），
#  而沒有上限的話一個請求就能塞爆 insert_many 與回應大小。
MAX_BULK_BLUEPRINTS = 200


@app_player.route('/blueprints/bulk', methods=['POST'])
@player_required
@limiter.limit('20 per minute')
def add_my_blueprints_bulk():
    """一次登記多張藍圖（畫面上勾選後送出）。

    跟單筆登記同樣的規則：只能登記主檔裡存在的 uuid、名稱一律取自主檔、
    狀態一律寫死。已經登記過的會被**跳過**而不是新增第二筆 —— 回應會分別
    列出實際新增與跳過的數量，讓畫面能誠實說「新增 12 張、跳過 3 張」。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [blueprint_uuids]
          properties:
            blueprint_uuids:      {type: array, items: {type: string}, description: "主檔 uuid 清單，最多 200 筆"}
            acquisition_method:   {type: string}
            acquisition_location: {type: string}
            notes:                {type: string}
    responses:
      200:
        description: 成功（含 added / skipped / not_found 統計）
      400:
        description: 沒有帶 uuid、或超過單次上限
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    raw = data.get('blueprint_uuids')
    if not isinstance(raw, list) or not raw:
        raise StockError('請先勾選要登記的藍圖。')

    # ⚠️ 先看**原始長度**再做任何逐項處理。
    #
    # 舊版是「去重後才檢查上限」，所以 `['bp-1'] * 1500000` 這種 body
    # （12MB，還在 MAX_CONTENT_LENGTH 16MB 之內）會先跑完 150 萬次
    # str()/strip() 與一次 dict.fromkeys 才被擋下 —— 實測單一請求峰值
    # 多吃 114MB 記憶體、耗時 1 秒，而限速是 20 次/分鐘，一個帳號就能
    # 讓 gunicorn worker 反覆配置 GB 級記憶體。
    if len(raw) > MAX_BULK_BLUEPRINTS:
        raise StockError(f'一次最多只能登記 {MAX_BULK_BLUEPRINTS} 張，'
                         f'這次送出了 {len(raw)} 筆。')

    # uuid 是 36 字元的 GUID，給到 64 已經很寬鬆。不設上限的話 200 筆
    # 超長字串會組出超過 Mongo 16MB 命令上限的 $in 查詢 → DocumentTooLarge
    # → 未攔截的 500（StockError 之外的例外都是 500）。
    uuids = [u for u in (str(item).strip() for item in raw)
             if u and len(u) <= 64]
    # 去重後才算「實際要處理幾筆」，跟畫面上的「已選 N 張」一致
    uuids = list(dict.fromkeys(uuids))

    # 一次 $in 批次查主檔，順便拿到名稱（不接受 client 傳來的名稱）
    names = BlueprintMaster.names_by_ids(uuids)
    items = [{'uuid': uuid, 'name': (names.get(uuid) or {}).get('name') or ''}
             for uuid in uuids if (names.get(uuid) or {}).get('name')]
    not_found = [uuid for uuid in uuids
                 if not (names.get(uuid) or {}).get('name')]

    result = BlueprintModel.bulk_create_for_player(
        player['_id'], items,
        acquisition_method=(data.get('acquisition_method') or '').strip(),
        acquisition_location=(data.get('acquisition_location') or '').strip(),
        notes=(data.get('notes') or '').strip(),
    )

    Log.create(f'player:{player.get("star_citizen_id")}', 'bulk_add_blueprints',
               f'批量登記藍圖：新增 {len(result["added"])} 張、'
               f'跳過 {len(result["skipped"])} 張、'
               f'主檔查不到 {len(not_found)} 張', success=True)

    return jsonify({
        'success': True,
        'added': len(result['added']),
        'skipped': len(result['skipped']),
        'not_found': len(not_found),
        'added_uuids': result['added'],
    })


@app_player.route('/blueprints/<blueprint_id>', methods=['DELETE'])
@player_required
def delete_my_blueprint(blueprint_id):
    """刪除自己名下的一筆藍圖紀錄（只能刪自己的，其他人的即使猜到 id 也刪不掉）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
      404:
        description: 找不到（或不是自己的）
    """
    player = _self_player_doc()
    if not BlueprintModel.soft_delete(blueprint_id, player_id=player['_id']):
        return jsonify({'success': False, 'message': '找不到這筆藍圖紀錄'}), 404
    return jsonify({'success': True})
