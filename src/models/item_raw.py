"""物品主檔的上游原始資料（Wiki API 整筆）另外放：item_master_raw（_id＝item_master._id，只有 raw）。

為什麼拆：item_master 每筆約 7.8 KB，raw 佔 6.3 KB（80%）。主檔的列表、篩選、彙整（facets、名稱搜尋、
game_versions…）每次都要把 raw 一起從磁碟讀進來，只為了少數幾個要看原始資料的地方
（物品數值、說明、內嵌 UEX 價格、來源合併、報表）。

- 同步（tasks/scdata_sync.py _sync_wiki_resource）：item_master 那筆不再存 raw（$unset），raw 寫到這裡。
- 讀：一律走這裡的 get()／many()／iter_docs()。舊資料（部署後還沒重新同步、或已下架沒再同步到的）
  raw 還在 item_master 裡，這裡會退回去讀，所以搬移前後都能用。
- 搬移：migrate()（`python -m src.models.item_raw`）把還留在主檔的 raw 搬過來再 $unset；
  同步也會順便搬，跑過一次物品同步後只剩下架的舊物品要靠 migrate()。
"""
from pymongo import UpdateOne

from src.mongo import get_db

COLLECTION = 'item_master_raw'
MASTER = 'item_master'
BATCH = 500


def _col():
    return get_db()[COLLECTION]


def _proj(fields) -> dict:
    """fields＝raw 底下要的欄位（例如 ['uex_prices', 'description_data']）；None＝整筆 raw。"""
    return {f'raw.{f}': 1 for f in fields} if fields else {'raw': 1}


def get(item_id, fields=None) -> dict:
    """一筆物品的 raw（找不到回 {}）。"""
    item_id = str(item_id or '')
    doc = _col().find_one({'_id': item_id}, _proj(fields))
    if doc is None:
        doc = get_db()[MASTER].find_one({'_id': item_id, 'raw': {'$exists': True}}, _proj(fields))
    raw = (doc or {}).get('raw')
    return raw if isinstance(raw, dict) else {}


def many(ids, fields=None) -> dict:
    """{物品 id: raw}；沒有的不放。"""
    ids = list({str(i) for i in ids or [] if i})
    if not ids:
        return {}
    out = {d['_id']: d.get('raw') or {} for d in _col().find({'_id': {'$in': ids}}, _proj(fields))}
    missing = [i for i in ids if i not in out]
    if missing:
        for d in get_db()[MASTER].find({'_id': {'$in': missing}, 'raw': {'$exists': True}}, _proj(fields)):
            out[d['_id']] = d.get('raw') or {}
    return out


def iter_docs(filt: dict, projection: dict, fields=None, batch: int = BATCH):
    """item_master 的 find(filt, projection)，每筆補上 raw（fields 同 get()）。報表、來源合併這種整批讀的用；
    分批查 raw，不會一次把整份 raw 讀進記憶體。"""
    buf = []
    for doc in get_db()[MASTER].find(filt, {**projection, **_proj(fields)}):
        buf.append(doc)
        if len(buf) >= batch:
            yield from _fill(buf, fields)
            buf = []
    if buf:
        yield from _fill(buf, fields)


def _fill(docs: list, fields):
    need = [d['_id'] for d in docs if not d.get('raw')]
    raws = {r['_id']: r.get('raw') or {} for r in _col().find({'_id': {'$in': need}}, _proj(fields))} if need else {}
    for d in docs:
        if not d.get('raw') and d['_id'] in raws:
            d['raw'] = raws[d['_id']]
        yield d


def save_ops(doc_id: str, raw) -> UpdateOne:
    """同步寫 raw 用的 bulk 操作（tasks/scdata_sync.py）。"""
    return UpdateOne({'_id': doc_id}, {'$set': {'raw': raw}}, upsert=True)


def migrate(batch: int = BATCH) -> dict:
    """把還留在 item_master 的 raw 搬到這裡：先寫新集合、確認寫進去了，再從主檔 $unset。可以重複執行。"""
    master = get_db()[MASTER]
    moved = 0
    while True:
        docs = list(master.find({'raw': {'$exists': True}}, {'raw': 1}).limit(batch))
        if not docs:
            break
        _col().bulk_write([save_ops(d['_id'], d.get('raw') or {}) for d in docs], ordered=False)
        ids = [d['_id'] for d in docs]
        have = {d['_id'] for d in _col().find({'_id': {'$in': ids}}, {'_id': 1})}
        done = [i for i in ids if i in have]
        if not done:
            raise RuntimeError('item_master_raw 寫入後讀不到，停止搬移')
        master.update_many({'_id': {'$in': done}}, {'$unset': {'raw': ''}})
        moved += len(done)
    return {'moved': moved, 'raw_docs': _col().estimated_document_count(),
            'left_in_master': master.count_documents({'raw': {'$exists': True}})}


if __name__ == '__main__':   # pragma: no cover
    print(migrate())
