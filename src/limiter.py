from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from src import REDIS_HOST, REDIS_PORT, REDIS_PASSWORD, REDIS_DB


def _storage_uri() -> str:
    auth = f':{REDIS_PASSWORD}@' if REDIS_PASSWORD else ''
    return f'redis://{auth}{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}'


#: 不登入也能用的 API（@public_api）每個 IP 的預設上限：正常瀏覽（切分頁、翻頁、邊打邊搜）遠低於這個數字，
#: 只擋一直打的程式。公會成員在同一個網路（同一個 IP）也夠用；會耗運算的端點另外加更低的 @limiter.limit。
PUBLIC_API_LIMIT = '600 per minute'
#: 名稱搜尋（邊打邊查，300ms 防抖）
SEARCH_LIMIT = '120 per minute'
#: 每次都要彙整或試算的端點（篩選選項、藍圖品質試算）
HEAVY_LIMIT = '60 per minute'

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[],
    storage_uri=_storage_uri(),
)
