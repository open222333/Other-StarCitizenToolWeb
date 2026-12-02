"""Discord 機器人設定（src/models/app_setting.py 的 DiscordBotSetting、/data/discord/config）。"""
from datetime import datetime, timedelta

import pytest

from src.models import app_setting
from src.models.app_setting import DiscordBotSetting
from src.mongo import get_db


def test_get_prefers_admin_over_env(app, monkeypatch):
    monkeypatch.setattr(app_setting, 'DISCORD_TOKEN', 'env-token-0000')
    monkeypatch.setattr(app_setting, 'DISCORD_GUILD_ID', '111111111111111111')
    assert DiscordBotSetting.get() == ('env-token-0000', '111111111111111111', False)
    st = DiscordBotSetting.set({'token': 'admin-token-9999'})
    assert DiscordBotSetting.get() == ('admin-token-9999', '111111111111111111', False)
    assert st['token'] == {'configured': True, 'source': 'admin', 'masked': '••••9999'}
    assert st['guild_source'] == 'env'
    DiscordBotSetting.set({'guild_id': '222222222222222222'})
    assert DiscordBotSetting.get()[1] == '222222222222222222'
    DiscordBotSetting.set({'token': '', 'guild_id': ''})
    assert DiscordBotSetting.get() == ('env-token-0000', '111111111111111111', False), '清掉改回 .env'
    DiscordBotSetting.set({'message_content': True})
    assert DiscordBotSetting.get()[2] is True and DiscordBotSetting.status()['message_content'] is True


def test_set_validation(app):
    for bad in ({'token': 'has space'}, {'token': 5}, {'guild_id': 'abc'}, {'guild_id': '123'}, {'guild_id': True}):
        with pytest.raises(ValueError):
            DiscordBotSetting.set(bad)
    DiscordBotSetting.set({'guild_id': 123456789012345678})
    assert DiscordBotSetting.get()[1] == '123456789012345678'


def test_bot_status_offline_when_stale(app):
    assert DiscordBotSetting.bot_status()['state'] == 'offline'
    DiscordBotSetting.report('online', user='SC Bot#1234', synced=13)
    st = DiscordBotSetting.bot_status()
    assert st['state'] == 'online' and st['user'] == 'SC Bot#1234' and st['synced'] == 13
    get_db()['bot_status'].update_one({'_id': 'discord'}, {'$set': {'at': datetime.utcnow() - timedelta(minutes=10)}})
    st = DiscordBotSetting.bot_status()
    assert st['state'] == 'offline' and st['reported_state'] == 'online'


def test_admin_api(client, auth_headers):
    res = client.put('/data/discord/config', headers=auth_headers,
                     json={'token': 'MTIz.secret-token-abcd', 'guild_id': '333333333333333333'})
    assert res.status_code == 200, res.get_data(as_text=True)
    body = res.get_data(as_text=True)
    assert 'secret-token' not in body
    data = res.get_json()['data']
    assert data['token']['masked'] == '••••abcd' and data['guild_id'] == '333333333333333333'
    assert client.put('/data/discord/config', headers=auth_headers, json={'guild_id': 'x'}).status_code == 400
    assert client.get('/data/discord/config').status_code in (401, 422)
    assert client.get('/data/discord/config', headers=auth_headers).get_json()['data']['bot']['state'] == 'offline'
