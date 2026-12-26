"""願望清單（玩家自己想買的物品、艦船、商品）：/player/wishlist*，見 src/models/wishlist.py。

路由掛在同一個 Blueprint `app_player` 上（由 view.py 最後面 import 進來註冊），只能動自己的資料。
"""

from flask import jsonify, request

from src.limiter import limiter
from src.models import wishlist
from src.models.inventory import StockError

from app.player.view import (  # noqa: E402
    app_player, player_required, _player_identity, _self_player_doc, _self_star_citizen_id,
)
from src.models.log import Log


@app_player.route('/wishlist', methods=['GET'])
@player_required
def list_my_wishlist():
    """自己的願望清單：每筆帶中文名稱、遊戲內最低買價（UEX）、艦船官網價，以及 aUEC／美金合計。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: keys, type: integer, description: "1＝只回 [{_id, kind, ref_id}]（各頁按鈕判斷已加入用，不查價格）"}
    responses:
      200:
        description: "{data: rows, totals: {auec, auec_missing, usd, usd_missing}}"
    """
    player = _self_player_doc()
    if request.args.get('keys') == '1':
        return jsonify({'success': True, 'data': wishlist.keys_for_player(player['_id'])})
    result = wishlist.list_for_player(player['_id'])
    return jsonify({'success': True, 'data': result['rows'], 'totals': result['totals']})


@app_player.route('/wishlist', methods=['POST'])
@player_required
@limiter.limit('60 per minute')
def add_my_wishlist():
    """加入願望清單（名稱取自主檔，不接受 client 傳的名稱）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          required: [kind, ref_id]
          properties:
            kind:     {type: string, enum: [item, vehicle, commodity]}
            ref_id:   {type: string, description: "物品／載具 uuid，或 UEX 商品 id"}
            quantity: {type: integer, description: "1～9999，預設 1"}
            note:     {type: string, description: "最多 200 字"}
    responses:
      201:
        description: "成功：data＝{_id, kind, ref_id}"
      400:
        description: 種類不對、找不到項目、已經在清單裡、超過上限
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    try:
        doc = wishlist.add(player['_id'], data.get('kind'), data.get('ref_id'),
                           data.get('quantity', 1), data.get('note', ''))
    except wishlist.WishlistError as err:
        raise StockError(str(err)) from err
    return jsonify({'success': True, 'data': {'_id': str(doc['_id']), 'kind': doc['kind'], 'ref_id': doc['ref_id']}}), 201


@app_player.route('/wishlist/<entry_id>', methods=['PUT'])
@player_required
def update_my_wishlist(entry_id):
    """改自己願望清單一筆的數量／備註。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          properties:
            quantity: {type: integer}
            note:     {type: string}
    responses:
      200:
        description: 成功
      404:
        description: 找不到（或不是自己的）
    """
    player = _self_player_doc()
    try:
        doc = wishlist.update(player['_id'], entry_id, request.get_json(silent=True) or {})
    except wishlist.WishlistError as err:
        raise StockError(str(err)) from err
    if doc is None:
        return jsonify({'success': False, 'message': '找不到這筆願望清單'}), 404
    return jsonify({'success': True, 'data': {'quantity': doc['quantity'], 'note': doc.get('note') or ''}})


@app_player.route('/wishlist/<entry_id>', methods=['DELETE'])
@player_required
def delete_my_wishlist(entry_id):
    """從自己的願望清單移除一筆（直接刪除）。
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
    if not wishlist.remove(player['_id'], entry_id):
        return jsonify({'success': False, 'message': '找不到這筆願望清單'}), 404
    return jsonify({'success': True})


@app_player.route('/wishlist/<entry_id>/purchase', methods=['POST'])
@player_required
@limiter.limit('60 per minute')
def purchase_my_wishlist(entry_id):
    """已購買：艦船登記進艦隊（加標籤、備註）、物品登記進個人倉庫（選地點）；清單扣掉買到的數量，買完就移出。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            quantity:  {type: integer, description: "買到幾個（預設全部）"}
            register:  {type: boolean, description: "要不要登記到艦隊／倉庫（預設要；商品沒有對應的登記）"}
            tags:      {type: array, items: {type: string}, description: "艦船：新的每一艘都加上的標籤"}
            note:      {type: string, description: "備註（艦船寫進艦隊備註、物品寫進倉庫紀錄；預設用願望清單的備註）"}
            location:  {type: string, description: "物品：放在哪個地點（必填）"}
            container: {type: string, description: "物品：容器（選填）"}
    responses:
      200:
        description: "{data: {registered: fleet|inventory|null, removed, remaining, quantity, fleet|inventory}}"
      400:
        description: 格式錯誤
      404:
        description: 找不到（或不是自己的）
    """
    player = _self_player_doc()
    scid = _self_star_citizen_id()
    try:
        out = wishlist.purchase(player['_id'], entry_id, request.get_json(silent=True) or {},
                                scid=scid, actor=_player_identity(scid))
    except wishlist.WishlistError as err:
        raise StockError(str(err)) from err
    if out is None:
        return jsonify({'success': False, 'message': '找不到這筆願望清單'}), 404
    where = {'fleet': '艦隊', 'inventory': '倉庫'}.get(out['registered'])
    Log.create(f'player:{scid}', 'wishlist_purchase',
               f"願望清單已購買 {out['quantity']} 個" + (f'，登記到{where}' if where else ''), success=True)
    return jsonify({'success': True, 'data': out})
