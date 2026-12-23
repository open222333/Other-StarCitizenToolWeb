"""後台「資料庫檢視」（唯讀）：資料表原樣列出（全部欄位、每欄可篩選），見 src/models/data_browser.py。"""

import json
from datetime import datetime
from urllib.parse import quote

from flask import stream_with_context, Blueprint, Response, jsonify, redirect, request
from flask_jwt_extended import get_jwt_identity

from src import backup, cloud_backup
from src.ai import ask as ai_ask, config as ai_config, models as ai_models, router as ai_router
from src.models import data_browser
from src.models import discord_news
from src.models.app_setting import DiscordBotSetting
from src.models.log import Log
from src.permissions import READ_ROLES, admin_api, public_api
from src.limiter import limiter

app_data = Blueprint('app_data', __name__)


#: API 規格快取（走過所有路由、解析 docstring YAML 才組得出來）
_spec_cache: dict = {}


@app_data.route('/api-spec', methods=['GET'])
@admin_api('admin')
def api_spec():
    """API 文件（Swagger 2.0 規格，後台「API 文件」頁用；只給 admin）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: Swagger 2.0 規格（paths、definitions…），跟 /apispec_1.json 同一份"
      403:
        description: 權限不足
    """
    # 規格只在部署（程式改了）時才會變：同一個行程算一次就留著（待辦 B6；測試換 app 時 swagger 物件不同會重算）
    from app import swagger
    if _spec_cache.get('owner') is not swagger:
        _spec_cache.update(owner=swagger, spec=swagger.get_apispecs('apispec_1'))
    return jsonify({'success': True, 'data': _spec_cache['spec']})


@app_data.route('/collections', methods=['GET'])
@admin_api(*READ_ROLES)
def list_collections():
    """可以檢視的資料表，依類別分組（附筆數）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{category, collections: [{name, label, count}]}]"
    """
    return jsonify({'success': True, 'data': data_browser.catalog()})


@app_data.route('/collections/<name>', methods=['GET'])
@admin_api(*READ_ROLES)
def list_documents(name):
    """某個資料表的文件（分頁）；欄位是取樣文件的全部欄位（物件展開成 a.b），陣列只給縮短的預覽。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: name, type: string, required: true}
      - {in: query, name: field, type: string, description: "搜尋的欄位；空的＝全部欄位"}
      - {in: query, name: q, type: string, description: "關鍵字（不分大小寫的部分比對；數字也比對相等）"}
      - {in: query, name: sort_by, type: string}
      - {in: query, name: sort_dir, type: string, description: "asc／desc"}
      - {in: query, name: filters, type: string, description: "篩選條件 JSON：[{field, op, value}]，op 是 contains／not_contains／eq／ne／gt／gte／lt／lte／empty／not_empty，全部都要符合；field 可以是任何欄位路徑（例如 raw.class）"}
      - {in: query, name: limit, type: integer, default: 50}
      - {in: query, name: offset, type: integer, default: 0}
    responses:
      200:
        description: "data: {label, columns, rows, total}"
      400:
        description: 欄位不存在
      404:
        description: 不開放檢視的資料表
    """
    args = request.args
    try:
        filters = json.loads(args.get('filters') or '[]')
    except ValueError:
        return jsonify({'success': False, 'message': '篩選條件格式錯誤'}), 400
    try:
        limit = int(args.get('limit') or 50)
        offset = int(args.get('offset') or 0)
        data = data_browser.list_docs(name, field=args.get('field') or '', q=args.get('q') or '',
                                      sort_by=args.get('sort_by') or '', sort_dir=args.get('sort_dir') or 'asc',
                                      limit=limit, offset=offset, filters=filters)
    except KeyError:
        return jsonify({'success': False, 'message': '不開放檢視的資料表'}), 404
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    return jsonify({'success': True, 'data': data})


@app_data.route('/collections/<name>/doc', methods=['GET'])
@admin_api(*READ_ROLES)
def get_document(name):
    """單筆完整內容（含 raw）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: name, type: string, required: true}
      - {in: query, name: id, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 找不到
    """
    try:
        found = data_browser.doc(name, request.args.get('id') or '')
    except KeyError:
        return jsonify({'success': False, 'message': '不開放檢視的資料表'}), 404
    if found is None:
        return jsonify({'success': False, 'message': '找不到這筆資料'}), 404
    return jsonify({'success': True, 'data': found})


# ═══════════════════════════════════════════
#  資料備份：匯出／匯入還原「不是同步排程抓來的」資料（見 src/backup.py），只有 admin 可以用
# ═══════════════════════════════════════════

@app_data.route('/backup/sets', methods=['GET'])
@admin_api('admin')
def backup_sets():
    """可以匯出／還原的資料（每一組的資料表與目前筆數）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{key, label, default, collections: [{name, count}]}]"
    """
    return jsonify({'success': True, 'data': backup.list_sets()})


@app_data.route('/backup/export', methods=['GET'])
@admin_api('admin')
def backup_export():
    """匯出成 gzip 壓縮的 JSON 下載（含密碼雜湊、token，檔案要自己保管好）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: set, type: string, required: true, description: "要匯出的資料（backup/sets 的 key），可重複帶多個"}
    responses:
      200:
        description: 備份檔（application/gzip）
      400:
        description: 沒選或選了不存在的資料
    """
    keys = request.args.getlist('set')
    try:
        body = backup.export_stream(keys)       # 串流：邊讀邊壓邊送（待辦 2-7）
    except backup.BackupError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    Log.create(get_jwt_identity(), 'backup_export', detail=','.join(keys))
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    return Response(stream_with_context(body), mimetype='application/gzip', headers={
        'Content-Disposition': f'attachment; filename="sc-tool-backup-{stamp}.json.gz"',
    })


@app_data.route('/backup/import', methods=['POST'])
@admin_api('admin')
def backup_import():
    """匯入還原：選的那幾組資料表整個換成備份檔的內容。dry_run=1 只讀檔回摘要，不寫入。
    ---
    tags: [Data]
    security:
      - Bearer: []
    consumes: [multipart/form-data]
    parameters:
      - {in: formData, name: file, type: file, required: true, description: "匯出的備份檔（.json.gz 或 .json）"}
      - {in: formData, name: set, type: string, description: "要還原的資料，可重複帶多個（dry_run 時不用）"}
      - {in: formData, name: dry_run, type: string, description: "1＝只回摘要"}
      - {in: formData, name: password, type: string, description: "加密的備份檔（雲端備份設了加密密碼）要帶；沒帶會回 need_password"}
    responses:
      200:
        description: "dry_run：data 是摘要；否則 data.restored 是 {資料表: 筆數}"
      400:
        description: 檔案不對、備份檔裡沒有選的資料、或還原後自己會登不進來
    """
    upload = request.files.get('file')
    if not upload:
        return jsonify({'success': False, 'message': '請選擇備份檔'}), 400
    try:
        data = backup.load_file(upload.read(), request.form.get('password') or '')
        if (request.form.get('dry_run') or '') in ('1', 'true'):
            return jsonify({'success': True, 'data': backup.summary(data)})
        keys = request.form.getlist('set')
        counts = backup.restore(data, keys, keep_username=get_jwt_identity())
    except backup.PasswordRequired as exc:
        # 前端看到 need_password 就跳出密碼欄
        return jsonify({'success': False, 'message': str(exc), 'need_password': True}), 400
    except backup.BackupError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    Log.create(get_jwt_identity(), 'backup_import', detail=json.dumps(counts, ensure_ascii=False))
    return jsonify({'success': True, 'data': {'restored': counts}})


# ═══════════════════════════════════════════
#  Discord 機器人（token、伺服器 ID、連線狀態），只有 admin 可以用
# ═══════════════════════════════════════════

@app_data.route('/discord/config', methods=['GET'])
@admin_api('admin')
def discord_config_get():
    """Discord 機器人設定（token 只給末 4 碼與來源）＋機器人連線狀態。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {token: {configured, source, masked}, guild_id, guild_source, updated_at, updated_by, bot: {state, at, user, guild_id, synced, error}}"
    """
    return jsonify({'success': True, 'data': DiscordBotSetting.status()})


@app_data.route('/discord/config', methods=['PUT'])
@admin_api('admin')
def discord_config_put():
    """更新 Discord 機器人設定（token 沒帶＝不動、空字串＝清掉改用 .env；guild_id 空字串＝清掉）。
    機器人每 30 秒讀一次，變了就自己重新連線。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            token: {type: string}
            guild_id: {type: string}
    responses:
      200:
        description: 更新後的設定
      400:
        description: 格式錯誤
    """
    try:
        data = DiscordBotSetting.set(request.get_json(silent=True) or {}, updated_by=get_jwt_identity())
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    # 不記 token 內容
    Log.create(get_jwt_identity(), 'discord_config_update')
    return jsonify({'success': True, 'data': data})


@app_data.route('/discord/news-webhook', methods=['GET'])
@admin_api('admin')
def discord_news_get():
    """新聞發到 Discord 的設定（Webhook 網址只給遮蔽過的）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {configured, masked_url, enabled, tags, site_url, last_sent_at, last_error, updated_at, updated_by}"
    """
    return jsonify({'success': True, 'data': discord_news.status()})


@app_data.route('/discord/news-webhook', methods=['PUT'])
@admin_api('admin')
def discord_news_put():
    """更新新聞發到 Discord 的設定（url 沒帶＝不動、空字串＝清掉）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            url: {type: string, description: "Discord Webhook 網址"}
            enabled: {type: boolean}
            tags: {type: array, items: {type: string}, description: "只發有這些標籤的新聞，空＝全部"}
            site_url: {type: string, description: "網站網址，卡片標題連到網站上的那則新聞"}
    responses:
      200:
        description: 更新後的設定
      400:
        description: 格式錯誤
    """
    try:
        data = discord_news.update(request.get_json(silent=True) or {}, updated_by=get_jwt_identity())
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    # 不記網址內容
    Log.create(get_jwt_identity(), 'discord_news_update')
    return jsonify({'success': True, 'data': data})


@app_data.route('/discord/news-webhook/test', methods=['POST'])
@admin_api('admin')
@limiter.limit('6 per minute')
def discord_news_test():
    """發一則測試訊息到 Webhook（用最新一則新聞的卡片）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: 已送出
      400:
        description: 沒設網址或 Discord 拒絕（訊息說明原因）
    """
    try:
        discord_news.send_test()
    except (ValueError, RuntimeError) as exc:
        return jsonify({'success': False, 'message': str(exc), 'data': discord_news.status()}), 400
    return jsonify({'success': True, 'data': discord_news.status()})


@app_data.route('/discord/news-webhook/pending', methods=['GET'])
@admin_api('admin')
def discord_news_pending():
    """最近沒送到 Discord 的新聞（給後台勾選補發）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: limit, type: integer, description: "最多幾則（1–30，預設 20）"}
    responses:
      200:
        description: "data: [{id, title, tags, created_at, published_at, matches_tags, suggested}]"
    """
    try:
        limit = int(request.args.get('limit') or 20)
    except ValueError:
        limit = 20
    return jsonify({'success': True, 'data': discord_news.pending(limit)})


@app_data.route('/discord/news-webhook/resend', methods=['POST'])
@admin_api('admin')
@limiter.limit('6 per minute')
def discord_news_resend():
    """補發勾選的新聞到 Discord（不看「啟用」與標籤）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema: {type: object, properties: {ids: {type: array, items: {type: string}}}}
    responses:
      200:
        description: "data: {sent, failed: [{id, title, error}], status}"
      400:
        description: 沒選、沒設網址，或 Webhook 不存在
    """
    try:
        result = discord_news.resend((request.get_json(silent=True) or {}).get('ids'))
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    Log.create(get_jwt_identity(), 'discord_news_resend', detail=f"sent={result['sent']} failed={len(result['failed'])}")
    return jsonify({'success': True, 'data': {**result, 'status': discord_news.status()}})


# ═══════════════════════════════════════════
#  AI 問答設定（Discord /ask，見 src/ai/），只有 admin 可以用
# ═══════════════════════════════════════════

@app_data.route('/ai/config', methods=['GET'])
@admin_api('admin')
def ai_config_get():
    """AI 問答設定（API key 只給末 4 碼）＋各家目前狀態（冷卻、今天次數、最後錯誤）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {enabled, order, user_per_minute, user_per_day, providers: [...], runtime: {key: {...}}}"
    """
    return jsonify({'success': True, 'data': {**ai_config.status(), 'runtime': ai_router.runtime_status()}})


@app_data.route('/ai/config', methods=['PUT'])
@admin_api('admin')
def ai_config_put():
    """更新 AI 問答設定（部分更新；api_key 沒帶＝不動、空字串＝清掉）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            enabled: {type: boolean}
            order: {type: array, items: {type: string}}
            user_per_minute: {type: integer}
            user_per_day: {type: integer}
            providers: {type: object, description: "{gemini: {enabled, model, api_key}, groq: {...}, cerebras: {...}, openrouter: {...}, openai: {...}}"}
            rules: {type: string, description: 回答規範（空字串＝恢復預設）}
            search: {type: object, description: "{provider: ''／tavily／brave, api_key}"}
    responses:
      200:
        description: 更新後的設定
      400:
        description: 格式錯誤
    """
    try:
        data = ai_config.update(request.get_json(silent=True) or {}, updated_by=get_jwt_identity())
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    # 不記 key 內容
    Log.create(get_jwt_identity(), 'ai_config_update')
    return jsonify({'success': True, 'data': {**data, 'runtime': ai_router.runtime_status()}})


@app_data.route('/ai/models', methods=['GET'])
@admin_api('admin')
def ai_models_list():
    """AI 供應商的模型清單（排程「AI 模型清單」從各家 /models 更新）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: provider, type: string, description: "gemini／groq／cerebras／openrouter／openai，不帶＝全部"}
      - {in: query, name: all, type: string, description: "1＝連非對話模型（嵌入、語音…）也列"}
    responses:
      200:
        description: "data: {rows: [{provider, model, chat, owned_by, context_window, released_at, created_at, disabled_at, updated_at, last_seen_at}], synced_at}"
    """
    provider = request.args.get('provider') or None
    if provider and provider not in ai_config.PROVIDERS:
        return jsonify({'success': False, 'message': '沒有這個供應商'}), 400
    rows = ai_models.list_models(provider, chat_only=request.args.get('all') != '1')
    return jsonify({'success': True, 'data': {'rows': rows, 'synced_at': ai_models.last_synced_at()}})


@app_data.route('/ai/models/sync', methods=['POST'])
@admin_api('admin')
@limiter.limit('6 per minute')
def ai_models_sync():
    """立即更新 AI 模型清單（跟排程同一支，直接在這個請求裡跑；只抓有設 API key 的供應商）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {providers: {key: {seen, added, disabled, restored} 或 {error} 或 {skipped}}, errors, seen, written, retired}"
      400:
        description: 一家都沒設 key，或全部抓取失敗
    """
    try:
        result = ai_models.sync()
    except ai_models.ModelSyncError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    Log.create(get_jwt_identity(), 'ai_models_sync', detail=f"seen={result['seen']} retired={result['retired']}")
    return jsonify({'success': True, 'data': result})


@app_data.route('/ai/test', methods=['POST'])
@admin_api('admin')
def ai_test():
    """後台測試問答（不受「啟用」與每人限流影響）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema: {type: object, properties: {question: {type: string}}}
    responses:
      200:
        description: "data: {answer, providers, tools, ms}"
      400:
        description: 問題是空的、太長，或所有供應商都不能用
    """
    question = ((request.get_json(silent=True) or {}).get('question') or '')
    try:
        result = ai_ask.ask(question, asker=f'admin:{get_jwt_identity()}', source='admin')
    except ai_ask.AskError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': result})


@app_data.route('/ai/search-test', methods=['POST'])
@admin_api('admin')
@limiter.limit('10 per minute')
def ai_search_test():
    """測試網路搜尋設定（用目前存的搜尋服務與 key；會算進每月用量）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema: {type: object, properties: {query: {type: string}, scope: {type: string, description: "official／forum／video／all"}}}
    responses:
      200:
        description: "data: {found, scope, results: [{title, url, snippet, date}]}"
      400:
        description: 沒設定、關鍵字是空的，或搜尋服務回錯誤
    """
    from src.ai import websearch
    body = request.get_json(silent=True) or {}
    try:
        result = websearch.search(str(body.get('query') or ''), str(body.get('scope') or 'all'))
    except websearch.SearchError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': result})


@app_data.route('/ai/logs', methods=['GET'])
@admin_api('admin')
def ai_logs():
    """最近的 AI 問答紀錄。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: limit, type: integer, default: 30}
    responses:
      200:
        description: "data: [{question, asker, source, providers, tools, ok, error, answer, ms, created_at}]"
    """
    try:
        limit = int(request.args.get('limit', 30))
    except ValueError:
        limit = 30
    return jsonify({'success': True, 'data': ai_ask.recent_logs(limit)})



# ── 雲端備份（Google 雲端硬碟，src/cloud_backup.py）─────────────────

def _cloud_redirect_uri() -> str:
    # ProxyFix 已還原 Host／協定；這個網址要原封不動登記在 Google Cloud 的 OAuth 用戶端「已授權的重新導向 URI」
    return request.host_url.rstrip('/') + cloud_backup.CALLBACK_PATH


def _cloud_status() -> dict:
    return {**cloud_backup.status(), 'redirect_uri': _cloud_redirect_uri()}


@app_data.route('/cloud-backup', methods=['GET'])
@admin_api('admin')
def cloud_backup_get():
    """雲端備份設定與最近結果（密鑰只給遮蔽過的）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {client_id, has_client_secret, masked_client_secret, connected, email, folder_url, keep, redirect_uri, history}"
    """
    return jsonify({'success': True, 'data': _cloud_status()})


@app_data.route('/cloud-backup', methods=['PUT'])
@admin_api('admin')
def cloud_backup_put():
    """更新雲端備份設定（client_secret 沒帶＝不動）。換了用戶端 ID／密鑰要重新連結帳號。
    ---
    tags: [Data]
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            client_id: {type: string}
            client_secret: {type: string}
            keep: {type: integer, description: "雲端保留最近幾份（1～365）"}
            alert_webhook: {type: string, description: "備份失敗通知的 Discord Webhook（空字串＝清掉、沒帶＝不動）"}
            alert_days: {type: integer, description: "超過幾天沒有成功備份就通知（1～30，預設 3）"}
            encrypt_password: {type: string, description: "備份檔加密密碼（8～200 字，空字串＝不加密、沒帶＝不動）"}
    responses:
      200:
        description: 更新後的設定
      400:
        description: 格式錯誤
    """
    try:
        cloud_backup.update(request.get_json(silent=True) or {}, get_jwt_identity())
    except ValueError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    Log.create(get_jwt_identity(), 'cloud_backup_update')
    return jsonify({'success': True, 'data': _cloud_status()})


@app_data.route('/cloud-backup/google/auth-url', methods=['POST'])
@admin_api('admin')
def cloud_backup_auth_url():
    """產生 Google 授權網址（後台開新視窗過去，授權完導回 /data/cloud-backup/google/callback）。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {url}"
      400:
        description: 還沒填用戶端 ID／密鑰
    """
    try:
        url = cloud_backup.auth_url(_cloud_redirect_uri(), get_jwt_identity())
    except cloud_backup.CloudBackupError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True, 'data': {'url': url}})


@app_data.route('/cloud-backup/google/callback', methods=['GET'])
@public_api
@limiter.limit('20 per minute')
def cloud_backup_callback():
    """Google 授權完導回來（不用登入：靠一次性的 state 核對）。處理完導回後台設定頁。
    ---
    tags: [Data]
    parameters:
      - {in: query, name: code, type: string}
      - {in: query, name: state, type: string}
    responses:
      302:
        description: 導回後台 /admin/settings?tab=backup
    """
    back = '/admin/settings?tab=backup&cloud='
    if request.args.get('error'):
        cloud_backup.handle_cancel()
        return redirect(back + 'cancel')
    try:
        res = cloud_backup.handle_callback(request.args.get('code', ''), request.args.get('state', ''))
    except cloud_backup.CloudBackupError as exc:
        return redirect(back + 'error&msg=' + quote(str(exc)[:200]))
    Log.create(res['by'] or 'google', 'cloud_backup_connect', res['email'])
    return redirect(back + 'ok')


@app_data.route('/cloud-backup/alert-test', methods=['POST'])
@admin_api('admin')
@limiter.limit('6 per minute')
def cloud_backup_alert_test():
    """發一則測試通知到備份失敗通知的 Discord Webhook。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: 已發送
      400:
        description: 沒設 Webhook 或發送失敗
    """
    try:
        cloud_backup.test_alert()
    except cloud_backup.CloudBackupError as exc:
        return jsonify({'success': False, 'message': str(exc)}), 400
    return jsonify({'success': True})


@app_data.route('/cloud-backup/google', methods=['DELETE'])
@admin_api('admin')
def cloud_backup_disconnect():
    """中斷 Google 帳號連結（撤銷授權）。雲端上已經備份的檔案不會刪。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: 更新後的設定
    """
    cloud_backup.disconnect(get_jwt_identity())
    Log.create(get_jwt_identity(), 'cloud_backup_disconnect')
    return jsonify({'success': True, 'data': _cloud_status()})


@app_data.route('/cloud-backup/run', methods=['POST'])
@admin_api('admin')
@limiter.limit('6 per minute')
def cloud_backup_run():
    """立即備份一次到雲端。
    ---
    tags: [Data]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {result: {name, size, removed}, status}"
      400:
        description: 沒連結或上傳失敗（message 是原因）
    """
    try:
        # 軟體下載的大檔交給排程傳（網頁請求有逾時）
        result = cloud_backup.run(get_jwt_identity(), with_software=False)
    except cloud_backup.CloudBackupError as exc:
        return jsonify({'success': False, 'message': str(exc), 'data': _cloud_status()}), 400
    Log.create(get_jwt_identity(), 'cloud_backup_run')
    return jsonify({'success': True, 'data': {'result': result, 'status': _cloud_status()}})
