"""定期匯出會員資料並上傳到雲端（先做 Google 雲端硬碟）。

內容：跟後台「備份」同一種檔案（src/backup.py，`players`＋`player_data` 兩組：會員帳號、Discord 綁定、倉庫、藍圖、
艦隊、戰術小隊、願望清單），gzip，可以直接用後台的還原匯入。檔名 sc-tool-members-YYYYmmdd-HHMMSS.json.gz。

授權：OAuth（一般 Gmail 也能用）。Google 的服務帳戶沒有自己的雲端硬碟空間，只能寫進 Workspace 的共用雲端硬碟，
所以不用服務帳戶。後台填 OAuth 用戶端（網頁應用程式）的 ID／密鑰 → 「連結 Google 帳號」授權一次 → 存 refresh token。
權限只要 drive.file：只看得到、只能動這個工具自己建立的檔案（第一次備份時自己建資料夾「星際公民工具備份」）。

排程：後台「資料同步排程」的 cloud_backup（tasks/scdata_sync.py；沒連結就略過）；後台也可以「立即備份」。
雲端上只留最近 keep 份（預設 14），更舊的丟到垃圾桶（Google 30 天後自動清掉）。

設定存在 app_settings 的 cloud_backup（OAuth 密鑰、refresh token 是機密：status() 只回末 4 碼，不寫進操作紀錄）。
對外 HTTP 都走 _http()，測試會替換。
"""
import json
import logging
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode, urlparse

import httpx

from src.mongo import get_db

log = logging.getLogger(__name__)

SETTING_ID = 'cloud_backup'
BACKUP_SETS = ['players', 'player_data']
FILE_PREFIX = 'sc-tool-members-'
FOLDER_NAME = '星際公民工具備份'
DEFAULT_KEEP = 14
KEEP_MAX = 365
HISTORY_MAX = 20
STATE_MINUTES = 10
CALLBACK_PATH = '/data/cloud-backup/google/callback'
TIMEOUT = 60.0

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
USERINFO_URL = 'https://openidconnect.googleapis.com/v1/userinfo'
DRIVE = 'https://www.googleapis.com/drive/v3'
UPLOAD = 'https://www.googleapis.com/upload/drive/v3/files'
SCOPES = 'https://www.googleapis.com/auth/drive.file openid email'


class CloudBackupError(Exception):
    """設定不完整、授權失效、上傳失敗…；訊息可以直接給後台看。"""


def _col():
    return get_db()['app_settings']


def _doc() -> dict:
    return _col().find_one({'_id': SETTING_ID}) or {}


def _mask(v: str) -> str:
    return f'••••{v[-4:]}' if v else ''


def _http(method: str, url: str, **kw) -> httpx.Response:
    try:
        return httpx.request(method, url, timeout=TIMEOUT, **kw)
    except httpx.HTTPError as exc:
        raise CloudBackupError(f'連不上 Google（{exc.__class__.__name__}）')


# ── 設定 ──────────────────────────────────────────────────────

def status() -> dict:
    d = _doc()
    g = d.get('google') or {}
    return {
        'provider': 'google_drive',
        'keep': int(d.get('keep') or DEFAULT_KEEP),
        'client_id': g.get('client_id') or '',
        'has_client_secret': bool(g.get('client_secret')),
        'masked_client_secret': _mask(g.get('client_secret') or ''),
        'connected': bool(g.get('refresh_token')),
        'email': g.get('email') or '',
        'connected_at': g.get('connected_at'),
        'folder_id': g.get('folder_id') or '',
        'folder_url': f"https://drive.google.com/drive/folders/{g['folder_id']}" if g.get('folder_id') else '',
        'callback_path': CALLBACK_PATH,
        'history': d.get('history') or [],
        'updated_at': d.get('updated_at'),
        'updated_by': d.get('updated_by'),
    }


def update(data: dict, updated_by: str = '') -> dict:
    """keep、client_id、client_secret（沒帶＝不動，空字串＝清掉）。換了用戶端會中斷原本的連結。"""
    if not isinstance(data, dict):
        raise ValueError('格式錯誤')
    sets = {}
    if 'keep' in data:
        try:
            keep = int(data['keep'])
        except (TypeError, ValueError):
            raise ValueError('保留份數要是整數')
        if not 1 <= keep <= KEEP_MAX:
            raise ValueError(f'保留份數要在 1～{KEEP_MAX}')
        sets['keep'] = keep
    g = _doc().get('google') or {}
    for key, label, limit in (('client_id', '用戶端 ID', 300), ('client_secret', '用戶端密鑰', 300)):
        if key not in data:
            continue
        v = data[key]
        if not isinstance(v, str) or len(v.strip()) > limit or any(c.isspace() for c in v.strip()):
            raise ValueError(f'{label}格式錯誤')
        v = v.strip()
        if key == 'client_id' and v and not v.endswith('.apps.googleusercontent.com'):
            raise ValueError('用戶端 ID 是 …apps.googleusercontent.com 結尾，請確認貼的是 OAuth 用戶端 ID')
        if v != (g.get(key) or ''):
            sets[f'google.{key}'] = v
            # 換了用戶端：原本的 refresh token 不能用了
            sets['google.refresh_token'] = ''
            sets['google.email'] = ''
    if sets:
        sets.update({'updated_at': datetime.utcnow(), 'updated_by': updated_by or None})
        _col().update_one({'_id': SETTING_ID}, {'$set': sets}, upsert=True)
    return status()


# ── OAuth ─────────────────────────────────────────────────────

def _check_redirect(redirect_uri: str) -> str:
    """回呼網址：https（本機開發可以 http://localhost／127.0.0.1），路徑一定是 CALLBACK_PATH。"""
    u = urlparse(redirect_uri or '')
    local = u.hostname in ('localhost', '127.0.0.1')
    if u.scheme not in ('https', 'http') or (u.scheme == 'http' and not local) or not u.netloc \
            or u.path != CALLBACK_PATH or u.query or u.fragment:
        raise CloudBackupError('回呼網址不正確（要是 https://<網站>/data/cloud-backup/google/callback）')
    return redirect_uri


def auth_url(redirect_uri: str, by: str = '') -> str:
    """產生 Google 授權網址（state 存 10 分鐘，回呼時核對）。"""
    g = _doc().get('google') or {}
    if not g.get('client_id') or not g.get('client_secret'):
        raise CloudBackupError('請先填 OAuth 用戶端 ID 與密鑰並儲存')
    redirect_uri = _check_redirect(redirect_uri)
    state = secrets.token_urlsafe(24)
    _col().update_one({'_id': SETTING_ID}, {'$set': {'oauth_state': {
        'value': state, 'redirect_uri': redirect_uri, 'by': by or None,
        'expires_at': datetime.utcnow() + timedelta(minutes=STATE_MINUTES)}}}, upsert=True)
    return f'{AUTH_URL}?' + urlencode({
        'client_id': g['client_id'], 'redirect_uri': redirect_uri, 'response_type': 'code', 'scope': SCOPES,
        # offline＋consent：每次都拿到 refresh token
        'access_type': 'offline', 'prompt': 'consent', 'include_granted_scopes': 'true', 'state': state})


def handle_cancel() -> None:
    """使用者在 Google 那邊按了取消：清掉 state。"""
    _col().update_one({'_id': SETTING_ID}, {'$unset': {'oauth_state': ''}})


def handle_callback(code: str, state: str) -> dict:
    """Google 導回來：核對 state、用 code 換 refresh token、查帳號 email。回傳 {email, by}（by＝按連結的管理員）。"""
    d = _doc()
    st = d.get('oauth_state') or {}
    _col().update_one({'_id': SETTING_ID}, {'$unset': {'oauth_state': ''}})
    if not state or not st.get('value') or not secrets.compare_digest(str(state), st['value']) \
            or (st.get('expires_at') or datetime.min) < datetime.utcnow():
        raise CloudBackupError('授權逾時或來源不符，請回後台重新按「連結 Google 帳號」')
    if not code:
        raise CloudBackupError('Google 沒有給授權碼（可能按了取消）')
    g = d.get('google') or {}
    res = _http('POST', TOKEN_URL, data={'code': code, 'client_id': g.get('client_id'), 'client_secret': g.get('client_secret'),
                                         'redirect_uri': st['redirect_uri'], 'grant_type': 'authorization_code'})
    body = _json(res)
    if res.status_code != 200 or not body.get('refresh_token'):
        raise CloudBackupError(f"換取授權失敗：{body.get('error_description') or body.get('error') or res.status_code}")
    email = ''
    info = _http('GET', USERINFO_URL, headers={'Authorization': f"Bearer {body.get('access_token')}"})
    if info.status_code == 200:
        email = _json(info).get('email') or ''
    _col().update_one({'_id': SETTING_ID}, {'$set': {
        'google.refresh_token': body['refresh_token'], 'google.email': email,
        'google.connected_at': datetime.utcnow(), 'google.connected_by': st.get('by')}})
    return {'email': email, 'by': st.get('by') or ''}


def disconnect(by: str = '') -> dict:
    """中斷連結：撤銷 refresh token（失敗也照樣清掉）。資料夾 ID 留著，重新連結同一個帳號會沿用。"""
    g = _doc().get('google') or {}
    if g.get('refresh_token'):
        try:
            _http('POST', REVOKE_URL, data={'token': g['refresh_token']})
        except CloudBackupError:
            pass
    _col().update_one({'_id': SETTING_ID}, {'$set': {'google.refresh_token': '', 'google.email': '',
                                                    'updated_at': datetime.utcnow(), 'updated_by': by or None}})
    return status()


def _json(res) -> dict:
    try:
        v = res.json()
        return v if isinstance(v, dict) else {}
    except (ValueError, json.JSONDecodeError):
        return {}


def _access_token(g: dict) -> str:
    if not g.get('refresh_token'):
        raise CloudBackupError('還沒連結 Google 帳號')
    res = _http('POST', TOKEN_URL, data={'client_id': g.get('client_id'), 'client_secret': g.get('client_secret'),
                                         'refresh_token': g['refresh_token'], 'grant_type': 'refresh_token'})
    body = _json(res)
    if res.status_code != 200 or not body.get('access_token'):
        if body.get('error') == 'invalid_grant':
            # 使用者撤銷了、或 OAuth 同意畫面還是「測試中」（7 天就過期）
            raise CloudBackupError('Google 授權已失效，請到後台重新「連結 Google 帳號」'
                                   '（OAuth 同意畫面若還是「測試」狀態，授權 7 天就會過期，建議改成「正式版」）')
        raise CloudBackupError(f"取得存取權杖失敗：{body.get('error_description') or body.get('error') or res.status_code}")
    return body['access_token']


# ── 上傳 ──────────────────────────────────────────────────────

def _ensure_folder(token: str, g: dict) -> str:
    """備份資料夾：記住的那個還在（沒被丟垃圾桶）就用，不然建一個新的（drive.file 只看得到自己建的）。"""
    auth = {'Authorization': f'Bearer {token}'}
    fid = g.get('folder_id') or ''
    if fid:
        res = _http('GET', f'{DRIVE}/files/{fid}', params={'fields': 'id,trashed'}, headers=auth)
        if res.status_code == 200 and not _json(res).get('trashed'):
            return fid
    res = _http('POST', f'{DRIVE}/files', params={'fields': 'id'}, headers=auth,
                json={'name': FOLDER_NAME, 'mimeType': 'application/vnd.google-apps.folder'})
    fid = _json(res).get('id') or ''
    if res.status_code not in (200, 201) or not fid:
        raise CloudBackupError(f'建立雲端資料夾失敗（{res.status_code}）：{res.text[:200]}')
    _col().update_one({'_id': SETTING_ID}, {'$set': {'google.folder_id': fid}})
    return fid


def _upload(token: str, folder: str, name: str, data: bytes) -> str:
    """可續傳上傳（resumable，大檔也行）：先拿上傳網址，再一次送完。回傳檔案 id。"""
    auth = {'Authorization': f'Bearer {token}'}
    res = _http('POST', UPLOAD, params={'uploadType': 'resumable', 'fields': 'id'},
                headers={**auth, 'X-Upload-Content-Type': 'application/gzip', 'X-Upload-Content-Length': str(len(data))},
                json={'name': name, 'parents': [folder], 'mimeType': 'application/gzip'})
    location = res.headers.get('Location') or res.headers.get('location')
    if res.status_code != 200 or not location:
        raise CloudBackupError(f'開始上傳失敗（{res.status_code}）：{res.text[:200]}')
    res = _http('PUT', location, content=data, headers={**auth, 'Content-Type': 'application/gzip'})
    fid = _json(res).get('id') or ''
    if res.status_code not in (200, 201) or not fid:
        raise CloudBackupError(f'上傳失敗（{res.status_code}）：{res.text[:200]}')
    return fid


def _prune(token: str, folder: str, keep: int) -> int:
    """資料夾裡這個工具的備份只留最新 keep 份，其餘丟到垃圾桶。回傳丟了幾份。"""
    auth = {'Authorization': f'Bearer {token}'}
    q = f"'{folder}' in parents and trashed=false and name contains '{FILE_PREFIX}'"
    res = _http('GET', f'{DRIVE}/files', headers=auth,
                params={'q': q, 'orderBy': 'createdTime desc', 'fields': 'files(id,name,createdTime)', 'pageSize': 1000})
    if res.status_code != 200:
        log.warning('cloud_backup: 列出舊備份失敗 %s %s', res.status_code, res.text[:200])
        return 0
    old = (_json(res).get('files') or [])[keep:]
    removed = 0
    for f in old:
        r = _http('PATCH', f"{DRIVE}/files/{f['id']}", headers=auth, json={'trashed': True})
        removed += 1 if r.status_code == 200 else 0
    return removed


def _record(entry: dict) -> None:
    _col().update_one({'_id': SETTING_ID}, {'$push': {'history': {'$each': [entry], '$position': 0,
                                                                 '$slice': HISTORY_MAX}}}, upsert=True)


def configured() -> bool:
    g = _doc().get('google') or {}
    return bool(g.get('client_id') and g.get('client_secret') and g.get('refresh_token'))


def run(by: str = '') -> dict:
    """匯出會員資料 → 上傳 → 清掉超過保留份數的。結果記進 history（最近 20 次）。失敗丟 CloudBackupError。"""
    from src import backup
    d = _doc()
    g = d.get('google') or {}
    keep = int(d.get('keep') or DEFAULT_KEEP)
    now = datetime.utcnow()
    name = f"{FILE_PREFIX}{now.strftime('%Y%m%d-%H%M%S')}.json.gz"
    entry = {'at': now, 'by': by or 'schedule', 'name': name, 'ok': False}
    try:
        token = _access_token(g)
        data = backup.export_gzip(BACKUP_SETS)
        folder = _ensure_folder(token, g)
        fid = _upload(token, folder, name, data)
        removed = _prune(token, folder, keep)
        entry.update({'ok': True, 'size': len(data), 'file_id': fid, 'removed': removed})
        return {'name': name, 'size': len(data), 'file_id': fid, 'removed': removed}
    except CloudBackupError as exc:
        entry['error'] = str(exc)[:300]
        raise
    except Exception as exc:  # noqa: BLE001 — 其他錯誤也要記下來給後台看
        log.exception('cloud_backup: 失敗')
        entry['error'] = f'{exc.__class__.__name__}: {exc}'[:300]
        raise CloudBackupError(entry['error'])
    finally:
        _record(entry)
