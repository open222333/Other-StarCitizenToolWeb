"""對外 HTTP 被限流（429）時「要等幾秒」的共用解析（X4）。

原本 src/scdata.py（遊戲資料同步）、src/ai/router.py（AI 問答）、src/models/discord_news.py（新聞發到 Discord）
各寫一份；三邊的重試次數、上限照舊各自決定，只有「從回應讀出等待秒數」共用這裡。
"""
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Optional

_DURATION = re.compile(r'(\d+(?:\.\d+)?)(ms|h|m|s)')
_UNIT = {'h': 3600, 'm': 60, 's': 1, 'ms': 0.001}
_RETRY_BODY_RE = re.compile(r'(?:retry(?:Delay)?|try again)["\s:]*(?:in\s*)?["\s]*([0-9.]+)\s*(ms|s)\b', re.IGNORECASE)


def header_seconds(raw) -> Optional[float]:
    """Retry-After 標頭：RFC 9110 允許「秒數」或「HTTP-date」。看不懂回 None。"""
    raw = str(raw or '').strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def duration_seconds(text) -> Optional[float]:
    """x-ratelimit-reset-* 的時間長度（'2m59.56s'、'7.66s'、'120ms'、'1h0m0s'、純數字）→ 秒；看不懂回 None。"""
    text = str(text or '').strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    parts = _DURATION.findall(text)
    return sum(float(n) * _UNIT[u] for n, u in parts) if parts else None


def retry_after(res) -> Optional[float]:
    """429 回應 → 建議幾秒後再試；依序看：Retry-After 標頭 → x-ratelimit-reset-* 標頭 →
    JSON 內文的 retry_after（Discord）→ 內文的「retry in Xs」／retryDelay（Gemini 等）。都沒有回 None。"""
    h = res.headers
    v = header_seconds(h.get('retry-after'))
    if v is not None:
        return v
    waits = [w for w in (duration_seconds(h.get('x-ratelimit-reset-requests')),
                         duration_seconds(h.get('x-ratelimit-reset-tokens'))) if w is not None]
    if waits:
        return min(waits) if all(w > 0 for w in waits) else max(waits)
    text = getattr(res, 'text', '') or ''
    try:
        body = json.loads(text) if text.lstrip().startswith('{') else None
    except ValueError:
        body = None
    if isinstance(body, dict) and isinstance(body.get('retry_after'), (int, float)):
        return float(body['retry_after'])
    m = _RETRY_BODY_RE.search(text)
    if m:
        n = float(m.group(1))
        return n / 1000 if m.group(2).lower() == 'ms' else n
    return None
