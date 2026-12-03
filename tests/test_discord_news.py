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
        raise RuntimeError('Webhook 不存在')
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
