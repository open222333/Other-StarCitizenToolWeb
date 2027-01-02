"""玩家自己存的清單（願望清單 wishlist.py、關注 follow.py）共用的部分：加入、移出、輕量鍵值。

一筆 = 一樣東西：_id, player_id（players._id）, kind, ref_id, name（英文，取自主檔）, created_at, updated_at＋各清單自己的欄位；
同一位玩家的 (kind, ref_id) 不重複（ensure_indexes）。
"""
from datetime import datetime
from typing import Optional

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

from src.mongo import get_db


def oid(value) -> Optional[ObjectId]:
    try:
        return ObjectId(str(value))
    except Exception:
        return None


class SavedList:
    def __init__(self, collection: str, label: str, kinds, max_entries: int, error: type):
        """label＝清單名稱（訊息用）；error＝使用者錯誤的例外類別（訊息直接給玩家看）。"""
        self.collection, self.label, self.kinds = collection, label, tuple(kinds)
        self.max_entries, self.error = max_entries, error

    def col(self):
        return get_db()[self.collection]

    def add(self, player_id, kind: str, ref_id, lookup_name, **fields) -> dict:
        """加入一筆；lookup_name(kind, ref_id) 從主檔取名稱（不接受 client 傳的），找不到、重複、超過上限都丟 error。"""
        pid = oid(player_id)
        if pid is None:
            raise self.error('找不到玩家資料，請重新登入。')
        if kind not in self.kinds:
            raise self.error('不支援的種類')
        ref = str(ref_id or '').strip()
        if not ref or len(ref) > 64:
            raise self.error('請從清單選擇要加入的項目')
        name = lookup_name(kind, ref)
        if not name:
            raise self.error('找不到這個項目，請重新選擇')
        dup = f'已經在{self.label}裡了'
        if self.col().find_one({'player_id': pid, 'kind': kind, 'ref_id': ref}, {'_id': 1}):
            raise self.error(dup)
        if self.col().count_documents({'player_id': pid}) >= self.max_entries:
            raise self.error(f'{self.label}最多 {self.max_entries} 筆')
        now = datetime.utcnow()
        doc = {'player_id': pid, 'kind': kind, 'ref_id': ref, 'name': name, **fields, 'created_at': now, 'updated_at': now}
        try:
            doc['_id'] = self.col().insert_one(doc).inserted_id
        except DuplicateKeyError as err:
            raise self.error(dup) from err
        return doc

    def remove(self, player_id, entry_id) -> bool:
        """直接刪除；只能刪自己的。"""
        pid, eid = oid(player_id), oid(entry_id)
        if pid is None or eid is None:
            return False
        return self.col().delete_one({'_id': eid, 'player_id': pid}).deleted_count > 0

    def docs(self, player_id) -> list:
        """這位玩家的全部，新加入的在前。"""
        pid = oid(player_id)
        return list(self.col().find({'player_id': pid}).sort([('created_at', -1), ('_id', -1)])) if pid else []

    def keys(self, player_id) -> list:
        """[{_id, kind, ref_id}]：各頁的按鈕判斷是否已加入用（輕量）。"""
        pid = oid(player_id)
        if pid is None:
            return []
        return [self.key(d) for d in self.col().find({'player_id': pid}, {'kind': 1, 'ref_id': 1})]

    def ids(self, player_id, kind: str) -> list:
        """這位玩家存的那一種的 ref_id（列表「只看願望清單」「只看關注」用）。"""
        return [k['ref_id'] for k in self.keys(player_id) if k['kind'] == kind]

    @staticmethod
    def key(doc: dict) -> dict:
        return {'_id': str(doc['_id']), 'kind': doc['kind'], 'ref_id': doc['ref_id']}

    @staticmethod
    def ensure_indexes(db, collection: str):
        db[collection].create_index([('player_id', ASCENDING), ('kind', ASCENDING), ('ref_id', ASCENDING)], unique=True)
        db[collection].create_index([('player_id', ASCENDING), ('created_at', DESCENDING)])
