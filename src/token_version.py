"""登入 token 的撤銷：帳號文件記 token_version，發 token 時放進 claims（tv），每次請求核對。

改密碼（後台使用者、玩家本人、後台重設玩家密碼）、移除玩家時版本 +1，之前發出去的 access／refresh token
就全部失效（原本 refresh token 30 天內都能一直換新的 access token，改密碼也擋不住外流的 token）。

- 後台帳號：users.token_version（identity＝username）
- 玩家：players.token_version（identity＝'player:<遊戲ID>'）
- 舊 token（這個機制上線前發的）沒有 tv：當成 0，帳號也還沒有 token_version（＝0）→ 照常可用，部署不會把大家登出。
- 版本 +1 由各自的 model 做（Player.set_password／soft_delete、User.update 改密碼），做完呼叫 clear_cache()。
- 每次請求查一次版本，同一個帳號在同一個 process 裡快取 CACHE_SECONDS 秒；
  本 process 改版本時直接更新快取，其他 worker 最多晚 CACHE_SECONDS 秒生效。
"""
import time

from src.mongo import get_db

CLAIM = 'tv'
PLAYER_PREFIX = 'player:'
CACHE_SECONDS = 5
_cache: dict = {}


def _where(identity: str):
    identity = str(identity or '')
    if identity.startswith(PLAYER_PREFIX):
        return 'players', {'star_citizen_id': identity[len(PLAYER_PREFIX):]}
    return 'users', {'username': identity}


def current(identity: str):
    """帳號目前的版本；帳號不存在回 None。"""
    hit = _cache.get(identity)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    col, filt = _where(identity)
    doc = get_db()[col].find_one(filt, {'token_version': 1})
    version = int(doc.get('token_version') or 0) if doc else None
    _cache[identity] = (time.monotonic(), version)
    return version


def claims(identity: str) -> dict:
    """發 token 時要帶的 claims。"""
    return {CLAIM: current(identity) or 0}


def is_revoked(payload: dict) -> bool:
    """flask_jwt_extended 的 token_in_blocklist_loader 用：版本對不上＝已撤銷。"""
    identity = payload.get('sub')
    if not identity:
        return False
    version = current(identity)
    # 帳號已經刪掉（後台使用者）：token 一律失效；玩家另外由 player_required 擋已移除的
    return version is None or int(payload.get(CLAIM) or 0) != version


def clear_cache() -> None:
    _cache.clear()
