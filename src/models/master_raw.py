"""主檔的上游原始資料（Wiki API 整筆 raw）另外放一個集合：<主檔>_raw（_id 同主檔，只有 raw）。

為什麼拆：主檔每筆的 raw 常佔八成大小（物品約 7.8 KB 裡 6.3 KB），列表、篩選、彙整每次都要把 raw 一起從磁碟讀進來，
只為了少數幾個要看原始資料的地方。目前拆了 item_master（src/models/item_raw.py）、mission_master（src/models/mission.py）。

- 同步（tasks/scdata_sync.py _sync_wiki_resource，RAW_STORES）：主檔那筆不存 raw（$unset），raw 寫到 <主檔>_raw。
- 讀：get()／many()／iter_docs()。舊資料（部署後還沒重新同步、或已下架沒再同步到的）raw 還在主檔，這裡退回去讀。
- 搬移：migrate()，同步完會順便搬；也可以手動 `python -m src.models.master_raw`（全部）。
"""
from pymongo import UpdateOne

from src.mongo import get_db

BATCH = 500


class RawStore:
    def __init__(self, master: str):
        self.MASTER = master
        self.COLLECTION = f'{master}_raw'

    def _col(self):
        return get_db()[self.COLLECTION]

    @staticmethod
    def _proj(fields) -> dict:
        """fields＝raw 底下要的欄位（例如 ['uex_prices']）；None＝整筆 raw。"""
        return {f'raw.{f}': 1 for f in fields} if fields else {'raw': 1}

    def get(self, doc_id, fields=None) -> dict:
        """一筆的 raw（找不到回 {}）。"""
        doc_id = str(doc_id or '')
        doc = self._col().find_one({'_id': doc_id}, self._proj(fields))
        if doc is None:
            doc = get_db()[self.MASTER].find_one({'_id': doc_id, 'raw': {'$exists': True}}, self._proj(fields))
        raw = (doc or {}).get('raw')
        return raw if isinstance(raw, dict) else {}

    def many(self, ids, fields=None) -> dict:
        """{id: raw}；沒有的不放。"""
        ids = list({str(i) for i in ids or [] if i})
        if not ids:
            return {}
        out = {d['_id']: d.get('raw') or {} for d in self._col().find({'_id': {'$in': ids}}, self._proj(fields))}
        missing = [i for i in ids if i not in out]
        if missing:
            for d in get_db()[self.MASTER].find({'_id': {'$in': missing}, 'raw': {'$exists': True}}, self._proj(fields)):
                out[d['_id']] = d.get('raw') or {}
        return out

    def iter_docs(self, filt: dict, projection: dict, fields=None, batch: int = BATCH):
        """主檔的 find(filt, projection)，每筆補上 raw（fields 同 get()），分批查 raw。"""
        buf = []
        for doc in get_db()[self.MASTER].find(filt, {**projection, **self._proj(fields)}):
            buf.append(doc)
            if len(buf) >= batch:
                yield from self._fill(buf, fields)
                buf = []
        if buf:
            yield from self._fill(buf, fields)

    def _fill(self, docs: list, fields):
        need = [d['_id'] for d in docs if not d.get('raw')]
        raws = ({r['_id']: r.get('raw') or {} for r in self._col().find({'_id': {'$in': need}}, self._proj(fields))}
                if need else {})
        for d in docs:
            if not d.get('raw') and d['_id'] in raws:
                d['raw'] = raws[d['_id']]
            yield d

    def save_ops(self, doc_id: str, raw) -> UpdateOne:
        """同步寫 raw 用的 bulk 操作。"""
        return UpdateOne({'_id': doc_id}, {'$set': {'raw': raw}}, upsert=True)

    def migrate(self, batch: int = BATCH) -> dict:
        """把還留在主檔的 raw 搬過來：先寫新集合、確認寫進去了，再從主檔 $unset。可以重複執行。"""
        master = get_db()[self.MASTER]
        moved = 0
        while True:
            docs = list(master.find({'raw': {'$exists': True}}, {'raw': 1}).limit(batch))
            if not docs:
                break
            self._col().bulk_write([self.save_ops(d['_id'], d.get('raw') or {}) for d in docs], ordered=False)
            ids = [d['_id'] for d in docs]
            have = {d['_id'] for d in self._col().find({'_id': {'$in': ids}}, {'_id': 1})}
            done = [i for i in ids if i in have]
            if not done:
                raise RuntimeError(f'{self.COLLECTION} 寫入後讀不到，停止搬移')
            master.update_many({'_id': {'$in': done}}, {'$unset': {'raw': ''}})
            moved += len(done)
        return {'moved': moved, 'raw_docs': self._col().estimated_document_count(),
                'left_in_master': master.count_documents({'raw': {'$exists': True}})}


ITEMS = RawStore('item_master')
MISSIONS = RawStore('mission_master')
#: 主檔 collection → RawStore（同步時用）
STORES = {s.MASTER: s for s in (ITEMS, MISSIONS)}


if __name__ == '__main__':   # pragma: no cover
    for store in STORES.values():
        print(store.MASTER, store.migrate())
