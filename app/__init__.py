import ipaddress
import logging
import time
from os import environ
from flask import Flask, request, jsonify
from flask_cors import CORS
from flasgger import Swagger
from flask_jwt_extended import JWTManager
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from app.auth.view import app_auth
from app.user.view import app_user
from app.admin.view import app_admin
from app.log.view import app_log
from app.docs.view import app_docs
from app.device.view import app_device
from app.item.view import app_item
from app.inventory.view import app_inventory
from app.player.view import app_player
from app.player.squad_view import app_squad
from app.blueprint.view import app_blueprint
from app.mining.view import app_mining
from app.mission.view import app_mission
from app.starmap.view import app_starmap
from app.data.view import app_data
from app.loadout.view import app_loadout
from app.links.view import app_links
from app.news.view import app_news
from app.api_key.view import app_api_key
from src import ADMIN_TITLE
from src.limiter import limiter

app = Flask(__name__)

# ⚠️ 只信任「一層」反向代理 —— nginx／web 容器是唯一會直接連到這個
# Flask/gunicorn 的角色（api 服務在 docker-compose.api.yml 只有 expose:，
# 沒有 ports:，不會發布到 host，外部連線一定先經過 nginx 或 web 容器；
# 兩邊的 nginx conf 也都正確設定了 X-Forwarded-For / X-Real-IP）。
#
# 沒有這行，Flask-Limiter 的 get_remote_address()（決定「同一個人」的 key）
# 拿到的是 request.remote_addr，也就是 nginx 容器在 docker network 裡的
# 內部 IP —— 對 Flask 來說每個訪客長得都一樣，所有 rate limit
# （/player/login、/player/register、/player/me/password 的「10 per minute」等）
# 變成整個公會共用同一份額度，而不是每人各自 10 次：一個人多按幾次，
# 或剛好幾個成員同時登入，就會讓其他人平白被 429 擋下來，看起來像是
# 「密碼突然不對」；同時也讓 rate limit 完全失去「擋單一來源暴力破解」的意義。
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


# ── 偵測「真實 IP 沒有傳到後端」的設定問題 ────────────────────────────
# ProxyFix 只信任最後一層。如果前面的 nginx 沒有用 real_ip 還原訪客 IP（例如主機 nginx →
# 容器 nginx 這種兩層代理，見 conf/nginx-web/default.conf），remote_addr 會變成 Docker 閘道
# 這種私有 IP，而真正的公網 IP 停在 X-Forwarded-For 前面幾段——登入失敗鎖定、操作紀錄 IP、
# 限流就會全站共用一個 IP。這種狀況每 10 分鐘最多記一次警告，不影響請求。
_REAL_IP_WARN_INTERVAL = 600
_real_ip_warned_at = [0.0]


def _is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address((value or '').strip())
    except ValueError:
        return False
    return ip.is_global


def warn_if_real_ip_lost(remote_addr: str, forwarded_for: str) -> bool:
    """remote_addr 是私有網段、X-Forwarded-For 裡卻有公網 IP → 記警告並回 True。"""
    try:
        ip = ipaddress.ip_address(remote_addr or '')
    except ValueError:
        return False
    if not ip.is_private or ip.is_loopback:
        return False
    if not any(_is_public_ip(p) for p in (forwarded_for or '').split(',')):
        return False
    now = time.monotonic()
    if now - _real_ip_warned_at[0] >= _REAL_IP_WARN_INTERVAL:
        _real_ip_warned_at[0] = now
        logging.getLogger(__name__).warning(
            '來源 IP 是私有網段 %s，但 X-Forwarded-For 帶有公網 IP（%s）：前面的反向代理沒有還原真實 IP，'
            '登入失敗鎖定、操作紀錄 IP、限流會全站共用同一個 IP。請在每一層 nginx 設定 real_ip'
            '（見 conf/nginx-web/default.conf、README「反向代理與真實 IP」）。',
            remote_addr, forwarded_for)
    return True


@app.before_request
def _check_real_ip():
    warn_if_real_ip_lost(request.remote_addr or '', request.headers.get('X-Forwarded-For', ''))

# Swagger（flasgger）：每個端點 docstring 裡 `---` 以下的 YAML 組成 API 文件。
# 文件只給後台管理員看（審查報告 A8）：/apidocs、/apispec_1.json 都要 admin token（瀏覽器直接開會 401），
# 後台「API 文件」頁走 GET /data/api-spec 拿同一份內容（app/data/view.py）。
template = {
    "swagger": "2.0",
    "info": {
        "title": f"{ADMIN_TITLE} API",
        "description": "星際公民公會工具（後台、玩家頁、Discord bot）的 API。需要 token 的端點："
                       "後台帳號用 POST /auth/login，玩家用 POST /player/login，放在 Authorization: Bearer <token>。",
        "version": "1.0",
    },
    "basePath": "/",
    "securityDefinitions": {
        "Bearer": {
            "type": "apiKey",
            "name": "Authorization",
            "in": "header",
            "description": "JWT token，格式: Bearer <token>"
        }
    }
}


def _docs_admin_only(fn):
    """Swagger 的 /apidocs、/apispec_1.json 只給後台 admin（晚一點 import，避免循環引用）。"""
    from src.permissions import admin_api
    return admin_api('admin')(fn)


swagger = Swagger(app, template=template, decorators=[_docs_admin_only])
jwt = JWTManager(app)


@jwt.token_in_blocklist_loader
def _token_revoked(_header, payload):
    # 改密碼、移除帳號後，之前發的 token 一律失效（src/token_version.py）
    from src import token_version
    return token_version.is_revoked(payload)

limiter.init_app(app)

# CORS origins：
#   - Vite 開發伺服器固定允許
#   - 生產域名從 CORS_ORIGIN 環境變數讀取（可多個，逗號分隔）
_extra = [o.strip() for o in environ.get('CORS_ORIGIN', '').split(',') if o.strip()]
_origins = ['http://localhost:5173'] + _extra
CORS(app, origins=_origins, supports_credentials=True)


@app.route("/")
def status():
    return 'ok'


# 主檔類 GET API 加 ETag（內容沒變回 304），見 src/http_cache.py
from src import http_cache  # noqa: E402
http_cache.register(app)


@app.after_request
def set_security_headers(response):
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    return response


_RATE_UNITS = {'second': '秒', 'minute': '分鐘', 'hour': '小時', 'day': '天',
               'month': '個月', 'year': '年'}


def rate_limit_message(e) -> str:
    """Flask-Limiter 的 429 → 中文訊息，例如「操作太頻繁（上限：每小時 4 次），請稍後再試」。

    套件預設的描述是英文的 "4 per 1 hour"，前端會原樣顯示，使用者看不懂是
    被網站自己的次數限制擋下來。解析不了限制內容時退回不帶上限的通用句子。
    """
    try:
        item = e.limit.limit
        unit = _RATE_UNITS.get(item.GRANULARITY.name, item.GRANULARITY.name)
        per = f'每{unit}' if item.multiples == 1 else f'每 {item.multiples} {unit}'
        return f'操作太頻繁（上限：{per} {item.amount} 次），請稍後再試'
    except Exception:
        return '操作太頻繁，請稍後再試'


@app.errorhandler(429)
def handle_rate_limit(e):
    return jsonify({'success': False, 'message': rate_limit_message(e)}), 429


@app.errorhandler(Exception)
def handle_exception(e):
    if isinstance(e, HTTPException):
        return jsonify({'success': False, 'message': e.description}), e.code
    logging.exception('Unhandled error on %s %s: %s', request.method, request.path, e)
    return jsonify({'success': False, 'message': '伺服器內部錯誤'}), 500


def create_app(config_object=None):
    app.register_blueprint(blueprint=app_auth, url_prefix='/auth')
    app.register_blueprint(blueprint=app_user, url_prefix='/user')
    app.register_blueprint(blueprint=app_admin, url_prefix='/admin')
    app.register_blueprint(blueprint=app_log, url_prefix='/log')
    app.register_blueprint(blueprint=app_device, url_prefix='/device')
    app.register_blueprint(blueprint=app_docs, url_prefix='/docs')
    app.register_blueprint(blueprint=app_item, url_prefix='/item')
    # 配裝模擬：放在 /item 底下，不用新增 nginx／vite 的 API 前綴
    app.register_blueprint(blueprint=app_loadout, url_prefix='/item/loadout')
    app.register_blueprint(blueprint=app_inventory, url_prefix='/inventory')
    app.register_blueprint(blueprint=app_player, url_prefix='/player')
    app.register_blueprint(blueprint=app_squad, url_prefix='/player/squads')
    app.register_blueprint(blueprint=app_blueprint, url_prefix='/blueprint')
    app.register_blueprint(blueprint=app_mining, url_prefix='/mining')
    app.register_blueprint(blueprint=app_mission, url_prefix='/mission')
    app.register_blueprint(blueprint=app_starmap, url_prefix='/starmap')
    app.register_blueprint(blueprint=app_links, url_prefix='/links')
    app.register_blueprint(blueprint=app_data, url_prefix='/data')
    app.register_blueprint(blueprint=app_news, url_prefix='/news')
    app.register_blueprint(blueprint=app_api_key, url_prefix='/data/api-keys')
    if config_object:
        app.config.from_object(config_object)
    return app
