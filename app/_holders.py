"""「查詢持有資訊」三種查詢（物品 `/inventory/search`、藍圖 `/blueprint/holders`、船艦 `/player/fleet/holders`）
共同的條件：玩家（多選）、有公開 Discord、持有人數與數量範圍、我有／我沒有。"""
from flask import request
from flask_jwt_extended import get_jwt_identity

from app._shared import multi_arg, num_arg
from src.models.player import Player


def self_scid() -> str:
    """玩家 token 的遊戲ID；後台 token 回空字串。"""
    identity = get_jwt_identity() or ''
    return identity.split(':', 1)[1] if identity.startswith('player:') else ''


def holder_args() -> dict:
    """{player_scid, holders, qty}，直接傳給 find_holders／search_filtered。
    player_scid：沒有篩是空字串；有篩是清單（選的玩家 ∩ 有公開 Discord 的），空清單＝沒有人符合。"""
    scids = multi_arg('player_id')[:50]
    who = scids or ''
    if request.args.get('discord') == '1':
        public = Player.public_discord_scids()
        who = [s for s in scids if s in public] if scids else sorted(public)
    return {'player_scid': who, 'holders': (num_arg('holders_min'), num_arg('holders_max')),
            'qty': (num_arg('qty_min'), num_arg('qty_max'))}


def split_mine(ids, mine) -> tuple:
    """「我有／我沒有」（?mine=1／0）套到候選 id：回傳 (ids, 要排除的)。ids 是 None＝不限；mine＝() -> 我有的 id（有篩才查）。"""
    want = request.args.get('mine')
    if want not in ('0', '1') or not self_scid():
        return ids, None
    own = set(mine())
    if want == '0':
        return ids, own
    return ([i for i in ids if i in own] if ids is not None else sorted(own)), None
