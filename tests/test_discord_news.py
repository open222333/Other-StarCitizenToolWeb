"""新聞發到 Discord（src/models/discord_news.py、/data/discord/news-webhook）。"""
from datetime import datetime, timedelta

import pytest

from src.models import discord_news, news

URL = 'https://discord.com/api/webhooks/123456/abcDEF-xyz_9876'


@pytest.fixture
def sent(app, monkeypatch):
    calls = []
    monkeypatch.setattr(discord_news, '_post', lambda url, payload: calls.append((url, payload)))
    monkeypatch.setattr(discord_news, 'SYNC', True)
    monkeypatch.setattr(discord_news.time, 'sleep', lambda s: None)
    return calls


def _item(i, **kw):
    return {'title': f'新聞 {i}', 'body': f'> 🤖 AI 聲明\n\n## 摘要\n- 第 {i} 則的重點，[連結](https://x.test)', 'source_url': f'https://src.test/{i}',
            'cover_url': 'https://img.test/c.jpg', 'tags': ['AI整理', '官方'], **kw}


def test_settings_validation_and_mask(app):
    st = discord_news.update({'url': URL, 'enabled': True, 'tags': ['官方'], 'site_url': 'https://sctw.example.com/'})
    assert st['configured'] and st['masked_url'] == 'https://discord.com/api/webhooks/123456/••••9876'
    assert 'url' not in st and st['site_url'] == 'https://sctw.example.com'
    for bad in ({'url': 'https://evil.test/api/webhooks/1/x'}, {'tags': 'x'}, {'site_url': 'ftp://x'}):
        with pytest.raises(ValueError):
            discord_news.update(bad)
    assert discord_news.update({'url': ''})['configured'] is False


def test_ingest_sends_only_created_one_card_each(sent):
    discord_news.update({'url': URL, 'enabled': True, 'site_url': 'https://sctw.example.com'})
    out = news.ingest([_item(i) for i in range(12)], by='api:test')
    assert len(out['created']) == 12
    assert len(sent) == 2 and len(sent[0][1]['embeds']) == 10 and len(sent[1][1]['embeds']) == 2, '每則訊息最多 10 張卡片'
    e = sent[0][1]['embeds'][0]
    assert e['title'] == '新聞 0' and e['url'].startswith('https://sctw.example.com/player/me?tab=news&news=')
    assert e['image']['url'] == 'https://img.test/c.jpg' and 'AI 聲明' not in e['description'] and '第 0 則的重點' in e['description']
    assert e['fields'][0]['value'] == '[原文連結](https://src.test/0)'
    sent.clear()
    news.ingest([_item(0, title='新聞 0 更新')], by='api:test')
    assert sent == [], '更新不發'
    assert discord_news.status()['last_sent_at'] and discord_news.status()['last_error'] is None


def test_tag_filter_disabled_and_scheduled(sent):
    discord_news.update({'url': URL, 'enabled': True, 'tags': ['PTU']})
    news.ingest([_item(1), _item(2, tags=['AI整理', 'PTU'])], by='api:test')
    assert [e['title'] for e in sent[0][1]['embeds']] == ['新聞 2']
    sent.clear()
    discord_news.update({'tags': []})
    future = (datetime.utcnow() + timedelta(days=1)).isoformat()
    news.ingest([_item(3, published_at=future)], by='api:test')
    assert sent == [], '排程發布的不發'
    discord_news.update({'enabled': False})
    news.create(_item(4), by='admin')
    assert sent == []


def test_failure_recorded(app, monkeypatch):
    monkeypatch.setattr(discord_news, 'SYNC', True)

    def boom(url, payload):
        raise discord_news.WebhookGone('Webhook 不存在')
    monkeypatch.setattr(discord_news, '_post', boom)
    discord_news.update({'url': URL, 'enabled': True})
    news.create(_item(5), by='admin')
    assert discord_news.status()['last_error'] == 'Webhook 不存在'


def test_admin_api(client, auth_headers, sent):
    res = client.put('/data/discord/news-webhook', headers=auth_headers, json={'url': URL, 'enabled': True})
    assert res.status_code == 200 and URL not in res.get_data(as_text=True)
    assert client.put('/data/discord/news-webhook', headers=auth_headers, json={'url': 'x'}).status_code == 400
    res = client.post('/data/discord/news-webhook/test', headers=auth_headers)
    assert res.status_code == 200 and sent[-1][1]['content'] == '🔔 新聞通知測試'
    assert client.get('/data/discord/news-webhook').status_code in (401, 422)


def _zh_item(i):
    return _item(i, title='中' * 200, body='文' * 400)


def test_batches_respect_utf8_size(sent):
    """10 則中文新聞一次塞一則訊息會超過 Discord 的 6000（UTF-8 位元組）→ 要拆成多則。"""
    discord_news.update({'url': URL, 'enabled': True, 'site_url': 'https://sctw.example.com'})
    out = news.ingest([_zh_item(i) for i in range(10)], by='api:test')
    assert len(out['created']) == 10
    assert len(sent) > 1 and sum(len(p['embeds']) for _, p in sent) == 10
    for _, p in sent:
        assert sum(discord_news.embed_bytes(e) for e in p['embeds']) <= discord_news.EMBED_BYTES_MAX
        assert len(p['embeds']) <= discord_news.EMBEDS_PER_MESSAGE
    from src.mongo import get_db
    assert get_db()['news'].count_documents({'discord_sent_at': {'$ne': None}}) == 10
    assert discord_news.pending() == []


def test_failed_batch_split_and_resend(app, monkeypatch):
    monkeypatch.setattr(discord_news, 'SYNC', True)
    monkeypatch.setattr(discord_news.time, 'sleep', lambda s: None)
    calls = []

    def post(url, payload):
        calls.append(len(payload['embeds']))
        if len(payload['embeds']) > 1 or payload['embeds'][0]['title'] == '新聞 2':
            raise RuntimeError('Discord 拒絕（413）：too big')
    monkeypatch.setattr(discord_news, '_post', post)
    discord_news.update({'url': URL, 'enabled': True})
    news.ingest([_item(i) for i in range(4)], by='api:test')
    assert calls == [4, 1, 1, 1, 1], '整批失敗就拆成一張一張重送'
    st = discord_news.status()
    assert '1 則沒送出' in st['last_error'] and '新聞 2' in st['last_error']
    rows = discord_news.pending()
    assert [r['title'] for r in rows] == ['新聞 2'] and rows[0]['suggested'] is False

    monkeypatch.setattr(discord_news, '_post', lambda url, payload: calls.append(payload))
    res = discord_news.resend([rows[0]['id']])
    assert res == {'sent': 1, 'failed': []} and discord_news.pending() == []
    assert discord_news.status()['last_error'] is None
    with pytest.raises(ValueError):
        discord_news.resend([])


def test_pending_suggests_news_after_last_success(app, monkeypatch):
    from src.mongo import get_db
    discord_news.update({'url': URL, 'enabled': False})
    t = datetime.utcnow() - timedelta(days=1)
    get_db()['app_settings'].update_one({'_id': discord_news.SETTING_ID}, {'$set': {'last_sent_at': t}})
    get_db()['news'].insert_many([
        {'title': 'old', 'created_at': t - timedelta(hours=1), 'published_at': t - timedelta(hours=1), 'deleted_at': None},
        {'title': 'new', 'created_at': t + timedelta(hours=1), 'published_at': t + timedelta(hours=1), 'deleted_at': None},
    ])
    rows = discord_news.pending()
    assert [(r['title'], r['suggested']) for r in rows] == [('new', True), ('old', False)]


def test_resend_api(client, auth_headers, sent):
    client.put('/data/discord/news-webhook', headers=auth_headers, json={'url': URL, 'enabled': False})
    nid = news.create(_item(9), by='admin')
    res = client.get('/data/discord/news-webhook/pending', headers=auth_headers)
    assert [r['id'] for r in res.get_json()['data']] == [nid]
    res = client.post('/data/discord/news-webhook/resend', headers=auth_headers, json={'ids': [nid]})
    assert res.status_code == 200 and res.get_json()['data']['sent'] == 1 and sent[-1][1]['embeds'][0]['title'] == '新聞 9'
    assert client.post('/data/discord/news-webhook/resend', headers=auth_headers, json={'ids': []}).status_code == 400


def test_hidden_tag_news_not_sent_nor_pending(sent):
    """帶下架標籤的新聞（玩家頁看不到）不發到 Discord、不列進補發、測試訊息也不挑它（待辦 X1）。"""
    discord_news.update({'url': URL, 'enabled': True})
    news.set_tag_display('內部', 'hidden', by='admin')
    news.ingest([_item(1, tags=['內部']), _item(2, tags=['官方'])], by='api:test')
    assert [e['title'] for _, p in sent for e in p['embeds']] == ['新聞 2']
    discord_news.update({'enabled': False})
    news.create(_item(3, tags=['內部']), by='admin')
    assert all(r['title'] != '新聞 3' for r in discord_news.pending()) and all(r['title'] != '新聞 1' for r in discord_news.pending())
    sent.clear()
    discord_news.send_test()
    assert sent[-1][1]['embeds'][0]['title'] == '新聞 2'


def test_send_due_scheduled_news(sent):
    """排程發布的新聞：建立時不發，發布時間到了 send_due 才發，只發一次（X2）。"""
    from datetime import datetime, timedelta
    from src.mongo import get_db
    discord_news.update({'url': URL, 'enabled': True})
    now = datetime.utcnow()
    col = get_db()['news']
    col.insert_many([
        {'title': '排程', 'body': 'x', 'tags': [], 'deleted_at': None, 'created_at': now - timedelta(hours=2),
         'published_at': now - timedelta(minutes=3)},
        {'title': '一般', 'body': 'x', 'tags': [], 'deleted_at': None, 'created_at': now - timedelta(minutes=3),
         'published_at': now - timedelta(minutes=3)},
        {'title': '太久', 'body': 'x', 'tags': [], 'deleted_at': None, 'created_at': now - timedelta(days=3),
         'published_at': now - timedelta(days=2)},
        {'title': '未來', 'body': 'x', 'tags': [], 'deleted_at': None, 'created_at': now, 'published_at': now + timedelta(hours=1)},
    ])
    before = len(sent)
    assert discord_news.send_due() == 1
    titles = [e['title'] for _, p in sent[before:] for e in p.get('embeds', [])]
    assert titles == ['排程']
    assert discord_news.send_due() == 0
