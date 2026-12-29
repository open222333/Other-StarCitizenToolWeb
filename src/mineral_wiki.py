"""需特殊取得的礦物：從 Star Citizen Wiki 網站（starcitizen.tools，社群編輯的 MediaWiki）抓頁面上手寫的說明。

遊戲解包資料只有「哪些地點會刷出哪些礦床」，Wiki 的結構化 API（api.star-citizen.wiki）對這些礦物也只標「可開採」、
取得方式與產地都是空的（例如 Carinite、Jaclium、Saldynium）；但 Wiki 網站的頁面常有人工寫的開頭說明與
「Harvest locations」產地表。這裡在同步「商品」之後，只抓 mineral_source.auto_sources() 列出的那幾種礦物頁面，
把開頭說明與產地表轉成純文字存進 mineral_wiki_notes（_id＝礦物的 resource_key），玩家頁「資料庫 › 礦物」
在沒有後台手填說明時顯示（英文原文＋Wiki 連結）。

社群隨手寫的內容格式不固定、不一定每頁都有，改版後也可能過時：抓不到或頁面沒有內容就不存（保留上次抓到的），
後台手填的取得方式永遠優先。
"""
import logging
import re
from datetime import datetime
from typing import Optional

import httpx

from src.mongo import get_db

logger = logging.getLogger(__name__)

COLLECTION = 'mineral_wiki_notes'
API_URL = 'https://starcitizen.tools/api.php'
PAGE_URL = 'https://starcitizen.tools/'
#: 產地表所在的段落（不分大小寫）；Acquisition 段多半只是模板（{{Entity/Availability}}），有文字才用
_LOCATION_SECTIONS = ('harvest locations', 'locations', 'location', 'acquisition', 'how to obtain', 'obtaining')
_LEAD_MAX = 800
_LINE_MAX = 300


def page_titles(name: str) -> list:
    """商品名稱 → 要試的 Wiki 頁名：原名，再試去掉「 (Ore)」「 (Raw)」「 (Pure)」之類的括號說明。"""
    name = (name or '').strip()
    if not name:
        return []
    base = re.sub(r'\s*\([^)]*\)\s*$', '', name).strip()
    return [t for t in dict.fromkeys([name, base]) if t]


def _strip_templates(text: str) -> str:
    # 模板可以巢狀：由內往外拿掉
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r'\{\{[^{}]*\}\}', '', text)
    return text


def wikitext_plain(text: str) -> str:
    """wikitext → 純文字：拿掉模板、引用、註解、HTML 標籤；[[頁|文字]] 留文字；'''粗體''' 去掉標記。"""
    text = re.sub(r'<!--.*?-->', '', text or '', flags=re.S)
    text = re.sub(r'<ref[^>/]*/>', '', text)
    text = re.sub(r'<ref[^>]*>.*?</ref>', '', text, flags=re.S)
    text = _strip_templates(text)
    text = re.sub(r'\[\[(?:File|Image|Category):[^\]]*\]\]', '', text, flags=re.I)
    text = re.sub(r'\[\[[^\]|]*\|([^\]]*)\]\]', r'\1', text)
    text = re.sub(r'\[\[([^\]]*)\]\]', r'\1', text)
    text = re.sub(r'\[https?://\S+\s+([^\]]*)\]', r'\1', text)
    text = re.sub(r"'{2,}", '', text)
    text = re.sub(r'<[^>]+>', '', text)
    return text


def _sections(wikitext: str) -> list:
    """[(標題（小寫，開頭段是 ''）, 內容)]，只切第二層（== 標題 ==）。"""
    parts = re.split(r'^==\s*([^=].*?)\s*==\s*$', wikitext or '', flags=re.M)
    out = [('', parts[0])]
    for i in range(1, len(parts) - 1, 2):
        out.append((parts[i].strip().lower(), parts[i + 1]))
    return out


def _table_lines(body: str) -> list:
    """wikitable → 每列一行（儲存格用「：」「，」接起來；表頭列略過）。"""
    lines = []
    for row in re.split(r'^\|-.*$', body, flags=re.M):
        cells = []
        for line in row.splitlines():
            line = line.strip()
            if not line.startswith('|') or line.startswith('|}') or line.startswith('{|'):
                continue
            for cell in line[1:].split('||'):
                cell = cell.split('|', 1)[1] if re.match(r'^\s*[\w-]+\s*=', cell) and '|' in cell else cell
                cell = ' '.join(wikitext_plain(cell).split())
                if cell:
                    cells.append(cell)
        if cells:
            lines.append((cells[0] + '：' + '，'.join(cells[1:]) if len(cells) > 1 else cells[0])[:_LINE_MAX])
    return lines


def parse_note(wikitext: str) -> dict:
    """頁面 wikitext → {lead: 開頭說明, locations: [產地／取得方式的每一行]}（都可能是空的）。"""
    sections = _sections(wikitext)
    lead = ' '.join(wikitext_plain(sections[0][1]).split())[:_LEAD_MAX]
    locations: list = []
    for title, body in sections[1:]:
        if title not in _LOCATION_SECTIONS:
            continue
        if '{|' in body:
            locations += _table_lines(body)
        else:
            for line in wikitext_plain(body).splitlines():
                line = ' '.join(line.lstrip('*#:; ').split())
                if line:
                    locations.append(line[:_LINE_MAX])
    return {'lead': lead, 'locations': locations[:20]}


def fetch_page(client: httpx.Client, title: str) -> Optional[dict]:
    """MediaWiki API 取一頁的 wikitext（跟著重新導向）；頁面不存在回 None。"""
    resp = client.get(API_URL, params={'action': 'parse', 'page': title, 'prop': 'wikitext', 'redirects': 1,
                                       'format': 'json', 'formatversion': 2})
    resp.raise_for_status()
    body = resp.json()
    parse = body.get('parse') if isinstance(body, dict) else None
    if not parse or not isinstance(parse.get('wikitext'), str):
        return None
    return {'title': parse.get('title') or title, 'wikitext': parse['wikitext']}


def refresh(client: Optional[httpx.Client] = None) -> dict:
    """同步「商品」後呼叫：抓需特殊取得的礦物頁面。回傳 {saved, missing, failed}。"""
    from src.models.mineral_source import auto_sources
    targets = {k: v.get('resource_name') or k for k, v in auto_sources().items()}
    own = client is None
    client = client or httpx.Client(timeout=20, follow_redirects=True,
                                    headers={'User-Agent': 'StarCitizenToolWeb/1.0 (mineral notes)'})
    col = get_db()[COLLECTION]
    saved = missing = failed = 0
    try:
        for key, name in targets.items():
            try:
                page = next((p for p in (fetch_page(client, t) for t in page_titles(name)) if p), None)
            except Exception as err:  # noqa: BLE001 — 一頁失敗不影響其他頁，保留上次的
                logger.warning('mineral_wiki: %s 讀取失敗：%s', name, err)
                failed += 1
                continue
            note = parse_note(page['wikitext']) if page else None
            if not note or not (note['lead'] or note['locations']):
                missing += 1
                continue
            col.update_one({'_id': key}, {'$set': {
                **note, 'page': page['title'], 'url': PAGE_URL + page['title'].replace(' ', '_'),
                'fetched_at': datetime.utcnow()}}, upsert=True)
            saved += 1
    finally:
        if own:
            client.close()
    return {'saved': saved, 'missing': missing, 'failed': failed}


def notes_map(keys) -> dict:
    """{resource_key: {lead, locations, page, url, fetched_at}}。"""
    keys = [k for k in keys or [] if k]
    if not keys:
        return {}
    return {d['_id']: d for d in get_db()[COLLECTION].find({'_id': {'$in': keys}})}
