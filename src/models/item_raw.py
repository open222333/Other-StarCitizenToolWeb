"""物品主檔的上游原始資料另外放：item_master_raw（實作見 src/models/master_raw.py 的 RawStore）。

物品 raw 佔每筆約 80%，主檔的列表、篩選、彙整不用讀它；要讀一律走這裡（get／many／iter_docs）。
手動搬移：`python -m src.models.item_raw`（或 `python -m src.models.master_raw` 全部主檔）。
"""
from src.models.master_raw import ITEMS as _STORE

COLLECTION = _STORE.COLLECTION
MASTER = _STORE.MASTER
get = _STORE.get
many = _STORE.many
iter_docs = _STORE.iter_docs
save_ops = _STORE.save_ops
migrate = _STORE.migrate


if __name__ == '__main__':   # pragma: no cover
    print(migrate())
