"""機器人顯示用的名稱：有中文就「中文（英文）」，沒有只顯示英文（同網站的 navFormat.js zhEnLabel；CLAUDE.md
「有對應中文就優先顯示中文」）。物品主檔讀取時已補 name_zh（ItemMaster._fill_zh）；艦船主檔沒有存中文，
用 vehicle_zh() 查統一名稱。"""
from typing import Optional

from src.sc_zh import vehicle_name_zh


def display_name(row: Optional[dict], limit: Optional[int] = None) -> str:
    """{name, name_zh} → 「中文（英文）」；超過 limit 時先截英文（中文比較重要），還不夠才整段截。"""
    row = row or {}
    en = str(row.get('name') or '').strip()
    zh = str(row.get('name_zh') or '').strip()
    text = f'{zh}（{en}）' if zh and zh != en else (en or zh)
    if limit and len(text) > limit:
        if zh and zh != en and len(zh) + 3 < limit:
            text = f'{zh}（{en[:limit - len(zh) - 3]}…）'
        text = text[:limit]
    return text


def vehicle_zh(row: Optional[dict]) -> Optional[dict]:
    """艦船列補上 name_zh（統一名稱；查不到留空）。原地修改並回傳。"""
    if row and not row.get('name_zh'):
        row['name_zh'] = vehicle_name_zh(row.get('class_name') or '', row.get('name') or '',
                                         game_name=row.get('game_name') or '')
    return row
