"""星際公民遊戲資料來源客戶端（Star Citizen Wiki API + UEX Corp API）。

沒有官方 CIG API，遊戲資料一律來自社群眾包／解包的第三方 API：

  - Star Citizen Wiki API：物品、載具、商品規格。免費、無 token、按 patch 版本分版。
  - UEX Corp API 2.0：價格、終端與商店位置。需要免費 token（後台「資料同步排程」頁設定，或 UEX_API_TOKEN 環境變數）。

本模組只負責「抓取與欄位映射」，寫入主檔由 tasks/scdata_sync.py 負責。
例外：靜態 JSON 檔（scunpacked-data 等）抓下來會存進資料庫快取（src/scdata_cache.py），
沒變動就不重新下載。

Unofficial Star Citizen fan tool. Not affiliated with the Cloud Imperium group of companies.
"""

import logging
import tempfile
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

import httpx

from src import http_retry

from src import (SCDATA_BULK_SIZE, SCDATA_HTTP_TIMEOUT, SCDATA_MAX_RETRIES,
                 SCDATA_PAGE_SIZES, SCDATA_REQUEST_DELAY, SCDATA_USER_AGENT,
                 SCDATA_SCUNPACKED_BASE, SCDATA_TRANSLATION_INI_URL, SCDATA_UEX_API_BASE,
                 SCDATA_WIKI_API_BASE)
from src.sc_zh import (
    amenity_zh,
    clean_mission_text,
    faction_name_zh,
    faction_texts_zh,
    item_name_zh,
    location_name_zh,
    mining_deposit_name_zh,
    mining_resource_name_zh,
    mission_giver_zh,
    mission_text_zh,
    jurisdiction_zh,
    starmap_description_zh,
    starmap_name_zh,
    starmap_type_zh,
)

from src import scdata_cache  # noqa: E402
from src.scdata_loadout import map_fps_item, map_ship_item, map_ship_loadout  # noqa: E402
from src import source_watch  # noqa: E402
from src.scdata_contracts import CONTRACTS_PATH, map_contract  # noqa: E402

logger = logging.getLogger(__name__)

# 1 SCU = 1,000,000 µSCU。API 的 volume_converted 單位是 µSCU
USCU_PER_SCU = 1_000_000

BULK_SIZE = SCDATA_BULK_SIZE


def uscu_to_scu(uscu) -> float:
    """µSCU → SCU。庫存體積計算一律走這個，不要自己除。"""
    return round((uscu or 0) / USCU_PER_SCU, 4)


class ScDataError(Exception):
    """上游 API 取得失敗。"""


# ─────────────────────────────────────────────────────────── HTTP

def build_client(token: str = '', transport: Optional[httpx.BaseTransport] = None) -> httpx.Client:
    """同步用的 httpx client。

    順便計算這個 client 實際送出的請求數（含重試、轉址）與收到幾次 429，
    掛在 `client.sc_counter`：同步完寫進各項目的 last_requests，後台排程頁顯示
    「上次打了上游幾次」，對照 UPSTREAM_PROVIDERS 的次數限制。
    """
    headers = {'User-Agent': SCDATA_USER_AGENT, 'Accept': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    counter = {'requests': 0, 'rate_limited': 0}

    def on_request(_request):
        counter['requests'] += 1

    def on_response(response):
        if response.status_code == 429:
            counter['rate_limited'] += 1

    client = httpx.Client(timeout=SCDATA_HTTP_TIMEOUT, headers=headers, follow_redirects=True,
                          transport=transport,   # 測試用 MockTransport；平常 None
                          event_hooks={'request': [on_request], 'response': [on_response]})
    client.sc_counter = counter
    return client


def request_counts(clients: dict) -> dict:
    """{client 名稱: {'requests': n, 'rate_limited': m}} 的快照（build_client 建的才有計數）。"""
    return {name: dict(getattr(c, 'sc_counter', None) or {'requests': 0, 'rate_limited': 0})
            for name, c in clients.items()}


def requests_used(before: dict, after: dict) -> dict:
    """兩次 request_counts() 快照的差：這段期間各上游打了幾次。沒打的不列。"""
    out = {}
    for name, now in after.items():
        prev = before.get(name) or {}
        n = now.get('requests', 0) - prev.get('requests', 0)
        limited = now.get('rate_limited', 0) - prev.get('rate_limited', 0)
        if n or limited:
            out[name] = {'requests': n, 'rate_limited': limited}
    return out


def _retry_after_seconds(raw: str, fallback: float) -> float:
    """解析 Retry-After（秒數或 HTTP-date，共用 src/http_retry.py）；看不懂用 fallback。

    只認秒數的話，回傳 HTTP-date 的上游會讓 float() 丟 ValueError —— 舊版因此整輪同步直接掛掉。
    """
    v = http_retry.header_seconds(raw)
    return fallback if v is None else v


class _RetryLater(Exception):
    """handle() 丟這個：這次的回應不算數，下一輪再試。sleep=False 表示不用等（例如 304 但快取不完整，改不帶 ETag 重抓）。"""

    def __init__(self, reason: str, sleep: bool = True):
        super().__init__(reason)
        self.sleep = sleep


@contextmanager
def _open(client: httpx.Client, url: str, params, headers, stream: bool):
    if stream:
        with client.stream('GET', url, params=params, headers=headers) as resp:
            yield resp
    else:
        yield client.get(url, params=params, headers=headers) if headers else client.get(url, params=params)


def _request_with_retry(client: httpx.Client, url: str, handle: Callable, *, label: str, params: Optional[dict] = None,
                        headers: Optional[Callable[[], dict]] = None, fail: Optional[Callable[[object], str]] = None,
                        stream: bool = False):
    """共用的下載重試（get_json、fetch_translation_ini、fetch_json_url 都走這裡）。

    - 429：照 Retry-After 等（秒數或 HTTP-date，沒給用目前的退避秒數）。
    - 5xx、連線錯誤、HTTPStatusError、ValueError（JSON 壞掉、內容格式不對）：指數退避（1、2、4…最多 60 秒）重試。
    - 其他狀態碼交給 handle(resp)：回傳值就是結果；丟 ScDataError（例如 4xx）不重試直接往上拋；
      丟 _RetryLater 照節奏再試一次。
    - stream=True 用串流請求（大檔案 handle 可以 resp.iter_bytes() 邊收邊寫），否則一般 client.get。
    重試 SCDATA_MAX_RETRIES 次都失敗丟 ScDataError（訊息用 fail(last_err)，沒給就是「label 重試 N 次後仍失敗」）。
    headers 是函式：每次重試前重新產生（ETag 失效後要拿掉 If-None-Match）。
    """
    delay = 1.0
    last_err = None

    for attempt in range(1, SCDATA_MAX_RETRIES + 1):
        try:
            with _open(client, url, params, headers() if headers else None, stream) as resp:
                if resp.status_code == 429:
                    wait = _retry_after_seconds(resp.headers.get('Retry-After', ''), delay)
                    last_err = f'HTTP 429（Retry-After={resp.headers.get("Retry-After", "-")}）'
                    logger.warning('scdata: %s 429 rate limited, 等 %.1fs 重試 (%d/%d)',
                                   label, wait, attempt, SCDATA_MAX_RETRIES)
                    time.sleep(wait)
                    delay = min(delay * 2, 60)
                    continue

                if resp.status_code >= 500:
                    last_err = f'HTTP {resp.status_code}'
                    logger.warning('scdata: %s HTTP %d, 等 %.1fs 重試 (%d/%d)',
                                   label, resp.status_code, delay, attempt, SCDATA_MAX_RETRIES)
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
                    continue

                return handle(resp)

        except _RetryLater as err:
            last_err = str(err)
            if err.sleep:
                logger.warning('scdata: %s %s (%d/%d)', label, err, attempt, SCDATA_MAX_RETRIES)
                time.sleep(delay)
                delay = min(delay * 2, 60)
        # ValueError 涵蓋 json.JSONDecodeError（維護頁面回 200 + HTML 就是這種）與 handle 自己的格式檢查
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as err:
            last_err = err
            logger.warning('scdata: %s 請求失敗: %s (%d/%d)', label, err, attempt, SCDATA_MAX_RETRIES)
            time.sleep(delay)
            delay = min(delay * 2, 60)

    raise ScDataError(fail(last_err) if fail else f'{label} 重試 {SCDATA_MAX_RETRIES} 次後仍失敗: {last_err}')


def get_json(client: httpx.Client, url: str, params: Optional[dict] = None) -> dict:
    """帶指數退避的 GET（_request_with_retry）。429 / 5xx / 連線錯誤 / 非 JSON 回應都會重試。

    回傳一定是 dict —— 上游若回 JSON 陣列或純字串，呼叫端的
    `payload.get('data')` 會炸在很遠的地方（AttributeError），
    所以在這裡就當成「回應格式不對」處理並重試。
    """
    def handle(resp):
        if 400 <= resp.status_code < 500:
            # 4xx（429 除外）是請求本身有問題（缺參數、token 錯…），重試幾次結果都一樣，
            # 直接回報，順便帶上回應內容——UEX 會在 body 說明缺什麼參數
            raise ScDataError(f'{url} HTTP {resp.status_code}: {resp.text[:300].strip()}')
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            raise ValueError(f'預期 JSON object，收到 {type(payload).__name__}')
        return payload

    return _request_with_retry(client, url, handle, label=url, params=params)


# 部分資源需要額外的查詢參數才會回傳完整資料。
#
# blueprints 的列表回應預設把 ingredients / dismantle_returns / output 留空
# （只給 ingredient_count 這種摘要）。加上 include 之後列表就會帶完整配方，
# 省下逐筆打一千多次明細端點（每張藍圖一次）。
# （任務另外會對「有前置條件」的那幾百筆各打一次明細，見 job_upstreams()。）
WIKI_QUERY_EXTRA: dict = {
    'blueprints': {'include': 'ingredients,output,dismantle_returns'},
    # 任務列表預設只有 has_blueprints 標記，帶 include 才會附上獎勵藍圖池
    # （哪些藍圖、掉落機率）——不用逐筆打 /missions/<uuid>。
    'missions': {'include': 'blueprints'},
}

#: 同一個 collection 放好幾個上游資源時，各資源「自己那一份」的範圍（算筆數、下架都只看這一份）
WIKI_SCOPES: dict = {
    # 多來源合併補上的物品（_source 'scunpacked'／'uex'，src/source_merge.py）不歸 Wiki 管，Wiki 同步不會把它們下架
    'items': {'_source': {'$nin': ['vehicle-items', 'scunpacked', 'uex']}},
    'vehicle-items': {'_source': 'vehicle-items'},
    # 多來源合併補上的艦船（_source 'scunpacked'，Wiki 還沒收錄的新船）不歸 Wiki 管；Wiki 的船同步時寫 _source='vehicles'
    'vehicles': {'_source': {'$ne': 'scunpacked'}},
    # 多來源合併補上的藍圖（Wiki 還沒收錄的，_source 'scunpacked'）同理
    'blueprints': {'_source': {'$ne': 'scunpacked'}},
    # 多來源合併補上的任務（合約解包資料，Wiki 還沒收錄的）同理
    'missions': {'_source': {'$ne': 'scunpacked'}},
}
#: 跟著某個 Wiki 同步項目一起跑的其他 Wiki 資源
WIKI_EXTRA: dict = {
    'items': ['vehicle-items'],
}

# 列表回應欄位太少、要逐筆打明細端點補齊的資源（筆數要小）。
# factions 列表只有名稱／類型／合法與否，說明、總部、聲望階級都只在明細裡；
# 目前 64 筆，多 64 個請求。明細抓失敗就用列表那筆，不拖垮整個資源。
WIKI_DETAIL_RESOURCES = {'factions'}

# 只有部分筆數要補明細、而且只取明細的幾個欄位的資源：resource → (要不要抓的判斷, 要合併的欄位)。
# 任務列表只有 has_prerequisites 是／否，前置任務（prerequisite_groups）只在明細裡；
# 只抓有前置條件的（數百筆，不是全部幾千筆），也只合併前置欄位，不讓明細的其他形狀蓋掉列表（例如 blueprints）。
WIKI_DETAIL_PARTIAL = {
    'missions': (lambda row: bool(row.get('has_prerequisites')), ('prerequisite_groups',)),
}

# wiki_rows() 的絕對安全網：萬一 meta.current_page 卡住不前進，最多跑這麼多
# 頁就強制停止。目前最大的資源（items）約 124 頁，留了充分餘裕。獨立成模組
# 常數是為了讓測試能 monkeypatch 成一個小數字，不用真的跑 500 輪。
WIKI_PAGINATION_MAX_PAGES = 500


def wiki_rows(client: httpx.Client, resource: str, params: Optional[dict] = None) -> Iterator[dict]:
    """走訪 Wiki API 分頁（Laravel JSON:API 風格 page[size] / page[number]）。

    自己算下一頁的 page[number]，**不**跟著 `links.next` 走。

    ⚠️ 這是踩過真的很隱蔽的上游 bug 之後才改的：blueprints 這種帶 include
    的大分頁，實測到從某一頁開始（目前觀察是第 9 頁），上游回應的
    `links`（不只 next，連 first/prev/1/2/...這些分頁按鈕連結全部）會把
    「這次請求本身用的 page[number]」跟「目標頁碼」兩個 query key 一起
    留在 URL 裡，變成 `...page[number]=9&page[size]=50&...&page[number]=10`
    這種帶重複 key 的畸形連結。乍看只是連結長得醜，但實測直接拿這個畸形
    URL 去打，上游會用**第一個** page[number]（也就是舊頁碼 9），回傳的
    還是第 9 頁的資料，不是第 10 頁——而且拿它自己回的 links.next 再打
    一次，會拿到一模一樣的畸形 URL，形成真正的無窮迴圈（不逾時也不報錯，
    整輪同步卡死）。乾淨地用單一 `page[number]=10` 直接打則能正確拿到
    第 10 頁，證實問題出在上游「產生分頁連結」的邏輯，不是頁碼本身失效。

    改法：完全不解析上游的 links，自己用 `meta.current_page + 1` 組下一頁
    的乾淨請求（跟第一次請求用同一份 base_params，只換 page[number]）。
    `meta.current_page`／`meta.last_page` 這兩個純數字欄位是準的（上游只有
    「產生連結」那段邏輯有 bug，回報目前在第幾頁是對的），拿頁碼自己組
    URL 就完全避開畸形連結，不需要再靠「重複 URL 判斷迴圈」這種被動防禦。

    仍保留一個絕對安全網（WIKI_PAGINATION_MAX_PAGES）：萬一 meta 本身也不
    可信、current_page 卡住不動，最多跑這麼多頁就強制停止，不會真的無窮
    迴圈。

    params：額外的查詢條件（例如 `{'filter[mission_giver]': 'Wikelo'}`），每一頁都會帶。
    """
    base_params = {
        'page[size]': SCDATA_PAGE_SIZES.get(resource, 100),
        **WIKI_QUERY_EXTRA.get(resource, {}),
        **(params or {}),   # 呼叫端額外的條件（例如維克洛：filter[mission_giver]=Wikelo）
    }
    url = f'{SCDATA_WIKI_API_BASE}/{resource}'

    page = 1
    for _ in range(WIKI_PAGINATION_MAX_PAGES):
        payload = get_json(client, url, {**base_params, 'page[number]': page})

        rows = payload.get('data') or []
        meta = payload.get('meta') or {}
        source_watch.note_deprecated(f'wiki:{resource}', meta.get('deprecated_fields'))
        current_page = meta.get('current_page', page)
        last_page = meta.get('last_page', current_page)
        logger.info('scdata: %s 第 %s/%s 頁 (%d 筆, 共 %s)',
                    resource, current_page, last_page, len(rows), meta.get('total', '?'))

        for row in rows:
            yield row

        if not rows or current_page >= last_page:
            return

        # 用回報的 current_page（而不是自己的 page 計數器）算下一頁，
        # 上游如果因為快取或其他原因把某一頁重複回給我們，至少不會因為
        # 「頁碼一直往前跳」而卡死——跳號也能正確接續下一頁。
        page = current_page + 1
        time.sleep(SCDATA_REQUEST_DELAY)
    else:
        logger.error(
            'scdata: %s 分頁超過 %d 頁仍未結束，判定 meta 不可信，強制停止',
            resource, WIKI_PAGINATION_MAX_PAGES)


def wiki_detail(client: httpx.Client, resource: str, uuid: str) -> Optional[dict]:
    """單筆明細（`/<resource>/<uuid>` 的 data）。抓不到回 None，由呼叫端退回用列表資料。"""
    if not uuid:
        return None
    try:
        payload = get_json(client, f'{SCDATA_WIKI_API_BASE}/{resource}/{uuid}')
    except ScDataError as err:
        logger.warning('scdata: %s/%s 明細抓取失敗，改用列表資料：%s', resource, uuid, err)
        return None
    data = payload.get('data')
    return data if isinstance(data, dict) else None


def uex_rows(client: httpx.Client, resource: str, params: Optional[dict] = None) -> list:
    """UEX 回應格式：{"status": "ok", "data": [...]}"""
    payload = get_json(client, f'{SCDATA_UEX_API_BASE}/{resource}/', params=params)
    status = payload.get('status')
    if status != 'ok':
        raise ScDataError(f'UEX {resource} 回傳 status={status}')
    return payload.get('data') or []


def fetch_translation_ini(client: httpx.Client, url: str = '') -> str:
    """下載社群繁中化包的 global.ini（約 10MB 純文字），回傳解碼後的字串。

    重試邏輯（429 / 5xx / 連線錯誤）走 _request_with_retry。檔頭有 UTF-8
    BOM，用 utf-8-sig 解碼去掉。內容明顯不像 global.ini（太短）也當成失敗重試，
    避免 GitHub 回一頁錯誤 HTML 就被當成「翻譯全部消失」寫進資料庫。
    """
    url = url or SCDATA_TRANSLATION_INI_URL

    def handle(resp):
        resp.raise_for_status()
        text = resp.content.decode('utf-8-sig')
        if text.count('=') < 1000:
            raise ValueError(f'內容不像 global.ini（只有 {len(text)} 字元）')
        return text

    return _request_with_retry(client, url, handle, label='翻譯包',
                               fail=lambda err: f'翻譯包下載失敗（{url}）：{err}')


#: 遊戲英文在地化表（scunpacked-data），翻譯同步的英文主語言來源
SCUNPACKED_LABELS_PATH = 'labels.json'


def _loc_key(raw_key) -> str:
    """localization key 正規化：去掉 BOM 與 `,P` 之類的旗標（英文表與翻譯包都有，
    位置一樣——約 1.3 萬筆），兩邊才對得上。"""
    return str(raw_key).lstrip('\ufeff').split(',', 1)[0].strip()


def iter_translation_ini(text: str):
    """逐行解析 global.ini，yield (key, value)。值原樣保留（包含字面上的 \\n）。

    自己用 str.find 逐行切，不用 splitlines()／StringIO：檔案約 10MB、9 萬行，
    splitlines 會一次產生整份字串清單，StringIO 會再複製一份（而且是較寬的內部
    編碼），worker 記憶體（256MB）吃不消多留一份。
    """
    text = text or ''
    pos = 1 if text.startswith('\ufeff') else 0
    size = len(text)
    while pos < size:
        end = text.find('\n', pos)
        if end == -1:
            end = size
        line = text[pos:end].rstrip('\r')
        pos = end + 1
        if '=' not in line or line.lstrip().startswith(';'):
            continue
        key, value = line.split('=', 1)
        key = _loc_key(key)
        if key:
            yield key, value


def normalize_labels(labels: dict) -> dict:
    """遊戲英文表 → {正規化後的 key: 英文}（去掉 BOM／`,P`，沒有英文的丟掉）。

    同步時先轉好就把原始 dict 丟掉，再去下載翻譯包——兩份 10MB 級的表不要同時
    留在 worker 記憶體裡（container 只有 256MB）。
    """
    english = {}
    for raw_key, en in labels.items():
        if isinstance(en, str) and en.strip():
            english[_loc_key(raw_key)] = en.strip()
    return english


def iter_translation_entries(english: dict, ini_text: str, lang: str):
    """遊戲英文表（normalize_labels 的結果）+ 某語言的 global.ini → yield (_id, text, None)。

    ⚠️ 會邊處理邊把 english 裡用過的 key 拿掉（省下另外記一份「處理過哪些 key」
    的集合），呼叫端傳進來的 dict 之後就不完整了，不要再拿去用。

    以英文表為準（英文是主語言）。翻譯包有、英文表沒有的 key 也收，英文就用
    翻譯包中英並列格式裡的英文（「English\\n中文」的前半）；兩邊都沒有英文的
    不收（沒有英文就無從反查）。中英並列格式會拿掉英文部分，見
    src/models/translation.py 的 strip_english。
    """
    from src.models.translation import LANG_EN, strip_english

    for key, value in iter_translation_ini(ini_text):
        en = english.pop(key, None)
        if not en:
            en = value.split('\\n', 1)[0].strip() if '\\n' in value else ''
            if not en:
                continue
        text = {LANG_EN: en}
        translated = strip_english(value, en)
        if translated:
            text[lang] = translated
        yield key, text, None

    # 剩下的是翻譯包沒有的 key：只有英文
    while english:
        key, en = english.popitem()
        yield key, {LANG_EN: en}, None


def fetch_json_url(client: httpx.Client, url: str, expect: type = list, label: str = ''):
    """抓一個靜態 JSON（GitHub raw／GitHub API，單一請求、無分頁、無 token），存進資料庫快取。

    這批檔案的回應是「裸陣列」（`[...]`），不是 Wiki API 那種 `{"data": [...]}`
    包裝，跟 get_json() 預期回傳 dict 的假設不同，所以另外寫一支；重試邏輯
    （429 / 5xx / 連線錯誤都重試）跟 get_json() 共用 _request_with_retry。

    內容存在資料庫（src/scdata_cache.py）：帶上次的 ETag 問上游，回 304 就直接讀資料庫、不下載；
    有新版才串流下載到暫存檔、一筆一筆解析寫進資料庫。陣列回傳 JsonRows（len()、迭代跟 list 一樣，
    用游標讀，大檔案不會整份放進記憶體），物件回傳 dict。

    :param url: 完整網址；label 是 log 用的名稱（沒給就用網址）
    :param expect: 預期的最外層型別；大部分檔案是陣列，labels.json（遊戲英文在地化表）是物件
    """
    path = label or url
    cached = scdata_cache.meta(url)
    state = {'etag': bool(cached and cached.get('etag'))}

    def headers():
        return {'If-None-Match': cached['etag']} if state['etag'] else {}

    def handle(resp):
        if resp.status_code == 304:
            rows = scdata_cache.load(url, expect)
            if rows is not None:
                scdata_cache.touch(url)
                logger.info('scdata: %s 沒有變動（304），用資料庫裡的版本', path)
                return rows
            # 資料庫那份不完整：馬上不帶 ETag 重抓
            state['etag'] = False
            raise _RetryLater('304 但資料庫裡的版本不完整', sleep=False)
        resp.raise_for_status()
        return _store_response(url, resp.iter_bytes(), resp.headers.get('ETag', ''), expect, path)

    return _request_with_retry(client, url, handle, label=f'scunpacked {path}', headers=headers, stream=True,
                               fail=lambda err: f'{path} 重試 {SCDATA_MAX_RETRIES} 次後仍失敗: {err}')


def _store_response(url: str, chunks, etag: str, expect: type, label: str):
    """回應內容先串流寫到暫存檔，再交給 scdata_cache.store() 一筆一筆解析存進資料庫。"""
    with tempfile.TemporaryFile() as fp:
        for chunk in chunks:
            fp.write(chunk)
        return scdata_cache.store(url, fp, expect, etag=etag, label=label)


def fetch_scunpacked_rows(client: httpx.Client, path: str, expect: type = list):
    """抓 scunpacked-data 的靜態 JSON 檔；path 相對於來源根目錄，例如 'resources/resources.json'。
    來源預設是官方（SCDATA_SCUNPACKED_BASE），官方還沒跟上遊戲改版時可以自動換成同格式的鏡像（src/scunpacked_source.py）。"""
    from src import scdump, scunpacked_source
    if path.endswith('.jsonl.xz'):
        return fetch_contract_rows(client, path)
    base = scunpacked_source.base(client)
    if base == scunpacked_source.LOCAL_BASE:
        # 自己解包（後台上傳）的資料：讀伺服器上的檔案；這份沒有這個檔就改抓其他鏡像裡版本最新的
        rows = scdump.fetch_local(path, expect)
        if rows is not None:
            return rows
        base = scunpacked_source.fallback_bases(client)[0]
        logger.warning('scdata: 自己解包的資料沒有 %s，改抓 %s', path, scunpacked_source.label_of(base))
    return fetch_json_url(client, f'{base}/{path}', expect, label=f'scunpacked {path}')


def fetch_contract_rows(client: httpx.Client, path: str):
    """合約（JSON Lines，src/scdata_contracts.py）→ slim 後的 JsonRows；哪個來源都沒有這個檔回 None（呼叫端跳過）。
    先用這次選到的解包來源；它沒有（官方 scunpacked-data 沒放合約）就依版本新到舊試其他鏡像（fallback_bases）。"""
    from src import scdata_contracts as C, scdump, scunpacked_source
    base = scunpacked_source.base(client)
    if base == scunpacked_source.LOCAL_BASE:
        rows = scdump.fetch_local(C.LOCAL_CONTRACTS_PATH, list)
        if rows is not None:
            return rows
    # 選到的來源先試，沒有這個檔就照「其他鏡像版本新到舊」逐一試（跟一般檔缺檔時同一套順序）
    bases = ([] if base == scunpacked_source.LOCAL_BASE else [base]) + scunpacked_source.fallback_bases(client, exclude=(base,))
    for b in bases:
        rows = _fetch_contracts_url(client, f'{b}/{path}')
        if rows is not None:
            return rows
    logger.warning('scdata: 解包來源都沒有 %s，這次不更新任務的解包資料', path)
    return None


def _fetch_contracts_url(client: httpx.Client, url: str):
    """下載一個合約檔（.jsonl.xz 或 .jsonl），邊解壓邊 slim，存進資料庫快取（ETag 沒變就不重下）。404 回 None。"""
    import lzma
    from src import scdata_contracts as C
    key = f'{url}#slim{C.SLIM_VERSION}'
    cached = scdata_cache.meta(key)
    state = {'etag': bool(cached and cached.get('etag'))}

    def headers():
        return {'If-None-Match': cached['etag']} if state['etag'] else {}

    def handle(resp):
        if resp.status_code == 404:
            return None
        if resp.status_code == 304:
            rows = scdata_cache.load(key, list)
            if rows is not None:
                scdata_cache.touch(key)
                logger.info('scdata: %s 沒有變動（304），用資料庫裡的版本', url)
                return rows
            state['etag'] = False
            raise _RetryLater('304 但資料庫裡的版本不完整', sleep=False)
        resp.raise_for_status()
        lines = C.xz_lines(resp.iter_bytes()) if url.endswith('.xz') else C.plain_lines(resp.iter_bytes())
        with tempfile.TemporaryFile() as fp:
            try:
                C.write_array(C.iter_jsonl(lines), fp)
            except (lzma.LZMAError, EOFError) as exc:
                raise ValueError(f'合約檔解壓失敗：{exc}') from exc
            return scdata_cache.store(key, fp, list, etag=resp.headers.get('ETag', ''), label=f'合約 {url}')

    return _request_with_retry(client, url, handle, label=f'合約 {url}', headers=headers, stream=True,
                               fail=lambda err: f'{url} 重試 {SCDATA_MAX_RETRIES} 次後仍失敗: {err}')


# ─────────────────────────────────────────────── 欄位映射
#
# 把 WMS 真正會查詢／排序的欄位拉平到頂層（好建索引），
# 原始 JSON 整包塞進 raw 保留 —— 未來要加欄位不用重新抓 API。

def map_item(doc: dict) -> Optional[dict]:
    if not doc.get('uuid'):
        return None

    dim = doc.get('dimension') or {}
    mfr = doc.get('manufacturer') or {}
    desc = doc.get('description') or {}
    name = doc.get('name') or ''

    return {
        '_id': doc['uuid'],
        'class_name': doc.get('class_name'),
        'slug': doc.get('slug'),
        'name': name,
        # 前綴查詢（^abc）要走索引就得靠這個小寫欄位
        'name_lower': name.lower(),
        # 查 sc_translations（翻譯同步在同一輪、主檔之前跑），查不到就是 None
        'name_zh': item_name_zh(name, doc.get('class_name') or ''),
        'description_en': desc.get('en_EN') if isinstance(desc, dict) else None,
        'type': doc.get('type'),
        'sub_type': doc.get('sub_type'),
        'classification': doc.get('classification'),
        'size': doc.get('size'),
        'grade': doc.get('grade'),
        # 組件類別：Civilian／Industrial／Military／Stealth／Competition（翻譯見 sc_zh.item_class_zh）
        'item_class': item_class_of(doc),
        'mass': doc.get('mass'),
        # 倉儲容量計算用，單位是 µSCU
        'volume_uscu': dim.get('volume_converted'),
        'volume_unit': dim.get('volume_converted_unit'),
        'volume_m3': dim.get('volume'),
        'cargo_dimension': dim.get('cargo_dimension'),
        'manufacturer_code': mfr.get('code'),
        'manufacturer_name': mfr.get('name'),
        'is_lootable': doc.get('is_lootable'),
        'is_craftable': doc.get('is_craftable'),
        'is_base_variant': doc.get('is_base_variant'),
        # 限定取得的來源（活動、訂閱者、IAE…）：照樣顯示，玩家頁標「限定取得」
        'event_source': [str(e) for e in doc.get('event_source') or [] if e],
        'tags': doc.get('tags') or [],
        'game_version': doc.get('version'),
        'source_updated_at': doc.get('updated_at'),
        'web_url': doc.get('web_url'),
        # 量子引擎規格（/vehicle-items 的 quantum_drive），航線規劃換引擎用（src/models/nav.py）
        **_quantum_drive_fields(doc.get('quantum_drive')),
        'raw': doc,
    }


def item_class_of(doc: dict) -> Optional[str]:
    """組件類別：Wiki 只有 classification 是 Ship.* 的才給頂層 class，
    沒有的話從遊戲說明的數值（description_data 的 Class）取。"""
    if not isinstance(doc, dict):
        return None
    value = doc.get('class')
    if not value:
        for row in doc.get('description_data') or []:
            if isinstance(row, dict) and (row.get('name') or '').strip().lower() == 'class':
                value = row.get('value')
                break
    return (value.strip() or None) if isinstance(value, str) else None


def grade_letter(grade) -> Optional[str]:
    """等級 → A–G（Wiki 有時給數字 1–7，飛船組件給字母）。"""
    if isinstance(grade, (int, float)) and 1 <= int(grade) <= 7:
        return 'ABCDEFG'[int(grade) - 1]
    if isinstance(grade, str):
        g = grade.strip().upper()
        if g.isdigit():
            return grade_letter(int(g))
        return g[:1] if g[:1] in 'ABCDEFG' and len(g) == 1 else None
    return None


def _quantum_drive_fields(qd) -> dict:
    """Wiki API 量子引擎規格 → qd_speed（公尺／秒）、qd_spool（秒）、qd_cooldown（秒）、
    qd_fuel_per_gm（每 Gm 用掉的量子燃料，單位跟艦船油箱 FuelCapacity 一樣＝quantum_fuel_requirement × 1000）。
    不是量子引擎回空 dict。"""
    if not isinstance(qd, dict):
        return {}
    jump = qd.get('standard_jump') if isinstance(qd.get('standard_jump'), dict) else {}
    requirement = qd.get('quantum_fuel_requirement')
    if not jump.get('drive_speed') or not requirement:
        return {}
    return {
        'qd_speed': jump.get('drive_speed'),
        'qd_spool': jump.get('spool_up_time'),
        'qd_cooldown': jump.get('cooldown_time'),
        'qd_fuel_per_gm': requirement * 1000,
    }


def _en_text(value) -> Optional[str]:
    """Wiki 的多語系欄位（{en_EN: …, de_DE: …}）取英文；本來就是字串的照用。"""
    if isinstance(value, dict):
        value = value.get('en_EN')
    return value.strip() if isinstance(value, str) and value.strip() else None


def map_vehicle(doc: dict) -> Optional[dict]:
    if not doc.get('uuid'):
        return None

    mfr = doc.get('manufacturer') or {}
    crew = doc.get('crew') or {}
    name = doc.get('name') or ''

    return {
        '_id': doc['uuid'],
        'class_name': doc.get('class_name'),
        'slug': doc.get('slug'),
        'name': name,
        'name_lower': name.lower(),
        'game_name': doc.get('game_name'),
        # 注意單位：cargo_capacity 已經是 SCU，vehicle_inventory 是 µSCU
        'cargo_capacity_scu': doc.get('cargo_capacity'),
        'vehicle_inventory_uscu': doc.get('vehicle_inventory'),
        'inventory_containers': doc.get('inventory_containers') or [],
        'cargo_grids': doc.get('cargo_grids') or [],
        'ore_capacity': doc.get('ore_capacity'),
        'mass_hull': doc.get('mass_hull'),
        'crew_min': crew.get('min'),
        'crew_max': crew.get('max'),
        'size_class': doc.get('size_class'),
        'career': doc.get('career'),
        'role': doc.get('role'),
        'manufacturer_code': mfr.get('code'),
        'manufacturer_name': mfr.get('name'),
        'is_spaceship': doc.get('is_spaceship'),
        'is_gravlev': doc.get('is_gravlev'),
        'msrp': doc.get('msrp'),
        # 開發狀態（flight-ready／in-concept…，Wiki 給多語系物件，存英文）：in-concept 的玩家頁標「概念階段」
        'production_status': _en_text(doc.get('production_status')),
        'game_version': doc.get('version'),
        'source_updated_at': doc.get('updated_at'),
        'web_url': doc.get('web_url'),
        'raw': doc,
    }


def map_commodity(doc: dict) -> Optional[dict]:
    if not doc.get('uuid'):
        return None

    name = doc.get('name') or ''
    return {
        '_id': doc['uuid'],
        'key': doc.get('key'),
        'slug': doc.get('slug'),
        'name': name,
        'name_lower': name.lower(),
        'display_name': doc.get('display_name'),
        'commodity_groups': doc.get('commodity_groups') or [],
        # 貨櫃拆併櫃用：可用的箱體規格（SCU）
        'box_sizes_scu': doc.get('box_sizes_scu') or [],
        'density_g_per_cc': doc.get('density_g_per_cc'),
        'is_mineable': doc.get('is_mineable'),
        'has_salvage': doc.get('has_salvage'),
        'tier': doc.get('tier'),
        'web_url': doc.get('web_url'),
        # 取得方式（礦物資料庫「特殊取得」自動判斷用，見 src/models/mineral_source.py 的 auto_sources）：
        # methods＝FPS／Ship／GroundVehicle／Harvestable…、systems／location_count＝遊戲資料標出的產地
        'kind': doc.get('kind'),
        'methods': doc.get('methods') or [],
        'systems': doc.get('systems') or [],
        'location_count': len(doc.get('locations') or []),
        'description': doc.get('description'),
        'raw': doc,
    }


def map_blueprint(doc: dict) -> Optional[dict]:
    """製造藍圖（Star Citizen 4.10 的 crafting 配方）。

    ⚠️ 這是**遊戲主檔**，跟 src/models/blueprint.py 的 `blueprints` collection
    是兩件不同的事：
      - blueprint_master（這裡）＝ 遊戲裡總共存在哪些配方，由 API 同步，唯讀
      - blueprints        ＝ 某個玩家聲稱自己擁有哪張藍圖，玩家自己填

    兩者靠 blueprints.blueprint_uuid 連起來（可為空，允許自由輸入）。

    `output_item_uuid` 直接對得上 item_master._id，所以「這張藍圖產出哪個物品」
    「這個物品要什麼材料」都能 join 現有物品主檔。
    """
    if not doc.get('uuid'):
        return None

    output = doc.get('output') or {}
    name = doc.get('output_name') or output.get('name') or ''

    # ingredients 只在帶 include 時才有內容（見 WIKI_QUERY_EXTRA），
    # 拉平成精簡結構方便前端直接用，原始資料仍在 raw。
    ingredients = []
    for ing in (doc.get('ingredients') or []):
        ingredients.append({
            'name': ing.get('name'),
            'kind': ing.get('kind'),
            'item_uuid': ing.get('item_uuid'),
            'resource_type_uuid': ing.get('resource_type_uuid'),
            'quantity': ing.get('quantity'),
            'quantity_scu': ing.get('quantity_scu'),
        })

    dismantle = []
    for ret in (doc.get('dismantle_returns') or []):
        dismantle.append({
            'name': ret.get('name'),
            'resource_type_uuid': ret.get('resource_type_uuid'),
            'quantity_scu': ret.get('quantity_scu'),
        })

    return {
        '_id': doc['uuid'],
        # 例如 BP_CRAFT_AMRS_LaserCannon_S1
        'key': doc.get('key'),
        'name': name,
        # 前綴查詢（^abc）要走索引就得靠這個小寫欄位（比照 map_item）
        'name_lower': name.lower(),
        'name_zh': item_name_zh(name, doc.get('output_class') or ''),
        'category_uuid': doc.get('category_uuid'),
        # 對應 item_master._id
        'output_item_uuid': doc.get('output_item_uuid'),
        'output_class': doc.get('output_class'),
        'output_type': output.get('type'),
        'output_type_label': output.get('type_label'),
        'output_sub_type': output.get('sub_type') or output.get('subtype'),
        'output_grade': output.get('grade'),
        'craft_time_seconds': doc.get('craft_time_seconds'),
        'craft_time_label': doc.get('craft_time_label'),
        'is_available_by_default': doc.get('is_available_by_default'),
        'ingredient_count': doc.get('ingredient_count'),
        'unlocking_missions_count': doc.get('unlocking_missions_count'),
        'ingredients': ingredients,
        'dismantle_returns': dismantle,
        'game_version': doc.get('game_version') or doc.get('version'),
        'web_url': doc.get('web_url'),
        'raw': doc,
    }


def _quality_leaves(node: dict) -> list:
    """一個部位可以放的材料（遞迴展開巢狀的 group）。"""
    out = []
    for child in node.get('Children') or []:
        if child.get('Kind') == 'group':
            out += _quality_leaves(child)
        elif child.get('Kind') in ('resource', 'item'):
            out.append({
                'kind': child.get('Kind'),
                'uuid': child.get('UUID'),
                'name': child.get('Name'),
                'quantity_scu': child.get('QuantityScu'),
                'quantity': child.get('Quantity'),
                'min_quality': child.get('MinQuality') or 0,
            })
    return out


def _dismantle_returns(doc: dict) -> list:
    """解包藍圖的拆解回收（Dismantle.Returns，遊戲資料裡的實際數量，不用拿 Efficiency 估算）→ blueprint_master 的格式。
    原料是 SCU，物品類材料（例如 Hadanite）是個數。"""
    dismantle = doc.get('Dismantle') if isinstance(doc.get('Dismantle'), dict) else {}
    out = []
    for r in dismantle.get('Returns') or []:
        if not isinstance(r, dict) or not r.get('Name'):
            continue
        is_item = r.get('Kind') == 'item'
        out.append({'name': r['Name'], 'kind': r.get('Kind'),
                    'item_uuid': r.get('UUID') if is_item else None,
                    'resource_type_uuid': None if is_item else r.get('UUID'),
                    'quantity': r.get('Quantity'), 'quantity_scu': r.get('QuantityScu')})
    return out


def map_blueprint_quality(doc: dict) -> Optional[dict]:
    """藍圖的「品質試算」資料（scunpacked-data blueprints.json）。

    Wiki API 的配方只有材料和數量；scunpacked 這份多了**每個部位（Frame／Barrel…）
    的品質加成**：放進去的材料品質 0–1000 會線性影響某些屬性（例如 Impact Force
    在 Q0 是 ×0.95、Q1000 是 ×1.05），以及每種材料的最低品質。_id 跟 blueprint_master
    一樣是遊戲的藍圖 UUID。只取第一個 tier（目前每張藍圖都只有一個）。
    """
    if not doc.get('UUID'):
        return None
    tiers = doc.get('Tiers') if isinstance(doc.get('Tiers'), list) else []
    tier = tiers[0] if tiers and isinstance(tiers[0], dict) else {}
    requirements = tier.get('Requirements') if isinstance(tier.get('Requirements'), dict) else {}
    slots = []
    for group in requirements.get('Children') or []:
        if not isinstance(group, dict) or group.get('Kind') != 'group':
            continue
        modifiers = []
        for m in group.get('Modifiers') or []:
            q = m.get('QualityRange') or {}
            r = m.get('ModifierRange') if isinstance(m.get('ModifierRange'), dict) else {}
            # 依品質分段：linear 每段是倍率（5.0 起分 0–500、501–1000 兩段，QualityRange／ModifierRange 只有第一段）；
            # linear_integer_additive（例如 Power Pips）每段加減一個整數
            segments = [{'q_min': seg.get('QualityMin'), 'q_max': seg.get('QualityMax'),
                         'at_start': seg.get('AdditiveAtStart', seg.get('ModifierAtStart')),
                         'at_end': seg.get('AdditiveAtEnd', seg.get('ModifierAtEnd'))}
                        for seg in (m.get('ValueSegments') or []) if isinstance(seg, dict)]
            modifiers.append({
                'key': m.get('Key'),
                'name': m.get('Name'),
                'unit_format': m.get('UnitFormat'),
                'type': m.get('ValueRangeType') or 'linear',
                'q_min': q.get('Min', 0),
                'q_max': q.get('Max', 1000),
                'at_min': r.get('AtMinQuality'),
                'at_max': r.get('AtMaxQuality'),
                **({'segments': segments} if segments else {}),
            })
        slots.append({
            'key': group.get('Key'),
            'name': group.get('Name'),
            'required_count': group.get('RequiredCount') or 1,
            'modifiers': modifiers,
            'options': _quality_leaves(group),
        })
    # 上游偶爾有 Output 是空陣列的項目
    output = doc.get('Output') if isinstance(doc.get('Output'), dict) else {}
    avail = doc.get('Availability') if isinstance(doc.get('Availability'), dict) else {}
    return {
        '_id': doc['UUID'],
        'key': doc.get('Key'),
        'output_name': output.get('Name'),
        # 產出物品與預設可用：Wiki 還沒收錄的藍圖用這份補進 blueprint_master（src/source_merge.py supplement_blueprints）
        'output_uuid': output.get('UUID'),
        'output_class': output.get('Class'),
        'output_type': output.get('Type'),
        'output_sub_type': output.get('Subtype') or output.get('SubType'),
        'output_grade': output.get('Grade'),
        'category_uuid': doc.get('CategoryUUID'),
        'available_by_default': avail.get('Default') if isinstance(avail.get('Default'), bool) else None,
        # 獎勵池名稱：活動進度獎勵只看得到這個（src/models/blueprint_event.py）
        'reward_pools': [p['Key'] for p in avail.get('RewardPools') or [] if isinstance(p, dict) and p.get('Key')],
        'craft_time_seconds': tier.get('CraftTimeSeconds'),
        'dismantle_returns': _dismantle_returns(doc),
        'slots': slots,
    }


def map_mining_deposit(doc: dict) -> Optional[dict]:
    """礦床成分機率表（scunpacked-data resources.json 裡 Kind == 'mineable' 的項目）。

    ⚠️ 這是**靜態**的成分機率對照——某種礦床可能含哪些礦物、比例區間（%）、
    出現機率，跟著遊戲改版變動；不是玩家實際掃描一顆礦石時看到的即時「回波」
    數值，那是遊戲端當下隨機生成的，本來就沒有外部資料源可以同步。
    """
    if doc.get('Kind') != 'mineable' or not doc.get('UUID'):
        return None

    comp = doc.get('Composition') or {}
    parts_raw = comp.get('Parts') or []
    if not parts_raw:
        return None

    parts = []
    for part in parts_raw:
        resource_key = part.get('Key')
        parts.append({
            'resource_key': resource_key,
            'resource_name': part.get('Name'),
            # 中文名稱查 sc_translations（見 src/sc_zh.py），是同步當下的快照：
            # 翻譯更新後要等下一次同步才會反映到這個 collection。
            # 查不到就是 None，前端退回顯示英文名。
            'resource_name_zh': mining_resource_name_zh(resource_key, part.get('Name') or ''),
            'min_percentage': part.get('MinPercentage'),
            'max_percentage': part.get('MaxPercentage'),
            'probability': part.get('Probability'),
        })

    # DepositName 幾乎都有值；doc['Name'] 常常是資料集還沒補上的
    # "<= PLACEHOLDER =>"，只在 DepositName 也缺的極端情況才退回去用。
    deposit_name = comp.get('DepositName') or doc.get('Key') or ''

    return {
        '_id': doc['UUID'],
        'key': doc.get('Key'),
        'deposit_name': deposit_name,
        'deposit_name_lower': deposit_name.lower(),
        'deposit_name_zh': mining_deposit_name_zh(deposit_name),
        'tier': doc.get('Tier'),
        'min_distinct_elements': comp.get('MinimumDistinctElements'),
        'parts': parts,
        # 船艦感測器掃描單顆這種礦床/岩石回傳的基準雷達截面訊號值（RS）。
        # 一叢礦石是這個值的整數倍（1~10 顆），例如某礦床單顆訊號 3000，
        # 掃到 3 顆一叢就會顯示 9000 —— 前端「回波比對」拿玩家輸入的
        # 掃描值去反查是哪個礦床（乘以 1~10 有沒有對得上）。
        # 少數 FPS 徒手採礦專用的項目這個值是 0（船艦掃描器用不到），
        # 前端比對時要排除。
        'signature': doc.get('Signature'),
        'raw': doc,
    }


def map_mining_location(doc: dict) -> Optional[dict]:
    """星系／地點 -> 可能出現哪些礦床、機率多少（scunpacked-data locations.json）。

    每筆是一個「地點群組」（Provider），底下 Groups[].Deposits[] 用
    ResourceUUID 連到 resources.json 的礦床項目——查詢端要顯示礦床名稱
    得自己做 id 對照，這裡先只存原始的 uuid 關聯，不在同步階段展開。
    """
    provider = doc.get('Provider') or {}
    provider_uuid = provider.get('UUID')
    if not provider_uuid:
        return None

    groups = []
    for group in (doc.get('Groups') or []):
        deposits = []
        for dep in (group.get('Deposits') or []):
            resource_uuid = dep.get('ResourceUUID')
            if not resource_uuid:
                continue
            deposits.append({
                'resource_uuid': resource_uuid,
                'relative_probability': dep.get('RelativeProbability'),
            })
        if not deposits:
            continue
        groups.append({
            'group_name': group.get('GroupName'),
            'group_probability': group.get('GroupProbability'),
            'deposits': deposits,
        })

    if not groups:
        return None

    locations = doc.get('Locations') or []
    # 有些 Provider 底下掛好幾個 Locations，優先挑有標星系的那筆。
    picked = next((loc for loc in locations if loc.get('System')),
                  locations[0] if locations else {})
    system = picked.get('System')
    location_name = picked.get('Name') or provider.get('Name') or ''
    # 地點類型：planet／moon／lagrange／belt／cluster／cave…（資料庫「礦物資料」顯示用）
    location_type = picked.get('Type') if picked.get('Type') not in (None, '', 'unknown') else None

    return {
        '_id': provider_uuid,
        'provider_name': provider.get('Name'),
        'system': system,
        'location_name': location_name,
        'location_name_lower': location_name.lower(),
        'location_name_zh': location_name_zh(location_name),
        'location_type': location_type,
        'groups': groups,
        'raw': doc,
    }


def _uuid_from_link(link) -> Optional[str]:
    """`https://api.star-citizen.wiki/api/blueprints/<uuid>` → `<uuid>`。"""
    if not isinstance(link, str) or not link.strip():
        return None
    tail = link.rstrip('/').rsplit('/', 1)[-1]
    return tail or None


def _names(values) -> list:
    """星系這類欄位上游可能給字串或 {name: ...}，統一成名稱清單。"""
    out = []
    for v in values or []:
        name = v.get('name') if isinstance(v, dict) else v
        if isinstance(name, str) and name.strip() and name.strip() not in out:
            out.append(name.strip())
    return out


_API_BLUEPRINT_LINK = '/api/blueprints/'


def _entry_blueprint_uuid(entry: dict) -> Optional[str]:
    """獎勵藍圖的一筆 → 藍圖 uuid（找不到回 None，之後再用物品 uuid 對主檔）。

    上游不同端點給的形狀不一樣：明細是「池 → items[]」，每筆 item 的 `uuid` 是
    **產出物品**的 uuid、藍圖 uuid 在 `blueprint_link`（.../api/blueprints/<uuid>）；
    列表帶 include=blueprints 時可能直接是一串藍圖物件。只信 API 連結（網頁連結
    web_blueprint_link 的結尾是名稱 slug，不是 uuid）。
    """
    if entry.get('blueprint_uuid'):
        return str(entry['blueprint_uuid'])
    for field in ('blueprint_link', 'link', 'api_link'):
        link = entry.get(field)
        if isinstance(link, str) and _API_BLUEPRINT_LINK in link:
            return _uuid_from_link(link)
    if str(entry.get('key') or '').upper().startswith('BP_') and entry.get('uuid'):
        return str(entry['uuid'])
    return None


def parse_blueprint_pools(raw) -> tuple:
    """任務的獎勵藍圖 → (pools, 攤平的藍圖 uuid)。

    pools：[{pool_uuid, drop_chance, items: [{name, item_uuid, blueprint_uuid}]}]。
    兩種上游形狀都吃：「池 → items[]」（明細端點），以及直接一串藍圖物件（每筆當成
    自己一個池）。連結裡拿不到藍圖 uuid 的，用產出物品 uuid 到藍圖主檔
    （blueprint_master.output_item_uuid）反查——所以藍圖要先同步過。
    """
    from src.models.item import BlueprintMaster   # 避免 import 迴圈

    pools = []
    for pool in raw or []:
        if not isinstance(pool, dict):
            continue
        entries = pool.get('items') if isinstance(pool.get('items'), list) else [pool]
        chance = pool.get('drop_chance')
        if chance is None and pool.get('drop_chance_percent') is not None:
            chance = pool['drop_chance_percent'] / 100
        if chance is None:
            chance = pool.get('chance')
        items = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            item_uuid = e.get('output_item_uuid') or e.get('item_uuid') \
                or (e.get('uuid') if 'items' in pool or e.get('item_link') else None)
            items.append({
                'name': e.get('name') or e.get('output_name'),
                'item_uuid': item_uuid,
                'blueprint_uuid': _entry_blueprint_uuid(e),
                '_candidates': [v for v in (e.get('uuid'), item_uuid) if v],
            })
        pools.append({'pool_uuid': pool.get('pool_uuid'), 'drop_chance': chance, 'items': items})

    # 連結裡沒有藍圖 uuid 的，用候選 uuid（藍圖本身或產出物品）到主檔對
    missing = {c for p in pools for it in p['items'] if not it['blueprint_uuid'] for c in it['_candidates']}
    resolved = BlueprintMaster.resolve_ids(missing) if missing else {}
    blueprint_uuids = []
    for p in pools:
        for it in p['items']:
            if not it['blueprint_uuid']:
                it['blueprint_uuid'] = next((resolved[c] for c in it['_candidates'] if c in resolved), None)
            it.pop('_candidates', None)
            if it['blueprint_uuid'] and it['blueprint_uuid'] not in blueprint_uuids:
                blueprint_uuids.append(it['blueprint_uuid'])
    return pools, blueprint_uuids


def parse_prerequisite_groups(groups) -> list:
    """任務明細的 prerequisite_groups → [{required_count, missions: [{uuid, title}], required_tags, excluded_tags}]。
    一組＝「下面這些任務要完成 required_count 個」（沒給就是全部）；組與組之間都要滿足。"""
    out = []
    for g in groups or []:
        if not isinstance(g, dict):
            continue
        missions = [{'uuid': m.get('uuid'), 'title': (m.get('title') or '').strip()}
                    for m in (g.get('missions') or []) if isinstance(m, dict) and m.get('uuid')]
        # 標籤可能是字串或 {name, uuid}（例如維克洛的 IntroDone）
        tags = lambda k: [n for n in ((t.get('name') if isinstance(t, dict) else t) for t in (g.get(k) or []))  # noqa: E731
                          if isinstance(n, str) and n]
        if not missions and not tags('required_tags'):
            continue
        count = g.get('required_count')
        out.append({
            'required_count': count if isinstance(count, int) and count > 0 else len(missions),
            'missions': missions,
            'required_tags': tags('required_tags'),
            'excluded_tags': tags('excluded_tags'),
        })
    return out


def map_mission(doc: dict) -> Optional[dict]:
    """任務（Star Citizen Wiki API /missions?include=blueprints）。

    中文標題／說明／發布者／勢力名稱是同步當下從 sc_translations 查的快照
    （翻譯先同步、主檔後同步，見 tasks/scdata_sync.py 的 _do_sync），查不到是 None。
    """
    if not doc.get('uuid'):
        return None

    title = (doc.get('title') or '').strip()
    description = clean_mission_text(doc.get('description') or '') or ''
    texts = mission_text_zh(title, doc.get('description') or '')
    faction = doc.get('faction') or {}
    faction_name = (faction.get('name') or '').strip() if isinstance(faction, dict) else ''
    giver = (doc.get('mission_giver') or '').strip()

    pools, blueprint_uuids = parse_blueprint_pools(doc.get('blueprints'))

    reputation = []
    for rep in (doc.get('reputation_gained') or []):
        if isinstance(rep, dict):
            reputation.append({
                'faction': rep.get('faction'),
                'faction_uuid': rep.get('faction_uuid'),
                'scope': rep.get('scope'),
                'tier': rep.get('tier'),
                'amount': rep.get('amount'),
            })

    out = {
        '_id': doc['uuid'],
        'title': title,
        'title_lower': title.lower(),
        'title_zh': texts['title_zh'],
        'title_key': texts['title_key'],
        'description': description,
        'description_zh': texts['description_zh'],
        'debug_name': doc.get('debug_name'),
        'mission_giver': giver,
        'mission_giver_zh': mission_giver_zh(giver) if giver else None,
        'faction_uuid': faction.get('uuid') if isinstance(faction, dict) else None,
        'faction_name': faction_name,
        'faction_name_zh': faction_name_zh(faction_name) if faction_name else None,
        # 上游的任務分類（Hauling／Assassination／…），畫面上的「類型」
        'reward_scope': doc.get('reward_scope'),
        'illegal': bool(doc.get('illegal')),
        'legality_label': doc.get('legality_label'),
        'rank_index': doc.get('rank_index'),
        'shareable': doc.get('shareable'),
        'once_only': doc.get('once_only'),
        'has_combat': doc.get('has_combat'),
        'has_defend_objective': doc.get('has_defend_objective'),
        'has_hauling': doc.get('has_hauling'),
        'has_chain': doc.get('has_chain'),
        'has_prerequisites': doc.get('has_prerequisites'),
        'enemy_count_min': doc.get('enemy_count_min'),
        'enemy_count_max': doc.get('enemy_count_max'),
        'reward_min': doc.get('reward_min'),
        'reward_max': doc.get('reward_max'),
        'reward_currency': doc.get('reward_currency'),
        'reputation_amount': doc.get('reputation_amount'),
        'reputation_gained': reputation,
        'min_standing_name': doc.get('min_standing_name'),
        'max_standing_name': doc.get('max_standing_name'),
        'min_crime_stat': doc.get('min_crime_stat'),
        'max_crime_stat': doc.get('max_crime_stat'),
        'available_in_prison': doc.get('available_in_prison'),
        'time_to_complete_minutes': doc.get('time_to_complete_minutes'),
        'cooldown_seconds': doc.get('cooldown_seconds'),
        'cooldown_label': doc.get('cooldown_label'),
        'max_players_per_instance': doc.get('max_players_per_instance'),
        'hauling_summary': doc.get('hauling_summary') or [],
        'star_systems': _names(doc.get('star_systems')),
        'variant_count': doc.get('variant_count'),
        'released': doc.get('released'),
        'work_in_progress': doc.get('work_in_progress'),
        'not_for_release': doc.get('not_for_release'),
        'has_blueprints': bool(doc.get('has_blueprints')),
        'blueprint_pools': pools,
        # 攤平的藍圖 uuid（有索引），「這張藍圖由哪些任務解鎖」靠它反查
        'blueprint_uuids': blueprint_uuids,
        'game_version': doc.get('game_version') or doc.get('version'),
        'web_url': doc.get('web_url'),
        'raw': doc,
    }
    # 前置任務只在明細裡（見 WIKI_DETAIL_PARTIAL）；這輪沒抓到明細就不寫，保留上次的
    if 'prerequisite_groups' in doc:
        groups = parse_prerequisite_groups(doc.get('prerequisite_groups'))
        out['prerequisite_groups'] = groups
        # 攤平的前置任務 uuid（有索引），「完成這個任務後可以接哪些」靠它反查
        out['prerequisite_uuids'] = list(dict.fromkeys(m['uuid'] for g in groups for m in g['missions']))
    elif not doc.get('has_prerequisites'):
        # 上游拿掉前置條件了：清掉上次存的
        out['prerequisite_groups'] = []
        out['prerequisite_uuids'] = []
    return out


#: 維克洛（Wikelo Emporium）的交易任務：Wiki API 任務的 mission_giver
WIKELO_GIVER = 'Wikelo'
WIKELO_FACTION = 'Wikelo Emporium'


def is_wikelo_mission(doc: dict) -> bool:
    faction = doc.get('faction') or {}
    name = faction.get('name') if isinstance(faction, dict) else faction
    return (doc.get('mission_giver') or '').strip() == WIKELO_GIVER or (name or '').strip() == WIKELO_FACTION


def _wikelo_entries(rows, amount_keys=('amount',)) -> list:
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or not (r.get('uuid') or r.get('name')):
            continue
        amount = next((r.get(k) for k in amount_keys if isinstance(r.get(k), (int, float))), None)
        out.append({'item_uuid': r.get('uuid'), 'name': (r.get('name') or '').strip(), 'amount': amount})
    return out


def map_wikelo_trade(doc: dict) -> Optional[dict]:
    """維克洛交易（Wiki API 任務明細 `/missions/<uuid>`）→ wikelo_trades 一筆。

    需求（hauling_orders）：[{item_uuid, name, amount, max_amount, min_scu, max_scu, kind}]，amount＝至少要交的數量；
    獎勵（reward_items，沒有就攤平 reward_groups）：[{item_uuid, name, amount}]；
    前置任務（prerequisite_groups，同任務）、維克洛聲望（reputation_gained 裡 Wikelo 的總和）。
    中文標題／說明是同步當下從 sc_translations 查的快照；物品中文名稱在讀取時才對主檔（見 src/models/wikelo.py）。
    """
    if not doc.get('uuid'):
        return None
    title = (doc.get('title') or '').strip()
    texts = mission_text_zh(title, doc.get('description') or '')
    requirements = []
    for r in doc.get('hauling_orders') or []:
        if not isinstance(r, dict) or not (r.get('uuid') or r.get('name')):
            continue
        lo, hi = r.get('min_amount'), r.get('max_amount')
        requirements.append({
            'item_uuid': r.get('uuid'), 'name': (r.get('name') or '').strip(), 'kind': r.get('kind'),
            'amount': lo if lo is not None else hi, 'max_amount': hi if hi not in (None, lo) else None,
            'min_scu': r.get('min_scu'), 'max_scu': r.get('max_scu'),
        })
    rewards = _wikelo_entries(doc.get('reward_items'))
    if not rewards:
        rewards = _wikelo_entries([it for g in (doc.get('reward_groups') or []) if isinstance(g, dict)
                                   for it in (g.get('items') or [])])
    rep = [r for r in (doc.get('reputation_gained') or []) if isinstance(r, dict)]
    wikelo_rep = sum(r.get('amount') or 0 for r in rep
                     if WIKELO_GIVER.lower() in f"{r.get('faction') or ''} {r.get('scope') or ''}".lower())
    groups = parse_prerequisite_groups(doc.get('prerequisite_groups'))
    return {
        '_id': doc['uuid'],
        'title': title,
        'title_lower': title.lower(),
        'title_zh': texts['title_zh'],
        'description': clean_mission_text(doc.get('description') or '') or '',
        'description_zh': texts['description_zh'],
        'debug_name': doc.get('debug_name'),
        'mission_type': doc.get('mission_type'),
        'requirements': requirements,
        'rewards': rewards,
        'reputation_amount': wikelo_rep or None,
        'reputation_gained': [{'faction': r.get('faction'), 'faction_uuid': r.get('faction_uuid'),
                               'scope': r.get('scope'), 'amount': r.get('amount')} for r in rep],
        'prerequisite_groups': groups,
        'prerequisite_uuids': list(dict.fromkeys(m['uuid'] for g in groups for m in g['missions'])),
        # 攤平（有索引）：物品／藍圖／艦船的「維克洛」按鈕靠它反查；艦船獎勵的 uuid 不一定是載具主檔的，另外用名稱對
        'requirement_uuids': list(dict.fromkeys(r['item_uuid'] for r in requirements if r['item_uuid'])),
        'reward_uuids': list(dict.fromkeys(r['item_uuid'] for r in rewards if r['item_uuid'])),
        'reward_names': list(dict.fromkeys(r['name'].lower() for r in rewards if r['name'])),
        'once_only': doc.get('once_only'),
        'shareable': doc.get('shareable'),
        'cooldown_seconds': doc.get('cooldown_seconds'),
        'star_systems': _names(doc.get('star_systems')),
        'game_version': doc.get('game_version') or doc.get('version'),
        'web_url': doc.get('web_url'),
        'raw': doc,
    }


def map_faction(doc: dict) -> Optional[dict]:
    """勢力（Star Citizen Wiki API /factions，列表＋明細合併後的那筆）。

    介紹欄位（說明、總部、領導…）的中文來自翻譯包同前綴的 RepUI 條目
    （見 src/sc_zh.py 的 faction_texts_zh），是同步當下的快照。
    """
    if not doc.get('uuid'):
        return None
    name = (doc.get('name') or '').strip()
    texts = faction_texts_zh(name) if name else {}
    out = {
        '_id': doc['uuid'],
        'name': name,
        'name_lower': name.lower(),
        'name_zh': texts.get('name_zh'),
        'faction_type': doc.get('faction_type'),
        'lawful': doc.get('lawful'),
        'is_npc': doc.get('is_npc'),
        'has_reputation': doc.get('has_reputation'),
        'able_to_arrest': doc.get('able_to_arrest'),
        'polices_criminality': doc.get('polices_criminality'),
        'polices_lawful_trespass': doc.get('polices_lawful_trespass'),
        'no_legal_rights': doc.get('no_legal_rights'),
        'default_reaction': doc.get('default_reaction'),
        # 結構隨上游變動，原樣保留，前端只做容錯顯示
        'reputation_ladder': doc.get('reputation_ladder'),
        'web_url': doc.get('web_url'),
        'raw': doc,
    }
    for field in ('description', 'focus', 'headquarters', 'leadership', 'area', 'founded'):
        value = doc.get(field)
        out[field] = value.strip() if isinstance(value, str) else value
        out[f'{field}_zh'] = texts.get(f'{field}_zh')
    return out


# resource -> (collection 名稱, mapper)。要加新資源就在這裡加一組。
WIKI_RESOURCES: dict = {
    'items': ('item_master', map_item),
    # 飛船組件（量子引擎、護盾、發電機、冷卻器、艦砲…）：跟著「物品」同步項目一起跑，
    # 寫進同一個 item_master（_source 區分，下架時各管各的，見 WIKI_SCOPES）
    'vehicle-items': ('item_master', map_item),
    'vehicles': ('vehicle_master', map_vehicle),
    'commodities': ('commodity_master', map_commodity),
    'blueprints': ('blueprint_master', map_blueprint),
    'factions': ('faction_master', map_faction),
    'missions': ('mission_master', map_mission),
}

# resource -> (collection, 用來組 _id 的欄位候選)
# 註：UEX 欄位名稱依官方文件，第一次同步後請用 db.uex_items.findOne() 確認
UEX_RESOURCES: dict = {
    'items': ('uex_items', ['id']),
    'terminals': ('uex_terminals', ['id']),
    'items_prices_all': ('uex_items_prices', ['id_item', 'id_terminal']),
    # 商品（含礦物）的縮寫代碼 code，例如 AGRI、QUAN；礦物資料庫靠名稱關聯（src/models/uex_commodity.py）
    'commodities': ('uex_commodities', ['id']),
    # 商品（貨物）在每個交易終端的買賣價：玩家頁「查詢 › 商品購買地點」、後台「商品資料庫 › 商品價格」
    # （src/models/uex_commodity_price.py）
    'commodities_prices_all': ('uex_commodities_prices', ['id_commodity', 'id_terminal']),
    # 原礦（未精煉）在各終端的賣價，UEX 另外一個端點；玩家頁礦物卡片「售價 · 原礦」（src/models/uex_commodity_price.py）
    'commodities_raw_prices_all': ('uex_commodities_raw_prices', ['id_commodity', 'id_terminal']),
    # 載具的遊戲內購買價／租船價（src/models/uex_vehicle_price.py）：後台「艦船」、玩家頁「艦隊 › 船艦資料」
    'vehicles': ('uex_vehicles', ['id']),
    'vehicles_purchases_prices_all': ('uex_vehicles_purchases', ['id_vehicle', 'id_terminal']),
    'vehicles_rentals_prices_all': ('uex_vehicles_rentals', ['id_vehicle', 'id_terminal']),
    # 精煉站對每種礦物的產量加成（%）：玩家頁「礦物 › 礦物訊號參考」（src/models/uex_refinery_yield.py）
    'refineries_yields': ('uex_refinery_yields', ['id_commodity', 'id_terminal']),
    # 精煉方式、玩家回報的精煉紀錄（原礦量／產出量／成本／時間）、精煉站容量（src/models/uex_refinery_method.py）
    'refineries_methods': ('uex_refinery_methods', ['id']),
    'refineries_audits': ('uex_refinery_audits', ['id']),
    'refineries_capacities': ('uex_refinery_capacities', ['id']),
}

#: 精煉相關的 UEX 資源另外一個同步項目「UEX 精煉」（uex_refinery），其餘的歸「UEX 價格」（uex）
UEX_REFINERY_RESOURCES = ('refineries_yields', 'refineries_methods', 'refineries_audits', 'refineries_capacities')
UEX_JOB_RESOURCES = {
    'uex': [r for r in UEX_RESOURCES if r not in UEX_REFINERY_RESOURCES],
    'uex_refinery': list(UEX_REFINERY_RESOURCES),
}

#: 同步完要把「這次沒出現的舊列」刪掉的 UEX 資源：價格表的一列＝某終端有在賣／收某商品（或載具），
#: 上游不再回報就代表已經不賣了，留著會讓玩家以為還買得到。
UEX_PRUNE_RESOURCES = {'commodities_prices_all', 'commodities_raw_prices_all', 'items_prices_all',
                       'vehicles_purchases_prices_all', 'vehicles_rentals_prices_all', 'refineries_yields',
                       'refineries_methods', 'refineries_capacities'}
#: 這次抓到的筆數不到上次的這個比例就不刪（上游異常回傳變短時，不要把整張表清掉）
UEX_PRUNE_MIN_RATIO = 0.5

_UNSET_MARKERS = ('<= UNINITIALIZED =>', '<= PLACEHOLDER =>')


def _real_text(value) -> str:
    """scunpacked 的未設定值（'<= UNINITIALIZED =>'、'<= PLACEHOLDER =>'）當成空字串。"""
    if not isinstance(value, str):
        return ''
    value = value.strip()
    return '' if any(m in value for m in _UNSET_MARKERS) else value


def map_starmap(doc: dict) -> Optional[dict]:
    """星圖地點（scunpacked-data starmap.json，約 2,000 筆：星系、行星、衛星、太空站、
    前哨站、小行星…）。

    上層關係只存 parent_uuid；所屬星系、上層名稱要等整份寫完才算得出來，
    同步完由 src/models/starmap.py 的 Starmap.rebuild_hierarchy() 補上。
    中文是同步當下從 sc_translations 查的快照（見 src/sc_zh.py「星圖地點」一節）；
    翻譯更新後由 Starmap.refresh_translations() 重新比對。
    """
    if not doc.get('UUID'):
        return None
    type_ = doc.get('Type') or {}
    type_code = type_.get('Name') or ''
    name = _real_text(doc.get('Name'))
    description = _real_text(doc.get('Description'))
    jurisdiction = doc.get('Jurisdiction') if isinstance(doc.get('Jurisdiction'), dict) else {}
    jurisdiction_name = _real_text(jurisdiction.get('Name'))
    affiliation = doc.get('Affiliation') if isinstance(doc.get('Affiliation'), dict) else {}
    from src.models.starmap import features_from_amenities   # 避免 import 迴圈
    amenities = []
    for a in doc.get('Amenities') or []:
        if not isinstance(a, dict):
            continue
        label = _real_text(a.get('DisplayName')) or _real_text(a.get('Name'))
        if label and label not in (x['name'] for x in amenities):
            amenities.append({'name': label, 'name_zh': amenity_zh(label)})
    quantum = doc.get('QuantumTravel') or {}
    tag = doc.get('LocationHierarchyTag') if isinstance(doc.get('LocationHierarchyTag'), dict) else {}

    return {
        '_id': doc['UUID'],
        'name': name,
        'name_lower': name.lower(),
        'name_zh': starmap_name_zh(name) if name else None,
        'is_named': bool(name),
        'description': description,
        'description_zh': starmap_description_zh(description) if description else None,
        'type': type_code,
        'type_zh': starmap_type_zh(type_code),
        'classification': _real_text(type_.get('Classification')),
        'quantum_travel': bool(type_.get('ValidQuantumTravelDestination')),
        'parent_uuid': doc.get('ParentUUID'),
        'hierarchy_tag': tag.get('Name'),
        'jurisdiction': jurisdiction_name,
        'jurisdiction_zh': jurisdiction_zh(jurisdiction_name) if jurisdiction_name else None,
        'is_prison': bool(jurisdiction.get('IsPrison')),
        'affiliation': _real_text(affiliation.get('DisplayName') or affiliation.get('Name')),
        'amenities': amenities,
        # 同步來的原始設施；後台手動改過的（amenities_override，mapper 不輸出）由
        # Starmap.apply_amenities() 在同步完重新套到 amenities／屬性欄位上
        'amenities_auto': [x['name'] for x in amenities],
        'amenity_count': len(amenities),
        # 各屬性一個布林欄位（has_hangar、shop_weapons…）、機庫／停機坪尺寸、自動「可存放」。
        # 實際的 can_store 要套上人工修正，同步完由 Starmap.apply_storage() 算
        **features_from_amenities(x['name'] for x in amenities),
        'respawn_type': None if doc.get('RespawnLocationType') in (None, 'None') else doc.get('RespawnLocationType'),
        'nav_icon': doc.get('NavIcon'),
        'size': doc.get('Size'),
        'arrival_radius': quantum.get('ArrivalRadius'),
        # 量子航行的阻擋半徑（公尺）：航線規劃判斷直線航段會不會被這顆星體擋住（src/models/nav.py）
        'obstruction_radius': quantum.get('ObstructionRadius'),
        'hide_in_starmap': bool(doc.get('HideInStarmap')),
        'is_scannable': bool(doc.get('IsScannable')),
        'raw': doc,
    }


def map_ship_nav(doc: dict) -> Optional[dict]:
    """艦船的量子航行參數（scunpacked-data ships.json，預設配備的量子引擎），航線規劃用。

    只留有量子引擎的太空船；不存 raw（整份 ships.json 四十多 MB）。
    油耗：ships.json 的 Range 就是「滿油可跑的距離」，所以每公尺耗油＝FuelCapacity / Range。
    """
    qt = doc.get('QuantumTravel') if isinstance(doc.get('QuantumTravel'), dict) else {}
    uuid = doc.get('UUID')
    speed, fuel, rng = qt.get('Speed'), qt.get('FuelCapacity'), qt.get('Range')
    if not uuid or not doc.get('IsSpaceship') or not speed:
        return None
    grids = [g for g in doc.get('CargoGrids') or [] if isinstance(g, dict)]
    class_name = doc.get('ClassName') or ''
    name = _real_text(doc.get('Name'))
    qd = _default_quantum_drive(doc.get('Loadout'))
    return {
        '_id': uuid,
        'class_name': class_name,
        'name': name,
        'name_lower': name.lower(),
        'size': doc.get('Size'),
        'qt_speed': speed,                          # 公尺／秒
        'qt_spool': qt.get('SpoolTime'),            # 秒
        'qt_fuel_capacity': fuel,
        'qt_range': rng,                            # 公尺
        'qt_fuel_per_m': (fuel / rng) if fuel and rng else None,
        'cargo_scu': doc.get('Cargo') or sum(g.get('SCU') or 0 for g in grids),
        # Hull 系列的外掛貨櫃：裝貨後只能停太空站（不能進大氣層）
        'external_cargo': '_hull_' in class_name.lower(),
        'mass': doc.get('Mass'),
        'mass_total': doc.get('MassTotal') or doc.get('Mass'),
        # 預設量子引擎與引擎槽尺寸（航線規劃可以換同尺寸的量子引擎，見 src/models/nav.py）
        'qd_uuid': qd.get('UUID'),
        'qd_class_name': qd.get('ClassName'),
        'qd_size': qd.get('MaxSize') or qd.get('MinSize'),
    }


def _default_quantum_drive(loadout) -> dict:
    """船的預設配備裡第一個量子引擎（Type 是 QuantumDrive.*）那一格，找不到回 {}。"""
    stack = [loadout]
    while stack:
        node = stack.pop(0)
        if isinstance(node, dict):
            if str(node.get('Type') or '').startswith('QuantumDrive') and node.get('ClassName'):
                return node
            stack.extend(v for v in node.values() if isinstance(v, (list, dict)))
        elif isinstance(node, list):
            stack.extend(node)
    return {}


#: 星圖地點的絕對座標（scunpacked-data，{entities: [...], connections: [...]}），
#: 地點同步完由 Starmap.apply_positions() 寫進 starmap_master
SCUNPACKED_POSITIONS_PATH = 'starmap_positions.json'


# resource -> (collection 名稱, 檔案路徑, mapper)。跟 WIKI_RESOURCES 不同的是
# 沒有分頁、不用 token——scunpacked-data 就是幾個公開的靜態 JSON 檔。
SCUNPACKED_RESOURCES: dict = {
    'mining_deposits': ('mining_deposit_master', 'resources/resources.json', map_mining_deposit),
    'mining_locations': ('mining_location_master', 'resources/locations.json', map_mining_location),
    'starmap': ('starmap_master', 'starmap.json', map_starmap),
    'ship_nav': ('ship_nav_master', 'ships.json', map_ship_nav),
    # 藍圖的品質試算資料（部位、品質加成），跟著「藍圖」同步項目一起更新
    'blueprint_quality': ('blueprint_quality_master', 'blueprints.json', map_blueprint_quality),
    # 配裝模擬：艦船配件數值、每艘船的掛點樹（見 src/scdata_loadout.py、src/models/loadout.py）
    'ship_items': ('ship_item_master', 'ship-items.json', map_ship_item),
    # 個人裝備（只取基本資料）：多來源合併補 Wiki 還沒收錄的物品，跟著「物品」同步項目一起更新
    'fps_items': ('fps_item_master', 'fps-items.json', map_fps_item),
    'ship_loadouts': ('ship_loadout_master', 'ships.json', map_ship_loadout),
    # 任務：遊戲的合約定義（社群鏡像的 contracts.jsonl.xz／自己解包的 contracts.jsonl，見 src/scdata_contracts.py），
    # 跟著「任務」同步項目一起更新，多來源合併補 Wiki 還沒收錄的任務
    'contracts': ('contract_master', CONTRACTS_PATH, map_contract),
}

#: 同步項目 → 它包含的 scunpacked 資源（見 src/models/sync_schedule.py 的 SYNC_JOBS）
SCUNPACKED_JOBS: dict = {
    'mining': ['mining_deposits', 'mining_locations'],
    'locations': ['starmap', 'ship_nav'],
    'loadout': ['ship_items', 'ship_loadouts'],
}

#: 掛在 Wiki 同步項目後面一起跑的 scunpacked 資源（例如藍圖品質試算資料只有 scunpacked 有）
SCUNPACKED_EXTRA: dict = {
    'blueprints': ['blueprint_quality'],
    'items': ['fps_items'],
    'missions': ['contracts'],
}


# ─────────────────────────────────────────── 貨物網格（sc-cargo.space）

#: 飛船貨物網格（sc-cargo.space 的資料，MIT）：一艘船一個 JSON（src/grids/<名稱>.json），
#: 列表用 GitHub API 取一次（未登入 60 次/小時），檔案走 raw。
CARGO_GRID_REPO = 'sccargospace/sc-cargo.space'
CARGO_GRID_BRANCH = 'main'
CARGO_GRID_DIR = 'src/grids'
CARGO_GRID_LIST_URL = (f'https://api.github.com/repos/{CARGO_GRID_REPO}/contents/{CARGO_GRID_DIR}'
                       f'?ref={CARGO_GRID_BRANCH}')
CARGO_GRID_RAW_BASE = f'https://raw.githubusercontent.com/{CARGO_GRID_REPO}/{CARGO_GRID_BRANCH}/{CARGO_GRID_DIR}'
CARGO_GRID_WEB_URL = f'https://github.com/{CARGO_GRID_REPO}/tree/{CARGO_GRID_BRANCH}/{CARGO_GRID_DIR}'


def _cargo_num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _cargo_layout(layout) -> Optional[dict]:
    """sc-cargo.space 的版面（official／unofficial）→ 容量、網格清單（每格長寬高、SCU、限制）。"""
    if not isinstance(layout, dict):
        return None
    grids = []
    for gi, group in enumerate(layout.get('groups') or [], start=1):
        group = group if isinstance(group, dict) else {}
        for grid in group.get('grids') or []:
            if not isinstance(grid, dict):
                continue
            w, h, l = (_cargo_num(grid.get(k)) for k in ('width', 'height', 'length'))
            grids.append({
                'group': group.get('name') or f'區 {gi}', 'name': grid.get('name'),
                'width': w, 'height': h, 'length': l, 'scu': w * h * l,
                'max_size': grid.get('maxSize'), 'min_size': grid.get('minSize'),
                'unsecured': bool(grid.get('unsecured')), 'prefer_horizontal': bool(grid.get('preferHorizontal')),
                'x': _cargo_num(group.get('x')) + _cargo_num(grid.get('x')), 'y': _cargo_num(grid.get('y')),
                'z': _cargo_num(group.get('z')) + _cargo_num(grid.get('z')),
            })
    return {
        'name': layout.get('name'),
        'capacity': layout.get('capacity'),
        'grid_scu': sum(g['scu'] for g in grids),
        'grid_count': len(grids),
        'group_count': len(layout.get('groups') or []),
        'grids': grids,
        'max_box': max((g['max_size'] for g in grids if isinstance(g.get('max_size'), (int, float))), default=None),
        'labels': layout.get('labels') or [],
    }


def map_cargo_grid(slug: str, doc: dict) -> Optional[dict]:
    """sc-cargo.space 的一艘船（檔名去掉 .json 當 _id）→ cargo_grid_master。"""
    if not slug or not isinstance(doc, dict) or not doc.get('name') or not isinstance(doc.get('official'), dict):
        return None
    name = str(doc['name']).strip()
    official = _cargo_layout(doc.get('official'))
    unofficial = _cargo_layout(doc.get('unofficial'))
    return {
        '_id': slug,
        'name': name,
        'name_lower': name.lower(),
        'manufacturer': doc.get('manufacturer'),
        'capacity_scu': official['capacity'],
        'grid_count': official['grid_count'],
        'max_box_scu': official['max_box'],
        'official': official,
        'unofficial': unofficial,
        'unofficial_capacity_scu': unofficial['capacity'] if unofficial else None,
        'labels': doc.get('labels') or [],
        'alternative_names': doc.get('alternativeNames') or [],
        'search_aliases': doc.get('searchAliases') or [],
        'source_url': f'{CARGO_GRID_RAW_BASE}/{slug}.json',
        'raw': doc,
    }


def uex_doc_id(row: dict, key_fields: list) -> Optional[str]:
    parts = []
    for field in key_fields:
        value = row.get(field)
        if value in (None, ''):
            return None
        parts.append(str(value))
    return ':'.join(parts)


def has_uex_token() -> bool:
    from src.models.app_setting import UexToken   # 後台設定優先，其次環境變數
    return bool(UexToken.get())


# ─────────────────────────────────────────────────────────── 上游來源一覽

#: 上游服務與已知的次數限制（2026-10 查證；README「排程打的上游 API」一節同步更新）。
#: key 跟 tasks/scdata_sync.py 的 client 名稱一致（client('wiki') / client('uex') / client('github')）。
#: limit_level：hard = 有公開配額、超過會被拒；soft = 會限流但沒公開數字；none = 用到的端點沒有限流。
UPSTREAM_PROVIDERS: dict = {
    'wiki': {
        'short': 'Wiki',
        'name': 'Star Citizen Wiki API',
        'base': SCDATA_WIKI_API_BASE,
        'auth': '不需要',
        'limit_level': 'none',
        # 依 StarCitizenWiki/API 原始碼（develop）：列表／明細 GET 沒掛 throttle，
        # 只有 search 類端點 60 次/分/IP（本站不用）。社群自費維運，仍以 REQUEST_DELAY 節流。
        'limit': '無公開配額；列表端點未限流（搜尋端點 60 次/分/IP，本站未使用）',
        'url': 'https://api.star-citizen.wiki',
    },
    'uex': {
        'short': 'UEX',
        'name': 'UEX Corp API 2.0',
        'base': SCDATA_UEX_API_BASE,
        'auth': 'token',
        'limit_level': 'hard',
        'limit': '120 次/分、172,800 次/日，超過回 requests_limit_reached',
        'url': 'https://uexcorp.space/api/documentation',
    },
    'rsi': {
        'short': 'RSI',
        'name': 'RSI 官方商店（升級工具）',
        'base': 'https://robertsspaceindustries.com',
        'auth': '不需要（匿名 token）',
        'limit_level': 'soft',
        'limit': '非公開 API、沒有公開配額；每輪約打 7 次（升級工具 4 次＋商店清單約 3 頁），排程每 6 小時一次',
        'url': 'https://robertsspaceindustries.com/pledge/ship-upgrades',
    },
    'rsi_support': {
        'short': 'RSI 客服',
        'name': 'RSI 客服知識庫（Zendesk 公開 API）',
        'base': 'https://support.robertsspaceindustries.com',
        'auth': '不需要',
        'limit_level': 'soft',
        'limit': 'Zendesk 公開文章 API；每輪只打 1 次，排程每天一次',
        'url': 'https://support.robertsspaceindustries.com/hc/en-us/articles/360003093114-Loaner-Ship-Matrix',
    },
    'cargodeck': {
        'short': 'CargoDeck',
        'name': 'SC CargoDeck 官方 MCP Server',
        'base': 'https://sccargodeck.com/mcp',
        'auth': '不需要',
        'limit_level': 'soft',
        'limit': '公開 MCP（唯讀、無狀態）、沒有公開配額；每輪只打 1 次（get_cargodeck_status），排程每小時一次',
        'url': 'https://sccargodeck.com/mcp',
    },
    'openhangar': {
        'short': 'Open Hangar',
        'name': 'Open Hangar 商店歷史（CC BY 4.0）',
        'base': 'https://openhangar.space',
        'auth': '不需要',
        'limit_level': 'soft',
        'limit': '公開 API、沒有公開配額；每輪只打 1 次，排程每天一次',
        'url': 'https://openhangar.space',
    },
    'ai': {
        'short': 'AI',
        'name': 'AI 供應商的模型清單（Gemini、Groq、OpenAI）',
        'base': '各家 OpenAI 相容 API',
        'auth': '後台「AI 問答」設定的 API key（沒設 key 的那家略過）',
        'limit_level': 'none',
        'limit': '/models 不算對話額度；每輪每家 1 次，排程每天一次',
        'url': 'https://platform.openai.com/docs/api-reference/models/list',
    },
    'google': {
        'short': 'Google',
        'name': 'Google 雲端硬碟（Drive API v3，會員資料備份）',
        'base': 'https://www.googleapis.com/drive/v3',
        'auth': 'OAuth（後台「設定 › 備份」連結 Google 帳號，權限只有 drive.file）',
        'limit_level': 'none',
        'limit': 'Drive API 免費、配額遠高於用量；每輪約 4～5 次（換權杖、上傳、清舊檔），排程每天一次',
        'url': 'https://developers.google.com/workspace/drive/api/guides/about-sdk',
    },
    'github': {
        'short': 'GitHub',
        'name': 'GitHub raw（scunpacked-data、翻譯包）',
        'base': 'https://raw.githubusercontent.com',
        'auth': '不需要',
        'limit_level': 'soft',
        'limit': '未公開數字，流量過大回 429；CDN 快取 5 分鐘',
        'url': 'https://github.com/StarCitizenWiki/scunpacked-data',
    },
}


def job_upstreams() -> dict:
    """同步項目 → 它打的上游端點清單 [{provider, url, note}]（後台排程頁、README 用）。"""
    wiki, uex, raw = SCDATA_WIKI_API_BASE, SCDATA_UEX_API_BASE, SCDATA_SCUNPACKED_BASE
    try:   # scunpacked 換了鏡像（src/scunpacked_source.py）就顯示實際用的那個
        from src import scunpacked_source
        raw = (scunpacked_source.last_choice() or {}).get('base') or raw
    except Exception:  # noqa: BLE001
        pass

    def w(resource, note=''):
        size = SCDATA_PAGE_SIZES.get(resource)
        extra = WIKI_QUERY_EXTRA.get(resource, {})
        query = ''.join(f'&{k}={v}' for k, v in extra.items())
        return {'provider': 'wiki', 'url': f'{wiki}/{resource}?page[size]={size}&page[number]=N{query}',
                'note': note or '分頁'}

    def g(path, note=''):
        return {'provider': 'github', 'url': f'{raw}/{path}', 'note': note}

    def u(path, note=''):
        return {'provider': 'uex', 'url': f'{uex}/{path}', 'note': note}

    out = {
        'translations': [g(SCUNPACKED_LABELS_PATH, '英文原文'),
                         {'provider': 'github', 'url': SCDATA_TRANSLATION_INI_URL, 'note': '繁中翻譯'}],
    }
    extras = {r for rs in WIKI_EXTRA.values() for r in rs}
    for key in WIKI_RESOURCES:
        if key in extras:
            continue
        rows = [w(key)] + [w(r, '飛船組件') for r in WIKI_EXTRA.get(key, [])]
        if key in WIKI_DETAIL_RESOURCES:
            rows.append({'provider': 'wiki', 'url': f'{wiki}/{key}/<uuid>', 'note': '每筆明細一次'})
        if key in WIKI_DETAIL_PARTIAL:
            rows.append({'provider': 'wiki', 'url': f'{wiki}/{key}/<uuid>', 'note': '有前置條件的任務抓明細（前置任務；列表那筆沒變、14 天內抓過的沿用）'})
        rows += [g(SCUNPACKED_RESOURCES[r][1]) for r in SCUNPACKED_EXTRA.get(key, [])]
        out[key] = rows
    for key, resources in SCUNPACKED_JOBS.items():
        out[key] = [g(SCUNPACKED_RESOURCES[r][1]) for r in resources]
    out['locations'].append(g(SCUNPACKED_POSITIONS_PATH, '地點座標'))
    out['uex'] = [u('categories/'), u('items/?id_category=<id>', '每個物品分類一次，間隔 ≥ 0.5 秒')] + \
        [u(f'{r}/') for r in UEX_JOB_RESOURCES['uex'] if r != 'items']
    out['uex_refinery'] = [u(f'{r}/') for r in UEX_JOB_RESOURCES['uex_refinery']]
    out['cargo_grids'] = [{'provider': 'github', 'url': CARGO_GRID_LIST_URL, 'note': '檔案清單（GitHub API）'},
                          {'provider': 'github', 'url': f'{CARGO_GRID_RAW_BASE}/<名稱>.json', 'note': '每艘船一次'}]
    from src import rsi_store
    out['ccu'] = [{'provider': 'rsi', 'url': rsi_store.AUTH_TOKEN_URL, 'note': '匿名 token'},
                  {'provider': 'rsi', 'url': rsi_store.CONTEXT_TOKEN_URL, 'note': '升級工具 context'},
                  {'provider': 'rsi', 'url': rsi_store.GRAPHQL_URL, 'note': 'initShipUpgrade（全部船、單買 SKU）'},
                  {'provider': 'rsi', 'url': rsi_store.GRAPHQL_URL, 'note': 'filterShips（各船的升級 SKU）'},
                  {'provider': 'rsi', 'url': rsi_store.STORE_GRAPHQL_URL,
                   'note': '商店 Standalone Ships（確認單買真的有在賣，每頁 100 筆，約 3 次）'}]
    from src import openhangar
    out['openhangar'] = [{'provider': 'openhangar', 'url': openhangar.CATALOG_URL,
                          'note': '整份商店目錄與上架歷史'}]
    out['wikelo'] = [{'provider': 'wiki', 'url': f'{wiki}/missions?filter[mission_giver]={WIKELO_GIVER}&page[size]=100',
                      'note': '維克洛的任務清單'},
                     {'provider': 'wiki', 'url': f'{wiki}/missions/<uuid>', 'note': '每筆交易一次明細（需求、獎勵）'}]
    out['game_version'] = [{'provider': 'cargodeck', 'url': 'https://sccargodeck.com/mcp',
                            'note': 'MCP tools/call get_cargodeck_status（LIVE／PTU 版本號）'}]
    from src import rsi_loaners
    out['loaners'] = [{'provider': 'rsi_support', 'url': rsi_loaners.ARTICLE_API, 'note': '借用船清單文章（Loaner Ship Matrix）'}]
    from src import ship_images
    out['ship_images'] = [{'provider': 'rsi', 'url': ship_images.MATRIX_URL, 'note': 'Ship Matrix（船名、商店圖網址）'},
                          {'provider': 'rsi', 'url': 'https://media.robertsspaceindustries.com/<id>/store_small.jpg',
                           'note': '只下載新船、網址變了、檔案不見的圖（每艘縮圖＋大圖各一張）'}]
    from src import cloud_backup
    out['cloud_backup'] = [{'provider': 'google', 'url': cloud_backup.TOKEN_URL, 'note': '用 refresh token 換存取權杖'},
                           {'provider': 'google', 'url': cloud_backup.UPLOAD, 'note': '上傳會員備份檔（可續傳上傳）'},
                           {'provider': 'google', 'url': f'{cloud_backup.DRIVE}/files', 'note': '列出舊備份，超過保留份數的丟垃圾桶'}]
    from src.ai import config as ai_config
    out['ai_models'] = [{'provider': 'ai', 'url': f"{meta['base_url']}/models", 'note': f"{meta['label']}的模型清單"}
                        for meta in ai_config.PROVIDERS.values()]
    return out
