"""
測試設定與全域 fixture。

MongoDB / Redis 在測試中使用記憶體 mock，不需要任何外部服務。
執行方式：
    pip install -r requirements-test.txt
    pytest              # 執行全部測試
    pytest -v -s        # 詳細輸出
    pytest tests/test_auth.py   # 單一檔案
"""
import os

os.environ.setdefault('TESTING', '1')

# ── 在 Flask app 載入前，替換所有外部依賴 ─────────────────────────

import mongomock
import fakeredis
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

# 1. MongoDB → mongomock（記憶體模式，不需要真實連線）
import src.mongo as _mongo_mod

# pymongo 4.11 起 UpdateOne／ReplaceOne 交給 bulk 時會多帶 sort 參數（預設 None），mongomock 4.3（目前最新版）
# 不認得這個參數就丟 TypeError。我們的程式沒用到 sort，這裡把它拿掉再交給 mongomock。
from mongomock.collection import BulkOperationBuilder as _MockBulk


def _drop_sort(fn):
    def wrapper(self, *args, sort=None, **kwargs):
        return fn(self, *args, **kwargs)
    return wrapper


for _name in ('add_update', 'add_replace'):
    setattr(_MockBulk, _name, _drop_sort(getattr(_MockBulk, _name)))

_MONGO_CLIENT = mongomock.MongoClient()
_MONGO_DB = _MONGO_CLIENT['flask_app_test']
_mongo_mod.get_db = lambda: _MONGO_DB

# 2. Redis → fakeredis（記憶體模式）
import src.redis_client as _redis_mod

_FAKE_REDIS = fakeredis.FakeRedis(decode_responses=True)
_redis_mod.get_redis = lambda: _FAKE_REDIS

# 3. Flask-Limiter → 記憶體 storage（避免連線真實 Redis）
#    在 app/__init__.py 的 `from src.limiter import limiter` 之前替換，
#    後續所有藍圖的 @limiter.limit(...) 裝飾器都會拿到這個記憶體版本。
import src.limiter as _limiter_mod

_limiter_mod.limiter = Limiter(
    key_func=get_remote_address,
    storage_uri='memory://',
    default_limits=[],
    enabled=False,
)

# ─────────────────────────────────────────────────────────────────

import bcrypt
import pytest

# 測試用最低的 bcrypt 輪數（4）：預設 12 輪一次雜湊約 0.3 秒，註冊＋登入玩家就佔掉測試大半時間。
# 只影響測試；src/models/user.py、player.py 照樣呼叫 bcrypt.gensalt()。
_real_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda rounds=4, prefix=b'2b': _real_gensalt(4, prefix)


@pytest.fixture(scope='session')
def app():
    """建立 Flask test app（整個 session 共用一個實例）。"""
    from app import create_app
    flask_app = create_app()
    flask_app.config.update({
        'TESTING': True,
        'RATELIMIT_ENABLED': False,
        'SECRET_KEY': 'test-secret-key',
        'JWT_SECRET_KEY': 'test-jwt-secret-key',
    })
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture(autouse=True)
def clean_db():
    """每個測試結束後清空全部 collection，保持測試隔離。"""
    yield
    for name in _MONGO_DB.list_collection_names():
        _MONGO_DB.drop_collection(name)
    # 翻譯查詢有 process 內快取（src/models/translation.py），collection 清掉了
    # 快取也要跟著清，否則上一個測試查到的翻譯會漏到下一個測試
    from src.models import translation
    translation.clear_cache()
    from src import sc_zh
    sc_zh.clear_display_names()
    sc_zh.clear_manufacturer_names()
    # 概念船清單的模組層快取（src/models/ccu.py）同理
    from src.models import ccu
    ccu._concept_cache.clear()
    ccu._list_cache.clear()
    from src.models import loadout
    loadout._ships_cache.clear()
    from src.models import item as item_model
    item_model._vehicle_facets_cache.clear()
    item_model._GAME_VERSION_CACHES.clear()
    from src.models import vehicle_features
    vehicle_features.clear_caches()
    from src import storage_check
    storage_check._cache.clear()
    from src import token_version
    token_version.clear_cache()
    from src import scunpacked_source
    scunpacked_source.clear_cache()
    from app.item import view as item_view
    item_view._job_counts_cache.clear()
    from src.models import uex_vehicle_price
    uex_vehicle_price._links_cache.clear()
    uex_vehicle_price._buy_index_cache.clear()
    from src.models import uex_commodity_price
    uex_commodity_price._buyable_cache.clear()
    from src.models import uex_item_price
    uex_item_price._buy_index_cache.clear()
    from src import game_version
    game_version._data_version_cache.clear()
    from src.sync_version import clear_ttl_caches
    clear_ttl_caches()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """測試不連外網：沒用 httpx.MockTransport 的請求一律丟 ConnectError（像連不上一樣）。
    以前同步的測試會真的去 GitHub 下載 28 MB 的解包檔，單一測試就跑一分鐘，網路不通時結果也會不一樣。
    真的要測連線行為的測試自己換 transport。"""
    import httpx

    def blocked(self, request):
        raise httpx.ConnectError(f'測試不連外網：{request.url}', request=request)
    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', blocked)


@pytest.fixture(autouse=True)
def clean_redis():
    """每個測試結束後清空 Redis。"""
    yield
    _FAKE_REDIS.flushall()


@pytest.fixture
def seed_admin():
    """建立系統 admin 帳號，回傳 (username, password)。"""
    from src.models.user_template import UserTemplate
    from src.models.user import User
    tid = UserTemplate.ensure_defaults()
    User.create('admin', 'Admin1234!', role='admin', template_id=tid)
    return 'admin', 'Admin1234!'


@pytest.fixture
def admin_token(client, seed_admin):
    """取得 admin JWT access token。"""
    username, password = seed_admin
    resp = client.post('/auth/login', json={
        'username': username,
        'password': password,
    })
    return resp.get_json()['token']


@pytest.fixture
def auth_headers(admin_token):
    """包含 Bearer token 的 Authorization header dict。"""
    return {'Authorization': f'Bearer {admin_token}'}


@pytest.fixture
def seed_translations():
    """寫入測試用翻譯（sc_translations），連同人工條目。

    用法：seed_translations({'vehicle_NameAEGS_Avenger_Stalker_short': ('Avenger Stalker', '復仇者 追獵')})
    值是 (英文, 繁中)；繁中給 None 代表只有英文。可以呼叫多次，會累加。
    """
    from datetime import datetime
    from src.models import translation as T

    def _seed(entries: dict, lang: str = 'zh-TW'):
        now = datetime.utcnow()
        T.sync_manual(now)
        col = _MONGO_DB[T.COLLECTION]
        for key, (en, zh) in entries.items():
            text = {'en': en}
            if zh:
                text[lang] = zh
            col.update_one({'_id': key}, {'$set': {
                'key_lower': key.lower(), 'text': text, 'en_lower': en.lower(),
                'en_norm': T.normalize_english(en),
                'source': T.SOURCE_GAME, 'domain': None, 'h': T.text_hash(text),
                'updated_at': now,
            }}, upsert=True)
        T.mark_synced('test', now)
    return _seed
