"""關注（任務、藍圖、勢力、維克洛、礦物、商品）：/player/follows*，見 src/models/follow.py。

路由掛在同一個 Blueprint `app_player` 上（由 view.py 最後面 import 進來註冊），只能動自己的資料。
"""

from flask import jsonify, request

from src.limiter import limiter
from src.models import follow
from src.models.inventory import StockError

from app.player.view import app_player, player_required, _self_player_doc  # noqa: E402


@app_player.route('/follows', methods=['GET'])
@player_required
def list_my_follows():
    """自己關注的項目。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: keys, type: integer, description: "1＝只回 [{_id, kind, ref_id}]（各頁按鈕判斷已關注用）"}
    responses:
      200:
        description: "data: [{_id, kind, kind_label, ref_id, name, name_zh, created_at, missing, data（主檔的列表欄位）}]"
    """
    player = _self_player_doc()
    rows = follow.FOLLOWS.keys(player['_id']) if request.args.get('keys') == '1' else follow.list_for_player(player['_id'])
    return jsonify({'success': True, 'data': rows})


@app_player.route('/follows', methods=['POST'])
@player_required
@limiter.limit('60 per minute')
def add_my_follow():
    """關注一個項目。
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
            kind:   {type: string, enum: [mission, blueprint, faction, wikelo, mineral, commodity]}
            ref_id: {type: string, description: "那一種主檔的 id（礦物是 resource_key、商品是 UEX 商品 id）"}
    responses:
      201:
        description: "成功：data＝{_id, kind, ref_id}"
      400:
        description: 種類不對、找不到項目、已經關注、超過上限
    """
    player = _self_player_doc()
    data = request.get_json(silent=True) or {}
    try:
        doc = follow.add(player['_id'], data.get('kind'), data.get('ref_id'))
    except follow.FollowError as err:
        raise StockError(str(err)) from err
    return jsonify({'success': True, 'data': follow.FOLLOWS.key(doc)}), 201


@app_player.route('/follows/<entry_id>', methods=['DELETE'])
@player_required
def delete_my_follow(entry_id):
    """取消關注（直接刪除）。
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
    if not follow.FOLLOWS.remove(player['_id'], entry_id):
        return jsonify({'success': False, 'message': '找不到這筆關注'}), 404
    return jsonify({'success': True})
