"""名稱比對的共用小工具（多來源合併 src/source_merge.py、顯示設定 src/models/visibility.py 都用；放這裡避免兩者互相 import）。"""

#: 多來源合併補進物品主檔的來源（_source）
SUPPLEMENT_SOURCES = ('scunpacked', 'uex')


def norm_name(name) -> str:
    """同名比對用：去頭尾空白、小寫；不是字串回空字串。"""
    return name.strip().lower() if isinstance(name, str) else ''


def name_lower_variants(names) -> list:
    """一組名稱 → 查 name_lower 欄位用的值（正規化後去重、去空）。主檔的 name_lower 是 name.lower()。"""
    return sorted({n for n in (norm_name(x) for x in names or []) if n})
