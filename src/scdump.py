"""自己解包的 scunpacked 資料：在 Windows 桌機跑「解包助手」（src/scdump_helper.ps1，後台「資料同步排程 ›
解包資料來源」下載），把 ScDataDumper 輸出的 JSON 壓成 zip 上傳回來，當成一個解包資料來源（scunpacked_source
的 'self' 鏡像），不用放到 GitHub。

- 上傳：POST /item/scdump/upload，API 金鑰（權限 scdump:write，後台「API 金鑰」建立）；zip 裡只收同步會用到的
  檔案（needed_files()）加上 `_version.json`，其他略過。每次上傳整批換掉上一份（只留一份）。
- 存放：SCDUMP_DIR（預設 <專案>/data/scdump，docker compose 掛 ./data/scdump；api 可寫、worker 唯讀）底下的
  current/；上傳時先解到暫存資料夾，全部成功才換上去，失敗不影響原本那份。
- 紀錄：app_settings `scdump`：{version, patch, branch, generated_at, uploaded_at, uploaded_by, files: [{path, size, sha256}]}。
- 同步讀檔：fetch_local()，跟網路下載一樣存進資料庫快取（src/scdata_cache.py），用檔案的 SHA-256 當 ETag，沒變就不重讀。
"""
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Optional

from src.mongo import get_db

logger = logging.getLogger(__name__)

SETTING_ID = 'scdump'
VERSION_FILE = '_version.json'
CURRENT = 'current'
#: 上傳的 zip 上限（JSON 壓縮後通常一兩百 MB）；解開後全部加起來的上限（防 zip 炸彈）
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
MAX_EXTRACT_BYTES = 4 * 1024 * 1024 * 1024
CHUNK = 1024 * 1024
#: 資料庫快取的網址前綴（scdata_cache 用網址當 key）
CACHE_PREFIX = 'local://scdump/'


class ScdumpError(ValueError):
    pass


def base_dir() -> Path:
    env = os.environ.get('SCDUMP_DIR')
    return Path(env) if env else Path(__file__).resolve().parent.parent / 'data' / 'scdump'


def needed_files() -> list:
    """同步會讀的 scunpacked 檔案（相對路徑），解包助手只打包這些。"""
    from src.scdata import SCUNPACKED_LABELS_PATH, SCUNPACKED_POSITIONS_PATH, SCUNPACKED_RESOURCES
    # 合約在鏡像上是 contracts.jsonl.xz；解包助手串成沒壓縮的 contracts.jsonl（整包 zip 一樣會壓）
    paths = [r[1].removesuffix('.xz') for r in SCUNPACKED_RESOURCES.values()] + \
        [SCUNPACKED_LABELS_PATH, SCUNPACKED_POSITIONS_PATH]
    return sorted(dict.fromkeys(paths))


def meta() -> dict:
    return get_db()['app_settings'].find_one({'_id': SETTING_ID}) or {}


def _clean_name(name: str) -> Optional[str]:
    """zip 裡的路徑 → 'resources/resources.json'；不安全（絕對路徑、..）回 None。"""
    name = (name or '').replace('\\', '/').lstrip('/')
    while name.startswith('./'):
        name = name[2:]
    parts = PurePosixPath(name).parts
    if not parts or any(p in ('', '.', '..') for p in parts) or ':' in parts[0]:
        return None
    return '/'.join(parts)


#: _version.json 最多讀多大（只有幾行；比這大就當格式不對，不整份解壓進記憶體）
VERSION_MAX_BYTES = 64 * 1024


def _parse_version(raw: bytes) -> dict:
    """JSON 解碼＋「沒有版本就丟錯」；欄位規則跟鏡像共用（scunpacked_source.parse_version_doc）。"""
    from src.scunpacked_source import parse_version_doc
    try:
        body = json.loads(raw.decode('utf-8-sig'))
    except (ValueError, UnicodeDecodeError):
        raise ScdumpError(f'{VERSION_FILE} 不是 JSON')
    if not isinstance(body, dict):
        raise ScdumpError(f'{VERSION_FILE} 格式不對')
    info = parse_version_doc(body)
    if not info['version'] or not info['patch']:
        raise ScdumpError(f'{VERSION_FILE} 沒有遊戲版本（例如 {{"version": "5.0.1"}}）')
    return info


def save_upload(stream, uploaded_by: str = '') -> dict:
    """收下上傳的 zip（stream：檔案物件），解開需要的檔案換上去，回傳 status()。格式不對丟 ScdumpError。"""
    root = base_dir()
    root.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(6)
    zip_path, staging = root / f'.upload-{token}.zip', root / f'.staging-{token}'
    try:
        size = 0
        with open(zip_path, 'wb') as fh:
            while True:
                chunk = stream.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise ScdumpError(f'檔案太大（上限 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB）')
                fh.write(chunk)
        if not size:
            raise ScdumpError('檔案是空的')
        try:
            zf = zipfile.ZipFile(zip_path)
        except zipfile.BadZipFile:
            raise ScdumpError('不是 zip 檔')
        wanted = set(needed_files())
        got, skipped, total, version = {}, 0, 0, None
        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = _clean_name(info.filename)
                if name == VERSION_FILE:
                    if info.file_size > VERSION_MAX_BYTES:
                        raise ScdumpError(f'{VERSION_FILE} 太大')
                    with zf.open(info) as fh:
                        version = _parse_version(fh.read(VERSION_MAX_BYTES + 1)[:VERSION_MAX_BYTES])
                    continue
                if name not in wanted:
                    skipped += 1
                    continue
                dest = staging / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                sha, n = hashlib.sha256(), 0
                with zf.open(info) as src, open(dest, 'wb') as out:
                    while True:
                        chunk = src.read(CHUNK)
                        if not chunk:
                            break
                        n += len(chunk)
                        total += len(chunk)
                        if total > MAX_EXTRACT_BYTES:
                            raise ScdumpError('解開後太大')
                        sha.update(chunk)
                        out.write(chunk)
                got[name] = {'size': n, 'sha256': sha.hexdigest()}
        if not version:
            raise ScdumpError(f'zip 裡沒有 {VERSION_FILE}（遊戲版本）')
        if not got:
            raise ScdumpError('zip 裡沒有同步會用到的檔案（例如 ship-items.json、labels.json）')
        (staging / VERSION_FILE).write_text(json.dumps(version, ensure_ascii=False), encoding='utf-8')
        # 換上去：舊的先改名，新的改成 current，再刪舊的（改名是瞬間的，同步中途讀不到半套資料的機會很小）
        current, old = root / CURRENT, root / f'.old-{token}'
        if current.exists():
            current.rename(old)
        staging.rename(current)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        zip_path.unlink(missing_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
    doc = {**version, 'files': [{'path': k, **v} for k, v in sorted(got.items())], 'skipped': skipped,
           'uploaded_at': datetime.utcnow(), 'uploaded_by': uploaded_by or None, 'size': size}
    get_db()['app_settings'].replace_one({'_id': SETTING_ID}, {'_id': SETTING_ID, **doc}, upsert=True)
    from src import scunpacked_source
    scunpacked_source.clear_cache()
    logger.info('scdump: 收到自己解包的資料 %s（%s 個檔案，略過 %s 個）', version['version'], len(got), skipped)
    return status()


def files() -> dict:
    """{路徑: {size, sha256}}"""
    return {f['path']: f for f in meta().get('files') or [] if isinstance(f, dict) and f.get('path')}


def status() -> dict:
    """後台用：{uploaded, version, patch, branch, generated_at, uploaded_at, uploaded_by, size, files: [{path, size}], missing}"""
    m = meta()
    have = files()
    out = {k: m.get(k) for k in ('version', 'patch', 'branch', 'generated_at', 'uploaded_by', 'size', 'skipped')}
    out['uploaded'] = bool(have)
    out['uploaded_at'] = m['uploaded_at'].isoformat() + 'Z' if isinstance(m.get('uploaded_at'), datetime) else None
    out['files'] = [{'path': p, 'size': v.get('size')} for p, v in sorted(have.items())]
    out['missing'] = [p for p in needed_files() if p not in have] if have else []
    return out


def stamp() -> Optional[str]:
    """這份上傳的識別（換了一份就不一樣），scunpacked_source 的快取用。"""
    at = meta().get('uploaded_at')
    return at.isoformat() if isinstance(at, datetime) else None


def delete() -> bool:
    had = bool(meta())
    shutil.rmtree(base_dir() / CURRENT, ignore_errors=True)
    get_db()['app_settings'].delete_one({'_id': SETTING_ID})
    from src import scunpacked_source
    scunpacked_source.clear_cache()
    return had


def fetch_local(path: str, expect: type = list):
    """同步讀自己解包的檔案（跟 fetch_json_url 一樣回 JsonRows／dict）。這份上傳沒有這個檔回 None（呼叫端改抓官方）。"""
    from src import scdata_cache
    info = files().get(path)
    file_path = base_dir() / CURRENT / path
    if not info or not file_path.is_file():
        return None
    url = CACHE_PREFIX + path
    jsonl = path.endswith('.jsonl')
    if jsonl:
        from src import scdata_contracts as C
        etag = f"{info['sha256']}#slim{C.SLIM_VERSION}"
    else:
        etag = info['sha256']
    cached = scdata_cache.meta(url)
    if cached and cached.get('etag') == etag:
        rows = scdata_cache.load(url, expect)
        if rows is not None:
            scdata_cache.touch(url)
            logger.info('scdata: 自己解包的 %s 沒有變動，用資料庫裡的版本', path)
            return rows
    if jsonl:
        # 合約（JSON Lines）：一行一行 slim 成 JSON 陣列再存（見 src/scdata_contracts.py）
        import tempfile
        with open(file_path, 'rb') as raw, tempfile.TemporaryFile() as fp:
            C.write_array(C.iter_jsonl(C.plain_lines(iter(lambda: raw.read(CHUNK), b''))), fp)
            return scdata_cache.store(url, fp, expect, etag=etag, label=f'自己解包 {path}')
    with open(file_path, 'rb') as fp:
        return scdata_cache.store(url, fp, expect, etag=etag, label=f'自己解包 {path}')


#: 用到解包資料的同步項目（上傳完 sync=1 時派送）：翻譯（labels.json）、物品（個人裝備）、藍圖（品質）、任務（合約）、礦物、地點、配裝
SYNC_JOBS = ('translations', 'items', 'blueprints', 'missions', 'mining', 'locations', 'loadout')

HELPER_TEMPLATE = Path(__file__).resolve().parent / 'scdump_helper.ps1'
_SERVER_RE = re.compile(r'^https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._~\-/]*)?$')


def sync_jobs() -> list:
    from src.models.sync_schedule import order_jobs
    return order_jobs(SYNC_JOBS)


def helper_script(server: str) -> bytes:
    """解包助手（PowerShell），填好網站網址與檔案清單。回傳 UTF-8（含 BOM，Windows PowerShell 5.1 才讀得懂中文）、CRLF。"""
    server = (server or '').strip().rstrip('/')
    if not _SERVER_RE.match(server):
        raise ScdumpError('網站網址格式不對（例如 https://example.com）')
    files_ps = ', '.join(f"'{p}'" for p in needed_files())
    text = HELPER_TEMPLATE.read_text(encoding='utf-8')
    text = text.replace('__SERVER_URL__', server).replace("'__FILES__'", files_ps)
    text = text.replace('\r\n', '\n').replace('\n', '\r\n')
    return b'\xef\xbb\xbf' + text.encode('utf-8')
