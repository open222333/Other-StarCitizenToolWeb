"""軟體下載（後台「工具網站」頁維護、玩家頁「工具網站」分頁的「軟體下載」顯示）。

一筆＝一個軟體（名稱、說明、排序、玩家頁顯示與否），底下有好幾個「版本」releases，
每個版本屬於一個平台（Windows／Android／iOS）：
  - 上傳的檔案：存在伺服器資料夾 SOFTWARE_DIR（預設 <專案>/data/software，docker compose 掛 ./data/software），
    檔名用隨機 id（不用上傳時的檔名，擋 ../ 與重名）；原始檔名只拿來當下載檔名。單檔上限 MAX_BYTES。
  - 或外部網址（App Store、Google Play、GitHub Releases…；iOS 通常只能這樣）。
下載：GET /player/software/download/<版本 id>（不用登入）；玩家站的 nginx 帶 X-Software-Accel 時改用 X-Accel-Redirect
交給 nginx 直接送檔（大檔不佔 api 的 worker），否則 Flask send_file（見 app/player/software_view.py）。
刪除一律軟刪除（開發原則：重要資料不永久刪除），檔案留著。
"""
import hashlib
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from bson import ObjectId

from src.mongo import get_db

COLLECTION = 'software'
PLATFORMS = {'windows': 'Windows', 'android': 'Android', 'ios': 'iOS'}
#: 單檔上限（MB）：環境變數 SOFTWARE_MAX_MB，預設 100。網站走 Cloudflare 時免費／Pro 方案單次上傳上限就是 100 MB；
#: 沒走 Cloudflare 可以調高，最多 500（各 nginx 設定 /links/software/ 放寬到 520m）。更大的檔案請填外部網址。
MAX_MB_LIMIT = 500


def _max_mb() -> int:
    try:
        mb = int(os.environ.get('SOFTWARE_MAX_MB', '100'))
    except ValueError:
        mb = 100
    return max(1, min(mb, MAX_MB_LIMIT))


MAX_BYTES = _max_mb() * 1024 * 1024
NAME_MAX = 80
DESC_MAX = 2000
VERSION_MAX = 40
NOTES_MAX = 2000
URL_MAX = 2000
MAX_RELEASES = 100
#: 可以上傳的副檔名（下載一律當附件、octet-stream，不會在瀏覽器裡執行；這裡再擋一層）
ALLOWED_EXT = {'.exe', '.msi', '.msix', '.msixbundle', '.appx', '.zip', '.7z', '.rar',
               '.apk', '.xapk', '.aab', '.ipa'}
CHUNK = 1024 * 1024


class SoftwareError(ValueError):
    """輸入不合法，訊息可以直接給使用者看。"""


def base_dir() -> Path:
    env = os.environ.get('SOFTWARE_DIR')
    return Path(env) if env else Path(__file__).resolve().parent.parent.parent / 'data' / 'software'


def _col():
    return get_db()[COLLECTION]


def _oid(value) -> Optional[ObjectId]:
    return ObjectId(value) if isinstance(value, str) and ObjectId.is_valid(value) else None


def _text(value, limit: int, label: str, required: bool = False) -> str:
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise SoftwareError(f'{label}格式錯誤')
    value = value.strip()
    if required and not value:
        raise SoftwareError(f'{label}不得為空')
    if len(value) > limit:
        raise SoftwareError(f'{label}最多 {limit} 字')
    return value


def _url(value) -> str:
    url = _text(value, URL_MAX, '下載網址')
    if not url:
        return ''
    parsed = urlparse(url)
    # 玩家頁會做成可以點的連結：只收 http/https（擋 javascript: 這類）
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc or any(c.isspace() for c in url):
        raise SoftwareError('下載網址必須是 http:// 或 https:// 開頭')
    return url


def _fields(data: dict, partial: bool = False) -> dict:
    if not isinstance(data, dict):
        raise SoftwareError('格式錯誤')
    out = {}
    if not partial or 'name' in data:
        out['name'] = _text(data.get('name'), NAME_MAX, '名稱', required=True)
    if not partial or 'description' in data:
        out['description'] = _text(data.get('description'), DESC_MAX, '說明')
    if not partial or 'sort_order' in data:
        try:
            out['sort_order'] = int(data.get('sort_order') or 0)
        except (TypeError, ValueError):
            raise SoftwareError('排序要是整數')
    if not partial or 'player_visible' in data:
        out['player_visible'] = data.get('player_visible', True) is not False
    return out


# ── 軟體 ──────────────────────────────────────────────────────

def _release_out(r: dict, public: bool) -> dict:
    out = {'id': r['id'], 'platform': r['platform'], 'platform_label': PLATFORMS.get(r['platform'], r['platform']),
           'version': r.get('version') or '', 'notes': r.get('notes') or '', 'created_at': r.get('created_at'),
           'url': r.get('url') or '', 'downloads': int(r.get('downloads') or 0)}
    f = r.get('file')
    if f:
        out['file'] = {'name': f.get('original') or '', 'size': f.get('size') or 0, 'sha256': f.get('sha256') or ''}
    if not public:
        out['created_by'] = r.get('created_by') or ''
    return out


def _out(doc: dict, public: bool = False) -> dict:
    releases = sorted((r for r in doc.get('releases') or [] if not r.get('deleted_at')),
                      key=lambda r: r.get('created_at') or datetime.min, reverse=True)
    out = {'_id': str(doc['_id']), 'name': doc.get('name') or '', 'description': doc.get('description') or '',
           'sort_order': doc.get('sort_order') or 0, 'updated_at': doc.get('updated_at'),
           'releases': [_release_out(r, public) for r in releases]}
    if not public:
        out['player_visible'] = doc.get('player_visible', True) is not False
    return out


def list_all() -> list:
    """後台：全部（沒刪除的）軟體與版本。"""
    rows = _col().find({'deleted_at': None}).sort([('sort_order', 1), ('name', 1)])
    return [_out(d) for d in rows]


def list_public() -> list:
    """玩家頁：顯示中、而且至少有一個版本的軟體。"""
    rows = _col().find({'deleted_at': None, 'player_visible': {'$ne': False}}).sort([('sort_order', 1), ('name', 1)])
    return [o for o in (_out(d, public=True) for d in rows) if o['releases']]


def create(data: dict, username: str = '') -> str:
    fields = _fields(data)
    now = datetime.utcnow()
    res = _col().insert_one({**fields, 'releases': [], 'deleted_at': None, 'created_at': now, 'updated_at': now,
                             'created_by': username or None})
    return str(res.inserted_id)


def update(sw_id: str, data: dict) -> bool:
    oid = _oid(sw_id)
    if not oid:
        return False
    fields = _fields(data, partial=True)
    if not fields:
        raise SoftwareError('沒有要更新的欄位')
    res = _col().update_one({'_id': oid, 'deleted_at': None}, {'$set': {**fields, 'updated_at': datetime.utcnow()}})
    return res.matched_count > 0


def delete(sw_id: str, username: str = '') -> bool:
    oid = _oid(sw_id)
    if not oid:
        return False
    res = _col().update_one({'_id': oid, 'deleted_at': None},
                            {'$set': {'deleted_at': datetime.utcnow(), 'deleted_by': username or None}})
    return res.matched_count > 0


# ── 版本 ──────────────────────────────────────────────────────

def _save_stream(stream, original: str) -> dict:
    """把上傳的檔案邊讀邊寫進 SOFTWARE_DIR（同時算 SHA-256、檢查大小），回傳 file 欄位。超過上限刪掉寫一半的檔。"""
    ext = Path(original).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise SoftwareError(f'不支援的檔案類型（可以上傳：{"、".join(sorted(ALLOWED_EXT))}）')
    folder = base_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stored = f'{secrets.token_hex(16)}{ext}'
    path = folder / stored
    sha, size = hashlib.sha256(), 0
    try:
        with open(path, 'wb') as fh:
            while True:
                chunk = stream.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise SoftwareError(f'檔案太大（上限 {MAX_BYTES // (1024 * 1024)} MB）')
                sha.update(chunk)
                fh.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if not size:
        path.unlink(missing_ok=True)
        raise SoftwareError('檔案是空的')
    return {'stored': stored, 'original': os.path.basename(original)[:200], 'size': size, 'sha256': sha.hexdigest()}


def add_release(sw_id: str, data: dict, stream=None, filename: str = '', username: str = '') -> Optional[str]:
    """新增一個版本：data {platform, version, notes, url}；stream（上傳的檔案）跟 url 擇一。找不到軟體回 None。"""
    oid = _oid(sw_id)
    doc = _col().find_one({'_id': oid, 'deleted_at': None}, {'releases': 1}) if oid else None
    if not doc:
        return None
    data = data if isinstance(data, dict) else {}
    platform = data.get('platform')
    if platform not in PLATFORMS:
        raise SoftwareError('平台要是 Windows、Android 或 iOS')
    version = _text(data.get('version'), VERSION_MAX, '版本', required=True)
    notes = _text(data.get('notes'), NOTES_MAX, '更新說明')
    url = _url(data.get('url'))
    if bool(url) == bool(stream):
        raise SoftwareError('請上傳檔案或填下載網址（擇一）')
    if len([r for r in doc.get('releases') or [] if not r.get('deleted_at')]) >= MAX_RELEASES:
        raise SoftwareError(f'版本最多 {MAX_RELEASES} 個，請先刪掉舊的')
    file = _save_stream(stream, filename or 'download') if stream else None
    rid = secrets.token_hex(8)
    release = {'id': rid, 'platform': platform, 'version': version, 'notes': notes, 'url': url or None,
               'file': file, 'downloads': 0, 'created_at': datetime.utcnow(), 'created_by': username or None,
               'deleted_at': None}
    _col().update_one({'_id': oid}, {'$push': {'releases': release}, '$set': {'updated_at': datetime.utcnow()}})
    return rid


def update_release(sw_id: str, rid: str, data: dict) -> bool:
    oid = _oid(sw_id)
    if not oid or not isinstance(data, dict):
        return False
    sets = {}
    if 'version' in data:
        sets['releases.$.version'] = _text(data.get('version'), VERSION_MAX, '版本', required=True)
    if 'notes' in data:
        sets['releases.$.notes'] = _text(data.get('notes'), NOTES_MAX, '更新說明')
    if 'platform' in data:
        if data['platform'] not in PLATFORMS:
            raise SoftwareError('平台要是 Windows、Android 或 iOS')
        sets['releases.$.platform'] = data['platform']
    if not sets:
        raise SoftwareError('沒有要更新的欄位')
    res = _col().update_one({'_id': oid, 'deleted_at': None, 'releases': {'$elemMatch': {'id': rid, 'deleted_at': None}}},
                            {'$set': sets})
    return res.matched_count > 0


def delete_release(sw_id: str, rid: str, username: str = '') -> bool:
    """軟刪除（檔案留在資料夾裡）。"""
    oid = _oid(sw_id)
    if not oid:
        return False
    res = _col().update_one({'_id': oid, 'releases': {'$elemMatch': {'id': rid, 'deleted_at': None}}},
                            {'$set': {'releases.$.deleted_at': datetime.utcnow(), 'releases.$.deleted_by': username or None}})
    return res.matched_count > 0


def download_target(rid: str) -> Optional[dict]:
    """下載：玩家頁看得到的版本 → {path, stored, name, size} 或 {url}；找不到回 None。下載次數加 1。"""
    rid = str(rid or '')
    if not rid.isalnum() or len(rid) > 32:
        return None
    query = {'deleted_at': None, 'player_visible': {'$ne': False},
             'releases': {'$elemMatch': {'id': rid, 'deleted_at': None}}}
    doc = _col().find_one(query, {'releases': 1})
    r = next((x for x in (doc or {}).get('releases') or [] if x.get('id') == rid), None)
    if not r:
        return None
    _col().update_one(query, {'$inc': {'releases.$.downloads': 1}})
    if r.get('url'):
        return {'url': r['url']}
    f = r.get('file') or {}
    stored = f.get('stored') or ''
    path = base_dir() / stored
    if not stored or '/' in stored or not path.is_file():
        return None
    return {'path': path, 'stored': stored, 'name': f.get('original') or stored, 'size': f.get('size') or 0}


# ── 雲端備份（src/cloud_backup.py）：上傳過的檔案記 file.cloud_id，下次不重傳 ───────────

def files_to_backup() -> list:
    """伺服器上有檔案、還沒備份到雲端的版本（含已刪除的軟體／版本：檔案本來就留著）：
    [{sw_id, rid, path, name（雲端上的檔名）, size}]。"""
    out = []
    for doc in _col().find({'releases.file.stored': {'$exists': True}}, {'name': 1, 'releases': 1}):
        for r in doc.get('releases') or []:
            f = r.get('file') or {}
            stored = f.get('stored') or ''
            if not stored or f.get('cloud_id') or '/' in stored:
                continue
            path = base_dir() / stored
            if not path.is_file():
                continue
            label = f"{doc.get('name') or ''} {PLATFORMS.get(r.get('platform'), r.get('platform') or '')} {r.get('version') or ''}"
            out.append({'sw_id': doc['_id'], 'rid': r['id'], 'path': path, 'size': path.stat().st_size,
                        'name': f"{' '.join(label.split())} - {f.get('original') or stored}"[:250]})
    return out


def mark_backed_up(sw_id, rid: str, cloud_id: str) -> None:
    _col().update_one({'_id': sw_id, 'releases.id': rid}, {'$set': {'releases.$.file.cloud_id': cloud_id,
                                                                  'releases.$.file.cloud_at': datetime.utcnow()}})
