"""玩家自助個人庫（倉庫）：/player/inventory、/player/inventory/add|remove|history。

從 app/player/view.py 拆出來（優化檢查 C5），路由仍然掛在同一個 Blueprint `app_player` 上：
網址、端點名稱（app_player.<函式名>）、權限都跟原本一樣。由 view.py 最後面 import 進來註冊。
"""

from flask import jsonify, request

from src import WMS_SCOPE_ID
from src.models.inventory import OWNER_PLAYER, Inventory, InventoryLog, StockError
from src.models.item import ItemMaster
from app._shared import attach_item_names

from app.player.view import (  # noqa: E402
    app_player, player_required, _player_identity, _self_star_citizen_id,
)


# ═══════════════════════════════════════════
#  玩家自助個人庫（需玩家登入，只能動自己的個人庫）
#  跟 app/inventory/view.py 共用 src/models/inventory.py 的邏輯，
#  差別只在這裡強制 owner_type=player 且 player 一律是呼叫者自己，
#  不像後台 /inventory/add 需要 admin/operator role。
# ═══════════════════════════════════════════

def _resolve_item_or_400(value: str) -> dict:
    value = (value or '').strip()
    if not value:
        raise StockError('必須指定物品。')
    item = ItemMaster.resolve(value)
    if not item:
        raise StockError(f'找不到物品「{value}」，或對到多筆。請改用 uuid（見 /item/search）。')
    return item


def _positive_int(data: dict, field: str) -> int:
    raw = data.get(field)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise StockError(f'{field} 必須是整數。')
    if value <= 0:
        raise StockError(f'{field} 必須大於 0。')
    if value > 1_000_000:
        raise StockError(f'{field} 超過單次上限 1,000,000。')
    return value


@app_player.route('/inventory', methods=['GET'])
@player_required
def list_my_inventory():
    """我的個人庫存清單（只有自己的，不會看到別人的）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    scid = _self_star_citizen_id()
    rows, total = Inventory.list_stock(WMS_SCOPE_ID, OWNER_PLAYER, scid, limit=200)
    summary = Inventory.capacity(WMS_SCOPE_ID, OWNER_PLAYER, scid)
    return jsonify({'success': True, 'data': rows, 'total': total, 'summary': summary})


@app_player.route('/inventory/add', methods=['POST'])
@player_required
def add_my_inventory():
    """把自己擁有的物品登記進個人庫（選擇物品＋數量＋地點）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [item, quantity, location]
          properties:
            item:      {type: string, description: "遊戲 uuid 或完整名稱"}
            quantity:  {type: integer}
            location:  {type: string}
            container: {type: string}
            note:      {type: string}
    responses:
      200:
        description: 成功
      400:
        description: 參數錯誤
    """
    scid = _self_star_citizen_id()
    data = request.get_json(silent=True) or {}
    item = _resolve_item_or_400(data.get('item'))
    quantity = _positive_int(data, 'quantity')
    location = (data.get('location') or '').strip()
    if not location:
        raise StockError('必須指定地點。')

    doc = Inventory.adjust(
        WMS_SCOPE_ID, OWNER_PLAYER, scid,
        location=location, container=data.get('container'),
        item_id=item['_id'], delta=quantity,
        actor=_player_identity(scid), actor_id=f'player:{scid}',
        note=(data.get('note') or '').strip(),
    )

    return jsonify({'success': True, 'data': {
        'item_id': item['_id'], 'item_name': item['name'],
        'quantity': doc['quantity'], 'delta': quantity,
        'location': doc['location'], 'container': doc.get('container'),
    }})


@app_player.route('/inventory/remove', methods=['POST'])
@player_required
def remove_my_inventory():
    """從自己的個人庫取出物品（可以附備註，記錄為何取出）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [item, quantity, location]
          properties:
            item:      {type: string}
            quantity:  {type: integer}
            location:  {type: string}
            container: {type: string}
            note:      {type: string, description: "為何取出，選填"}
    responses:
      200:
        description: 成功
      400:
        description: 庫存不足或參數錯誤
    """
    scid = _self_star_citizen_id()
    data = request.get_json(silent=True) or {}
    item = _resolve_item_or_400(data.get('item'))
    quantity = _positive_int(data, 'quantity')
    location = (data.get('location') or '').strip()
    if not location:
        raise StockError('必須指定地點。')

    doc = Inventory.adjust(
        WMS_SCOPE_ID, OWNER_PLAYER, scid,
        location=location, container=data.get('container'),
        item_id=item['_id'], delta=-quantity,
        actor=_player_identity(scid), actor_id=f'player:{scid}',
        note=(data.get('note') or '').strip(),
    )

    return jsonify({'success': True, 'data': {
        'item_id': item['_id'], 'item_name': item['name'],
        'quantity': doc['quantity'], 'delta': -quantity,
        'location': doc['location'], 'container': doc.get('container'),
    }})


@app_player.route('/inventory/history', methods=['GET'])
@player_required
def my_inventory_history():
    """我的個人庫存入／取出紀錄。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: limit, type: integer, default: 50, description: "最多 200"}
    responses:
      200:
        description: 成功
    """
    scid = _self_star_citizen_id()
    try:
        limit = int(request.args.get('limit', 50))
    except ValueError:
        limit = 50
    limit = max(1, min(limit, 200))

    rows = InventoryLog.recent_for_owner(WMS_SCOPE_ID, OWNER_PLAYER, scid, limit=limit)

    # 補上物品名稱／中文名稱，前端不用再逐筆查（單一 $in 批次查，見 app/_shared.py）
    return jsonify({'success': True, 'data': attach_item_names(rows)})
