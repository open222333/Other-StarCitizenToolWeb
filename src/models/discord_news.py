"""新聞發到 Discord（Webhook）：後台「系統設定 › Discord › 新聞通知」。

設定存在 app_settings 的 `discord_news_webhook`：
  url（Webhook 網址，機密：API 只回遮蔽過的）、enabled、tags（只發有這些標籤的新聞，空＝全部）、
  site_url（網站網址，卡片標題連到 <site_url>/player/me?tab=news&news=<id>）、
  last_sent_at／last_error（最後一次發送結果，給後台看）

新聞「新增」時發（news.create、news.ingest 的 created）；更新、未變的不發。每則新聞一張卡片（embed），
一則訊息最多 10 張；Discord 回 429 照 retry_after 等一次再送。發送在背景執行緒跑，不拖慢新聞寫入；
排程發布（published_at 在未來）的新聞不發——那種要等發布時間到，目前不處理。
"""

import logging
import re
import threading
import time
from datetime import datetime
from typing import Optional

import httpx

from src.mongo import get_db

log = logging.getLogger(__name__)

SETTING_ID = 'discord_news_webhook'
URL_RE = re.compile(r'^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$')
SITE_RE = re.compile(r'^https?://[^\s/]+(?::\d+)?/?$')
TAGS_MAX = 20
EMBEDS_PER_MESSAGE = 10
TIMEOUT = 15
#: embed 欄位上限（Discord：標題 256、描述 4096；描述只放摘要）
TITLE_MAX = 250
DESC_MAX = 300
COLOR = 0x3AA7DE

#: 測試時改成 True：不開背景執行緒，直接發（方便驗證）
SYNC = False


def _col():
    return get_db()['app_settings']


def _mask(url: str) -> str:
    """https://discord.com/api/webhooks/123/abcdef… → https://discord.com/api/webhooks/123/••••wxyz"""
    if not url:
        return ''
    head, _, token = url.rpartition('/')
    return f'{head}/••••{token[-4:]}' if token else '••••'


def load() -> dict:
    doc = _col().find_one({'_id': SETTING_ID}) or {}
    return {
        'url': (doc.get('url') or '').strip(),
        'enabled': bool(doc.get('enabled')),
        'tags': [t for t in (doc.get('tags') or []) if isinstance(t, str)],
        'site_url': (doc.get('site_url') or '').strip().rstrip('/'),
        'last_sent_at': doc.get('last_sent_at'), 'last_error': doc.get('last_error'),
        'updated_at': doc.get('updated_at'), 'updated_by': doc.get('updated_by'),
    }


def status() -> dict:
    cfg = load()
    return {k: v for k, v in cfg.items() if k != 'url'} | {
        'configured': bool(cfg['url']), 'masked_url': _mask(cfg['url'])}


def update(data: dict, updated_by: str = '') -> dict:
    """部分更新：url（沒帶＝不動、空字串＝清掉）、enabled、tags、site_url。格式不對丟 ValueError。"""
    if not isinstance(data, dict):
        raise ValueError('設定格式錯誤')
    sets, unsets = {}, {}
    if 'url' in data:
        url = data['url'].strip() if isinstance(data['url'], str) else None
        if url is None or (url and not URL_RE.match(url)):
            raise ValueError('Webhook 網址格式不對（Discord 伺服器設定 › 整合 › Webhooks › 複製 Webhook 網址）')
        if url:
            sets['url'] = url
        else:
            unsets['url'] = ''
    if 'enabled' in data:
        sets['enabled'] = bool(data['enabled'])
    if 'tags' in data:
        tags = data['tags']
        if not isinstance(tags, list) or len(tags) > TAGS_MAX or not all(isinstance(t, str) and t.strip() for t in tags):
            raise ValueError(f'標籤格式錯誤（最多 {TAGS_MAX} 個）')
        sets['tags'] = list(dict.fromkeys(t.strip() for t in tags))
    if 'site_url' in data:
        site = data['site_url'].strip() if isinstance(data['site_url'], str) else None
        if site is None or (site and not SITE_RE.match(site)):
            raise ValueError('網站網址格式不對（例如 https://sctw.entestxyz.site）')
        sets['site_url'] = site.rstrip('/')
    if sets or unsets:
        sets.update({'updated_at': datetime.utcnow(), 'updated_by': updated_by or None})
        op = {'$set': sets}
        if unsets:
            op['$unset'] = unsets
        _col().update_one({'_id': SETTING_ID}, op, upsert=True)
    return status()


def _record(error: Optional[str]) -> None:
    sets = {'last_error': error}
    if not error:
        sets['last_sent_at'] = datetime.utcnow()
    _col().update_one({'_id': SETTING_ID}, {'$set': sets}, upsert=True)


# ── 卡片 ──────────────────────────────────────────────────────────

def _excerpt(body: str) -> str:
    """內文 → 純文字摘要：拿掉 AI 聲明那行（> 🤖 …）、標題、Markdown 連結與符號。"""
    lines = []
    for line in (body or '').splitlines():
        s = line.strip()
        if not s or s.startswith('>') or s.startswith('#'):
            continue
        lines.append(s)
    text = ' '.join(lines)
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', text)            # 圖片
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)        # 連結 → 文字
    text = re.sub(r'[*_`|]+', '', text)
    text = re.sub(r'^\s*[-+]\s+', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:DESC_MAX - 1] + '…' if len(text) > DESC_MAX else text


def news_link(site_url: str, news_id: str) -> Optional[str]:
    return f'{site_url.rstrip("/")}/player/me?tab=news&news={news_id}' if site_url else None


def embed_of(doc: dict, site_url: str = '') -> dict:
    title = (doc.get('title') or '（無標題）').strip()
    embed = {
        'title': title[:TITLE_MAX] + ('…' if len(title) > TITLE_MAX else ''),
        'description': _excerpt(doc.get('body') or ''),
        'color': COLOR,
    }
    link = news_link(site_url, str(doc.get('_id'))) or doc.get('source_url')
    if link:
        embed['url'] = link
    if doc.get('cover_url'):
        embed['image'] = {'url': doc['cover_url']}
    tags = [t for t in doc.get('tags') or [] if t]
    footer = ' · '.join(tags[:6])
    if footer:
        embed['footer'] = {'text': footer[:200]}
    if isinstance(doc.get('published_at'), datetime):
        embed['timestamp'] = doc['published_at'].strftime('%Y-%m-%dT%H:%M:%S.000Z')
    if doc.get('source_url') and link != doc.get('source_url'):
        embed['fields'] = [{'name': '來源', 'value': f'[原文連結]({doc["source_url"]})', 'inline': True}]
    return embed


def _wanted(doc: dict, cfg: dict) -> bool:
    if doc.get('deleted_at'):
        return False
    pub = doc.get('published_at')
    if isinstance(pub, datetime) and pub > datetime.utcnow():
        return False        # 排程發布的還沒到時間
    if cfg['tags'] and not set(cfg['tags']) & set(doc.get('tags') or []):
        return False
    return True


# ── 發送 ──────────────────────────────────────────────────────────

def _post(url: str, payload: dict) -> None:
    """送一則訊息；429 照 retry_after 等一次再送。失敗丟 RuntimeError（訊息給後台看）。測試會替換這支。"""
    for attempt in range(2):
        try:
            res = httpx.post(f'{url}?wait=true', json=payload, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            raise RuntimeError(f'連線失敗：{exc.__class__.__name__}')
        if res.status_code == 429 and attempt == 0:
            try:
                wait = float((res.json() or {}).get('retry_after') or 1)
            except ValueError:
                wait = 1
            time.sleep(min(max(wait, 0.5), 10))
            continue
        if res.status_code == 404:
            raise RuntimeError('Webhook 不存在（可能被刪掉了，請重建後貼上新網址）')
        if res.status_code >= 400:
            raise RuntimeError(f'Discord 拒絕（{res.status_code}）：{res.text[:200]}')
        return
    raise RuntimeError('Discord 限流，重試後仍失敗')


def send_embeds(url: str, embeds: list) -> int:
    """每 10 張卡片一則訊息，回傳送出幾則訊息。"""
    sent = 0
    for i in range(0, len(embeds), EMBEDS_PER_MESSAGE):
        _post(url, {'embeds': embeds[i:i + EMBEDS_PER_MESSAGE], 'allowed_mentions': {'parse': []}})
        sent += 1
        if i + EMBEDS_PER_MESSAGE < len(embeds):
            time.sleep(0.5)
    return sent


def notify(news_ids) -> int:
    """把這幾則（剛新增的）新聞發到 Discord；沒開或沒設網址就不發。回傳發了幾則新聞。"""
    cfg = load()
    if not cfg['enabled'] or not cfg['url'] or not news_ids:
        return 0
    from bson import ObjectId
    oids = [ObjectId(i) for i in news_ids if ObjectId.is_valid(str(i))]
    docs = [d for d in get_db()['news'].find({'_id': {'$in': oids}}) if _wanted(d, cfg)]
    if not docs:
        return 0
    order = {str(i): n for n, i in enumerate(news_ids)}
    docs.sort(key=lambda d: order.get(str(d['_id']), 0))
    try:
        send_embeds(cfg['url'], [embed_of(d, cfg['site_url']) for d in docs])
    except RuntimeError as exc:
        log.warning('新聞發到 Discord 失敗：%s', exc)
        _record(str(exc))
        return 0
    _record(None)
    return len(docs)


def notify_async(news_ids) -> None:
    """背景發送（不拖慢新聞寫入）；任何錯誤只記 log。"""
    ids = [str(i) for i in news_ids or []]
    if not ids:
        return
    cfg = load()
    if not cfg['enabled'] or not cfg['url']:
        return

    def run():
        try:
            notify(ids)
        except Exception:
            log.exception('新聞發到 Discord 時發生錯誤')
    if SYNC:
        run()
    else:
        threading.Thread(target=run, name='discord-news', daemon=True).start()


def send_test() -> None:
    """後台「發送測試訊息」：用最新一則已發布的新聞（沒有就用範例）發一張卡片。失敗丟 RuntimeError／ValueError。"""
    cfg = load()
    if not cfg['url']:
        raise ValueError('還沒設定 Webhook 網址')
    doc = get_db()['news'].find_one({'deleted_at': None, 'published_at': {'$lte': datetime.utcnow()}},
                                    sort=[('published_at', -1)])
    embed = embed_of(doc, cfg['site_url']) if doc else {
        'title': '星際公民工具網站：新聞通知測試', 'description': '看到這則訊息，代表 Webhook 設定成功。', 'color': COLOR}
    try:
        _post(cfg['url'], {'content': '🔔 新聞通知測試', 'embeds': [embed], 'allowed_mentions': {'parse': []}})
    except RuntimeError as exc:
        _record(str(exc))
        raise
    _record(None)
