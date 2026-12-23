"""新聞發到 Discord（Webhook）：後台「系統設定 › Discord › 新聞通知」。

設定存在 app_settings 的 `discord_news_webhook`：
  url（Webhook 網址，機密：API 只回遮蔽過的）、enabled、tags（只發有這些標籤的新聞，空＝全部）、
  site_url（網站網址，卡片標題連到 <site_url>/player/me?tab=news&news=<id>）、
  last_sent_at／last_error（最後一次發送結果，給後台看）

新聞「新增」時發（news.create、news.ingest 的 created）；更新、未變的不發。每則新聞一張卡片（embed），
一則訊息最多 10 張、而且卡片文字加總不超過 EMBED_BYTES_MAX 位元組（Discord 的 6000 上限實際用 UTF-8 位元組算，
中文一個字 3 bytes，10 張中文卡片會被 413 退回）；Discord 回 429 照 retry_after 等一次再送。
某一則訊息失敗就把那批拆成一張一張重送，只有真的送不出去的才算失敗。
送出的新聞在 news 文件記 discord_sent_at；後台可以列出最近沒送出的新聞、勾選補發（pending／resend）。發送在背景執行緒跑，不拖慢新聞寫入；
排程發布（published_at 在未來）的新聞寫入當下不發；發布時間到了由 celery beat 自動發（send_due，24 小時內），也會出現在後台「沒送出的新聞」清單（pending）可以補發。
"""

import logging
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

import httpx

from src import http_retry

from src.mongo import get_db

log = logging.getLogger(__name__)

SETTING_ID = 'discord_news_webhook'
URL_RE = re.compile(r'^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$')
SITE_RE = re.compile(r'^https?://[^\s/]+(?::\d+)?/?$')
TAGS_MAX = 20
EMBEDS_PER_MESSAGE = 10
#: 一則訊息所有卡片文字（標題、描述、頁尾、欄位）的 UTF-8 位元組上限（Discord 上限 6000，留緩衝）
EMBED_BYTES_MAX = 5000
PENDING_MAX = 30
TIMEOUT = 15
#: embed 欄位上限（Discord：標題 256、描述 4096；描述只放摘要）
TITLE_MAX = 250
DESC_MAX = 300
COLOR = 0x3AA7DE

#: 測試時改成 True：不開背景執行緒，直接發（方便驗證）
SYNC = False



class WebhookGone(RuntimeError):
    """Webhook 回 404（被刪掉了）：整批中止、不用一張張重送。用型別判斷，不靠錯誤訊息文字（AA8）。"""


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
        'last_news_sent_at': doc.get('last_news_sent_at'),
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


def _record(error: Optional[str], news_sent: bool = False) -> None:
    sets = {'last_error': error}
    if not error or news_sent:
        sets['last_sent_at'] = datetime.utcnow()
    if news_sent:
        sets['last_news_sent_at'] = datetime.utcnow()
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


def _hidden_tags() -> set:
    """下架的標籤（後台新聞標籤設成不顯示）：帶這些標籤的新聞玩家頁整則看不到，也不要推到 Discord。"""
    from src.models import news
    return set(news.unlisted_tags())


def _wanted(doc: dict, cfg: dict, hidden: set = None) -> bool:
    if doc.get('deleted_at'):
        return False
    hidden = _hidden_tags() if hidden is None else hidden
    if hidden & set(doc.get('tags') or []):
        return False        # 帶下架標籤：玩家頁看不到這則（卡片標題連回去也打不開）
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
            wait = http_retry.retry_after(res) or 1   # Discord 在 JSON 內文給 retry_after（src/http_retry.py）
            time.sleep(min(max(wait, 0.5), 10))
            continue
        if res.status_code == 404:
            raise WebhookGone('Webhook 不存在（可能被刪掉了，請重建後貼上新網址）')
        if res.status_code >= 400:
            raise RuntimeError(f'Discord 拒絕（{res.status_code}）：{res.text[:200]}')
        return
    raise RuntimeError('Discord 限流，重試後仍失敗')


def embed_bytes(embed: dict) -> int:
    """Discord 算進 6000 上限的文字（UTF-8 位元組）。"""
    parts = [embed.get('title'), embed.get('description'), (embed.get('footer') or {}).get('text'),
             (embed.get('author') or {}).get('name')]
    for f in embed.get('fields') or []:
        parts += [f.get('name'), f.get('value')]
    return sum(len((p or '').encode('utf-8')) for p in parts)


def batches(embeds: list) -> list:
    """分批：每批最多 EMBEDS_PER_MESSAGE 張、文字加總不超過 EMBED_BYTES_MAX 位元組。回傳 [[index, ...], ...]。"""
    out, cur, size = [], [], 0
    for i, e in enumerate(embeds):
        n = embed_bytes(e)
        if cur and (len(cur) >= EMBEDS_PER_MESSAGE or size + n > EMBED_BYTES_MAX):
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += n
    if cur:
        out.append(cur)
    return out


def send_embeds(url: str, embeds: list) -> dict:
    """分批送出（見 batches）。某批失敗就拆成一張一張重送。
    回傳 {messages: 送出幾則訊息, sent: [送成功的 index], failed: [(index, 錯誤)]}。
    Webhook 不存在（404）直接丟 RuntimeError，不用一張張試。"""
    result = {'messages': 0, 'sent': [], 'failed': []}

    def post(idx):
        _post(url, {'embeds': [embeds[i] for i in idx], 'allowed_mentions': {'parse': []}})
        result['messages'] += 1
        result['sent'] += idx

    groups = batches(embeds)
    for n, idx in enumerate(groups):
        if n:
            time.sleep(0.5)
        try:
            post(idx)
            continue
        except RuntimeError as exc:
            if isinstance(exc, WebhookGone):
                raise
            if len(idx) == 1:
                result['failed'].append((idx[0], str(exc)))
                continue
        for i in idx:
            time.sleep(0.5)
            try:
                post([i])
            except RuntimeError as exc:
                if isinstance(exc, WebhookGone):
                    raise
                result['failed'].append((i, str(exc)))
    return result


def _send_docs(cfg: dict, docs: list) -> dict:
    """送出這些新聞、在送成功的新聞記 discord_sent_at、更新最後結果。回傳 {sent, failed: [{id, title, error}]}。"""
    try:
        res = send_embeds(cfg['url'], [embed_of(d, cfg['site_url']) for d in docs])
    except RuntimeError as exc:
        log.warning('新聞發到 Discord 失敗：%s', exc)
        _record(str(exc))
        return {'sent': 0, 'failed': [{'id': str(d['_id']), 'title': d.get('title'), 'error': str(exc)} for d in docs]}
    ok = [docs[i]['_id'] for i in res['sent']]
    if ok:
        get_db()['news'].update_many({'_id': {'$in': ok}}, {'$set': {'discord_sent_at': datetime.utcnow()}})
    failed = [{'id': str(docs[i]['_id']), 'title': docs[i].get('title'), 'error': err} for i, err in res['failed']]
    if failed:
        titles = '、'.join(f'「{(f["title"] or "")[:30]}」' for f in failed[:5])
        error = f'{len(failed)} 則沒送出（{titles}{"…" if len(failed) > 5 else ""}）：{failed[0]["error"]}'
        log.warning('新聞發到 Discord 部分失敗：%s', error)
        _record(error[:500], news_sent=bool(ok))
    else:
        _record(None, news_sent=True)
    return {'sent': len(ok), 'failed': failed}


def notify(news_ids) -> int:
    """把這幾則（剛新增的）新聞發到 Discord；沒開或沒設網址就不發。回傳發了幾則新聞。"""
    cfg = load()
    if not cfg['enabled'] or not cfg['url'] or not news_ids:
        return 0
    from bson import ObjectId
    oids = [ObjectId(i) for i in news_ids if ObjectId.is_valid(str(i))]
    hidden = _hidden_tags()
    docs = [d for d in get_db()['news'].find({'_id': {'$in': oids}}) if _wanted(d, cfg, hidden)]
    if not docs:
        return 0
    order = {str(i): n for n, i in enumerate(news_ids)}
    docs.sort(key=lambda d: order.get(str(d['_id']), 0))
    return _send_docs(cfg, docs)['sent']


#: 排程發布的新聞：發布時間到了之後多久內還會自動發（排程停過太久就不一次補一大堆，留給後台「補發」）
DUE_WINDOW = timedelta(hours=24)


def send_due() -> int:
    """排程發布（新增時 published_at 在未來）的新聞，發布時間到了自動發（celery beat 每 5 分鐘，X2）。
    只看發布時間在最近 DUE_WINDOW 內、還沒記 discord_sent_at、而且「建立時還沒到發布時間」的；回傳發了幾則。"""
    cfg = load()
    if not cfg['enabled'] or not cfg['url']:
        return 0
    now = datetime.utcnow()
    hidden = _hidden_tags()
    rows = get_db()['news'].find({'deleted_at': None, 'discord_sent_at': None,
                                  'published_at': {'$lte': now, '$gt': now - DUE_WINDOW}})
    docs = [d for d in rows if isinstance(d.get('created_at'), datetime) and d['created_at'] < d['published_at']
            and _wanted(d, cfg, hidden)]
    if not docs:
        return 0
    docs.sort(key=lambda d: d['published_at'])
    return _send_docs(cfg, docs)['sent']


def pending(limit: int = 20) -> list:
    """最近已發布、還沒記到 discord_sent_at 的新聞（新的在前），給後台勾選補發。
    suggested＝建議補發：在最後一次成功發新聞之後才新增的（修好 413 之前送過的新聞沒有 discord_sent_at，所以不能只看那個欄位）。"""
    cfg = load()
    limit = max(1, min(int(limit or 20), PENDING_MAX))
    cutoff = cfg['last_news_sent_at'] or cfg['last_sent_at']
    # 帶下架標籤的不列（玩家頁看不到，不該補發）
    rows = get_db()['news'].find({'deleted_at': None, 'discord_sent_at': None, 'tags': {'$nin': list(_hidden_tags())},
                                  'published_at': {'$lte': datetime.utcnow()}},
                                 {'title': 1, 'tags': 1, 'published_at': 1, 'created_at': 1}
                                 ).sort('created_at', -1).limit(limit)
    out = []
    for d in rows:
        created = d.get('created_at')
        out.append({'id': str(d['_id']), 'title': d.get('title'), 'tags': d.get('tags') or [],
                    'created_at': created, 'published_at': d.get('published_at'),
                    'matches_tags': not cfg['tags'] or bool(set(cfg['tags']) & set(d.get('tags') or [])),
                    'suggested': bool(cutoff and isinstance(created, datetime) and created > cutoff)})
    return out


def resend(news_ids) -> dict:
    """後台勾選補發（不看「啟用」和標籤，管理員自己選的就發）。舊的先發。回傳 {sent, failed}。"""
    cfg = load()
    if not cfg['url']:
        raise ValueError('還沒設定 Webhook 網址')
    from bson import ObjectId
    if not isinstance(news_ids, list) or not news_ids or len(news_ids) > PENDING_MAX:
        raise ValueError(f'請選擇要補發的新聞（最多 {PENDING_MAX} 則）')
    oids = [ObjectId(i) for i in news_ids if isinstance(i, str) and ObjectId.is_valid(i)]
    docs = list(get_db()['news'].find({'_id': {'$in': oids}, 'deleted_at': None}))
    if not docs:
        raise ValueError('找不到這些新聞')
    docs.sort(key=lambda d: d.get('published_at') or d.get('created_at') or datetime.min)
    return _send_docs(cfg, docs)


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
    doc = get_db()['news'].find_one({'deleted_at': None, 'published_at': {'$lte': datetime.utcnow()},
                                     'tags': {'$nin': list(_hidden_tags())}}, sort=[('published_at', -1)])
    embed = embed_of(doc, cfg['site_url']) if doc else {
        'title': '星際公民工具網站：新聞通知測試', 'description': '看到這則訊息，代表 Webhook 設定成功。', 'color': COLOR}
    try:
        _post(cfg['url'], {'content': '🔔 新聞通知測試', 'embeds': [embed], 'allowed_mentions': {'parse': []}})
    except RuntimeError as exc:
        _record(str(exc))
        raise
    _record(None)
