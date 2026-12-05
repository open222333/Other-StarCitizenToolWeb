"""艦船圖片（待辦 Y1–Y5）：RSI 官方 Ship Matrix 的商店圖 → 本機資料夾，玩家頁列表、卡片、詳細資料用。

來源（Y1）：RSI Ship Matrix（https://robertsspaceindustries.com/ship-matrix/index ，JSON，約 250 艘、每艘都有
media[0].images）。用 RSI 已經縮好的兩種尺寸，不在伺服器另外轉檔（不用裝影像套件）：
  thumb  ← store_small（約 350×210，列表縮圖、卡片）
  medium ← store_large（詳細資料用的大圖）
原圖（source.jpg，常有 1–3 MB）不下載、不給前端。

對到載具主檔用 src/models/ccu.py 的 match_vehicle（跟 CCU 同一套船名比對）；對不到的（遊戲內變體、地面載具、
概念船改名…）記在同步結果的 unmatched，之後再看要不要用 FleetYards／Wiki 補（待辦）。

存放（Y3）：資料在 MongoDB `ship_images`（_id＝載具 uuid），圖檔在資料夾 SHIP_IMAGES_DIR
（預設 <專案>/data/ship_images/<uuid>/{thumb,medium}.jpg，docker compose 掛 ./data/ship_images）。
圖檔可以從 image_url 重新產生，不放進網站備份。

每次同步逐筆檢查（Y2），這些情況才重新下載：新船、官方網址變了、檔案不見／大小 0／checksum 不符。
都正常就略過；下載失敗不刪舊圖，記在 last_error 與同步結果。資料夾整個被清掉，下次同步會自動補回。

授權（Y5）：照 RSI「Star Citizen Fankit and Fandom FAQ」，非商業粉絲網站可用，要標示非官方與版權
（credit 欄位，前端顯示在圖旁）並附官方連結（source_url）。
"""

import hashlib
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.mongo import get_db

log = logging.getLogger(__name__)

COLLECTION = 'ship_images'
MATRIX_URL = 'https://robertsspaceindustries.com/ship-matrix/index'
RSI_SITE = 'https://robertsspaceindustries.com'
MEDIA_HOSTS = ('https://media.robertsspaceindustries.com/', 'https://robertsspaceindustries.com/')
CREDIT = '圖片 © Cloud Imperium Games／Roberts Space Industries（非官方粉絲網站）'
#: 尺寸 → RSI 的圖片名稱
SIZES = {'thumb': 'store_small', 'medium': 'store_large'}
MIN_ROWS = 100              # Ship Matrix 少於這麼多艘當成格式改了
MAX_BYTES = 5 * 1024 * 1024
DOWNLOAD_GAP_S = 0.15       # 每張圖之間停一下，不要一次轟 RSI


class ShipImageError(Exception):
    pass


def base_dir() -> Path:
    env = os.environ.get('SHIP_IMAGES_DIR')
    return Path(env) if env else Path(__file__).resolve().parent.parent / 'data' / 'ship_images'


def _col():
    return get_db()[COLLECTION]


def file_path(uuid: str, size: str) -> Optional[Path]:
    """圖檔路徑；uuid、尺寸不合法回 None（擋 ../ 之類的路徑）。"""
    if size not in SIZES or not uuid or not all(c.isalnum() or c == '-' for c in uuid) or len(uuid) > 64:
        return None
    return base_dir() / uuid / f'{size}.jpg'


# ── 抓 Ship Matrix ─────────────────────────────────────────────────

def parse_matrix(data) -> list:
    """Ship Matrix JSON → [{rsi_id, name, manufacturer, manufacturer_code, page_url, urls: {thumb, medium}, modified}]。"""
    rows = (data or {}).get('data') if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ShipImageError('Ship Matrix 回應格式不對')
    out = []
    for r in rows:
        if not isinstance(r, dict) or not r.get('name'):
            continue
        media = next((m for m in r.get('media') or [] if isinstance(m, dict) and m.get('images')), None)
        images = (media or {}).get('images') or {}
        urls = {size: images.get(name) for size, name in SIZES.items()}
        if not all(isinstance(u, str) and u.startswith(MEDIA_HOSTS) for u in urls.values()):
            continue
        maker = r.get('manufacturer') or {}
        out.append({
            'rsi_id': r.get('id'), 'name': str(r['name']).strip(),
            'manufacturer': maker.get('name') or '', 'manufacturer_code': maker.get('code') or '',
            'page_url': RSI_SITE + r['url'] if isinstance(r.get('url'), str) and r['url'].startswith('/') else None,
            'urls': urls, 'modified': (media or {}).get('time_modified'),
        })
    return out


def fetch_matrix(client) -> list:
    try:
        res = client.get(MATRIX_URL)
    except Exception as err:
        raise ShipImageError(f'連不到 RSI Ship Matrix：{err}') from err
    if res.status_code != 200:
        raise ShipImageError(f'RSI Ship Matrix 回 HTTP {res.status_code}')
    try:
        data = res.json()
    except ValueError as err:
        raise ShipImageError('RSI Ship Matrix 回的不是 JSON') from err
    rows = parse_matrix(data)
    if len(rows) < MIN_ROWS:
        raise ShipImageError(f'Ship Matrix 只解析出 {len(rows)} 艘有圖的船（少於 {MIN_ROWS}），可能格式改了，不更新')
    return rows


# ── 下載與檢查 ────────────────────────────────────────────────────

def _sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _is_image(data: bytes) -> bool:
    return data[:3] == b'\xff\xd8\xff' or data[:8] == b'\x89PNG\r\n\x1a\n' or (data[:4] == b'RIFF' and data[8:12] == b'WEBP')


def file_ok(path: Path, checksum: Optional[str]) -> bool:
    """檔案存在、不是空的、checksum 對得上。"""
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
        return not checksum or _sha1(path.read_bytes()) == checksum
    except OSError:
        return False


def download(client, url: str) -> bytes:
    try:
        res = client.get(url)
    except Exception as err:
        raise ShipImageError(f'下載失敗：{err.__class__.__name__}') from err
    if res.status_code != 200:
        raise ShipImageError(f'下載失敗：HTTP {res.status_code}')
    data = res.content or b''
    if not data or len(data) > MAX_BYTES or not _is_image(data):
        raise ShipImageError('下載的不是圖片或檔案太大')
    return data


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, path)


# ── 同步 ──────────────────────────────────────────────────────────

def sync(client, stamp: datetime = None, progress=None) -> dict:
    """抓 Ship Matrix → 對到載具 → 需要的才下載。回傳 {seen, matched, downloaded, skipped, failed, unmatched, errors}。

    progress(done, total)：給同步排程回報進度（可省略）。測試用 client 是假的 httpx client。"""
    from src.models.ccu import _vehicle_index, match_vehicle
    stamp = stamp or datetime.utcnow()
    rows = fetch_matrix(client)
    index = _vehicle_index()
    col = _col()
    existing = {d['_id']: d for d in col.find({})}
    stats = {'seen': len(rows), 'matched': 0, 'downloaded': 0, 'skipped': 0, 'failed': 0, 'unmatched': 0}
    unmatched, errors, done_uuids = [], [], set()
    for n, r in enumerate(rows, 1):
        if progress:
            progress(n, len(rows))
        uuid = match_vehicle(r['name'], r['manufacturer'], index)
        if not uuid:
            unmatched.append(r['name'])
            continue
        if uuid in done_uuids:      # 兩筆對到同一艘：用第一筆
            continue
        done_uuids.add(uuid)
        stats['matched'] += 1
        old = existing.get(uuid) or {}
        checksums = dict(old.get('checksum') or {})
        fresh = {}
        failed = None
        for size, url in r['urls'].items():
            path = file_path(uuid, size)
            same_url = (old.get('urls') or {}).get(size) == url
            if same_url and file_ok(path, checksums.get(size)):
                continue
            try:
                data = download(client, url)
                _write(path, data)
                checksums[size] = _sha1(data)
                fresh[size] = len(data)
                time.sleep(DOWNLOAD_GAP_S)
            except (ShipImageError, OSError) as err:
                failed = f'{size}：{err}'
        doc = {
            'source': 'rsi', 'rsi_id': r['rsi_id'], 'rsi_name': r['name'],
            'manufacturer': r['manufacturer'], 'image_url': r['urls']['medium'], 'urls': r['urls'],
            'source_url': r['page_url'] or RSI_SITE, 'credit': CREDIT,
            'checksum': checksums, 'last_seen_at': stamp, 'last_error': failed,
            'is_current': True,
        }
        if fresh:
            doc['updated_at'] = stamp
            stats['downloaded'] += 1
        elif not failed:
            stats['skipped'] += 1
        if failed:
            stats['failed'] += 1
            errors.append(f'{r["name"]}：{failed}')
            log.warning('艦船圖片下載失敗 %s：%s', r['name'], failed)
        ok_sizes = [s for s in SIZES if file_ok(file_path(uuid, s), checksums.get(s))]
        doc['sizes'] = ok_sizes
        col.update_one({'_id': uuid}, {'$set': doc, '$setOnInsert': {'created_at': stamp}}, upsert=True)
    # 這輪沒對到的舊資料標成非現役（圖檔留著，不刪）
    gone = [u for u in existing if u not in done_uuids and existing[u].get('is_current', True)]
    if gone:
        col.update_many({'_id': {'$in': gone}}, {'$set': {'is_current': False, 'last_seen_at': stamp}})
    stats['unmatched'] = len(unmatched)
    stats['retired'] = len(gone)
    stats['unmatched_names'] = unmatched[:50]
    stats['errors'] = errors[:20]
    return stats


# ── 給列表用 ──────────────────────────────────────────────────────

def image_url(uuid: str, size: str, checksum: str = '') -> str:
    v = f'?v={checksum[:10]}' if checksum else ''
    return f'/item/vehicles/{uuid}/image/{size}{v}'


def infos_for(uuids) -> dict:
    """{uuid: {thumb, medium, credit, source_url}}（只回有圖檔的）。給載具列表一次查好。"""
    ids = [u for u in dict.fromkeys(uuids or []) if u]
    if not ids:
        return {}
    out = {}
    for d in _col().find({'_id': {'$in': ids}, 'sizes': {'$ne': []}},
                         {'sizes': 1, 'checksum': 1, 'credit': 1, 'source_url': 1}):
        sizes = d.get('sizes') or []
        cs = d.get('checksum') or {}
        info = {s: image_url(d['_id'], s, cs.get(s, '')) for s in SIZES if s in sizes}
        if info:
            info.update(credit=d.get('credit') or CREDIT, source_url=d.get('source_url'))
            out[d['_id']] = info
    return out
