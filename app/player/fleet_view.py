"""艦隊（玩家擁有的船／載具）：/player/fleet*、/player/fleet/holders。

從 app/player/view.py 拆出來（優化檢查 C5），路由仍然掛在同一個 Blueprint `app_player` 上：
網址、端點名稱（app_player.<函式名>）、權限都跟原本一樣。由 view.py 最後面 import 進來註冊。
"""

from flask import jsonify, request

from app._holders import holder_args, split_mine
from app._vehicle_filter import vehicle_filter_args, vehicle_id_limits
from src.limiter import limiter
from src.models.inventory import StockError
from src.models.fleet import MAX_QUANTITY as FLEET_MAX_QUANTITY, TAG_PRESETS, TAGS_PER_UNIT, TAG_MAX_LEN, Fleet, clamp_quantity
from src.models import fleet_import
from src.models.item import VehicleMaster
from src.models.log import Log

from app.player.view import (  # noqa: E402
    app_player, parse_bulk_uuids, player_required, _self_player_doc,
)


# ═══════════════════════════════════════════════════════════
#  艦隊（玩家擁有的船／載具）—— 玩家自助
# ═══════════════════════════════════════════════════════════
#
# 跟藍圖自助區塊（app/player/blueprint_view.py）同一套規則：只能登記 vehicle_master 裡存在的 uuid、
# 名稱一律取自主檔（不接受 client 傳來的名稱，否則「誰有這艘船」會因為
# 拼法不同分成好幾組）、只能動自己的資料。

#: 一次批量登記的上限（畫面一頁最多 200 筆，理由同 MAX_BULK_BLUEPRINTS）
MAX_BULK_VEHICLES = 200


@app_player.route('/fleet', methods=['GET'])
@player_required
def list_my_fleet():
    """自己的艦隊，每筆帶 quantity 與 `vehicle`（主檔摘要：尺寸／類型／廠商／角色）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功（另帶 max_quantity 給前端的數量輸入框用）
    """
    from src.models import uex_vehicle_price
    player = _self_player_doc()
    rows = Fleet.find_for_player(player['_id'])
    # 每艘船附遊戲內最低購買價／租船價（vehicle.uex_price；官網美金價是 vehicle.msrp）
    uex_vehicle_price.attach_summaries(rows, key='vehicle_uuid', target='vehicle')
    # 遊戲幣總價用自己選的購買地點（auec_terminal）：auec_price／auec_at＝那裡目前的價格與地點；那裡不再賣了就是 None（前端退回最低價）
    chosen = uex_vehicle_price.buy_prices_at({r['vehicle_uuid']: r['auec_terminal'] for r in rows
                                              if r.get('auec_terminal') and r.get('vehicle_uuid')})
    for r in rows:
        picked = (chosen.get(r.get('vehicle_uuid')) if r.get('auec_terminal') else None) or {}
        r['auec_price'], r['auec_at'] = picked.get('price'), picked.get('buy_at')
    # 維克洛可換、官網商店販售中、有借用船、有貨物網格／配裝資料（vehicle.features，跟資料庫 › 艦船同一套條件）
    from src.models import vehicle_features
    vehicle_features.attach(rows)
    return jsonify({'success': True, 'data': rows, 'max_quantity': FLEET_MAX_QUANTITY,
                    # 每艘標籤：內建選項（遊戲幣、現金）與上限，自訂的標籤從自己用過的彙整（前端）
                    'tag_presets': list(TAG_PRESETS), 'tags_per_unit': TAGS_PER_UNIT, 'tag_max_len': TAG_MAX_LEN})


@app_player.route('/fleet/bulk', methods=['POST'])
@player_required
@limiter.limit('20 per minute')
def add_my_fleet_bulk():
    """一次登記多款船／載具（畫面上勾選後送出）。已登記過的款式會跳過
    （要加艘數請改「我的艦隊」裡的數量）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [vehicle_uuids]
          properties:
            vehicle_uuids: {type: array, items: {type: string}, description: "載具主檔 uuid，最多 200 筆"}
            quantity:      {type: integer, description: "每款登記幾艘（預設 1，上限 99）"}
            tags:          {type: array, items: {type: string}, description: "選填：每一艘都加上的標籤（每個最多 20 字、最多 8 個）"}
    responses:
      200:
        description: 成功（含 added / skipped / not_found 統計）
      400:
        description: 沒有帶 uuid、或超過單次上限
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    # 檢查上限（先看原始長度）、單筆長度、去重：規則與理由見 parse_bulk_uuids（app/player/view.py）
    uuids = parse_bulk_uuids(data.get('vehicle_uuids'), MAX_BULK_VEHICLES,
                             '請先勾選要登記的船／載具。', '款')

    masters = VehicleMaster.by_ids(uuids)
    items = [{'uuid': u, 'name': masters[u].get('name')}
             for u in uuids if (masters.get(u) or {}).get('name')]
    not_found = [u for u in uuids if not (masters.get(u) or {}).get('name')]

    try:
        result = Fleet.bulk_create_for_player(player['_id'], items,
                                              quantity=clamp_quantity(data.get('quantity'), 1), tags=data.get('tags'))
    except ValueError as exc:
        raise StockError(str(exc))

    Log.create(f'player:{player.get("star_citizen_id")}', 'bulk_add_fleet',
               f'批量登記艦隊：新增 {len(result["added"])} 款、'
               f'跳過 {len(result["skipped"])} 款、主檔查不到 {len(not_found)} 款',
               success=True)

    return jsonify({
        'success': True,
        'added': len(result['added']),
        'skipped': len(result['skipped']),
        'not_found': len(not_found),
        'added_uuids': result['added'],
    })


@app_player.route('/fleet/import', methods=['POST'])
@player_required
@limiter.limit('30 per minute')
def import_my_fleet():
    """「艦隊 › JSON 匯入」：匯入 HangarXPLOR 匯出的機庫船單（規則見 src/models/fleet_import.py）。

    先帶 apply=false 拿預覽（每款船匯入幾艘、現有、匯入後、自訂名稱、對不到的），
    確認後再帶 apply=true 寫入。重複匯入同一份不會越加越多（數量取較大值）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [ships]
          properties:
            ships: {type: array, description: "HangarXPLOR 的 shiplist.json 內容（最多 1000 艘）"}
            apply: {type: boolean, description: "false＝只預覽（預設）；true＝寫入"}
    responses:
      200:
        description: "預覽：data {rows, unmatched, total}；寫入：data {added, updated, unchanged, unmatched, ...}"
      400:
        description: 格式不對
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    try:
        if data.get('apply'):
            result = fleet_import.apply(player['_id'], data.get('ships'))
            Log.create(f'player:{player.get("star_citizen_id")}', 'import_fleet',
                       f'匯入機庫船單：新增 {result["added"]} 款、更新 {result["updated"]} 款、'
                       f'沒變 {result["unchanged"]} 款、對不到 {result["unmatched"]} 款', success=True)
        else:
            result = fleet_import.plan(player['_id'], data.get('ships'))
    except fleet_import.FleetImportError as err:
        raise StockError(str(err))
    return jsonify({'success': True, 'data': result, 'max_items': fleet_import.MAX_IMPORT_ITEMS})


@app_player.route('/fleet/<fleet_id>', methods=['PUT'])
@player_required
def update_my_fleet(fleet_id):
    """改自己某筆艦隊登記的數量／備註／配件網址／每艘的區別名稱（只能改自己的）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            quantity: {type: integer, description: "1～99"}
            notes:    {type: string}
            loadout_links:
              type: array
              description: "配件網址（erkul.games 的分享代碼如 abcd1234，或完整網址），整份取代，空陣列 = 清掉；最多 10 條，會公開給其他玩家看"
              items:
                type: object
                properties:
                  label: {type: string, description: "選填，最多 50 字"}
                  url:   {type: string, description: "erkul 分享代碼（補成 https://erkul.games/s/<代碼>）或 http(s) 網址"}
            unit_names:
              type: array
              description: "每艘船的區別名稱（第 i 個對應第 i 艘，空字串 = 沒取名），整份取代；每個最多 50 字，只有自己看得到"
              items: {type: string}
            unit_loadout:
              type: object
              description: "只設定某一艘的配件網址（整筆的 loadout_links 會重算成所有艘的合併）"
              properties:
                unit:  {type: integer, description: "第幾艘（1 起算）"}
                links: {type: array, items: {type: object}, description: "同 loadout_links 的格式，空陣列 = 清掉這艘的"}
            auec_terminal: {type: string, description: "遊戲幣總價用哪個購買地點的價格（GET /item/vehicles/<uuid>/prices 的 terminal.id），空字串＝用最低價"}
            unit_tags:
              type: array
              description: "每艘的標籤（第 i 個對應第 i 艘，[] = 沒有），整份取代；內建「遊戲幣」「現金」，也可以自訂（每個最多 20 字、每艘最多 8 個），只有自己看得到"
              items: {type: array, items: {type: string}}
    responses:
      200:
        description: 成功
      400:
        description: 格式錯誤
      404:
        description: 找不到（或不是自己的）
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    if not any(k in data for k in ('quantity', 'notes', 'loadout_links', 'unit_names', 'unit_loadout', 'unit_tags',
                                   'auec_terminal')):
        raise StockError('沒有要更新的欄位。')
    try:
        ok = Fleet.update_for_player(
            fleet_id, player['_id'],
            quantity=data.get('quantity') if 'quantity' in data else None,
            notes=data.get('notes') if 'notes' in data else None,
            loadout_links=data.get('loadout_links') if 'loadout_links' in data else None,
            unit_names=data.get('unit_names') if 'unit_names' in data else None,
            unit_loadout=data.get('unit_loadout') if 'unit_loadout' in data else None,
            unit_tags=data.get('unit_tags') if 'unit_tags' in data else None,
            auec_terminal=(data.get('auec_terminal') or '') if 'auec_terminal' in data else None)
    except ValueError as exc:
        raise StockError(str(exc))
    if not ok:
        return jsonify({'success': False, 'message': '找不到這筆艦隊紀錄'}), 404
    return jsonify({'success': True})


@app_player.route('/fleet/tags', methods=['POST'])
@player_required
@limiter.limit('60 per minute')
def batch_tag_my_fleet():
    """艦長室「勾選設定標籤」：勾選的幾筆艦隊登記，每一艘都加上或移除同一個標籤（其他標籤不動，只能動自己的）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [ids, tag, action]
          properties:
            ids:    {type: array, items: {type: string}, description: "艦隊登記的 _id"}
            tag:    {type: string, description: "標籤（最多 20 字）"}
            action: {type: string, enum: [add, remove]}
    responses:
      200:
        description: "成功：data {updated: 改到幾筆, full: 標籤已滿沒加上的艘數, unit_tags: {登記 id: 每艘標籤}}"
      400:
        description: 格式錯誤
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    try:
        result = Fleet.batch_tag_for_player(player['_id'], data.get('ids'), data.get('tag'), data.get('action'))
    except ValueError as exc:
        raise StockError(str(exc))
    return jsonify({'success': True, 'data': result})


@app_player.route('/fleet/<fleet_id>/units/<int:unit>', methods=['DELETE'])
@player_required
def delete_my_fleet_unit(fleet_id, unit):
    """同款船有好幾艘時刪掉其中一艘（第 unit 艘，1 起算）：數量減 1，那艘的區別名稱／配件網址一起拿掉。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
      400:
        description: 只剩 1 艘（請刪整筆）或沒有這一艘
      404:
        description: 找不到（或不是自己的）
    """
    player = _self_player_doc()
    try:
        ok = Fleet.remove_unit(fleet_id, player['_id'], unit)
    except ValueError as exc:
        raise StockError(str(exc))
    if not ok:
        return jsonify({'success': False, 'message': '找不到這筆艦隊紀錄'}), 404
    return jsonify({'success': True})


@app_player.route('/fleet/<fleet_id>', methods=['DELETE'])
@player_required
def delete_my_fleet(fleet_id):
    """刪除自己名下的一筆艦隊登記（軟刪除；其他人的即使猜到 id 也刪不掉）。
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
    if not Fleet.soft_delete(fleet_id, player['_id']):
        return jsonify({'success': False, 'message': '找不到這筆艦隊紀錄'}), 404
    return jsonify({'success': True})


@app_player.route('/fleet/holders', methods=['GET'])
@player_required
def fleet_holders():
    """「查詢 › 持有船艦」：誰有哪款船，同一款的持有者聚成一組。

    公會成員互查是功能需求（比照 /blueprint/holders、/inventory/search），
    所以任何登入玩家都能查別人的艦隊；不回 notes，Discord 只給本人勾了公開的。
    條件全部留空則列出全公會的登記。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q,            type: string, description: "船名關鍵字"}
      - {in: query, name: vehicle_id,   type: string, description: "指定一款載具（主檔 uuid）"}
      - {in: query, name: type,              type: string, description: "ship／ground／gravlev，可多選"}
      - {in: query, name: size_class,        type: integer, description: "尺寸，可多選"}
      - {in: query, name: manufacturer_code, type: string, description: "廠商代碼，可多選"}
      - {in: query, name: role,              type: string, description: "角色，可多選"}
      - {in: query, name: career,            type: string, description: "career，可多選"}
      - {in: query, name: acquire,           type: array, items: {type: string}, description: "buy／rent／wikelo／store，同 /item/vehicles"}
      - {in: query, name: feature,           type: array, items: {type: string}, description: "loaner／cargo_grid／loadout，同 /item/vehicles"}
      - {in: query, name: scu_min,           type: number, description: "貨艙下限（scu_max 上限）；價格同理：usd_min、auec_min、rent_min"}
      - {in: query, name: unit_name,         type: string, description: "識別名稱關鍵字"}
      - {in: query, name: has_links,         type: integer, description: "1＝只看有公開配件網址的"}
      - {in: query, name: player_id,    type: array, items: {type: string}, description: "玩家遊戲ID（star_citizen_id），可重複帶多個"}
      - {in: query, name: discord,     type: integer, description: "1＝只看有公開 Discord 的玩家"}
      - {in: query, name: mine,        type: integer, description: "1＝只看我有的、0＝只看我沒有的（玩家 token）"}
      - {in: query, name: holders_min, type: integer, description: "持有人數下限（holders_max 上限）"}
      - {in: query, name: qty_min,     type: integer, description: "總艘數下限（qty_max 上限）"}
      - {in: query, name: limit,        type: integer, default: 100}
    responses:
      200:
        description: 成功
    """
    vf = vehicle_filter_args()
    vehicle_uuids = VehicleMaster.ids_matching_filter(
        ids=vehicle_id_limits(vf['acquire'], vf['auec'], vf['rent'], vf['features']), ranges=vf['ranges'],
        query=(request.args.get('q') or '').strip(),
        types=request.args.getlist('type'),
        size_classes=request.args.getlist('size_class'),
        manufacturer_codes=request.args.getlist('manufacturer_code'),
        roles=request.args.getlist('role'),
        careers=request.args.getlist('career'),
    )
    # vehicle_id：「船艦名稱」欄位從候選清單選定的那一款（精確比對 uuid，
    # 不用名稱中綴——選了「Cutlass Black」不該連「Cutlass Black Best In Show」
    # 一起撈出來）。跟其他條件一樣是 AND。
    vehicle_id = (request.args.get('vehicle_id') or '').strip()
    if vehicle_id:
        vehicle_uuids = ([vehicle_id] if vehicle_uuids is None
                         else [u for u in vehicle_uuids if u == vehicle_id])
    try:
        limit = int(request.args.get('limit', 100))
    except ValueError:
        limit = 100
    vehicle_uuids, exclude = split_mine(vehicle_uuids, lambda: [
        r['vehicle_uuid'] for r in Fleet.find_for_player(_self_player_doc()['_id']) if r.get('vehicle_uuid')])
    groups = Fleet.find_holders(vehicle_uuids=vehicle_uuids, exclude_uuids=exclude, limit=limit,
                                unit_name=(request.args.get('unit_name') or '').strip()[:60],
                                has_loadout=request.args.get('has_links') == '1', **holder_args())
    return jsonify({'success': True, 'data': groups})
