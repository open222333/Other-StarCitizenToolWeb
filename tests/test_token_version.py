"""改密碼、移除帳號後，之前發的 token 失效（src/token_version.py）。"""
from flask_jwt_extended import create_access_token

from src.mongo import get_db


def _player(client, scid='AlicePilot'):
    client.post('/player/register', json={'nickname': 'A', 'star_citizen_id': scid, 'password': 'pw-123456'})
    return client.post('/player/login', json={'star_citizen_id': scid, 'password': 'pw-123456',
                                              'remember_me': True}).get_json()


def _h(token):
    return {'Authorization': f'Bearer {token}'}


def test_player_password_change_revokes_old_tokens(client):
    old = _player(client)
    other = client.post('/player/login', json={'star_citizen_id': 'AlicePilot', 'password': 'pw-123456'}).get_json()
    assert client.get('/player/me', headers=_h(old['token'])).status_code == 200
    res = client.put('/player/me/password', headers=_h(old['token']),
                     json={'current_password': 'pw-123456', 'new_password': 'pw-654321'}).get_json()
    assert res['success'] and res['token'] and res['refresh_token']
    # 這個分頁拿到新的繼續用；其他裝置（舊 access／refresh token）都失效
    assert client.get('/player/me', headers=_h(res['token'])).status_code == 200
    assert client.get('/player/me', headers=_h(other['token'])).status_code == 401
    assert client.post('/player/refresh', headers=_h(old['refresh_token'])).status_code == 401
    assert client.post('/player/refresh', headers=_h(res['refresh_token'])).status_code == 200


def test_admin_reset_and_remove_player_revoke(client, auth_headers):
    old = _player(client)
    pid = get_db()['players'].find_one({'star_citizen_id': 'AlicePilot'})['_id']
    assert client.put(f'/player/{pid}/password', headers=auth_headers, json={'new_password': 'reset-123'}).status_code == 200
    assert client.get('/player/me', headers=_h(old['token'])).status_code == 401
    new = client.post('/player/login', json={'star_citizen_id': 'AlicePilot', 'password': 'reset-123'}).get_json()
    assert client.get('/player/me', headers=_h(new['token'])).status_code == 200
    assert client.delete(f'/player/{pid}', headers=auth_headers).status_code == 200
    assert client.get('/player/me', headers=_h(new['token'])).status_code in (401, 403)


def test_admin_password_change_and_legacy_tokens(app, client, seed_admin, auth_headers):
    # 這個機制上線前發的 token（沒有 tv）：帳號版本也是 0 → 照常可用
    with app.app_context():
        legacy = create_access_token(identity='admin')
    assert client.get('/auth/me', headers=_h(legacy)).status_code == 200
    uid = get_db()['users'].find_one({'username': 'admin'})['_id']
    from src.models.user import User
    User.update(str(uid), password='Changed1234!')
    from src import token_version
    token_version.clear_cache()   # 別的 process 最多晚 CACHE_SECONDS 秒
    assert client.get('/auth/me', headers=auth_headers).status_code == 401
    assert client.get('/auth/me', headers=_h(legacy)).status_code == 401
    tok = client.post('/auth/login', json={'username': 'admin', 'password': 'Changed1234!'}).get_json()['token']
    assert client.get('/auth/me', headers=_h(tok)).status_code == 200
    # 帳號刪掉：token 失效
    get_db()['users'].delete_one({'_id': uid})
    token_version.clear_cache()
    assert client.get('/auth/me', headers=_h(tok)).status_code == 401


def test_admin_changes_own_password_gets_new_token(client, auth_headers):
    uid = get_db()['users'].find_one({'username': 'admin'})['_id']
    res = client.put(f'/user/{uid}', headers=auth_headers, json={'password': 'Newpass123!', 'remember_me': True}).get_json()
    assert res['success'] and res['token'] and res['refresh_token']
    assert client.get('/auth/me', headers=auth_headers).status_code == 401
    assert client.get('/auth/me', headers=_h(res['token'])).status_code == 200


def test_player_reregister_after_removal_can_login(client, auth_headers):
    """移除玩家後用同一個遊戲 ID 重新註冊：新帳號的 token 不會被舊文件的版本判成撤銷。"""
    from src import token_version
    _player(client, 'ReuseId')
    db = get_db()
    old = db['players'].find_one({'star_citizen_id': 'ReuseId'})
    db['players'].update_one({'_id': old['_id']}, {'$set': {'token_version': 7}})
    from src.models.player import Player
    Player.soft_delete(str(old['_id']))
    token_version.clear_cache()
    fresh = _player(client, 'ReuseId')
    assert fresh.get('token'), fresh
    assert client.get('/player/me', headers=_h(fresh['token'])).status_code == 200
    token_version.clear_cache()
    assert token_version.current('player:ReuseId') == 0, '讀的是新帳號，不是已移除那份'
