"""定期匯出會員資料並上傳到雲端（先做 Google 雲端硬碟）。

內容：跟後台「備份」同一種檔案（src/backup.py，`players`＋`player_data` 兩組：會員帳號、Discord 綁定、倉庫、藍圖、
艦隊、戰術小隊、願望清單），gzip，可以直接用後台的還原匯入。檔名 sc-tool-members-YYYYmmdd-HHMMSS.json.gz。

授權：OAuth（一般 Gmail 也能用）。Google 的服務帳戶沒有自己的雲端硬碟空間，只能寫進 Workspace 的共用雲端硬碟，
所以不用服務帳戶。後台填 OAuth 用戶端（網頁應用程式）的 ID／密鑰 → 「連結 Google 帳號」授權一次 → 存 refresh token。
權限只要 drive.file：只看得到、只能動這個工具自己建立的檔案（第一次備份時自己建資料夾「星際公民工具備份」）。

軟體下載的檔案（data/software，src/models/software.py）也一起備份到子資料夾「軟體下載檔案」：
只傳還沒傳過的（版本的 file.cloud_id），分段上傳（不整個讀進記憶體），不參與「只留最近 N 份」。

排程：後台「資料同步排程」的 cloud_backup（tasks/scdata_sync.py；沒連結就略過）；後台也可以「立即備份」。
雲端上只留最近 keep 份（預設 14），更舊的丟到垃圾桶（Google 30 天後自動清掉）。

加密（可選）：設了 encrypt_password 就把檔案用 AES-256-GCM 加密（src/backup_crypto.py），檔名多 .enc；
還原時在後台「資料備份」匯入會要求輸入密碼。密碼存在設定裡（排程要用；後台只顯示有沒有設），遺失＝備份無法還原。

失敗通知：填了 Discord Webhook 的話，超過 alert_days 天（預設 3）沒有成功備份（包含一直沒連結），
每天最多發一則到那個頻道（check_alert()，排程每次跑「雲端備份」都會檢查，沒連結也會）。

設定存在 app_settings 的 cloud_backup（OAuth 密鑰、refresh token、Webhook 網址是機密：status() 只回末 4 碼，不寫進操作紀錄）。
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
SOFTWARE_FOLDER_NAME = '軟體下載檔案'
#: 分段上傳每段大小（Drive 要求 256 KB 的倍數，最後一段除外）
UPLOAD_CHUNK = 8 * 1024 * 1024
DEFAULT_KEEP = 14
KEEP_MAX = 365
HISTORY_MAX = 20
DEFAULT_ALERT_DAYS = 3
ALERT_DAYS_MAX = 30
#: 同一個問題最多隔多久再通知一次
ALERT_EVERY = timedelta(hours=23)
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


def _mask_webhook(url: str) -> str:
    from src.models.discord_news import _mask as mask_url
    return mask_url(url) if url else ''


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
        'last_ok_at': d.get('last_ok_at'),
        'alert_days': int(d.get('alert_days') or DEFAULT_ALERT_DAYS),
        'has_alert_webhook': bool(d.get('alert_webhook')),
        'masked_alert_webhook': _mask_webhook(d.get('alert_webhook') or ''),
        'last_alert_at': d.get('last_alert_at'),
        'encrypted': bool(d.get('encrypt_password')),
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
    if 'alert_days' in data:
        try:
            days = int(data['alert_days'])
        except (TypeError, ValueError):
            raise ValueError('通知天數要是整數')
        if not 1 <= days <= ALERT_DAYS_MAX:
            raise ValueError(f'通知天數要在 1～{ALERT_DAYS_MAX}')
        sets['alert_days'] = days
    if 'encrypt_password' in data:
        from src import backup_crypto
        pw = data['encrypt_password'] if isinstance(data['encrypt_password'], str) else None
        if pw is None or (pw and not backup_crypto.PASSWORD_MIN <= len(pw) <= backup_crypto.PASSWORD_MAX):
            raise ValueError(f'加密密碼要 {backup_crypto.PASSWORD_MIN}～{backup_crypto.PASSWORD_MAX} 個字（空字串＝不加密）')
        sets['encrypt_password'] = pw
    if 'alert_webhook' in data:
        from src.models.discord_news import URL_RE
        url = data['alert_webhook'].strip() if isinstance(data['alert_webhook'], str) else None
        if url is None or (url and not URL_RE.match(url)):
            raise ValueError('Webhook 網址格式不對（Discord 頻道設定 › 整合 › Webhooks › 複製 Webhook 網址）')
        sets['alert_webhook'] = url
        if url and not _doc().get('alert_since'):
            sets['alert_since'] = datetime.utcnow()   # 從設定通知那天開始算（之前從沒成功過的話）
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

def _ensure_folder(token: str, g: dict, key: str = 'folder_id', name: str = FOLDER_NAME, parent: str = '') -> str:
    """備份資料夾：記住的那個還在（沒被丟垃圾桶）就用，不然建一個新的（drive.file 只看得到自己建的）。
    key／name／parent：子資料夾（軟體下載檔案）用。"""
    auth = {'Authorization': f'Bearer {token}'}
    fid = g.get(key) or ''
    if fid:
        res = _http('GET', f'{DRIVE}/files/{fid}', params={'fields': 'id,trashed'}, headers=auth)
        if res.status_code == 200 and not _json(res).get('trashed'):
            return fid
    meta = {'name': name, 'mimeType': 'application/vnd.google-apps.folder', **({'parents': [parent]} if parent else {})}
    res = _http('POST', f'{DRIVE}/files', params={'fields': 'id'}, headers=auth, json=meta)
    fid = _json(res).get('id') or ''
    if res.status_code not in (200, 201) or not fid:
        raise CloudBackupError(f'建立雲端資料夾失敗（{res.status_code}）：{res.text[:200]}')
    _col().update_one({'_id': SETTING_ID}, {'$set': {f'google.{key}': fid}})
    return fid


def _upload(token: str, folder: str, name: str, data: bytes) -> str:
    """可續傳上傳（resumable，大檔也行）：先拿上傳網址，再一次送完。回傳檔案 id。"""
    auth = {'Authorization': f'Bearer {token}'}
    mime = 'application/octet-stream' if name.endswith('.enc') else 'application/gzip'
    res = _http('POST', UPLOAD, params={'uploadType': 'resumable', 'fields': 'id'},
                headers={**auth, 'X-Upload-Content-Type': mime, 'X-Upload-Content-Length': str(len(data))},
                json={'name': name, 'parents': [folder], 'mimeType': mime})
    location = res.headers.get('Location') or res.headers.get('location')
    if res.status_code != 200 or not location:
        raise CloudBackupError(f'開始上傳失敗（{res.status_code}）：{res.text[:200]}')
    res = _http('PUT', location, content=data, headers={**auth, 'Content-Type': mime})
    fid = _json(res).get('id') or ''
    if res.status_code not in (200, 201) or not fid:
        raise CloudBackupError(f'上傳失敗（{res.status_code}）：{res.text[:200]}')
    return fid


def _upload_file(token: str, folder: str, name: str, path, size: int) -> str:
    """大檔分段上傳（每段 UPLOAD_CHUNK，不整個讀進記憶體）。回傳檔案 id。"""
    auth = {'Authorization': f'Bearer {token}'}
    res = _http('POST', UPLOAD, params={'uploadType': 'resumable', 'fields': 'id'},
                headers={**auth, 'X-Upload-Content-Type': 'application/octet-stream', 'X-Upload-Content-Length': str(size)},
                json={'name': name, 'parents': [folder]})
    location = res.headers.get('Location') or res.headers.get('location')
    if res.status_code != 200 or not location:
        raise CloudBackupError(f'開始上傳 {name} 失敗（{res.status_code}）：{res.text[:200]}')
    sent = 0
    with open(path, 'rb') as fh:
        while True:
            chunk = fh.read(UPLOAD_CHUNK)
            if not chunk and sent:
                break
            end = sent + len(chunk) - 1
            res = _http('PUT', location, content=chunk,
                        headers={**auth, 'Content-Range': f'bytes {sent}-{end}/{size}' if chunk else f'bytes */{size}'})
            sent += len(chunk)
            if res.status_code in (200, 201):
                fid = _json(res).get('id') or ''
                if not fid:
                    break
                return fid
            if res.status_code != 308:
                raise CloudBackupError(f'上傳 {name} 失敗（{res.status_code}）：{res.text[:200]}')
            if not chunk:
                break
    raise CloudBackupError(f'上傳 {name} 沒有完成')


def _backup_software(token: str, folder: str, g: dict) -> dict:
    """軟體下載的檔案：還沒傳過的傳上去（src/models/software.py 記 file.cloud_id）。"""
    from src.models import software
    todo = software.files_to_backup()
    if not todo:
        return {'uploaded': 0, 'bytes': 0}
    sub = _ensure_folder(token, g, 'software_folder_id', SOFTWARE_FOLDER_NAME, folder)
    done = total = 0
    for f in todo:
        fid = _upload_file(token, sub, f['name'], f['path'], f['size'])
        software.mark_backed_up(f['sw_id'], f['rid'], fid)
        done += 1
        total += f['size']
    return {'uploaded': done, 'bytes': total}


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


def run(by: str = '', with_software: bool = True) -> dict:
    """匯出會員資料 → 上傳 → 清掉超過保留份數的。結果記進 history（最近 20 次）。失敗丟 CloudBackupError。
    with_software：一起傳軟體下載的檔案（排程才傳；後台「立即備份」是在網頁請求裡跑，大檔會超過逾時）。"""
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
        if d.get('encrypt_password'):
            # 加密（src/backup_crypto.py）：還原時在後台「資料備份」匯入會要求輸入密碼
            from src import backup_crypto
            data = backup_crypto.encrypt(data, d['encrypt_password'])
            name += backup_crypto.SUFFIX
            entry['name'] = name
        folder = _ensure_folder(token, g)
        fid = _upload(token, folder, name, data)
        removed = _prune(token, folder, keep)
        entry.update({'ok': True, 'size': len(data), 'file_id': fid, 'removed': removed})
        _col().update_one({'_id': SETTING_ID}, {'$set': {'last_ok_at': now}})
        # 軟體下載的檔案（失敗只記在這次的結果，不算會員備份失敗；下次會再試沒傳成的）
        sw = None
        if with_software:
            try:
                sw = _backup_software(token, folder, _doc().get('google') or {})
            except Exception as exc:  # noqa: BLE001
                log.warning('cloud_backup: 軟體檔案備份失敗', exc_info=True)
                sw = {'error': str(exc)[:300]}
            entry['software'] = sw
        return {'name': name, 'size': len(data), 'file_id': fid, 'removed': removed, 'software': sw}
    except CloudBackupError as exc:
        entry['error'] = str(exc)[:300]
        raise
    except Exception as exc:  # noqa: BLE001 — 其他錯誤也要記下來給後台看
        log.exception('cloud_backup: 失敗')
        entry['error'] = f'{exc.__class__.__name__}: {exc}'[:300]
        raise CloudBackupError(entry['error'])
    finally:
        _record(entry)


# ── 失敗通知（Discord Webhook）─────────────────────────────────

def _send_alert(url: str, text: str) -> None:
    from src.models import discord_news
    try:
        discord_news._post(url, {'content': text[:1900], 'allowed_mentions': {'parse': []}})
    except RuntimeError as exc:
        raise CloudBackupError(f'Discord 通知送不出去：{exc}')


def alert_reason(now: datetime = None):
    """該通知就回原因文字，不用回 None。"""
    d = _doc()
    if not d.get('alert_webhook'):
        return None
    now = now or datetime.utcnow()
    days = int(d.get('alert_days') or DEFAULT_ALERT_DAYS)
    g = d.get('google') or {}
    since = d.get('last_ok_at') or g.get('connected_at') or d.get('alert_since')
    if since and now - since < timedelta(days=days):
        return None
    if not g.get('refresh_token'):
        return f'⚠️ 會員資料雲端備份：還沒連結 Google 帳號，已經超過 {days} 天沒有備份。請到後台「系統設定 › 備份」連結。'
    last = (d.get('history') or [{}])[0]
    detail = f"最後一次錯誤：{last.get('error')}" if last and not last.get('ok') and last.get('error') else ''
    when = (d.get('last_ok_at') or since)
    when_text = (when + timedelta(hours=8)).strftime('%Y-%m-%d %H:%M') + '（台北）' if when else '從來沒有'
    return f'⚠️ 會員資料雲端備份：超過 {days} 天沒有成功備份（上次成功：{when_text}）。{detail}'.strip()


def check_alert(now: datetime = None) -> bool:
    """排程用：該通知、而且距離上次通知超過一天才發。回傳有沒有發。發不出去只記 log。"""
    now = now or datetime.utcnow()
    reason = alert_reason(now)
    d = _doc()
    if not reason or (d.get('last_alert_at') and now - d['last_alert_at'] < ALERT_EVERY):
        return False
    try:
        _send_alert(d['alert_webhook'], reason)
    except CloudBackupError:
        log.warning('cloud_backup: 失敗通知送不出去', exc_info=True)
        return False
    _col().update_one({'_id': SETTING_ID}, {'$set': {'last_alert_at': now}})
    return True


def test_alert() -> None:
    """後台「發送測試通知」。"""
    url = _doc().get('alert_webhook')
    if not url:
        raise CloudBackupError('請先填 Discord Webhook 網址並儲存')
    _send_alert(url, '✅ 會員資料雲端備份：測試通知。備份超過設定天數沒有成功時，會在這個頻道通知。')
