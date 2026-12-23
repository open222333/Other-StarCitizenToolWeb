import logging
from datetime import datetime, timedelta

from src.celery_app import celery_app
from src.mongo import get_db

logger = logging.getLogger(__name__)


@celery_app.task(name='tasks.scheduled.cleanup_old_logs', bind=True, max_retries=3)
def cleanup_old_logs(self, days: int = 90):
    """刪除 N 天前的操作日誌。"""
    try:
        cutoff = datetime.utcnow() - timedelta(days=days)
        result = get_db()['logs'].delete_many({'created_at': {'$lt': cutoff}})
        logger.info('cleanup_old_logs: deleted %d records older than %d days', result.deleted_count, days)
        return {'deleted': result.deleted_count, 'days': days}
    except Exception as exc:
        logger.error('cleanup_old_logs failed: %s', exc)
        raise self.retry(exc=exc, countdown=60)


@celery_app.task(name='tasks.scheduled.periodic_health_check')
def periodic_health_check():
    """確認 MongoDB 連線正常。"""
    try:
        get_db().command('ping')
        return {'status': 'ok', 'checked_at': datetime.utcnow().isoformat()}
    except Exception as exc:
        logger.error('health_check failed: %s', exc)
        return {'status': 'error', 'error': str(exc)}


@celery_app.task(name='tasks.scheduled.send_due_news')
def send_due_news():
    """排程發布的新聞到時間了：發到 Discord（src/models/discord_news.py send_due）。"""
    from src.models import discord_news
    try:
        return {'sent': discord_news.send_due()}
    except Exception as exc:   # noqa: BLE001 — 下一輪再試
        logger.error('send_due_news failed: %s', exc)
        return {'error': str(exc)}
