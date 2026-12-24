"""Discord Webhook 共用：網址檢查、遮蔽、送出（新聞通知 src/models/discord_news.py、雲端備份失敗通知
src/cloud_backup.py 共用；之後健康檢查通知也用這支）。

送出用 `?wait=true` 讓 Discord 回結果；429 照 retry_after 等一次再送；404 丟 WebhookGone（Webhook 被刪了）。
測試替換 `post`（或各呼叫端自己的包裝）即可，不會真的連線。
"""
import re
import time

import httpx

from src import http_retry

URL_RE = re.compile(r'^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$')
TIMEOUT = 15
#: 純文字訊息上限（Discord 2000，留緩衝）
TEXT_MAX = 1900


class WebhookGone(RuntimeError):
    """Webhook 回 404（被刪掉了）：呼叫端整批中止、不用一張張重送。用型別判斷，不靠錯誤訊息文字（AA8）。"""


def mask(url: str) -> str:
    """https://discord.com/api/webhooks/123/abcdef… → https://discord.com/api/webhooks/123/••••wxyz"""
    if not url:
        return ''
    head, _, token = url.rpartition('/')
    return f'{head}/••••{token[-4:]}' if token else '••••'


def post(url: str, payload: dict) -> None:
    """送一則訊息；429 照 retry_after 等一次再送。失敗丟 RuntimeError（訊息給後台看），404 丟 WebhookGone。"""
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


def post_text(url: str, text: str) -> None:
    """送純文字（截到 TEXT_MAX、不觸發任何 @ 提及）。"""
    post(url, {'content': (text or '')[:TEXT_MAX], 'allowed_mentions': {'parse': []}})
