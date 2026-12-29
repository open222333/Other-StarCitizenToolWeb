"""scunpacked-data 的來源（鏡像）選擇：Wiki 維護的官方 scunpacked-data 跟 Wiki API 一起更新，遊戲改版後
常常好幾天到兩週才跟上；社群另外有「同格式」的鏡像（例如 Azharran/sc-unpacked-data，改版後自己解包），
檔名與欄位一樣，換網址就能用。

- 鏡像清單：MIRRORS（官方網址照設定檔 SCDATA_SCUNPACKED_BASE）；設定檔 [SCDATA] SCUNPACKED_MIRRORS 可以再加
  （`名稱=網址,名稱=網址`）。
- 後台設定（app_settings `scunpacked_source`）：mode＝'auto'（預設，挑遊戲版本最新的）或指定某個鏡像的 key；
  prefer_newer＝True 時（預設關，資料衝突以 Wiki 為主），解包資料比 Wiki 新就讓多來源合併先用解包的值（src/source_merge.py）。
- 版本：讀鏡像根目錄的 `_version.json`（Azharran 格式 {jeu: {version, patch, branche}}，或一般的 {version}）；
  官方沒有這個檔，版本當成跟 Wiki 主檔一樣（game_version.data_version()，標 inferred）。
- 自己解包（'self'）：後台上傳的 ScDataDumper 輸出（src/scdump.py），base 是 LOCAL_BASE，讀伺服器上的檔案；
  自動模式下跟其他鏡像一樣新（同一個 patch）時優先用自己的。還沒上傳就當成讀不到版本（不會被選到）。
- 選擇結果在每個 process 快取 CHECK_SECONDS 秒（同步一輪內所有檔案用同一個鏡像），也記在設定裡給後台看。
  choose() 每次都讀一次設定文件與自己解包的上傳時間：後台改設定、上傳自己解包時，其他 process 下一次讀就重選；
  別的 process 按「重新檢查版本」寫進設定的較新結果直接沿用。
"""
import logging
import re
import time
from datetime import datetime
from typing import Optional

import httpx

from src import SCDATA_SCUNPACKED_BASE, config
from src.mongo import get_db

logger = logging.getLogger(__name__)

SETTING_ID = 'scunpacked_source'
CHECK_SECONDS = 600
VERSION_FILE = '_version.json'
TIMEOUT = 15
#: 自己解包的資料不是網址，fetch_scunpacked_rows 看到這個前綴就改讀伺服器上的檔案（src/scdump.py）
LOCAL_BASE = 'local://scdump'
SELF_KEY = 'self'

MIRRORS: dict = {
    'official': {'label': 'StarCitizenWiki 官方', 'base': SCDATA_SCUNPACKED_BASE},
    'azharran': {'label': 'Azharran 鏡像（社群自行解包，非官方）',
                 'base': 'https://raw.githubusercontent.com/Azharran/sc-unpacked-data/master'},
    SELF_KEY: {'label': '自己解包（後台上傳）', 'base': LOCAL_BASE},
}
for _pair in (config.get('SCDATA', 'SCUNPACKED_MIRRORS', fallback='') or '').split(','):
    _key, _, _url = _pair.partition('=')
    if _key.strip() and _url.strip().startswith('https://'):
        MIRRORS[_key.strip()] = {'label': _key.strip(), 'base': _url.strip().rstrip('/')}

_cache: dict = {'at': 0.0, 'choice': None, 'stamp': None}
_PATCH_RE = re.compile(r'^(\d+)\.(\d+)')


def patch_tuple(text) -> tuple:
    """'5.0.205.33738'、'4.10.3-LIVE.13165946'、'5.0' → (主版本, 次版本)；只比到 patch（5.0、4.10），
    解包工具的內部版號（5.0.205）跟遊戲的小版號（5.0.1）不能直接比。不是版本號回 ()。"""
    m = _PATCH_RE.match(str(text or '').strip())
    return (int(m.group(1)), int(m.group(2))) if m else ()


def _doc() -> dict:
    return get_db()['app_settings'].find_one({'_id': SETTING_ID}) or {}


def settings() -> dict:
    d = _doc()
    mode = d.get('mode') if d.get('mode') == 'auto' or d.get('mode') in MIRRORS else 'auto'
    # 預設關：資料衝突時畫面以 Wiki 為主，其他來源的值看玩家頁「其他來源資料」（後台可打開「新版本優先」）
    return {'mode': mode, 'prefer_newer': d.get('prefer_newer') is True}


def save_settings(data: dict, updated_by: Optional[str] = None) -> dict:
    sets = {}
    if 'mode' in data:
        if data['mode'] != 'auto' and data['mode'] not in MIRRORS:
            raise ValueError('沒有這個來源')
        sets['mode'] = data['mode']
    if 'prefer_newer' in data:
        sets['prefer_newer'] = bool(data['prefer_newer'])
    if not sets:
        raise ValueError('沒有要更新的設定')
    sets.update({'updated_at': datetime.utcnow(), 'updated_by': updated_by or None})
    get_db()['app_settings'].update_one({'_id': SETTING_ID}, {'$set': sets}, upsert=True)
    clear_cache()
    return settings()


def clear_cache() -> None:
    _cache.update(at=0.0, choice=None, stamp=None)


def _wiki_version() -> Optional[str]:
    from src import game_version
    return game_version.data_version()


def parse_version_doc(body) -> dict:
    """版本檔（`_version.json`）的內容 → {version, patch, branch, generated_at}（讀不到的是 None）。
    格式：Azharran 的 {jeu: {version, patch, branche}, genere_le}，或一般的 {version, patch, branch, generated_at}；
    沒有 patch 就從 version 推（'5.0.205.33738' → '5.0'）。鏡像（probe）與自己上傳（src/scdump.py）共用。"""
    if not isinstance(body, dict):
        return {'version': None, 'patch': None, 'branch': None, 'generated_at': None}
    game = body.get('jeu') if isinstance(body.get('jeu'), dict) else body
    version = str(game.get('version') or game.get('game_version') or '').strip()[:60] or None
    t = patch_tuple(game.get('patch') or version)
    return {'version': version, 'patch': f'{t[0]}.{t[1]}' if t else None,
            'branch': str(game.get('branch') or game.get('branche') or '').strip()[:80] or None,
            'generated_at': str(body.get('generated_at') or body.get('genere_le') or '').strip()[:40] or None}


def probe(client: httpx.Client, key: str) -> dict:
    """讀某個鏡像的版本：{key, label, base, version, patch, generated_at, inferred, error}。"""
    m = MIRRORS[key]
    out = {'key': key, 'label': m['label'], 'base': m['base'], 'version': None, 'patch': None,
           'generated_at': None, 'inferred': False, 'error': None}
    if m['base'] == LOCAL_BASE:
        from src import scdump
        info = scdump.status()
        if not info['uploaded']:
            out['error'] = '還沒上傳'
        else:
            stamp = str(info['generated_at'] or info['uploaded_at'] or '')
            # 跟其他鏡像一樣顯示成 'YYYY-MM-DD HH:MM:SS'（UTC）
            out.update(version=info['version'], patch=info['patch'],
                       generated_at=stamp.replace('T', ' ').rstrip('Z')[:19] or None)
        return out
    try:
        resp = client.get(f"{m['base']}/{VERSION_FILE}", timeout=TIMEOUT)
        if resp.status_code == 404:
            resp = None
        elif resp.status_code >= 400:
            out['error'] = f'HTTP {resp.status_code}'
            resp = None
    except httpx.HTTPError as exc:
        out['error'] = f'連線失敗：{exc.__class__.__name__}'
        resp = None
    body = None
    if resp is not None:
        try:
            body = resp.json()
        except ValueError:
            out['error'] = f'{VERSION_FILE} 不是 JSON'
    if isinstance(body, dict):
        info = parse_version_doc(body)
        out.update(version=info['version'], patch=info['patch'], generated_at=info['generated_at'])
    if not out['version'] and key == 'official' and not out['error']:
        # 官方沒有版本檔：跟 Wiki API 同一批資料，版本當成跟主檔一樣
        out['version'] = _wiki_version()
        out['inferred'] = True
    if not out['patch'] and out['version']:
        t = patch_tuple(out['version'])
        out['patch'] = f'{t[0]}.{t[1]}' if t else None
    return out


def choose(client: httpx.Client, force: bool = False) -> dict:
    """這次同步要用的鏡像：{key, base, label, version, patch, reason, mirrors: [probe…]}（快取 CHECK_SECONDS 秒）。"""
    now = time.monotonic()
    from src import scdump
    # 快取每個 process 各一份（api、Celery worker）：上傳了新的自己解包、後台改了來源設定（updated_at），
    # 不論是哪個 process 收的都馬上重選；後台按「重新檢查版本」寫進資料庫的較新選擇，直接沿用
    doc = _doc()
    stamp = (scdump.stamp(), str(doc.get('updated_at') or ''))
    cached = _cache['choice']
    if not force and cached and _cache['stamp'] == stamp:
        newer = doc.get('last_choice') or {}
        if isinstance(newer.get('checked_at'), datetime) and isinstance(cached.get('checked_at'), datetime) \
                and newer['checked_at'] > cached['checked_at'] and newer.get('base'):
            _cache.update(at=now, choice=newer)
            return newer
        if now - _cache['at'] < CHECK_SECONDS:
            return cached
    cfg = settings()
    mirrors = [probe(client, key) for key in MIRRORS]
    by_key = {m['key']: m for m in mirrors}
    if cfg['mode'] != 'auto':
        pick, reason = by_key[cfg['mode']], '後台指定'
    else:
        # 挑 patch 最新、讀得到版本的；一樣新時用自己解包的，再來是官方（清單順序在前的）
        usable = [m for m in mirrors if m['patch'] and not m['error']]
        usable.sort(key=lambda m: m['key'] != SELF_KEY)
        pick = max(usable, key=lambda m: patch_tuple(m['patch'])) if usable else by_key['official']
        reason = '自動（遊戲版本最新）' if usable else '自動（都讀不到版本，用官方）'
    # 毫秒精度（跟存進 MongoDB 的一樣），別的 process 比「資料庫那份比較新」才不會誤判
    stamp_dt = datetime.utcnow()
    checked = stamp_dt.replace(microsecond=stamp_dt.microsecond // 1000 * 1000)
    choice = {**{k: pick[k] for k in ('key', 'base', 'label', 'version', 'patch')}, 'reason': reason,
              'mirrors': mirrors, 'checked_at': checked}
    _cache.update(at=now, choice=choice, stamp=stamp)
    try:
        get_db()['app_settings'].update_one({'_id': SETTING_ID}, {'$set': {'last_choice': choice}}, upsert=True)
    except Exception:  # noqa: BLE001 — 記錄失敗不影響同步
        logger.exception('scunpacked_source: 記錄選擇失敗')
    if pick['key'] != 'official':
        logger.info('scunpacked_source: 改用 %s（%s，版本 %s）', pick['key'], reason, pick['version'])
    return choice


def base(client: httpx.Client) -> str:
    """scunpacked 檔案的網址前綴（fetch_scunpacked_rows 用）。選鏡像失敗就退回官方。"""
    try:
        return choose(client)['base']
    except Exception:  # noqa: BLE001
        logger.exception('scunpacked_source: 選擇鏡像失敗，用官方')
        return MIRRORS['official']['base']


def fallback_bases(client: httpx.Client, exclude=()) -> list:
    """選到的來源缺某個檔時，依序要試的其他鏡像網址：讀得到版本的依 patch 新到舊（一樣新照清單順序），
    再來是讀不到版本的；不含自己解包（LOCAL_BASE）與 exclude。最後一定有官方。"""
    try:
        mirrors = choose(client)['mirrors']
    except Exception:  # noqa: BLE001
        logger.exception('scunpacked_source: 讀鏡像版本失敗，缺檔時只試官方')
        mirrors = []
    order = list(MIRRORS)
    usable = sorted((m for m in mirrors if m['patch'] and not m['error']),
                    key=lambda m: (tuple(-x for x in patch_tuple(m['patch'])), order.index(m['key'])))
    rest = [m for m in mirrors if m not in usable]
    out = []
    for m in usable + rest + [{'base': MIRRORS['official']['base']}]:
        b = m['base']
        if b != LOCAL_BASE and b not in exclude and b not in out:
            out.append(b)
    return out


def label_of(base_url: str) -> str:
    return next((m['label'] for m in MIRRORS.values() if m['base'] == base_url), base_url)


def last_choice() -> Optional[dict]:
    return _doc().get('last_choice')


def scunpacked_newer_than_wiki() -> bool:
    """最近一次選到的解包資料 patch 比 Wiki 主檔新（例如 5.0 vs 4.10）。多來源合併的「新版本優先」用。"""
    choice = last_choice() or {}
    mine, wiki = patch_tuple(choice.get('patch') or choice.get('version')), patch_tuple(_wiki_version())
    return bool(mine and wiki and mine > wiki)


def describe() -> dict:
    """後台用：{settings, mirrors: [{key, label}], last_choice, newer_than_wiki, wiki_version}"""
    return {'settings': settings(), 'mirrors': [{'key': k, 'label': m['label']} for k, m in MIRRORS.items()],
            'last_choice': last_choice(), 'newer_than_wiki': scunpacked_newer_than_wiki(),
            'wiki_version': _wiki_version()}
