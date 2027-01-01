"""玩家名冊 API。

- 一般 CRUD（列表／新增／編輯／刪除）：後台用，需要登入（比照 app/user/view.py）。
- `POST /player/register`：公開自助註冊，不需要登入，只收暱稱＋遊戲ID。

`star_citizen_id` 就是 src/models/inventory.py 個人庫用的 `player`（RSI handle）
字串，兩邊共用同一個值，不建立額外的外鍵對應。
"""

import re
from flask import Blueprint, g, jsonify, request
from flask_jwt_extended import (
    create_access_token, create_refresh_token,
    get_jwt, get_jwt_identity, jwt_required,
)

from src import WMS_SCOPE_ID, token_version
from src.limiter import limiter
from src.timeutil import iso_utc
from src.models.inventory import OWNER_PLAYER, Inventory, StockError
from src.models.log import Log
from src.models.app_setting import PlayerTabAccess, PlayerTabOrder
from src.models.player import ROSTER_MAX, Player, PlayerError
from src.models.tool_link import ToolLink
from src.models.chat_code import ChatCodeError, get_dictionary as get_chat_code_dictionary
from src.permissions import PLAYER_CLAIM, READ_ROLES, WRITE_ROLES, admin_api, public_api

app_player = Blueprint('app_player', __name__)


@app_player.errorhandler(StockError)
def handle_stock_error(err):
    """StockError 是預期中的使用者錯誤（例如庫存不足、找不到物品），訊息直接回給玩家看。"""
    return jsonify({'success': False, 'message': str(err)}), 400

PLAYER_IDENTITY_PREFIX = 'player:'

# 標記「這是玩家自助 token」的 claim 名稱。
#
# ⚠️ 千萬不要用 'type' —— 那是 flask-jwt-extended 自己的保留 claim，它用
#    type='access' / type='refresh' 來區分兩種 token。之前這裡傳
#    additional_claims={'type': 'player'} 把它蓋掉了，造成兩個問題：
#      1. /player/refresh 永遠回 422「Only refresh tokens are allowed」，
#         玩家 8 小時後一律被登出，refresh 功能等於不存在。
#      2. 更糟：access 與 refresh token 的 type 都變成 'player'，而
#         verify_token_type() 對非 refresh 端點只擋 type == 'refresh'。
#         於是**30 天有效的 refresh token 可以直接當 access token 用**，
#         短效 access token 的意義完全消失。



def _player_identity(star_citizen_id: str) -> str:
    """玩家 JWT 的 identity 字串，跟後台 users 的 identity（username 本身）區隔開，
    避免玩家 token 被誤用來打需要 admin/operator/viewer role 的後台 API。"""
    return f'{PLAYER_IDENTITY_PREFIX}{star_citizen_id}'


def _scid_from_identity():
    """玩家 token 的 star_citizen_id；不是玩家 token 就回 None。"""
    identity = get_jwt_identity() or ''
    if not identity.startswith(PLAYER_IDENTITY_PREFIX):
        return None
    return identity[len(PLAYER_IDENTITY_PREFIX):] or None


def player_required(fn):
    """比照 jwt_required()，但額外檢查這個 token 是玩家自己的
    （additional_claims.type == 'player'），而且那個帳號現在還存在。

    為什麼要多查一次 DB：JWT 一旦簽出去就無法撤銷，access token 8 小時、
    refresh token 30 天。只看 claim 的話，管理員把某個玩家軟刪除之後，
    那個人在 token 到期前照樣能讀寫自己的個人庫存，「移除成員」等於沒有效果。

    這件事之前只有 /player/me 與 /player/blueprints 做到（它們本來就要撈
    player doc），四支個人庫存端點沒做 —— 同一個檔案裡兩套標準。集中在這裡
    做，之後新增端點就不會再漏。

    代價是每個請求多一次 players 的 indexed find_one（star_citizen_id 有
    unique index），對這個規模的公會工具可以忽略。
    """
    from functools import wraps

    @wraps(fn)
    @jwt_required()
    def wrapper(*args, **kwargs):
        if not get_jwt().get(PLAYER_CLAIM):
            return jsonify({'success': False, 'message': '此 token 不是玩家帳號'}), 403

        scid = _scid_from_identity()
        player = Player.find_by_star_citizen_id(scid) if scid else None
        if not player:
            return jsonify({'success': False, 'message': '這個帳號已不存在，請重新登入'}), 403

        # 存進 request context 讓 _self_player_doc() 直接取用，
        # 否則需要 player doc 的端點會在同一個請求裡查第二次。
        g.player_doc = player
        return fn(*args, **kwargs)
    return wrapper


#: 批量登記的 uuid 長度上限：uuid 是 36 字元的 GUID，給到 64 已經很寬鬆
BULK_UUID_MAX_LEN = 64


def parse_bulk_uuids(raw, limit: int, empty_msg: str, unit: str) -> list:
    """批量登記（藍圖、艦隊…）的 uuid 清單：檢查、清理、去重，回傳要處理的 uuid（保留原順序）。

    ⚠️ 先看**原始長度**再做任何逐項處理。舊版是「去重後才檢查上限」，所以 `['bp-1'] * 1500000`
    這種 body（12MB，還在 MAX_CONTENT_LENGTH 16MB 之內）會先跑完 150 萬次 str()/strip() 與一次
    dict.fromkeys 才被擋下 —— 實測單一請求峰值多吃 114MB 記憶體、耗時 1 秒，限速 20 次/分鐘下
    一個帳號就能讓 gunicorn worker 反覆配置 GB 級記憶體。

    單筆超過 BULK_UUID_MAX_LEN 的丟掉：不設上限的話 200 筆超長字串會組出超過 Mongo 16MB 命令上限
    的 $in 查詢 → DocumentTooLarge → 未攔截的 500。去重後才算「實際要處理幾筆」，跟畫面上的「已選 N 筆」一致。
    錯誤一律丟 StockError（訊息直接給玩家看）。
    """
    if not isinstance(raw, list) or not raw:
        raise StockError(empty_msg)
    if len(raw) > limit:
        raise StockError(f'一次最多只能登記 {limit} {unit}，這次送出了 {len(raw)} 筆。')
    uuids = [u for u in (str(item).strip() for item in raw) if u and len(u) <= BULK_UUID_MAX_LEN]
    return list(dict.fromkeys(uuids))


_FORM_FIELDS = ('player_name', 'star_citizen_id', 'nickname',
                'discord_name', 'discord_id', 'notes')

# 這兩個欄位被清空的後果不可逆：star_citizen_id 是玩家登入的帳號、也是
# inventory.player 的 join key，清空後玩家再也無法登入、個人庫變成孤兒，
# 而且 unique index 不是 partial，第二個被清空的玩家會直接撞 DuplicateKeyError。
_NEVER_EMPTY = ('player_name', 'star_citizen_id')


def _serialize_form(data: dict, *, partial: bool = False) -> dict:
    """整理表單欄位。

    `partial=True`（PUT 用）只回傳 data 裡實際出現的 key —— 否則沒傳的欄位會被
    當成空字串寫進資料庫。舊版無條件回傳全部 6 個 key、缺的填 ''，所以
    `PUT /player/<id> {"notes": "x"}` 會把該玩家的 player_name、star_citizen_id、
    nickname、discord_* 全部清空。
    """
    if partial:
        return {k: (data.get(k) or '').strip() for k in _FORM_FIELDS if k in data}
    return {k: (data.get(k) or '').strip() for k in _FORM_FIELDS}


# ═══════════════════════════════════════════
#  後台 CRUD（需後台帳號 + 角色）
#
#  這一段是「可以操作任何玩家」的管理端，跟下面玩家自助的區塊
#  （@player_required，只能動自己）是完全不同的信任等級。
#  一律用 admin_api()，不要只掛 @jwt_required() —— 玩家自助 token
#  會直接通過 @jwt_required()，詳見 src/permissions.py 的說明。
# ═══════════════════════════════════════════

@app_player.route('/', methods=['GET'])
@admin_api(*READ_ROLES)
def list_players():
    """列出所有玩家。

    `?include_deleted=1` 會一併回傳已軟刪除的玩家（回傳的文件帶 `deleted_at`）。
    後台需要看得到他們才能還原 —— 否則誤刪的成員在畫面上等於消失，
    而他的遊戲ID在自助註冊時又會出現「已經被註冊過了」，沒有人能解釋。
    """
    include_deleted = request.args.get('include_deleted') in ('1', 'true', 'True')
    return jsonify({'success': True,
                    'data': Player.find_all(include_deleted=include_deleted)})


@app_player.route('/<player_id>', methods=['GET'])
@admin_api(*READ_ROLES)
def get_player(player_id):
    """單一玩家資料。"""
    player = Player.find_by_id(player_id)
    if not player:
        return jsonify({'success': False, 'message': '找不到玩家'}), 404
    return jsonify({'success': True, 'data': player})


@app_player.route('/', methods=['POST'])
@admin_api(*WRITE_ROLES)
def create_player():
    """新增玩家（後台用，欄位比自助註冊完整）。"""
    data = request.get_json(silent=True) or {}
    fields = _serialize_form(data)

    if not fields['player_name']:
        return jsonify({'success': False, 'message': '玩家名稱不得為空'}), 400
    if not fields['star_citizen_id']:
        return jsonify({'success': False, 'message': 'Star Citizen ID 不得為空'}), 400

    try:
        player_id = Player.create(**fields)
    except PlayerError as e:
        return jsonify({'success': False, 'message': str(e)}), 409

    return jsonify({'success': True, 'id': player_id}), 201


@app_player.route('/<player_id>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def update_player(player_id):
    """更新玩家資料（只更新有傳入的欄位）。"""
    data = request.get_json(silent=True) or {}
    fields = _serialize_form(data, partial=True)

    if not fields:
        return jsonify({'success': False, 'message': '沒有要更新的欄位'}), 400
    for key in _NEVER_EMPTY:
        if key in fields and not fields[key]:
            return jsonify({'success': False, 'message': f'{key} 不得為空'}), 400

    try:
        ok = Player.update(player_id, **fields)
    except PlayerError as e:
        return jsonify({'success': False, 'message': str(e)}), 409

    if not ok:
        return jsonify({'success': False, 'message': '玩家不存在或沒有變更'}), 404
    return jsonify({'success': True})


@app_player.route('/<player_id>', methods=['DELETE'])
@admin_api(*WRITE_ROLES)
def delete_player(player_id):
    """軟刪除玩家（開發原則：重要資料不做永久刪除）。可用 /restore 還原。"""
    player = Player.find_by_id(player_id)
    if not Player.soft_delete(player_id):
        return jsonify({'success': False, 'message': '玩家不存在'}), 404

    Log.create(get_jwt_identity(), 'delete_player',
               f'移除玩家：{(player or {}).get("player_name")}'
               f'（{(player or {}).get("star_citizen_id")}）', success=True)
    return jsonify({'success': True})


@app_player.route('/<player_id>/restore', methods=['POST'])
@admin_api(*WRITE_ROLES)
def restore_player(player_id):
    """還原被軟刪除的玩家。

    個人庫存與藍圖是用 star_citizen_id 字串對應的，所以還原之後原本的資料
    會自動回到他名下，不需要另外搬。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 已還原
      404:
        description: 找不到這筆已移除的玩家
      409:
        description: 這個遊戲ID已經有一筆使用中的玩家資料
    """
    player = Player.find_by_id(player_id, include_deleted=True)

    try:
        ok = Player.restore(player_id)
    except PlayerError as e:
        return jsonify({'success': False, 'message': str(e)}), 409

    if not ok:
        return jsonify({'success': False, 'message': '找不到這筆已移除的玩家'}), 404

    Log.create(get_jwt_identity(), 'restore_player',
               f'還原玩家：{(player or {}).get("player_name")}'
               f'（{(player or {}).get("star_citizen_id")}）', success=True)
    return jsonify({'success': True})


@app_player.route('/<player_id>/password', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_player_password(player_id):
    """後台直接設定／重設某玩家的登入密碼，不需要知道原密碼。

    獨立成一支路由，不跟 update_player() 共用 _serialize_form()：那條路徑是
    「字串欄位原樣寫進 DB」，密碼要先 bcrypt hash 過，混在一起容易漏做雜湊
    或誤把明碼存進 DB。也順便涵蓋「玩家是後台 create_player() 建立、從來
    沒設過密碼」的情況 —— 那種玩家在這支路由跑之前完全無法登入。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [new_password]
          properties:
            new_password: {type: string, description: "至少 6 個字元"}
    responses:
      200:
        description: 成功
      400:
        description: 密碼太短
      404:
        description: 玩家不存在
    """
    player = Player.find_by_id(player_id)
    if not player:
        return jsonify({'success': False, 'message': '找不到玩家'}), 404

    data = request.get_json(silent=True) or {}
    new_password = data.get('new_password') or ''
    if len(new_password) < 6:
        return jsonify({'success': False, 'message': '新密碼至少需要 6 個字元'}), 400

    Player.set_password(player['_id'], new_password)

    username = get_jwt_identity()
    Log.create(username, 'reset_player_password',
               f'重設玩家密碼：{player.get("player_name")}（{player.get("star_citizen_id")}）',
               success=True)
    return jsonify({'success': True})


# ═══════════════════════════════════════════
#  公開自助註冊（不需要登入）
# ═══════════════════════════════════════════

@app_player.route('/register', methods=['POST'])
@limiter.limit('10 per minute')
@limiter.limit('20 per day')   # 同一個 IP 一天最多註冊 20 個帳號（擋灌帳號）
def register_player():
    """玩家自助註冊：暱稱、遊戲ID（唯一）、密碼。註冊完成即可用 /player/login 登入。"""
    data = request.get_json(silent=True) or {}
    nickname        = (data.get('nickname') or '').strip()
    star_citizen_id = (data.get('star_citizen_id') or '').strip()
    password        = data.get('password') or ''
    # 相容前端目前的 payload（player_name 目前跟 nickname 相同值）
    player_name = (data.get('player_name') or nickname or '').strip()

    if not nickname:
        return jsonify({'success': False, 'message': '暱稱不得為空'}), 400
    if not star_citizen_id:
        return jsonify({'success': False, 'message': '遊戲ID 不得為空'}), 400
    if len(password) < 6:
        return jsonify({'success': False, 'message': '密碼至少需要 6 個字元'}), 400

    if Player.find_by_star_citizen_id(star_citizen_id):
        return jsonify({'success': False, 'message': '這個遊戲ID已經被註冊過了'}), 409

    try:
        player_id = Player.create(
            player_name=player_name or nickname,
            star_citizen_id=star_citizen_id,
            nickname=nickname,
            password=password,
        )
    except PlayerError as e:
        return jsonify({'success': False, 'message': str(e)}), 409

    return jsonify({'success': True, 'id': player_id}), 201


@app_player.route('/login', methods=['POST'])
@limiter.limit('10 per minute')
@limiter.limit('60 per hour')
def login_player():
    """玩家登入：用遊戲ID（star_citizen_id）＋密碼，回傳玩家專用 JWT。

    這組 token 跟後台 `/auth/login` 發出的 admin/operator/viewer token 是分開的
    身分體系（additional_claims.type == 'player'），玩家 token 不能拿去打
    後台需要 role 的 API，反之亦然。
    """
    data = request.get_json(silent=True) or {}
    star_citizen_id = (data.get('star_citizen_id') or '').strip()
    password        = data.get('password') or ''

    if not star_citizen_id or not password:
        return jsonify({'success': False, 'message': '遊戲ID 或密碼不得為空'}), 400

    # 防暴力破解：同帳號／同 IP 失敗太多次就暫時鎖定（見 src/models/login_guard.py）
    from src.models import login_guard
    ip = request.remote_addr
    actor = f'player:{star_citizen_id}'
    wait = login_guard.locked_seconds('player', star_citizen_id, ip)
    if wait:
        Log.create(actor, 'player_login', '失敗次數太多，暫時鎖定', success=False)
        return jsonify({'success': False, 'message': login_guard.locked_message(wait)}), 429

    player = Player.find_by_star_citizen_id(star_citizen_id, include_password=True)
    if not player or not Player.check_password(password, player.get('password')):
        login_guard.record_failure('player', star_citizen_id, ip)
        Log.create(actor, 'player_login', '遊戲ID 或密碼錯誤', success=False)
        return jsonify({'success': False, 'message': '遊戲ID 或密碼錯誤'}), 401
    login_guard.clear('player', star_citizen_id)

    identity = _player_identity(star_citizen_id)
    claims = {PLAYER_CLAIM: True, **token_version.claims(identity)}
    resp = {
        'success':         True,
        'token':           create_access_token(identity=identity, additional_claims=claims),
        'nickname':        player.get('nickname'),
        'star_citizen_id': player.get('star_citizen_id'),
    }
    # 「記住我（30 天）」：有 refresh_token 才會在 access token（8 小時）過期後自動換新；
    # 沒帶 remember_me 的舊版前端照舊給（相容）
    if data.get('remember_me', True):
        resp['refresh_token'] = create_refresh_token(identity=identity, additional_claims=claims)
    return jsonify(resp)


@app_player.route('/refresh', methods=['POST'])
@limiter.limit('30 per minute')
@jwt_required(refresh=True)
def refresh_player():
    """用玩家 refresh token 換發新的 access token（比照 /auth/refresh）。"""
    identity = get_jwt_identity()
    if not identity.startswith(PLAYER_IDENTITY_PREFIX):
        return jsonify({'success': False, 'message': '此 refresh token 不是玩家帳號'}), 403

    # refresh token 有 30 天，這裡不查 DB 的話，被移除的玩家可以一路換發新的
    # access token 到 refresh token 過期為止 —— 等於「移除成員」要一個月後才生效。
    scid = _scid_from_identity()
    if not scid or not Player.find_by_star_citizen_id(scid):
        return jsonify({'success': False, 'message': '這個帳號已不存在，請重新登入'}), 403

    return jsonify({
        'success': True,
        'token':   create_access_token(identity=identity,
                                       additional_claims={PLAYER_CLAIM: True, **token_version.claims(identity)}),
    })


@app_player.route('/search', methods=['GET'])
@player_required
def search_players():
    """依暱稱／遊戲ID／真實名稱找玩家，給「查詢」頁的「玩家id」「玩家暱稱」
    兩個自動完成欄位用——使用者打字看候選名單，選一個代入查詢欄位。

    掛 @player_required 而不是這個檔案其他唯讀端點慣用的 admin_api()：
    這支本來就要給任何登入玩家用（比照 /inventory/search、/blueprint/holders
    這類公會成員互查功能），跟這個檔案裡其他 CRUD 端點的信任等級不同，見
    檔案開頭那段「一律用 admin_api()」的說明——那是給後台專屬端點的規則，
    這支跟 /player/me、/player/blueprints 一樣是玩家自助區塊。

    故意不回 Discord 欄位，見 Player.search_basic() 的說明。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q, type: string, description: "暱稱／遊戲ID／真實名稱；留空＝列出全部玩家"}
      - {in: query, name: limit, type: integer, default: 20, description: "有 q 時最多 50；q 留空時最多 1000"}
    responses:
      200:
        description: 成功
    """
    q = (request.args.get('q') or '').strip()
    try:
        limit = int(request.args.get('limit', 20 if q else ROSTER_MAX))
    except ValueError:
        limit = 20 if q else ROSTER_MAX
    rows = Player.search_basic(q, limit=limit)
    return jsonify({'success': True, 'data': rows})


@app_player.route('/chat-code/dictionary', methods=['GET'])
@public_api
def chat_code_dictionary():
    """玩家頁「中文轉碼」：聊天輸入用的中文 ↔ @xxx 代碼表原文（社群 chsc-tw 的 textinput.txt）。

    伺服器快取 24 小時，過期才重新下載；下載失敗沿用舊版（stale=true）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {text, fetched_at, entries, stale}"
      503:
        description: 從來沒有成功下載過，也下載不到
    """
    try:
        res = jsonify({'success': True, 'data': get_chat_code_dictionary()})
        # 代碼表一天才更新一次（伺服器快取 24 小時）：瀏覽器直接用 1 小時，之後靠 ETag 確認（src/http_cache.py）
        res.headers['Cache-Control'] = 'public, max-age=3600'
        return res
    except ChatCodeError as err:
        return jsonify({'success': False, 'message': str(err)}), 503


@app_player.route('/game-text', methods=['GET'])
@public_api
@limiter.limit('60 per minute')
def search_game_text():
    """玩家頁「中文轉碼 › 遊戲文字代碼」：遊戲文字代碼（localization key）⇄ 中文，也可以用英文找。

    資料是全站翻譯的唯一來源 sc_translations（src/models/translation.py 的 search）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q, type: string, required: true, description: "代碼（例如 vehicle_NameAEGS_Avenger_Stalker）、中文或英文"}
      - {in: query, name: mode, type: string, default: auto, description: "auto／key（代碼→中文）／zh（中文→代碼）／en（英文）"}
    responses:
      200:
        description: "data: [{key, en, zh}]，最多 50 筆；mode：實際用的查法"
    """
    from src.models import translation
    rows, mode = translation.search(request.args.get('q') or '', request.args.get('mode') or 'auto')
    return jsonify({'success': True, 'data': rows, 'mode': mode})


@app_player.route('/commodities/buyable', methods=['GET'])
@public_api
def list_buyable_commodities():
    """玩家頁「查詢 › 商品購買地點」：至少在一個交易終端買得到的商品（UEX 價格表），附終端數。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, code, name, kind, is_illegal, terminal_count}]、star_systems、areas（[{system, planet, place}]）"
    """
    from src.models.uex_commodity_price import UexCommodityPrice
    return jsonify({'success': True, 'data': UexCommodityPrice.buyable_commodities(),
                    'star_systems': UexCommodityPrice.star_systems(),
                    'areas': UexCommodityPrice.buy_areas()})


@app_player.route('/commodities/buy-locations', methods=['GET'])
@public_api
@limiter.limit('60 per minute')
def commodity_buy_locations():
    """玩家頁「查詢 › 商品購買地點」：勾選的商品「全部」都買得到的交易終端。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: id, type: array, items: {type: string}, collectionFormat: multi, required: true,
         description: "UEX 商品 id，可重複帶多個（最多 20 個）"}
      - {in: query, name: star_system, type: array, items: {type: string}, collectionFormat: multi}
    responses:
      200:
        description: "data: {locations: [{terminal, items: [{id, code, name, price_buy, scu_buy, date_modified}]}], commodities: [{…, terminal_count}]}"
      400:
        description: 選太多種
    """
    from src.models.uex_commodity_price import UexCommodityPrice
    try:
        data = UexCommodityPrice.buy_locations(request.args.getlist('id'),
                                               request.args.getlist('star_system'))
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    return jsonify({'success': True, 'data': data})


@app_player.route('/commodities/terminal-goods', methods=['GET'])
@public_api
@limiter.limit('60 per minute')
def commodity_terminal_goods():
    """玩家頁「查詢 › 商品購買地點」反過來查：選的星系／行星／地點裡，每個交易終端買得到哪些商品。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: star_system, type: array, items: {type: string}, collectionFormat: multi}
      - {in: query, name: planet, type: array, items: {type: string}, collectionFormat: multi}
      - {in: query, name: place, type: array, items: {type: string}, collectionFormat: multi}
      - {in: query, name: only, type: integer, description: "1＝只列其他地方都沒賣的商品"}
    responses:
      200:
        description: "data: {locations: [{terminal, items: [{id, code, name, kind, price_buy, scu_buy, date_modified}]}], commodity_count}"
      400:
        description: 星系、行星、地點都沒選
    """
    from src.models.uex_commodity_price import UexCommodityPrice
    args = request.args
    try:
        data = UexCommodityPrice.terminal_goods(args.getlist('star_system')[:20], args.getlist('planet')[:50],
                                                args.getlist('place')[:50], only=args.get('only') == '1')
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    return jsonify({'success': True, 'data': data})


@app_player.route('/tool-links', methods=['GET'])
@public_api
def list_tool_links():
    """玩家頁「工具網站」分頁：後台維護的外部工具網站連結（見 app/links/view.py）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': ToolLink.list_public(), 'tags': ToolLink.tags(visible_only=True)})


@app_player.route('/tab-config', methods=['GET'])
@public_api
def get_tab_config():
    """玩家頁的分頁順序與開放狀態（後台的全站設定），沒登入的訪客也要照這份排分頁。
    登入後 /player/me 也會帶同樣兩個欄位。
    ---
    tags: [Player]
    responses:
      200:
        description: "data: {tab_order: [分頁…], tab_access: {分頁: hidden|closed}}"
    """
    return jsonify({'success': True, 'data': {'tab_order': PlayerTabOrder.get(),
                                              'tab_access': PlayerTabAccess.get()}})


@app_player.route('/me', methods=['GET'])
@player_required
def get_current_player():
    """玩家自己查詢自己的名冊資料（用玩家 token，不是後台 token）。"""
    star_citizen_id = get_jwt_identity()[len(PLAYER_IDENTITY_PREFIX):]
    player = Player.find_by_star_citizen_id(star_citizen_id)
    if not player:
        return jsonify({'success': False, 'message': '找不到玩家'}), 404
    # 分頁順序是後台的全站設定（PlayerTabOrder），跟著個人資料一起給，玩家頁不用多打一支 API
    return jsonify({'success': True, 'data': {**player, 'tab_order': PlayerTabOrder.get(),
                                              'tab_access': PlayerTabAccess.get()}})


@app_player.route('/me', methods=['PUT'])
@player_required
def update_current_player():
    """玩家自己修改自己的資料。

    只能改暱稱／Discord／備註 —— `star_citizen_id`（遊戲ID）刻意不開放自己改，
    因為它同時是 inventory.player / discord_bindings.handle 用的鍵值，
    改了會讓既有的個人庫存對不起來。要換遊戲ID要請管理員從後台處理。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            nickname:       {type: string}
            discord_name:   {type: string}
            discord_id:     {type: string}
            discord_public: {type: boolean, description: "是否讓其他玩家在查詢結果看到自己的 Discord。預設 false"}
            notes:          {type: string}
    responses:
      200:
        description: 成功
      404:
        description: 找不到玩家
    """
    star_citizen_id = get_jwt_identity()[len(PLAYER_IDENTITY_PREFIX):]
    player = Player.find_by_star_citizen_id(star_citizen_id)
    if not player:
        return jsonify({'success': False, 'message': '找不到玩家'}), 404

    data = request.get_json(silent=True) or {}
    fields = {}
    for key in ('nickname', 'discord_name', 'discord_id', 'notes'):
        if key in data:
            fields[key] = (data.get(key) or '').strip()

    # 布林欄位不能走上面那圈 —— (False or '').strip() 會變成空字串 ''，
    # 存進 DB 後 bool('') 剛好還是 False，看起來沒事，但 True 會變成 'True'
    # 這種字串，之後 bool('False') 之類的比對就全錯了。
    if 'discord_public' in data:
        fields['discord_public'] = bool(data.get('discord_public'))

    if not fields:
        return jsonify({'success': True})

    Player.update(player['_id'], **fields)
    return jsonify({'success': True})


@app_player.route('/me/discord-code', methods=['POST'])
@player_required
@limiter.limit('5 per minute')
def issue_my_discord_code():
    """產生一組 10 分鐘有效的 Discord 綁定碼，拿去 Discord 打 `/bind`。

    Discord 帳號與遊戲帳號之間沒有可信連結，所以「證明你是這個遊戲ID的人」
    這件事只能在需要密碼的地方做 —— 也就是這裡。詳見
    src/models/inventory.py 的 DiscordBinding.bind()。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 回傳 code 與 expires_at
      404:
        description: 找不到玩家
    """
    player = _self_player_doc()
    issued = Player.issue_discord_code(player['_id'])
    if not issued:
        return jsonify({'success': False, 'message': '找不到玩家資料，請重新登入'}), 404

    # 綁定碼本身不寫進稽核日誌（等同一次性密碼），只記「有產生」這件事
    Log.create(f'player:{player.get("star_citizen_id")}', 'issue_discord_code',
               f'產生 Discord 綁定碼：{player.get("star_citizen_id")}', success=True)
    return jsonify({'success': True,
                    'code': issued['code'],
                    'expires_at': iso_utc(issued['expires_at']),
                    'star_citizen_id': player.get('star_citizen_id')})


@app_player.route('/me/password', methods=['PUT'])
@player_required
@limiter.limit('10 per minute')
def change_my_password():
    """玩家自己更改登入密碼，需先驗證目前密碼。

    跟後台的 set_player_password() 不同：這裡是本人操作，沒有 role 當作
    背書，所以一定要先核對 current_password 才能改，避免一個沒鎖螢幕的
    分頁或外流的 access token 被拿來直接把密碼換掉、永久鎖死本人。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [current_password, new_password]
          properties:
            current_password: {type: string}
            new_password:      {type: string, description: "至少 6 個字元"}
    responses:
      200:
        description: 成功
      400:
        description: 目前密碼錯誤，或新密碼太短
    """
    data = request.get_json(silent=True) or {}
    current_password = data.get('current_password') or ''
    new_password     = data.get('new_password') or ''

    if len(new_password) < 6:
        return jsonify({'success': False, 'message': '新密碼至少需要 6 個字元'}), 400

    # g.player_doc（player_required 存的）用的是預設的 find_by_star_citizen_id()，
    # 沒帶 include_password=True，password 欄位在 _serialize() 就被拿掉了 ——
    # 這裡要驗證目前密碼，得帶 include_password=True 重查一次。
    scid = _self_star_citizen_id()
    player = Player.find_by_star_citizen_id(scid, include_password=True)
    if not player or not Player.check_password(current_password, player.get('password')):
        return jsonify({'success': False, 'message': '目前密碼不正確'}), 400

    Player.set_password(player['_id'], new_password)
    # 改密碼會讓之前所有裝置的 token 失效（src/token_version.py）；這個分頁換發新的繼續用
    identity = _player_identity(scid)
    claims = {PLAYER_CLAIM: True, **token_version.claims(identity)}
    resp = {'success': True, 'token': create_access_token(identity=identity, additional_claims=claims)}
    if data.get('remember_me', True):
        resp['refresh_token'] = create_refresh_token(identity=identity, additional_claims=claims)
    return jsonify(resp)







# ═══════════════════════════════════════════
#  定居點（玩家自己設定的可選居住地，倉庫「全部物品轉移到定居點」用）
# ═══════════════════════════════════════════

@app_player.route('/me/home', methods=['PUT'])
@player_required
def set_my_home():
    """設定自己的定居點：只能選可選居住地（/starmap/home-locations）；null／空字串＝清掉。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            home_location: {type: string, description: "可選居住地的英文名稱，例如 Lorville；null = 清掉"}
    responses:
      200:
        description: 成功，data.home_location
      400:
        description: 不是可選居住地
    """
    from src.models.starmap import Starmap
    data = request.get_json(silent=True) or {}
    name = (data.get('home_location') or '').strip()
    if name:
        homes = {h['name'] for h in Starmap.home_locations() if h.get('name')}
        if name not in homes:
            return jsonify({'success': False, 'message': '只能選擇可選居住地'}), 400
    player = _self_player_doc()
    Player.set_home(player['_id'], name or None)
    Log.create(f'player:{player.get("star_citizen_id")}', 'player_set_home',
               f'定居點設為 {name or "（未設定）"}', success=True)
    return jsonify({'success': True, 'data': {'home_location': name or None}})


@app_player.route('/settings/tab-order', methods=['GET'])
@admin_api(*READ_ROLES)
def get_tab_order():
    """玩家頁分頁的排列順序（空陣列＝照程式預設順序）與開放狀態（{分頁: hidden／closed}，沒列到的＝開放）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功，data.tab_order、data.tab_access
    """
    return jsonify({'success': True, 'data': {'tab_order': PlayerTabOrder.get(), 'tab_access': PlayerTabAccess.get()}})


@app_player.route('/settings/tab-order', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_tab_order():
    """設定玩家頁分頁的排列順序與開放狀態。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            tab_order: {type: array, items: {type: string}, description: "分頁代號，由左到右；空陣列＝恢復預設"}
            tab_access: {type: object, description: "{分頁代號: open（開放）／hidden（預設不顯示，玩家可自己打開）／closed（不開放）}；沒帶＝不改"}
    responses:
      200:
        description: 成功，data.tab_order、data.tab_access
      400:
        description: 格式錯誤
    """
    data = request.get_json(silent=True) or {}
    username = get_jwt_identity()
    try:
        keys = PlayerTabOrder.set(data.get('tab_order'), updated_by=username)
        access = PlayerTabAccess.set(data['tab_access'], updated_by=username) if 'tab_access' in data \
            else PlayerTabAccess.get()
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    label = {'hidden': '預設不顯示', 'closed': '不開放'}
    Log.create(username, 'set_player_tab_order', f'玩家頁分頁順序：{"、".join(keys) or "預設"}；'
               f'開放狀態：{"、".join(f"{k} {label[v]}" for k, v in access.items()) or "全部開放"}', success=True)
    return jsonify({'success': True, 'data': {'tab_order': keys, 'tab_access': access}})


#: 玩家頁分頁代號的格式（實際有哪些分頁是前端決定的，後端只擋格式、數量）
_TAB_KEY_RE = re.compile(r'^[a-z][a-z0-9_]{0,19}$')
MAX_HIDDEN_TABS = 30


@app_player.route('/me/tabs', methods=['PUT'])
@player_required
def set_my_hidden_tabs():
    """設定玩家頁不顯示的分頁（「個人資料」分頁永遠顯示，前端不會送）。
    ---
    tags: [Player]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            hidden_tabs: {type: array, items: {type: string}, description: '不顯示的分頁代號，例如 ["mining", "gamelog"]；空陣列＝全部顯示'}
            shown_tabs: {type: array, items: {type: string}, description: "後台設成「預設不顯示」、自己打開的分頁；沒帶＝不改"}
    responses:
      200:
        description: 成功，data.hidden_tabs
      400:
        description: 格式錯誤
    """
    data = request.get_json(silent=True) or {}
    keys = data.get('hidden_tabs')
    if not isinstance(keys, list) or len(keys) > MAX_HIDDEN_TABS \
            or not all(isinstance(k, str) and _TAB_KEY_RE.match(k) for k in keys):
        return jsonify({'success': False, 'message': '格式錯誤'}), 400
    keys = [k for k in dict.fromkeys(keys) if k != 'profile']
    shown = data.get('shown_tabs')
    if shown is not None:
        if not isinstance(shown, list) or len(shown) > MAX_HIDDEN_TABS \
                or not all(isinstance(k, str) and _TAB_KEY_RE.match(k) for k in shown):
            return jsonify({'success': False, 'message': '格式錯誤'}), 400
        shown = list(dict.fromkeys(shown))
    player = _self_player_doc()
    Player.set_hidden_tabs(player['_id'], keys, shown)
    out = {'hidden_tabs': keys}
    if shown is not None:
        out['shown_tabs'] = shown
    return jsonify({'success': True, 'data': out})


@app_player.route('/inventory/move-all-home', methods=['POST'])
@player_required
@limiter.limit('10 per minute')
def move_all_inventory_home():
    """把自己個人庫的全部物品移到定居點（不放容器；已經在定居點的不動）。沒設定定居點回 400。
    ---
    tags: [Player]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {moved: 筆數, units: 件數, failed: [...], home_location}"
      400:
        description: 還沒設定定居點
    """
    player = Player.find_by_star_citizen_id(_self_star_citizen_id()) or {}
    home = (player.get('home_location') or '').strip()
    if not home:
        return jsonify({'success': False, 'message': '請先設定定居點'}), 400
    scid = _self_star_citizen_id()
    result = Inventory.move_all(WMS_SCOPE_ID, OWNER_PLAYER, scid, home,
                                actor=_player_identity(scid), actor_id=f'player:{scid}')
    Log.create(f'player:{scid}', 'player_move_all_home',
               f'全部物品轉移到定居點 {home}：{result["moved"]} 筆、{result["units"]} 件'
               + (f'，失敗 {len(result["failed"])} 筆' if result['failed'] else ''), success=not result['failed'])
    return jsonify({'success': True, 'data': {**result, 'home_location': home}})


# ── 倉庫、藍圖、艦隊與這個檔案共用：目前登入的玩家 ──

def _self_star_citizen_id() -> str:
    return get_jwt_identity()[len(PLAYER_IDENTITY_PREFIX):]


def _self_player_doc() -> dict:
    """目前登入玩家自己的名冊資料（含 _id）。

    player_required 已經查過並放進 g.player_doc，這裡直接取用，不重查。
    g 沒有值代表這支端點沒掛 player_required（不該發生），退回自己查一次。
    """
    player = getattr(g, 'player_doc', None)
    if player:
        return player
    player = Player.find_by_star_citizen_id(_self_star_citizen_id())
    if not player:
        raise StockError('找不到玩家資料，請重新登入。')
    return player

# ═══════════════════════════════════════════
#  拆出去的路由（優化檢查 C5）：倉庫、藍圖、艦隊各自一個檔案，掛在同一個 app_player 上。
#  放在最後 import：它們要用上面定義好的 app_player、player_required。
# ═══════════════════════════════════════════
from app.player import blueprint_view, fleet_view, follow_view, inventory_view, software_view, wishlist_view  # noqa: E402,F401
