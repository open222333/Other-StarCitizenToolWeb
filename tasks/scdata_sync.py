"""星際公民遊戲資料同步（Celery 任務）。

抓取邏輯在 src/scdata.py，這裡只負責寫入 MongoDB 與批次紀錄。

## 三個關鍵設計

1. **永不刪除。** 每輪同步有一個 run_id；沒被這輪碰到的文件會被標
   is_current=False + retired_at，不會刪掉。舊 patch 移除的物品仍留在 DB，
   這樣 inventory.item_id 的外鍵不會斷。查主檔時記得加 is_current=True。

2. **版本快照。** 每個 patch 額外寫一份 *_versions（_id 是 uuid@version，
   $setOnInsert 只寫一次），用來比對 patch 之間的數值變動。

3. **每個同步項目一把鎖。** 同一個項目（同一個 collection）同一時間只允許一輪，
   不同項目可以同時跑（各自一個 Celery 任務）。這不是效能考量而是資料正確性 ——
   見下面「為什麼一定要鎖」。

## 為什麼一定要鎖

`_sync_wiki_resource` 收尾會執行：

    update_many({'_sync.run_id': {'$ne': run_id}}, {'$set': {'is_current': False}})

也就是「不是我這輪寫的，就標成已下架」。如果兩輪同步並行，B 的下架步驟會把
A 剛寫進去的文件全部標成 is_current=False —— 而所有主檔查詢都過濾
is_current=True，結果是物品搜尋、autocomplete、庫存 join 大面積變空，
要等到下一次同步才會恢復。

並行是必然會發生的，不是理論風險：心跳每 5 分鐘跑一次，而物品同步要好幾分鐘，
手動同步也可能剛好撞上排程。下架步驟只影響同一個 collection，所以鎖是「每個
同步項目一把」（`scdata_sync:lock:<項目>`）：同一項不會並行，不同項目可以同時跑。
翻譯同步跟其他項目並行也安全——replace_source 是逐筆 upsert、最後才刪掉舊 key，
其他項目查中文時看到的不是舊值就是新值。

手動觸發（全部，或指定項目，例如只同步任務）：
    docker compose exec worker python -c \\
      "from tasks.scdata_sync import sync_scdata; print(sync_scdata(jobs=['missions']))"
"""

import hashlib
import json
import logging
import time
import uuid as uuidlib
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Optional

from pymongo import UpdateOne
from redis.exceptions import WatchError

from src.models.app_setting import UexToken
from src.celery_app import celery_app
from src.mongo import get_db
from src.models.sync_schedule import JOB_KEYS, SyncJobs, order_jobs
# 測試透過本模組讀這兩個常數（tests/test_sync_lock.py 的 sync_mod.*），保留匯入
from src.models.sync_schedule import FAILURE_BACKOFF_MIN, MAX_CONSECUTIVE_FAILURES  # noqa: F401
from src.redis_client import get_redis
from src import SCDATA_TRANSLATION_INI_URL
from src.models import translation as translation_model
from src.models.mission import Faction, Mission
from src.models import visibility
from src import source_merge
from src import uex_check
from src import source_watch
from src.models.item import VehicleMaster
from src.models.starmap import Starmap
from src import SCDATA_REQUEST_DELAY
from src.scdata import (BULK_SIZE, CARGO_GRID_LIST_URL, CARGO_GRID_RAW_BASE, SCUNPACKED_EXTRA, SCUNPACKED_JOBS, SCUNPACKED_LABELS_PATH, SCUNPACKED_POSITIONS_PATH,
                        SCUNPACKED_RESOURCES,
                        UEX_JOB_RESOURCES, UEX_PRUNE_MIN_RATIO, UEX_PRUNE_RESOURCES, UEX_RESOURCES,
                        WIKI_DETAIL_PARTIAL, WIKI_DETAIL_RESOURCES, WIKI_EXTRA, WIKI_RESOURCES, WIKI_SCOPES, ScDataError, build_client,
                        fetch_json_url, fetch_scunpacked_rows, fetch_translation_ini, iter_translation_entries,
                        map_cargo_grid,
                        normalize_labels, request_counts, requests_used, uex_doc_id, uex_rows,
                        wiki_detail, wiki_rows)

logger = logging.getLogger(__name__)

# ── 互斥鎖 ─────────────────────────────────────────────────────────────
SYNC_LOCK_KEY = 'scdata_sync:lock'
# TTL 遠大於單次同步時間（5–10 分鐘），但仍會過期，
# 這樣 worker 被 kill -9 時鎖不會永遠卡住。
SYNC_LOCK_TTL_S = 3600

# 失敗後的重試節奏（FAILURE_BACKOFF_MIN／MAX_CONSECUTIVE_FAILURES）在
# src/models/sync_schedule.py，每個同步項目各自計算。


def job_lock_key(job: str) -> str:
    """某個同步項目的鎖（不同項目可以同時同步，同一項不行）。"""
    return f'{SYNC_LOCK_KEY}:{job}'


def _release_lock(redis, owner: str, key: str = SYNC_LOCK_KEY) -> bool:
    """只在鎖仍是自己持有時才刪掉它。

    「先 GET 再 DELETE」中間鎖可能已過期並被別人取得，那樣就會誤刪別人的鎖。
    用 WATCH/MULTI/EXEC 做 compare-and-delete —— 這是原子操作，
    而且不需要 Lua（fakeredis 預設沒有 EVAL，測試環境也跑得起來）。
    """
    with redis.pipeline() as pipe:
        while True:
            try:
                pipe.watch(key)
                if pipe.get(key) != owner:
                    pipe.unwatch()
                    return False          # 已經不是我的鎖了，不要動
                pipe.multi()
                pipe.delete(key)
                pipe.execute()
                return True
            except WatchError:
                # 期間有人改了這個 key，重新確認一次
                continue


def running_jobs() -> list:
    """目前正在同步的項目（看各項目的鎖，照 SYNC_JOBS 順序）。

    Redis 不可用時回空清單 —— 寧可讓使用者按得下去，也不要因為
    查不到鎖狀態就永遠不准同步。真正的互斥仍由 sync_lock 保證。
    """
    try:
        redis = get_redis()
        pipe = redis.pipeline()
        for key in JOB_KEYS:
            pipe.exists(job_lock_key(key))
        return [k for k, held in zip(JOB_KEYS, pipe.execute()) if held]
    except Exception:
        logger.warning('running_jobs: Redis 不可用', exc_info=True)
        return []


def is_sync_running() -> bool:
    """目前是否有任何同步正在跑。"""
    try:
        if get_redis().exists(SYNC_LOCK_KEY) > 0:
            return True
    except Exception:
        logger.warning('is_sync_running: Redis 不可用', exc_info=True)
        return False
    return bool(running_jobs())


@contextmanager
def sync_lock(owner: str, key: str = SYNC_LOCK_KEY):
    """同步鎖。`with sync_lock(run_id, job_lock_key('items')) as acquired:` —— 沒拿到就
    acquired=False。key 預設是舊的全域鎖（只剩測試與相容用途）。

    Redis 不可用時選擇「放行」而不是「擋住」：同步本身比鎖重要，
    而且單一 worker 的情況下並行本來就不會發生。
    """
    try:
        redis = get_redis()
        acquired = bool(redis.set(key, owner, nx=True, ex=SYNC_LOCK_TTL_S))
    except Exception:
        logger.warning('sync_lock: Redis 不可用，這輪不加鎖', exc_info=True)
        yield True
        return

    if not acquired:
        yield False
        return

    try:
        yield True
    finally:
        try:
            _release_lock(redis, owner, key)
        except Exception:
            # 解鎖失敗不影響同步結果，TTL 會把鎖清掉
            logger.warning('sync_lock: 解鎖失敗，等 TTL 過期', exc_info=True)


# ── 進度回報（後台「資料同步排程」頁的「進行中」區塊）─────────────────
# 每個 worker process 一次只跑一個任務，所以「目前在跑哪一項」放模組變數就夠了。
# 寫入有節流（最多每 2 秒一次），不要每一筆都打 Mongo。
_progress_job = None
_progress_last = 0.0
PROGRESS_INTERVAL_S = 2.0


class SyncCancelled(BaseException):
    """後台按了「終止」。繼承 BaseException：各資源外層的 `except Exception`（記錯誤、接著跑下一個）攔不到，
    一路退到 _do_sync 記成「已終止」。下架（_retire_missing 等）都在抓完之後，中途停下不會誤下架。"""


def _report(force: bool = False, **fields):
    """寫入目前進度（最多每 PROGRESS_INTERVAL_S 秒一次），順便看後台有沒有按「終止」。"""
    global _progress_last
    if not _progress_job:
        return
    now = time.monotonic()
    if not force and now - _progress_last < PROGRESS_INTERVAL_S:
        return
    _progress_last = now
    try:
        SyncJobs.set_progress(_progress_job, fields)
        cancel = SyncJobs.is_cancel_requested(_progress_job)
    except Exception:
        logger.debug('scdata_sync: 寫入進度失敗', exc_info=True)
        return
    if cancel:
        raise SyncCancelled(_progress_job)


def _flush(collection_name: str, ops: list) -> int:
    if not ops:
        return 0
    result = get_db()[collection_name].bulk_write(ops, ordered=False)
    return (result.upserted_count or 0) + (result.modified_count or 0)


#: 「抓取不完整」的門檻：這輪抓到的筆數低於原有上架筆數的這個比例，整輪失敗、不下架（待辦 3-1）
GUARD_RATIO = 0.8


def _guard_count(label: str, seen: int, before: int, unit: str = '筆', action: str = '判定抓取不完整，不更新') -> None:
    """抓到 0 筆、或少於原有筆數的 80%：丟 ScDataError（這輪記失敗、走 backoff 重試，主檔維持原狀）。
    首次同步（before == 0）沒有基準，只要有資料就放行。"""
    floor = int(before * GUARD_RATIO)
    if seen == 0 or (before and seen < floor):
        raise ScDataError(f'{label}: 只抓到 {seen} {unit}，低於原有 {before} {unit}的 80%（門檻 {floor}），'
                          f'判定抓取不完整，{action.removeprefix("判定抓取不完整，")}')


def _retire_missing(col, run_id: str, stamp: datetime, scope: Optional[dict] = None) -> int:
    """這輪沒碰到的（_sync.run_id 不是這輪）標下架（is_current=False、retired_at），不刪；回傳下架筆數。"""
    return col.update_many({**(scope or {}), '_sync.run_id': {'$ne': run_id}, 'is_current': {'$ne': False}},
                           {'$set': {'is_current': False, 'retired_at': stamp}}).modified_count


#: 版本快照（*_versions）每個主檔只留最近幾個遊戲版本；更舊的在同步時刪掉（2026-12-23 使用者決定，原本一直累積）
VERSION_KEEP = 5


def _prune_versions(col, keep: int = VERSION_KEEP) -> int:
    """版本快照只留最近 keep 個遊戲版本（依該版本第一次出現的時間排，不比版本字串），回傳刪了幾筆。"""
    firsts = list(col.aggregate([{'$group': {'_id': '$game_version', 'first': {'$min': '$snapshot_at'}}}]))
    if len(firsts) <= keep:
        return 0
    firsts.sort(key=lambda r: (r.get('first') or datetime.min), reverse=True)
    old = [r['_id'] for r in firsts[keep:]]
    removed = col.delete_many({'game_version': {'$in': old}}).deleted_count
    logger.info('scdata_sync: %s 版本快照刪掉舊版本 %s，共 %d 筆', col.name, old, removed)
    return removed


#: 部分明細（WIKI_DETAIL_PARTIAL，例如任務的前置任務）列表那筆沒變也最多隔幾天重抓一次（保險：上游改了明細卻沒動列表）
DETAIL_MAX_AGE = timedelta(days=14)


def _row_signature(row: dict) -> str:
    """列表那一筆的指紋（含 game_version）：沒變就不用重抓明細。"""
    return hashlib.sha1(json.dumps(row, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()


def _cached_details(col, partial_keys, scope: dict) -> dict:
    """上次抓過明細的 {uuid: (指紋, 抓的時間, {明細欄位: 原始值})}；明細欄位從 raw 取（mapper 會照原樣再解析一次）。
    raw 拆到 <主檔>_raw 的（src/models/master_raw.py）從那邊讀。"""
    from src.models import master_raw
    store = master_raw.STORES.get(col.name)
    filt = {**scope, '_detail.sig': {'$exists': True}}
    docs = (store.iter_docs(filt, {'_detail': 1}, list(partial_keys)) if store
            else col.find(filt, {'_detail': 1, **{f'raw.{k}': 1 for k in partial_keys}}))
    out = {}
    for d in docs:
        raw = d.get('raw') or {}
        if all(k in raw for k in partial_keys):
            out[d['_id']] = (d['_detail'].get('sig'), d['_detail'].get('at'), {k: raw[k] for k in partial_keys})
    return out


def _sync_wiki_resource(client, resource: str, run_id: str, stamp: datetime) -> dict:
    collection_name, mapper = WIKI_RESOURCES[resource]
    history_name = f'{collection_name}_versions'
    db = get_db()

    main_ops: list = []
    history_ops: list = []
    raw_ops: list = []
    seen = written = skipped = 0
    # 物品、任務主檔的 raw 另外存在 <主檔>_raw（src/models/master_raw.py），主檔那筆 $unset 掉
    from src.models import master_raw
    raw_store = master_raw.STORES.get(collection_name)
    split_raw = raw_store is not None

    logger.info('scdata_sync: 同步 %s -> %s', resource, collection_name)

    with_detail = resource in WIKI_DETAIL_RESOURCES
    partial_when, partial_keys = WIKI_DETAIL_PARTIAL.get(resource, (None, ()))
    # 同一個 collection 放好幾個上游資源（item_master：/items、/vehicle-items）時只看自己那一份
    scope = WIKI_SCOPES.get(resource, {})
    expected = db[collection_name].count_documents({**scope, 'is_current': {'$ne': False}})
    _report(force=True, phase='讀取 Star Citizen Wiki API', seen=0, total=expected or None)
    # 部分明細：列表那筆（含遊戲版本）跟上次一樣、明細也不太舊，就沿用上次的明細，不重抓。
    # 任務有前置條件的約 670 筆，每筆都打明細＋間隔，光等待就約 170 秒，大部分晚上其實都沒變。
    cached = _cached_details(db[collection_name], partial_keys, scope) if partial_when else {}
    detail_fetched = detail_reused = 0
    # 對接來源檢查：記欄位概況，跟上次同步比（src/source_watch.py）
    watch = source_watch.Profile(f'wiki:{resource}', mapper)
    watch_detail = source_watch.Profile(f'wiki:{resource}/明細', partial=True)

    for row in wiki_rows(client, resource):
        seen += 1
        _report(seen=seen, total=expected or None)
        detail_sig = None
        if with_detail and row.get('uuid'):
            # 列表欄位不夠的資源（見 src/scdata.py 的 WIKI_DETAIL_RESOURCES）逐筆補明細，
            # 抓失敗就用列表那筆
            detail = wiki_detail(client, resource, row['uuid'])
            if detail:
                row = {**row, **detail}
            time.sleep(SCDATA_REQUEST_DELAY)
        elif partial_when and row.get('uuid') and partial_when(row):
            # 只有部分筆數要、也只取幾個欄位的明細（WIKI_DETAIL_PARTIAL，例如任務的前置任務）
            sig = _row_signature(row)
            hit = cached.get(row['uuid'])
            if hit and hit[0] == sig and hit[1] and stamp - hit[1] < DETAIL_MAX_AGE:
                row = {**row, **hit[2]}
                detail_sig = {'sig': sig, 'at': hit[1]}
                detail_reused += 1
            else:
                detail = wiki_detail(client, resource, row['uuid'])
                detail_sig = None
                if detail:
                    watch_detail.add(detail)
                    row = {**row, **{k: detail.get(k) for k in partial_keys}}
                    detail_sig = {'sig': sig, 'at': stamp}
                detail_fetched += 1
                time.sleep(SCDATA_REQUEST_DELAY)
        watch.add(row)
        doc = mapper(row)
        if doc is None:
            skipped += 1
            continue

        doc['_sync'] = {'run_id': run_id, 'at': stamp}
        doc['is_current'] = True
        if detail_sig:
            doc['_detail'] = detail_sig
        if resource in WIKI_SCOPES:
            doc['_source'] = resource

        update = {'$set': doc, '$setOnInsert': {'first_seen_at': stamp}}
        if split_raw and 'raw' in doc:
            raw_ops.append(raw_store.save_ops(doc['_id'], doc.pop('raw')))
            update['$unset'] = {'raw': ''}
        main_ops.append(UpdateOne({'_id': doc['_id']}, update, upsert=True))

        version = doc.get('game_version')
        if version:
            snapshot = dict(doc)
            snapshot.pop('_sync', None)
            snapshot.pop('is_current', None)
            # raw 是完整的 API 原始 JSON，主檔已經有一份了。
            # 版本快照每個 patch 都會多存一份，帶著 raw 會讓 *_versions
            # 長成 item_master 的 10–20 倍體積，而比對數值變動只需要拉平後的欄位。
            snapshot.pop('raw', None)
            snapshot['item_uuid'] = doc['_id']
            snapshot['_id'] = f"{doc['_id']}@{version}"
            history_ops.append(UpdateOne(
                {'_id': snapshot['_id']},
                {'$setOnInsert': {**snapshot, 'snapshot_at': stamp}},
                upsert=True,
            ))

        if len(main_ops) >= BULK_SIZE:
            if split_raw:
                _flush(raw_store.COLLECTION, raw_ops)   # 先寫 raw，主檔才 $unset
            written += _flush(collection_name, main_ops)
            _flush(history_name, history_ops)
            main_ops, history_ops, raw_ops = [], [], []

    if split_raw:
        _flush(raw_store.COLLECTION, raw_ops)
    written += _flush(collection_name, main_ops)
    _flush(history_name, history_ops)
    if split_raw:
        # 這輪沒碰到的（已下架的舊物品）raw 還在主檔：一起搬（第一次部署後跑一次，之後幾乎沒有要搬的）
        try:
            moved = raw_store.migrate()
            if moved['moved']:
                logger.info('scdata_sync: %s 的 raw 搬到 %s %d 筆', collection_name, raw_store.COLLECTION, moved['moved'])
        except Exception:
            logger.exception('scdata_sync: 搬移 %s raw 失敗（不影響同步）', collection_name)
    try:
        _prune_versions(db[history_name])
    except Exception:
        logger.exception('scdata_sync: %s 清舊版本快照失敗（不影響同步）', history_name)
    _report(force=True, phase='下架已移除的項目', seen=seen, total=expected or None)

    # ⚠️ 上游資料「短少」時**不要**下架 —— 否則一次不完整的抓取就會把主檔
    #    大半標成已下架，所有查詢（都過濾 is_current=True）瞬間變空。
    #
    #    原本只擋 seen == 0，但真正會發生的情況比那個更陰險：Wiki API 是
    #    跟著 links.next 走分頁的，只要某次回應少了 links.next（上游出錯、
    #    中間有快取代理、或剛好 deploy），迴圈就會提早結束 —— seen=100
    #    而實際有 20,000 筆，然後把其餘 19,900 筆全部下架，這輪還記成成功。
    #    症狀是物品搜尋、bot autocomplete、庫存名稱 join 全部變空，
    #    而且要等下一次成功的完整同步才會恢復。
    #
    #    所以改成跟「上次同步後還在架上的筆數」比：少於 80% 就當成抓取不完整
    #    往上拋，讓這輪記成失敗並走 backoff 重試，主檔維持原狀。
    #    首次同步（before == 0）沒有基準，只要有資料就放行。
    before_current = db[collection_name].count_documents({**scope, 'is_current': {'$ne': False}})
    _guard_count(resource, seen, before_current, action='跳過下架步驟以免清空主檔')
    watch.finish(stamp)
    watch_detail.finish(stamp)

    # 這輪沒碰到的 → 目前 patch 已不存在，但保留紀錄
    retired = _retire_missing(db[collection_name], run_id, stamp, scope)

    logger.info('scdata_sync: %s 完成 讀取=%d 寫入=%d 跳過=%d 下架=%d',
                resource, seen, written, skipped, retired)
    out = {'resource': resource, 'collection': collection_name, 'seen': seen,
           'written': written, 'skipped': skipped, 'retired': retired}
    if partial_when:
        logger.info('scdata_sync: %s 明細 重抓=%d 沿用=%d', resource, detail_fetched, detail_reused)
        out.update({'detail_fetched': detail_fetched, 'detail_reused': detail_reused})
    return out


def _uex_item_rows(client) -> list:
    """UEX /items 一定要帶 id_category（或 id_company／uuid），不帶會回 400。

    所以先抓 /categories，再逐個「物品類」分類抓 /items?id_category=…（約幾十個請求，
    每週一次的同步可以接受）。單一分類失敗只記 log、略過，不讓整份物品清單失敗。
    """
    categories = uex_rows(client, 'categories')
    item_categories = [c for c in categories
                       if c.get('id') is not None and (c.get('type') in (None, '', 'item'))]
    rows, failed = [], 0
    for i, cat in enumerate(item_categories, 1):
        _report(phase=f'下載 UEX items（分類 {i}/{len(item_categories)}）')
        if i > 1:
            # UEX 配額 120 req/min：至少隔 0.5 秒，避免幾十個分類連打撞到 429
            time.sleep(max(SCDATA_REQUEST_DELAY, 0.5))
        try:
            rows.extend(uex_rows(client, 'items', params={'id_category': cat['id']}))
        except Exception as err:
            failed += 1
            logger.warning('scdata_sync: UEX items 分類 %s 失敗：%s', cat.get('id'), err)
    if item_categories and failed == len(item_categories):
        raise ScDataError(f'UEX items 全部 {failed} 個分類都失敗')
    return rows


def _sync_uex_resource(client, resource: str, run_id: str, stamp: datetime) -> dict:
    collection_name, key_fields = UEX_RESOURCES[resource]
    logger.info('scdata_sync: 同步 UEX %s -> %s', resource, collection_name)
    _report(force=True, phase=f'下載 UEX {resource}')

    rows = _uex_item_rows(client) if resource == 'items' else uex_rows(client, resource)
    previous = get_db()[collection_name].count_documents({}) if resource in UEX_PRUNE_RESOURCES else 0
    _report(force=True, phase=f'寫入 UEX {resource}', seen=0, total=len(rows))
    ops: list = []
    skipped = 0

    for row in rows:
        doc_id = uex_doc_id(row, key_fields)
        if doc_id is None:
            skipped += 1
            continue

        doc = dict(row)
        doc['_id'] = doc_id
        # UEX items 的 uuid 對應 item_master._id；沒有就留 None
        doc['wiki_uuid'] = row.get('uuid') or None
        doc['_sync'] = {'run_id': run_id, 'at': stamp}
        ops.append(UpdateOne(
            {'_id': doc_id},
            {'$set': doc, '$setOnInsert': {'first_seen_at': stamp}},
            upsert=True,
        ))

        if len(ops) >= BULK_SIZE:
            _flush(collection_name, ops)
            ops = []

    _flush(collection_name, ops)

    # 價格表：這次沒出現的舊列刪掉（終端已經不賣／不收了）。抓到的筆數異常少時不刪，見 UEX_PRUNE_MIN_RATIO
    retired = 0
    written = len(rows) - skipped
    if resource in UEX_PRUNE_RESOURCES:
        if written and written >= previous * UEX_PRUNE_MIN_RATIO:
            retired = get_db()[collection_name].delete_many(
                {'_sync.run_id': {'$ne': run_id}}).deleted_count
        else:
            logger.warning('scdata_sync: UEX %s 這次只有 %d 筆（上次 %d 筆），不刪舊列',
                           resource, written, previous)

    source_watch.record(f'uex:{resource}', rows, stamp=stamp)
    logger.info('scdata_sync: UEX %s 完成 %d 筆（跳過 %d、刪除舊列 %d）', resource, len(rows), skipped, retired)
    return {'resource': f'uex:{resource}', 'collection': collection_name,
            'seen': len(rows), 'written': written, 'skipped': skipped, 'retired': retired}


def _sync_scunpacked_resource(client, resource: str, run_id: str, stamp: datetime) -> dict:
    """同步 scunpacked-data 的靜態礦物回波參考表。

    跟 _sync_wiki_resource 不同：來源沒有分頁，一次 GET 一個 JSON 檔就是全部，
    所以「讀取筆數 seen」在這裡是「檔案裡的項目數」而不是「累積跨頁筆數」。
    is_current / retired_at / 80% 下架門檻的保護邏輯照抄 _sync_wiki_resource，
    理由一樣：上游檔案任何一次抓取異常變短，都不該把既有參考表下架清空。
    """
    collection_name, path, mapper = SCUNPACKED_RESOURCES[resource]
    db = get_db()

    logger.info('scdata_sync: 同步 scunpacked %s -> %s', resource, collection_name)

    _report(force=True, phase=f'下載 {path}')
    rows = fetch_scunpacked_rows(client, path)
    if rows is None:
        # 解包來源都沒有這個檔（例如官方 scunpacked-data 沒放合約）：不算失敗，主檔維持原狀
        logger.info('scdata_sync: scunpacked %s 沒有來源，跳過', resource)
        return {'resource': f'scunpacked:{resource}', 'collection': collection_name, 'seen': 0,
                'written': 0, 'skipped': 0, 'retired': 0, 'note': '解包來源沒有這個檔'}
    ops: list = []
    seen = written = skipped = 0
    watch = source_watch.Profile(f'scunpacked:{resource}', mapper)
    _report(force=True, phase=f'寫入 {resource}', seen=0, total=len(rows))

    for row in rows:
        seen += 1
        _report(seen=seen, total=len(rows))
        watch.add(row)
        doc = mapper(row)
        if doc is None:
            skipped += 1
            continue

        doc['_sync'] = {'run_id': run_id, 'at': stamp}
        doc['is_current'] = True

        ops.append(UpdateOne(
            {'_id': doc['_id']},
            {'$set': doc, '$setOnInsert': {'first_seen_at': stamp}},
            upsert=True,
        ))

        if len(ops) >= BULK_SIZE:
            written += _flush(collection_name, ops)
            ops = []

    written += _flush(collection_name, ops)

    before_current = db[collection_name].count_documents({'is_current': {'$ne': False}})
    _guard_count(f'scunpacked:{resource}', seen, before_current, action='跳過下架步驟以免清空主檔')
    watch.finish(stamp)

    retired = _retire_missing(db[collection_name], run_id, stamp)

    logger.info('scdata_sync: scunpacked %s 完成 讀取=%d 寫入=%d 跳過=%d 下架=%d',
                resource, seen, written, skipped, retired)
    return {'resource': f'scunpacked:{resource}', 'collection': collection_name, 'seen': seen,
            'written': written, 'skipped': skipped, 'retired': retired}


def _sync_cargo_grids(client, run_id: str, stamp: datetime) -> dict:
    """「貨物網格」：sc-cargo.space 的飛船貨物網格（一艘船一個 JSON）→ cargo_grid_master。

    檔案清單用 GitHub API 抓一次，每個檔案走 raw；下架與 80% 門檻跟 scunpacked 一樣。
    寫完對到載具主檔（src/models/cargo_grid.py 的 link_vehicles）。
    """
    from src.models import cargo_grid
    collection_name = cargo_grid.COLLECTION
    db = get_db()
    _report(force=True, phase='讀取貨物網格檔案清單')
    listing = fetch_json_url(client, CARGO_GRID_LIST_URL, list, label='sc-cargo.space 檔案清單')
    names = sorted(e['name'] for e in listing
                   if isinstance(e, dict) and e.get('type') == 'file' and str(e.get('name', '')).endswith('.json'))
    ops, seen, written, skipped = [], 0, 0, 0
    for name in names:
        seen += 1
        _report(phase='下載貨物網格', seen=seen, total=len(names))
        slug = name[:-len('.json')]
        doc = map_cargo_grid(slug, fetch_json_url(client, f'{CARGO_GRID_RAW_BASE}/{name}', dict,
                                                  label=f'sc-cargo.space {name}'))
        if doc is None:
            skipped += 1
            continue
        doc['_sync'] = {'run_id': run_id, 'at': stamp}
        doc['is_current'] = True
        ops.append(UpdateOne({'_id': doc['_id']}, {'$set': doc, '$setOnInsert': {'first_seen_at': stamp}},
                             upsert=True))
    written += _flush(collection_name, ops)
    good = seen - skipped
    before_current = db[collection_name].count_documents({'is_current': {'$ne': False}})
    _guard_count('cargo_grids', good, before_current, unit='艘', action='跳過下架步驟')
    retired = _retire_missing(db[collection_name], run_id, stamp)
    linked = cargo_grid.link_vehicles()
    logger.info('scdata_sync: 貨物網格完成 讀取=%d 寫入=%d 跳過=%d 下架=%d 對應載具更新=%d',
                seen, written, skipped, retired, linked)
    return {'resource': 'cargo_grids', 'collection': collection_name, 'seen': seen,
            'written': written, 'skipped': skipped, 'retired': retired}


def _sync_ccu(client, run_id: str, stamp: datetime) -> dict:
    """「CCU」：RSI 官方商店的船價、單買 SKU 與升級 SKU 快照 → rsi_ships、ccu_offers（見 src/models/ccu.py）。

    ⚠️ 用的是官網升級工具背後的非公開端點（src/rsi_store.py）。抓到的船數低於原有的 80%、
    或原本有升級 SKU 這次卻一個都沒有，判定抓取不完整，整輪失敗、不下架任何資料。
    """
    from src import rsi_store
    from src.models import ccu
    db = get_db()
    _report(force=True, phase='讀取 RSI 商店')
    try:
        raw = rsi_store.fetch_store(client)
    except rsi_store.RsiStoreError as err:
        raise ScDataError(f'ccu: {err}') from err
    exponent = raw.get('exponent', 2)
    ships = rsi_store.map_ships(raw['ships'], exponent)
    ship_index = {s['rsi_id']: s for s in ships}
    ship_offers = rsi_store.map_ship_offers(raw['ships'], exponent)
    # 單買船：升級工具列的 SKU 不等於商店有在賣，要到商店清單確認（見 src/rsi_store.py 的 confirm_ship_offers）
    listing = rsi_store.map_store_listing(raw.get('listing') or [], exponent)
    confirmed, cstats = rsi_store.confirm_ship_offers(ship_offers, ships, listing)
    if ship_offers and not cstats['confirmed']:
        raise ScDataError(f'ccu: 商店清單 {len(listing)} 筆，一個單買 SKU 都對不上，可能商店格式改了，不更新')
    logger.info('scdata_sync: CCU 商店確認 單買 %d 筆（確認 %d、商店沒賣 %d、商店另有 %d）',
                len(ship_offers), cstats['confirmed'], cstats['dropped'], cstats['store_only'])
    offers = confirmed + \
        rsi_store.map_upgrade_offers(raw['upgrades'], ship_index, raw.get('from_id'), exponent)

    _guard_count('ccu', len(ships), db[ccu.SHIPS].count_documents({'is_current': True}), unit='艘船')
    # 商店確認過的單買數比上一輪少很多（商店改分類、只抓到一半）：照 3-1 的 80% 門檻擋下，免得一次下架一大批（I2）
    before_confirmed = db[ccu.OFFERS].count_documents({'is_current': True, 'kind': 'ship', 'store_confirmed': True})
    if before_confirmed:
        _guard_count('ccu 商店確認的單買', len(confirmed), before_confirmed, action='判定商店清單不完整，不更新')
    before_ccu = db[ccu.OFFERS].count_documents({'is_current': True, 'kind': 'ccu'})
    if before_ccu >= 20 and not any(o['kind'] == 'ccu' for o in offers):
        raise ScDataError(f'ccu: 原本有 {before_ccu} 個升級 SKU，這次一個都沒抓到，判定抓取不完整，不更新')

    source_watch.record('rsi:ships', raw['ships'], stamp=stamp)
    source_watch.record('rsi:listing', raw.get('listing'), stamp=stamp)
    _report(force=True, phase='寫入船價與 CCU')
    ship_stats = ccu.save_ships(ships, run_id, stamp)
    offer_stats = ccu.save_offers(offers, ships, run_id, stamp)
    logger.info('scdata_sync: CCU 完成 船=%d（對到載具 %d、下架 %d） SKU=%d（新上架 %d、下架 %d）',
                ship_stats['seen'], ship_stats['linked'], ship_stats['retired'],
                offer_stats['seen'], offer_stats['opened'], offer_stats['ended'])
    return {'resource': 'ccu', 'collection': ccu.OFFERS, 'seen': ship_stats['seen'] + offer_stats['seen'],
            'written': ship_stats['written'] + offer_stats['written'], 'retired': ship_stats['retired'] + offer_stats['ended'],
            'ships': ship_stats['seen'], 'offers': offer_stats['seen'], 'opened': offer_stats['opened'],
            'ended': offer_stats['ended'], 'linked': ship_stats['linked']}


def _sync_loaners(client, run_id: str, stamp: datetime) -> dict:
    """「借用船」：RSI 官方 Loaner Ship Matrix（客服知識庫文章）→ ship_loaners（見 src/models/ship_loaner.py）。

    解析出的列數少於 MIN_ROWS、或低於原有的 80%，判定格式變了或抓取不完整，整輪失敗、不下架任何資料。
    """
    from src import rsi_loaners
    from src.models import ship_loaner
    _report(force=True, phase='讀取借用船清單')
    try:
        data = rsi_loaners.fetch_matrix(client)
    except rsi_loaners.LoanerError as err:
        raise ScDataError(f'loaners: {err}') from err
    _guard_count('loaners', len(data['rows']), get_db()[ship_loaner.COLLECTION].count_documents({'is_current': True}),
                 unit='列')
    source_watch.record('loaners:matrix', data['rows'], stamp=stamp)
    _report(force=True, phase='寫入借用船清單')
    stats = ship_loaner.save(data['rows'], run_id, stamp, data.get('updated_at'), data.get('url'))
    logger.info('scdata_sync: 借用船 完成 %d 列（下架 %d）', stats['seen'], stats['retired'])
    return {'resource': 'loaners', 'collection': ship_loaner.COLLECTION, **stats}


def _sync_game_version(client, stamp: datetime) -> dict:
    """「遊戲版本」：SC CargoDeck 官方 MCP Server 的 get_cargodeck_status → 目前 LIVE／PTU 版本號
    （game_version_status，只留最新一筆，見 src/game_version.py）。抓不到整輪失敗、保留上一次的結果。"""
    from src import game_version
    _report(force=True, phase='讀取 LIVE／PTU 版本')
    try:
        info = game_version.fetch(client)
    except game_version.GameVersionError as err:
        raise ScDataError(f'game_version: {err}') from err
    result = game_version.save(info, stamp)
    logger.info('scdata_sync: 遊戲版本 LIVE %s、PTU %s（變動：%s）', result['live'], result['ptu'] or '—',
                '、'.join(result['changed']) or '無')
    return {'resource': 'game_version', 'collection': game_version.COLLECTION,
            'seen': 1, 'written': len(result['changed']), 'retired': 0}


def _sync_wikelo(client, run_id: str, stamp: datetime) -> dict:
    """「維克洛」：Wiki API 的維克洛任務（filter[mission_giver]=Wikelo）逐筆抓明細 → wikelo_trades
    （需求物品與數量、獎勵、前置任務；見 src/models/wikelo.py）。

    列表只有名稱，需求（hauling_orders）和獎勵（reward_items）只在明細裡。某筆明細抓不到就整輪失敗
    （不然那筆會變成沒有需求），筆數低於原有的 80% 也當成抓取不完整，都不下架任何資料。
    """
    from src.models import wikelo
    from src.scdata import WIKELO_GIVER, is_wikelo_mission, map_wikelo_trade
    _report(force=True, phase='讀取維克洛任務清單')
    rows = [r for r in wiki_rows(client, 'missions', {'filter[mission_giver]': WIKELO_GIVER})
            if r.get('uuid') and is_wikelo_mission(r)]
    _guard_count('wikelo', len(rows), wikelo.count_current())
    docs = []
    for i, row in enumerate(rows, 1):
        _report(phase='讀取每筆交易的需求與獎勵', seen=i, total=len(rows))
        detail = wiki_detail(client, 'missions', row['uuid'])
        if not detail:
            raise ScDataError(f'wikelo: {row.get("title") or row["uuid"]} 明細抓不到，這輪不更新')
        doc = map_wikelo_trade({**row, **detail})
        if doc:
            docs.append(doc)
        time.sleep(SCDATA_REQUEST_DELAY)
    _report(force=True, phase='寫入維克洛交易')
    stats = wikelo.save(docs, run_id, stamp)
    logger.info('scdata_sync: 維克洛 完成 %d 筆（寫入 %d、下架 %d）', stats['seen'], stats['written'], stats['retired'])
    return {'resource': 'wikelo', 'collection': wikelo.COLLECTION, **stats}


def _sync_ai_models() -> dict:
    """「AI 模型清單」：各 AI 供應商（有設 API key 的）的 /models → ai_models（新增日期、停用日期、最後編輯日期），
    見 src/ai/models.py。某家抓失敗只記錯誤、不停用那家的模型；一家都沒成功（或都沒設 key）才算失敗。
    """
    from src.ai import models as ai_models
    _report(force=True, phase='讀取 AI 模型清單')
    result = ai_models.sync()
    logger.info('scdata_sync: AI 模型清單 完成 %d 個（新增／恢復 %d、停用 %d）',
                result['seen'], result['written'], result['retired'])
    if result['errors']:
        logger.warning('scdata_sync: AI 模型清單部分失敗：%s', '；'.join(result['errors']))
    return {'resource': 'ai_models', 'collection': ai_models.COLLECTION,
            **{k: result[k] for k in ('seen', 'written', 'retired')}}


def _sync_ship_images(client, stamp: datetime) -> dict:
    """「艦船圖片」：RSI Ship Matrix → 對到載具 → 只下載需要的（新船、網址變了、檔案不見或壞掉），見 src/ship_images.py。
    Ship Matrix 抓不到或格式不對整輪失敗；個別圖下載失敗只記錯誤、不刪舊圖。"""
    from src import ship_images
    _report(force=True, phase='讀取 RSI Ship Matrix')
    try:
        stats = ship_images.sync(client, stamp, progress=lambda done, total: _report(
            phase='檢查／下載艦船圖片', seen=done, total=total))
    except ship_images.ShipImageError as err:
        raise ScDataError(f'ship_images: {err}') from err
    logger.info('scdata_sync: 艦船圖片 Matrix %d 艘、載具 %d 筆（對到 %d、其中沿用原型船 %d、對不到 %d）；'
                '圖檔下載 %d、略過 %d、失敗 %d',
                stats['seen'], stats['vehicles'], stats['matched'], stats['inherited'], stats['unmatched'],
                stats['downloaded'], stats['skipped'], stats['failed'])
    if stats['unmatched_names']:
        logger.info('scdata_sync: 艦船圖片對不到載具：%s', '、'.join(stats['unmatched_names']))
    return {'resource': 'ship_images', 'collection': ship_images.COLLECTION,
            'seen': stats['seen'], 'written': stats['downloaded'], 'retired': stats['retired'],
            'matched': stats['matched'], 'inherited': stats['inherited'], 'skipped': stats['skipped'],
            'failed': stats['failed'], 'unmatched': stats['unmatched']}


def _sync_openhangar(client, run_id: str, stamp: datetime) -> dict:
    """「Open Hangar 歷史」：openhangar.space 整理的 RSI 商店上架歷史（2021-11 起）→ ship_sale_history。

    每次都是整份歷史，直接覆寫。抓到的船數低於原有的 80%，判定抓取不完整、整輪失敗不寫入。
    """
    from src import openhangar
    from src.models import ccu
    _report(force=True, phase='讀取 Open Hangar')
    try:
        data = openhangar.fetch_catalog(client)
    except openhangar.OpenHangarError as err:
        raise ScDataError(f'openhangar: {err}') from err
    ships = openhangar.map_history(data)
    _guard_count('openhangar', len(ships), get_db()[ccu.SALE_HISTORY].count_documents({}), unit='艘船的歷史')
    source_watch.record('openhangar:history', ships, stamp=stamp)
    _report(force=True, phase='寫入上架歷史')
    stats = ccu.save_sale_history(ships, run_id, stamp)
    logger.info('scdata_sync: Open Hangar 完成 船=%d（對到 RSI %d、對到載具 %d）',
                stats['seen'], stats['linked_rsi'], stats['linked_vehicle'])
    return {'resource': 'openhangar', 'collection': ccu.SALE_HISTORY, 'seen': stats['seen'],
            'written': stats['written'], 'linked': stats['linked_vehicle'], 'linked_rsi': stats['linked_rsi']}


TRANSLATION_LANG = 'zh-TW'


def _sync_translations(client, run_id: str, stamp: datetime) -> dict:
    """同步遊戲文字翻譯到 sc_translations（全站中文化的唯一來源）。

    英文（主語言）來自 scunpacked-data 的 labels.json，繁中來自社群翻譯包的
    global.ini，兩邊 key 一樣，一個 key 一筆；翻譯包沒有的人工條目
    （src/data/sc_translation_manual.json）一併寫入。見 src/models/translation.py。

    跑在其他資源之前：物品／礦物的 name_zh 是同步當下查表寫進主檔的，
    同一輪同步就要用到這次更新的翻譯。

    保護：翻譯包或英文表任何一份下載異常變短（< 原有筆數 80%）就整個跳過，
    不要讓「下載到半份檔案」把九成翻譯刪掉。
    """
    logger.info('scdata_sync: 同步翻譯（英文表 + %s）', TRANSLATION_LANG)
    manual = translation_model.sync_manual(stamp)

    before = translation_model.count(translation_model.SOURCE_GAME)
    floor = int(before * 0.8)

    # 英文表先轉成精簡的 {key: 英文} 就丟掉原始 dict，再下載翻譯包（記憶體考量，
    # 見 normalize_labels）
    _report(force=True, phase='下載英文表（labels.json）')
    english = normalize_labels(fetch_scunpacked_rows(client, SCUNPACKED_LABELS_PATH, expect=dict))
    if len(english) < max(1000, floor):
        raise ScDataError(f'translations: 英文表只有 {len(english)} 筆，低於原有 {before} 筆的 80%，跳過')
    _report(force=True, phase='下載社群翻譯包（global.ini）')
    ini_text = fetch_translation_ini(client)
    ini_lines = ini_text.count('\n')
    if ini_lines < max(1000, floor):
        raise ScDataError(f'translations: 翻譯包只有 {ini_lines} 行，低於原有 {before} 筆的 80%，跳過')

    _report(force=True, phase='寫入翻譯資料庫')
    stats = translation_model.replace_source(
        iter_translation_entries(english, ini_text, TRANSLATION_LANG),
        translation_model.SOURCE_GAME, stamp)
    del english, ini_text
    # 舊條目沒有 en_norm（寬鬆比對用），內容沒變的同步時不會重寫，這裡補上
    translation_model.backfill_en_norm()

    translation_model.mark_synced(
        run_id, stamp,
        langs=[translation_model.LANG_EN, TRANSLATION_LANG],
        sources={translation_model.LANG_EN: f'scunpacked-data/{SCUNPACKED_LABELS_PATH}',
                 TRANSLATION_LANG: SCDATA_TRANSLATION_INI_URL},
        counts={'game': stats['seen'], 'manual': manual['seen']})

    logger.info('scdata_sync: 翻譯完成 條目=%d 寫入=%d 移除=%d 人工=%d',
                stats['seen'], stats['written'], stats['retired'], manual['seen'])
    return {'resource': 'translations', 'collection': translation_model.COLLECTION,
            'seen': stats['seen'], 'written': stats['written'],
            'retired': stats['retired'], 'manual': manual['seen']}


def _run_job(key: str, run_id: str, stamp: datetime, clients: dict) -> tuple:
    """跑單一同步項目，回傳 (stats 清單, 錯誤清單, ok)。ok=None 代表略過（不算失敗）。

    clients 是這一輪共用的 httpx client（同一種來源只建一次），呼叫端負責關閉。
    """
    def client(name, **kw):
        if name not in clients:
            clients[name] = build_client(**kw)
        return clients[name]

    stats, errors = [], []

    if key == 'translations':
        try:
            stats.append(_sync_translations(client('github'), run_id, stamp))
        except Exception as err:
            # 翻譯失敗不影響主檔同步——主檔照樣用資料庫裡上一版的翻譯
            logger.exception('scdata_sync: 翻譯同步失敗')
            errors.append(f'translations: {err}')
        if not errors:
            # 任務／勢力的中文是同步當下的快照；翻譯更新後重新比對一次，
            # 不用等任務、勢力下次同步（兩者也可能剛好同時在跑）
            try:
                _report(force=True, phase='重新比對任務、勢力、地點的中文')
                logger.info('scdata_sync: 任務中文更新 %d 筆、勢力 %d 筆、地點 %d 筆',
                            Mission.refresh_translations(), Faction.refresh_translations(),
                            Starmap.refresh_translations())
            except Exception:
                logger.exception('scdata_sync: 重新比對任務、勢力中文失敗')

    elif key in WIKI_RESOURCES:
        try:
            stats.append(_sync_wiki_resource(client('wiki'), key, run_id, stamp))
        except Exception as err:
            logger.exception('scdata_sync: %s 失敗', key)
            errors.append(f'{key}: {err}')
        # 例如「物品」一起同步飛船組件（/vehicle-items）
        for extra in WIKI_EXTRA.get(key, []):
            try:
                stats.append(_sync_wiki_resource(client('wiki'), extra, run_id, stamp))
            except Exception as err:
                logger.exception('scdata_sync: %s 失敗', extra)
                errors.append(f'{extra}: {err}')
        # 例如藍圖的品質試算資料（部位、品質加成）只有 scunpacked 有，另外抓一份（見 map_blueprint_quality）
        for extra in SCUNPACKED_EXTRA.get(key, []):
            try:
                stats.append(_sync_scunpacked_resource(client('github'), extra, run_id, stamp))
            except Exception as err:
                logger.exception('scdata_sync: scunpacked %s 失敗', extra)
                errors.append(f'scunpacked:{extra}: {err}')
        if key in ('missions', 'factions') and not errors:
            # 上游缺勢力／聲望門檻的任務自己補（只給一個勢力聲望 → 那個勢力；標題「<階級> Rank」→ 那一階），
            # 見 Mission.infer_missing；任務、勢力誰先同步都沒關係
            try:
                _report(force=True, phase='補任務缺的勢力與聲望門檻')
                logger.info('scdata_sync: 任務補勢力／門檻 %s', Mission.infer_missing())
            except Exception:
                logger.exception('scdata_sync: 補任務勢力／門檻失敗')
        if key == 'blueprints' and not errors:
            # 任務的獎勵藍圖有些要靠藍圖主檔反查（見 src/scdata.py 的 parse_blueprint_pools），
            # 藍圖更新後重新對一次，任務跟藍圖誰先同步都沒關係
            try:
                _report(force=True, phase='重新對應任務的獎勵藍圖')
                relinked = Mission.relink_blueprints()
                logger.info('scdata_sync: 重新對應任務獎勵藍圖 %d 筆', relinked)
            except Exception:
                logger.exception('scdata_sync: 重新對應任務獎勵藍圖失敗')
        if key == 'vehicles' and not errors:
            # 同名變體的系統說明（見 src/models/item.py 的 VehicleMaster.apply_system_notes）
            try:
                logger.info('scdata_sync: 艦船系統說明更新 %d 筆', VehicleMaster.apply_system_notes())
            except Exception:
                logger.exception('scdata_sync: 艦船系統說明更新失敗')

    elif key in SCUNPACKED_JOBS:
        # scunpacked-data 是公開靜態檔案，不用 token、沒有速率限制
        for resource in SCUNPACKED_JOBS[key]:
            try:
                stats.append(_sync_scunpacked_resource(client('github'), resource, run_id, stamp))
            except Exception as err:
                logger.exception('scdata_sync: scunpacked %s 失敗', resource)
                errors.append(f'scunpacked:{resource}: {err}')
        if key == 'locations' and not errors:
            # 上層、所屬星系要整份寫完才算得出來（見 src/models/starmap.py）
            _report(force=True, phase='整理上下層與所屬星系')
            logger.info('scdata_sync: 地點上下層更新 %d 筆', Starmap.rebuild_hierarchy())
            logger.info('scdata_sync: 地點設施人工修正 %d 筆', Starmap.apply_amenities())
            logger.info('scdata_sync: 地點「可存放」更新 %d 筆', Starmap.apply_storage())
            logger.info('scdata_sync: 地點「可選居住地」更新 %d 筆', Starmap.apply_home())
            logger.info('scdata_sync: 地點 UEX 終端屬性更新 %d 筆', Starmap.apply_uex_terminals())
            try:
                _report(force=True, phase=f'下載 {SCUNPACKED_POSITIONS_PATH}')
                payload = fetch_scunpacked_rows(client('github'), SCUNPACKED_POSITIONS_PATH, expect=dict)
                logger.info('scdata_sync: 地點座標更新 %d 筆', Starmap.apply_positions(payload))
            except Exception as err:
                logger.exception('scdata_sync: 地點座標更新失敗')
                errors.append(f'scunpacked:positions: {err}')

    elif key == 'cargo_grids':
        try:
            stats.append(_sync_cargo_grids(client('github'), run_id, stamp))
        except Exception as err:
            logger.exception('scdata_sync: 貨物網格失敗')
            errors.append(f'cargo_grids: {err}')

    elif key == 'ccu':
        try:
            stats.append(_sync_ccu(client('rsi'), run_id, stamp))
        except Exception as err:
            logger.exception('scdata_sync: CCU 失敗')
            errors.append(f'ccu: {err}')

    elif key == 'openhangar':
        try:
            stats.append(_sync_openhangar(client('openhangar'), run_id, stamp))
        except Exception as err:
            logger.exception('scdata_sync: Open Hangar 失敗')
            errors.append(f'openhangar: {err}')

    elif key == 'wikelo':
        try:
            stats.append(_sync_wikelo(client('wiki'), run_id, stamp))
        except Exception as err:
            logger.exception('scdata_sync: 維克洛失敗')
            errors.append(f'wikelo: {err}')

    elif key == 'ai_models':
        try:
            stats.append(_sync_ai_models())
        except Exception as err:
            logger.exception('scdata_sync: AI 模型清單失敗')
            errors.append(f'ai_models: {err}')

    elif key == 'ship_images':
        try:
            stats.append(_sync_ship_images(client('rsi'), stamp))
        except Exception as err:
            logger.exception('scdata_sync: 艦船圖片失敗')
            errors.append(f'ship_images: {err}')

    elif key == 'game_version':
        try:
            stats.append(_sync_game_version(client('cargodeck'), stamp))
        except Exception as err:
            logger.exception('scdata_sync: 遊戲版本失敗')
            errors.append(f'game_version: {err}')

    elif key == 'cloud_backup':
        from src import cloud_backup
        if not cloud_backup.configured():
            cloud_backup.check_alert()   # 一直沒連結也算「太久沒備份」，有設 Webhook 就通知
            return stats, [f'{key}: 未連結雲端帳號，略過'], None
        try:
            res = cloud_backup.run()
            stats.append({'resource': 'cloud_backup', 'collection': 'players+player_data',
                          'seen': 1, 'written': 1, 'retired': res.get('removed', 0)})
        except Exception as err:
            logger.exception('scdata_sync: 雲端備份失敗')
            errors.append(f'cloud_backup: {err}')
        cloud_backup.check_alert()

    elif key == 'loaners':
        try:
            stats.append(_sync_loaners(client('rsi_support'), run_id, stamp))
        except Exception as err:
            logger.exception('scdata_sync: 借用船失敗')
            errors.append(f'loaners: {err}')

    elif key in UEX_JOB_RESOURCES:
        # 後台「資料同步排程」頁設定的 token 優先，沒有就用環境變數 UEX_API_TOKEN
        uex_token = UexToken.get()
        if not uex_token:
            logger.warning('scdata_sync: 沒有 UEX token，跳過 UEX 同步。'
                           '到 https://uexcorp.space/api/apps 建 app 取得免費 token')
            return stats, [f'{key}: 未設定 UEX token，略過'], None
        for resource in UEX_JOB_RESOURCES[key]:
            try:
                stats.append(_sync_uex_resource(client('uex', token=uex_token),
                                                resource, run_id, stamp))
            except Exception as err:
                logger.exception('scdata_sync: UEX %s 失敗', resource)
                errors.append(f'uex:{resource}: {err}')
        if 'terminals' in UEX_JOB_RESOURCES[key] and not any(e.startswith('uex:terminals') for e in errors):
            # 交易終端的停靠埠、裝卸碼頭、貨梯、自動裝貨、最大貨櫃寫進地點（見 Starmap.apply_uex_terminals）
            try:
                logger.info('scdata_sync: 地點 UEX 終端屬性更新 %d 筆', Starmap.apply_uex_terminals())
            except Exception:
                logger.exception('scdata_sync: 地點 UEX 終端屬性更新失敗')

    if key == 'commodities' and not errors:
        # 需特殊取得的礦物：抓 Wiki 網站頁面上手寫的說明與產地表（src/mineral_wiki.py；失敗不影響同步結果）
        try:
            _report(force=True, phase='讀取特殊礦物的 Wiki 說明')
            from src import mineral_wiki
            logger.info('scdata_sync: 特殊礦物 Wiki 說明 %s', mineral_wiki.refresh())
        except Exception:
            logger.exception('scdata_sync: 特殊礦物 Wiki 說明讀取失敗')

    if key == 'uex' and not errors:
        # 沒填 uuid 的物品用名稱補對應（要在多來源合併之前，src/uex_check.py）
        try:
            logger.info('scdata_sync: UEX 物品依名稱補對應 %d 筆', uex_check.fill_item_uuids())
        except Exception:
            logger.exception('scdata_sync: UEX 物品依名稱補對應失敗')

    if key in source_merge.MERGE_AFTER_JOBS:
        # 多來源合併（艦船美金價、基本數值、物品基本資料＋補上缺少的物品），依後台設定的來源優先順序（src/source_merge.py）
        try:
            _report(force=True, phase='依來源優先順序合併')
            merged = source_merge.run(source_merge.MERGE_AFTER_JOBS[key])   # 補上物品時會順便套「玩家可見」
            logger.info('scdata_sync: %s 多來源合併 %s', key, merged)
        except Exception:
            logger.exception('scdata_sync: %s 多來源合併失敗', key)

    if key in visibility.SYNC_JOB_DATASETS:
        # 「玩家頁面顯示」：依名稱自動判斷，再套上後台的手動設定（見 src/models/visibility.py）
        try:
            _report(force=True, phase='整理玩家頁面顯示')
            logger.info('scdata_sync: %s 玩家頁面顯示更新 %d 筆', key, visibility.apply_for_job(key))
        except Exception:
            logger.exception('scdata_sync: %s 整理玩家頁面顯示失敗', key)

    if key == 'uex' and not errors:
        try:
            _report(force=True, phase='檢查 UEX 對應')
            logger.info('scdata_sync: UEX 對應檢查 %s', uex_check.run())
        except Exception:
            logger.exception('scdata_sync: UEX 對應檢查失敗')

    return stats, errors, not errors


def _sum_stats(stats: list) -> dict:
    out = {}
    for s in stats:
        for k in ('seen', 'written', 'retired'):
            if isinstance(s.get(k), (int, float)):
                out[k] = out.get(k, 0) + s[k]
    return out


def _do_sync(jobs=None, translations_only: bool = False) -> dict:
    """同步的核心邏輯：依序跑指定的同步項目，寫入 sync_runs 與各項目的上次結果。

    每一項各自拿自己的鎖（job_lock_key），拿不到代表那一項已經有人在跑，略過它、
    其他項目照跑——所以不同的 Celery 任務可以同時同步不同的項目。

    刻意是純函式而不是 Celery task —— 這樣 `sync_scdata`（走 Celery 的
    retry 語意）與部署後的翻譯補跑可以共用同一份邏輯。

    jobs：同步項目 key 清單（見 src/models/sync_schedule.py 的 SYNC_JOBS），
    None = 全部；會照 SYNC_JOBS 的順序執行（翻譯最先）。
    translations_only：只同步翻譯（部署後資料庫還沒有翻譯時，心跳會自動跑一次）。
    """
    global _progress_job
    if translations_only:
        jobs = ['translations']
    requested = list(JOB_KEYS if jobs is None else jobs)
    unknown = [k for k in requested if k not in JOB_KEYS]
    if unknown:
        raise ValueError(f'未知的同步項目: {", ".join(map(str, unknown))}')
    jobs = order_jobs(requested)

    run_id = str(uuidlib.uuid4())
    started = datetime.utcnow()
    stats: list = []
    errors: list = []
    skipped: list = []
    busy: list = []
    ran: list = []

    logger.info('scdata_sync: 開始 run_id=%s jobs=%s', run_id, jobs)

    clients: dict = {}
    try:
        for key in jobs:
            with sync_lock(run_id, job_lock_key(key)) as acquired:
                if not acquired:
                    # 這一項已經有另一個任務在跑（例如排程跟手動同步撞在一起）
                    logger.info('scdata_sync: %s 已在同步中，略過', key)
                    busy.append(key)
                    continue
                ran.append(key)
                job_started = datetime.utcnow()
                SyncJobs.mark_started(key, run_id, job_started)
                _progress_job = key
                before = request_counts(clients)
                cancelled = False
                try:
                    job_stats, job_errors, ok = _run_job(key, run_id, job_started, clients)
                except SyncCancelled:
                    # 後台按「終止」：已寫入的不回滾（都是 upsert），只是這輪不做下架等收尾
                    logger.info('scdata_sync: %s 已手動終止', key)
                    cancelled = True
                    job_stats, job_errors, ok = [], ['已手動終止'], None
                finally:
                    _progress_job = None
                stats += job_stats
                if ok is None:
                    skipped.append(key)
                else:
                    errors += job_errors
                SyncJobs.record_result(key, run_id, job_started, datetime.utcnow(), ok,
                                       error='；'.join(job_errors), stats=_sum_stats(job_stats),
                                       requests=requests_used(before, request_counts(clients)),
                                       cancelled=cancelled)
        # 整輪打了各上游幾次（clients 在 finally 裡關掉，先取快照）
        upstream_requests = requests_used({}, request_counts(clients))
    finally:
        for c in clients.values():
            try:
                c.close()
            except Exception:
                pass

    if not ran:
        return {'skipped': True, 'reason': 'already_running', 'jobs': jobs, 'busy': busy}

    finished = datetime.utcnow()
    summary = {
        '_id': run_id,
        'started_at': started,
        'finished_at': finished,
        'duration_s': round((finished - started).total_seconds(), 1),
        'jobs': ran,
        'skipped_jobs': skipped,
        'busy_jobs': busy,
        # 舊欄位（歷史紀錄頁、既有查詢用）
        'resources': [k for k in ran if k in WIKI_RESOURCES],
        'with_uex': 'uex' in ran and 'uex' not in skipped,
        'with_scunpacked': 'mining' in ran,
        'with_translations': 'translations' in ran,
        'translations_only': translations_only,
        'stats': stats,
        'requests': upstream_requests,
        'errors': errors,
        'ok': not errors,
    }
    get_db()['sync_runs'].insert_one(summary)

    logger.info('scdata_sync: 結束 %.1fs errors=%d', summary['duration_s'], len(errors))
    return {'run_id': run_id, 'duration_s': summary['duration_s'],
            'ok': summary['ok'], 'errors': errors, 'jobs': ran, 'busy': busy,
            'stats': [{k: s[k] for k in ('resource', 'seen', 'written', 'retired')
                       if k in s} for s in stats]}


@celery_app.task(name='tasks.scdata_sync.sync_scdata', bind=True, max_retries=2)
def sync_scdata(self, jobs=None):
    """同步指定的項目（手動「立即同步」與排程到期都派送這支，一般一次一項）。

    :param jobs: 同步項目 key 清單，預設全部（見 src/models/sync_schedule.py 的 SYNC_JOBS）
    """
    task_id = getattr(self.request, 'id', None)
    # 去重但不過濾：不能經過 order_jobs，它會丟掉這個 worker 不認得的 key（見 finally）
    requested = list(dict.fromkeys(JOB_KEYS if jobs is None else jobs))
    # 排隊時就在後台按了「終止」的項目不跑（worker 沒收到 revoke 的情況，例如當時 worker 沒開）
    cancelled = [k for k in requested if SyncJobs.take_cancelled_task(k, task_id)]
    if cancelled:
        logger.info('scdata_sync: %s 排隊時已終止，略過', cancelled)
        jobs = [k for k in requested if k not in cancelled]
        if not jobs:
            return {'skipped': True, 'reason': 'cancelled', 'jobs': cancelled}
    try:
        return _do_sync(jobs=jobs)
    except ScDataError as exc:
        # 上游整體不可用 → 退避重試，不要寫一筆假的成功紀錄。
        # 注意：這條路徑只在透過 .delay() 派送時有效
        #（Task.retry 在 called_directly 時會直接重拋原例外）。
        logger.error('scdata_sync: 上游 API 不可用: %s', exc)
        raise self.retry(exc=exc, countdown=600)
    finally:
        # 沒拿到鎖而略過的項目也要把「排隊中」標記清掉。
        # 不能經過 order_jobs：它會丟掉這個 worker 不認得的 key（api 比 worker 新、
        # 派了新項目時），那筆就會一直卡在「排隊中」直到 QUEUE_STALE_MIN 過期（6a31583）。
        for key in requested:
            SyncJobs.clear_queued(key, task_id)


def cancel_job(key: str, by: str = None) -> str:
    """後台「終止」：正在跑的請它停下（下次回報進度時中止）→ 'running'；排隊中的直接取消並 revoke → 'queued'；
    都不是 → ''。"""
    if key in set(running_jobs()):
        SyncJobs.request_cancel(key, by)
        return 'running'
    job = next((j for j in SyncJobs.all() if j['key'] == key), None) or {}
    if job.get('queued'):
        task_id = SyncJobs.cancel_queued(key, by)
        if task_id:
            try:
                celery_app.control.revoke(task_id)
            except Exception:
                # broker 連不上也沒關係：worker 之後接到時看 cancel_task_id 會略過
                logger.warning('cancel_job: revoke %s 失敗', task_id, exc_info=True)
        return 'queued'
    return ''


def dispatch_jobs(keys, by: str = None) -> tuple:
    """把同步項目各自派成一個 Celery 任務（可以同時跑），回傳 (已派送, 略過)。

    正在跑的、或已經排隊等 worker 的項目不重複派送。
    """
    keys = order_jobs(keys)
    running = set(running_jobs())
    now = datetime.utcnow()
    jobs = {j['key']: j for j in SyncJobs.all()}
    sent, skipped = [], []
    for key in keys:
        if key in running or SyncJobs.is_queued(jobs.get(key) or {}, now):
            skipped.append(key)
            continue
        result = sync_scdata.apply_async(kwargs={'jobs': [key]})
        SyncJobs.mark_queued(key, getattr(result, 'id', None), now, by)
        sent.append(key)
    return sent, skipped


TRANSLATION_BOOTSTRAP_RETRY = timedelta(minutes=30)


def _translations_bootstrap():
    """資料庫沒有翻譯時先只同步翻譯；有翻譯（或 30 分鐘內剛試過）回 None。"""
    status = translation_model.status()
    if status.get('version'):
        return None
    last = status.get('bootstrap_attempt_at')
    now = datetime.utcnow()
    if last and now - last < TRANSLATION_BOOTSTRAP_RETRY:
        return None
    if 'translations' in running_jobs():
        return None

    get_db()[translation_model.META_COLLECTION].update_one(
        {'_id': 'status'}, {'$set': {'bootstrap_attempt_at': now}}, upsert=True)
    logger.info('check_and_run_scheduled_sync: 資料庫沒有翻譯，先同步翻譯')
    try:
        return _do_sync(translations_only=True)
    except ScDataError as exc:
        logger.error('check_and_run_scheduled_sync: 翻譯同步失敗: %s', exc)
        return {'ok': False, 'errors': [str(exc)]}


@celery_app.task(name='tasks.scdata_sync.check_and_run_scheduled_sync')
def check_and_run_scheduled_sync():
    """每 5 分鐘的心跳（見 tasks/celeryconfig.py 的 check-sync-schedule）。

    排程存在 DB（src/models/sync_schedule.py 的 SyncJobs，每個資料庫一筆），可在
    後台「資料同步排程」頁個別編輯，不用改 celeryconfig.py、也不用重啟 worker/beat。
    這支只負責挑出到期的項目、各自派成一個 sync_scdata 任務（不同項目同時跑，
    同時跑幾個看 worker 的 concurrency），本身不做同步、很快就結束。

    到期判斷各自依「最後一次嘗試」（失敗走較短的 backoff）；正在跑或已經在排隊
    的項目不重複派送。
    """
    # 資料庫還沒有任何翻譯（剛部署、或 sc_translations 被清掉）時，不等排程到期，
    # 先只同步翻譯——否則全站中文化要等下一次排程（預設一週）才會出現。
    # 失敗的話 30 分鐘後才再試，不要每 5 分鐘打一次 GitHub。
    bootstrap = _translations_bootstrap()
    if bootstrap is not None:
        return bootstrap

    due = SyncJobs.due_jobs()
    if not due:
        logger.debug('check_and_run_scheduled_sync: 沒有到期的同步項目')
        return {'skipped': True, 'reason': 'not_due'}

    sent, skipped = dispatch_jobs([k for k, _ in due], by='schedule')
    logger.info('check_and_run_scheduled_sync: 派送 %s（略過進行中／排隊中的 %s）',
                '、'.join(f'{k}（{reason}）' for k, reason in due if k in sent) or '—',
                '、'.join(skipped) or '—')
    return {'skipped': not sent, 'dispatched': sent, 'busy': skipped}
