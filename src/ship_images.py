"""艦船圖片（待辦 Y1–Y5）：RSI 官方 Ship Matrix 的商店圖 → 本機資料夾，玩家頁列表、卡片、詳細資料用。

來源（Y1）：RSI Ship Matrix（https://robertsspaceindustries.com/ship-matrix/index ，JSON，約 250 艘、每艘都有
media[0].images）。用 RSI 已經縮好的兩種尺寸，不在伺服器另外轉檔（不用裝影像套件）：
  thumb  ← store_small（約 350×210，列表縮圖、卡片）
  medium ← store_large（詳細資料用的大圖）
原圖（source.jpg，常有 1–3 MB）不下載、不給前端。

比對（match_rows）是「每一筆載具找一張圖」，不是「每張圖找一艘船」：同名重複的載具（Carrack、Idris-P 各兩筆）
每筆都會帶到圖。依序：
  1. 名稱相同（載具的 name／game_name／去掉廠商字首；Matrix 也去掉「Anvil Ballista …」這種廠商字首）
  2. 去掉不影響辨識的字（super、edition、starlifter、star fighter…）後一方的字是另一方的子集
     （600i → 600i Touring、Ares Star Fighter Inferno → Ares Inferno、HM6 Ballista Snowblind → Ballista Snowblind）
  3. 遊戲內變體（Wikelo … Special、PYAM Exec、Alliance、塗裝／年份版…）沿用原型船：同一個型號（第一個字）的第一張
沿用別艘的圖 inherited=True（名稱裡有變體字樣才算），對不到的記在同步結果的 unmatched_names。

存放（Y3）：資料在 MongoDB——`ship_image_files`（_id＝RSI Ship Matrix 的 id：圖片網址、checksum）、
`ship_images`（_id＝載具 uuid：對到哪一張、怎麼對到的、圖片網址）；圖檔在資料夾 SHIP_IMAGES_DIR
（預設 <專案>/data/ship_images/rsi/<rsi_id>/{thumb,medium}.jpg，docker compose 掛 ./data/ship_images），
好幾筆載具共用同一張圖只存一份。圖檔可以從圖片網址重新產生，不放進網站備份。

每次同步逐筆檢查（Y2），這些情況才重新下載：新船、官方網址變了、檔案不見／大小 0／checksum 不符。
都正常就略過；下載失敗不刪舊圖，記在 last_error 與同步結果。資料夾整個被清掉，下次同步會自動補回。

授權（Y5）：照 RSI「Star Citizen Fankit and Fandom FAQ」，非商業粉絲網站可用，要標示非官方與版權
（credit 欄位，前端顯示在圖旁）並附官方連結（source_url）。
"""

import hashlib
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.mongo import get_db
from src.textnorm import norm_ascii as _norm

log = logging.getLogger(__name__)

COLLECTION = 'ship_images'
FILES = 'ship_image_files'
MATRIX_URL = 'https://robertsspaceindustries.com/ship-matrix/index'
RSI_SITE = 'https://robertsspaceindustries.com'
MEDIA_HOSTS = ('https://media.robertsspaceindustries.com/', 'https://robertsspaceindustries.com/')
CREDIT = '圖片 © Cloud Imperium Games／Roberts Space Industries（非官方粉絲網站）'
#: 尺寸 → RSI 的圖片名稱
SIZES = {'thumb': 'store_small', 'medium': 'store_large'}
MIN_ROWS = 100              # Ship Matrix 少於這麼多艘當成格式改了
GUARD_RATIO = 0.8           # 對到的載具少於原本有圖的這個比例就整輪失敗、不下架
MAX_BYTES = 5 * 1024 * 1024
DOWNLOAD_GAP_S = 0.15       # 每張圖之間停一下，不要一次轟 RSI


class ShipImageError(Exception):
    pass


def base_dir() -> Path:
    env = os.environ.get('SHIP_IMAGES_DIR')
    return Path(env) if env else Path(__file__).resolve().parent.parent / 'data' / 'ship_images'


def _col():
    return get_db()[COLLECTION]


def file_path(rsi_id, size: str) -> Optional[Path]:
    """圖檔路徑（RSI Ship Matrix 的 id）；id、尺寸不合法回 None（擋 ../ 之類的路徑）。"""
    sid = str(rsi_id or '')
    if size not in SIZES or not sid.isdigit() or len(sid) > 12:
        return None
    return base_dir() / 'rsi' / sid / f'{size}.jpg'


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


# ── 比對 ──────────────────────────────────────────────────────────

#: 比對時忽略的字（寫法不同、不影響是哪一艘）
_NOISE = {'super', 'edition', 'starlifter', 'star', 'fighter', 'w', 'the'}
#: 名稱裡有這些字（或 29xx 年份）＝遊戲內變體，可以沿用原型船的圖
_VARIANT = {'wikelo', 'special', 'pyam', 'exec', 'executive', 'alliance', 'best', 'show', 'citizencon', 'kitten',
            'line', 'pirate', 'liberator', 'emerald', 'collector', 'military', 'war', 'gold', 'invictus', 'pyro',
            'carbon', 'expedition', 'stealth', 'renegade', 'plus', 'edition', 'standard', 'blue', 'red', 'orange'}
_YEAR = re.compile(r'^29\d\d$')


def _tokens(text: str, strip: tuple = ()) -> list:
    words = _norm(text).split()
    while words and strip and words[0] in strip:
        words = words[1:]
    return words


def _key(words) -> tuple:
    return tuple(w for w in words if w not in _NOISE)


def _maker_words(*names) -> tuple:
    out = set()
    for n in names:
        w = _norm(n).split()
        if w:
            out.add(w[0])
        if n and len(_norm(n).split()) > 1:
            out.add(_norm(n))
    return tuple(out)


def _is_variant(words) -> bool:
    return any(w in _VARIANT or _YEAR.match(w) for w in words)


def match_rows(vehicles: list, rows: list) -> dict:
    """每筆載具找一張 Matrix 的圖：{uuid: (row, matched_by, inherited)}，對不到的不在結果裡。
    vehicles：[{_id, name, game_name, manufacturer_name, manufacturer_code}]；rows：parse_matrix 的結果。"""
    exact, keyed = {}, []
    for r in rows:
        strip = _maker_words(r['manufacturer'], r['manufacturer_code'])
        for words in (_tokens(r['name']), _tokens(r['name'], strip)):
            exact.setdefault(' '.join(words), r)
        k = _key(_tokens(r['name'], strip))
        if k:
            keyed.append((k, r))
    out = {}
    for v in vehicles:
        strip = _maker_words(v.get('manufacturer_name'), v.get('manufacturer_code'))
        names = [v.get('name'), v.get('game_name')]
        cands = []
        for n in names:
            if n:
                cands += [_tokens(n), _tokens(n, strip)]
        cands = [c for c in cands if c]
        if not cands:
            continue
        hit = next((exact[' '.join(c)] for c in cands if ' '.join(c) in exact), None)
        if hit:
            out[v['_id']] = (hit, 'name', False)
            continue
        # 2. 字的子集（去掉雜字後）：分數＝共同字數，多出來的字扣一點；同分取 Matrix 順序前面的
        best, best_score, best_c = None, None, None
        for c in cands:
            vk = _key(c)
            if not vk:
                continue
            vs = set(vk)
            for mk, r in keyed:
                ms = set(mk)
                # 子集＋型號字要對得上（任一方的第一個字在另一方裡；HM6 Ballista Snowblind 對 Ballista Snowblind）
                if not (ms <= vs or vs <= ms) or not (vk[0] in ms or mk[0] in vs):
                    continue
                score = len(vs & ms) - 0.5 * len(vs ^ ms)
                if best_score is None or score > best_score:
                    best, best_score, best_c = r, score, vk
        if best is not None:
            extra = set(best_c) - set(_key(_tokens(best['name'])))
            out[v['_id']] = (best, 'similar', _is_variant(extra))
            continue
        # 3. 變體沿用原型船：同一個型號（第一個字）的第一張
        for c in cands:
            vk = _key(c)
            if vk and _is_variant(vk[1:]) and len(vk[0]) >= 3:
                base = next((r for mk, r in keyed if mk[0] == vk[0]), None)
                if base:
                    out[v['_id']] = (base, 'variant', True)
                    break
    return out


# ── 同步 ──────────────────────────────────────────────────────────

def _ensure_files(client, r: dict, old: dict, stamp: datetime) -> dict:
    """確保這張圖（一個 Matrix 項目）的檔案都在：網址變了、檔案不見／壞掉才下載。回傳寫回 ship_image_files 的文件。"""
    checksums = dict(old.get('checksum') or {})
    fresh, failed = False, None
    for size, url in r['urls'].items():
        path = file_path(r['rsi_id'], size)
        if path is None:
            failed = f'{size}：id 不合法'
            continue
        if (old.get('urls') or {}).get(size) == url and file_ok(path, checksums.get(size)):
            continue
        try:
            data = download(client, url)
            _write(path, data)
            checksums[size] = _sha1(data)
            fresh = True
            time.sleep(DOWNLOAD_GAP_S)
        except (ShipImageError, OSError) as err:
            failed = f'{size}：{err}'
    doc = {'rsi_name': r['name'], 'manufacturer': r['manufacturer'], 'urls': r['urls'], 'checksum': checksums,
           'source_url': r['page_url'] or RSI_SITE, 'last_seen_at': stamp, 'last_error': failed,
           'sizes': [s for s in SIZES if file_ok(file_path(r['rsi_id'], s), checksums.get(s))]}
    if fresh:
        doc['updated_at'] = stamp
    return doc, fresh, failed


def sync(client, stamp: datetime = None, progress=None) -> dict:
    """抓 Ship Matrix → 每筆載具找圖（match_rows）→ 用到的圖需要才下載。
    回傳 {seen, vehicles, matched, inherited, downloaded, skipped, failed, unmatched, unmatched_names, retired, errors}。

    progress(done, total)：給同步排程回報進度（可省略）。測試用 client 是假的 httpx client。"""
    stamp = stamp or datetime.utcnow()
    rows = fetch_matrix(client)
    db = get_db()
    vehicles = list(db['vehicle_master'].find(
        {'is_current': {'$ne': False}}, {'name': 1, 'game_name': 1, 'manufacturer_name': 1, 'manufacturer_code': 1}))
    matches = match_rows(vehicles, rows)
    # 對到的載具比原本有圖的少於 80%（Matrix 名稱格式改了、或載具主檔那輪不完整）：整輪失敗、不下架，
    # 不然玩家頁的船圖會整批消失到下次同步（跟其他同步項目的門檻一致）
    before = db[COLLECTION].count_documents({'is_current': {'$ne': False}})
    if before and len(matches) < int(before * GUARD_RATIO):
        raise ShipImageError(f'這輪只對到 {len(matches)} 艘載具，低於原本有圖的 {before} 艘的 80%，'
                             '判定資料不完整，不更新')
    used = {}
    for r, _, _ in matches.values():
        used.setdefault(r['rsi_id'], r)
    files = {d['_id']: d for d in db[FILES].find({'_id': {'$in': list(used)}})}
    stats = {'seen': len(rows), 'vehicles': len(vehicles), 'matched': len(matches),
             'inherited': sum(1 for _, _, inh in matches.values() if inh),
             'downloaded': 0, 'skipped': 0, 'failed': 0}
    errors, file_docs = [], {}
    for n, (rid, r) in enumerate(used.items(), 1):
        if progress:
            progress(n, len(used))
        doc, fresh, failed = _ensure_files(client, r, files.get(rid) or {}, stamp)
        db[FILES].update_one({'_id': rid}, {'$set': doc, '$setOnInsert': {'created_at': stamp}}, upsert=True)
        file_docs[rid] = doc
        if failed:
            stats['failed'] += 1
            errors.append(f'{r["name"]}：{failed}')
            log.warning('艦船圖片下載失敗 %s：%s', r['name'], failed)
        elif fresh:
            stats['downloaded'] += 1
        else:
            stats['skipped'] += 1
    col = _col()
    for uuid, (r, how, inherited) in matches.items():
        f = file_docs[r['rsi_id']]
        col.update_one({'_id': uuid}, {'$set': {
            'source': 'rsi', 'rsi_id': r['rsi_id'], 'rsi_name': r['name'], 'matched_by': how, 'inherited': inherited,
            'image_url': r['urls']['medium'], 'urls': r['urls'], 'source_url': f['source_url'], 'credit': CREDIT,
            'checksum': f['checksum'], 'sizes': f['sizes'], 'last_error': f['last_error'],
            'last_seen_at': stamp, 'is_current': True}, '$setOnInsert': {'created_at': stamp}}, upsert=True)
    gone = col.update_many({'_id': {'$nin': list(matches)}, 'is_current': {'$ne': False}},
                           {'$set': {'is_current': False, 'sizes': [], 'last_seen_at': stamp}})
    unmatched = sorted(v.get('name') or v['_id'] for v in vehicles if v['_id'] not in matches)
    stats.update(unmatched=len(unmatched), unmatched_names=unmatched[:80], retired=gone.modified_count,
                 errors=errors[:20], legacy_removed=_remove_legacy_dirs())
    return stats


def _remove_legacy_dirs() -> int:
    """舊版（12-05 b60fdc7）圖檔放在 <載具 uuid>/ 底下，改成依 Ship Matrix id 共用後清掉；
    只刪「裡面只有 thumb.jpg／medium.jpg」的資料夾，其他東西不碰。"""
    removed = 0
    try:
        for d in base_dir().iterdir():
            if not d.is_dir() or d.name == 'rsi':
                continue
            files = list(d.iterdir())
            if files and all(f.is_file() and f.name in ('thumb.jpg', 'medium.jpg', 'thumb.tmp', 'medium.tmp') for f in files):
                for f in files:
                    f.unlink()
                d.rmdir()
                removed += 1
    except OSError as err:
        log.warning('清舊的艦船圖片資料夾失敗：%s', err)
    return removed


# ── 給列表用 ──────────────────────────────────────────────────────

def image_url(rsi_id, size: str, checksum: str = '') -> str:
    v = f'?v={checksum[:10]}' if checksum else ''
    return f'/item/ship-images/{rsi_id}/{size}{v}'


def infos_for(uuids) -> dict:
    """{uuid: {thumb, medium, credit, source_url, inherited}}（只回有圖檔的）。給載具列表一次查好。"""
    ids = [u for u in dict.fromkeys(uuids or []) if u]
    if not ids:
        return {}
    out = {}
    for d in _col().find({'_id': {'$in': ids}, 'is_current': {'$ne': False}, 'sizes': {'$ne': []}},
                         {'rsi_id': 1, 'sizes': 1, 'checksum': 1, 'credit': 1, 'source_url': 1, 'inherited': 1}):
        if d.get('rsi_id') is None:
            continue
        sizes = d.get('sizes') or []
        cs = d.get('checksum') or {}
        info = {s: image_url(d['rsi_id'], s, cs.get(s, '')) for s in SIZES if s in sizes}
        if info:
            info.update(credit=d.get('credit') or CREDIT, source_url=d.get('source_url'),
                        inherited=bool(d.get('inherited')))
            out[d['_id']] = info
    return out
