"""機器人顯示名稱：有中文就「中文（英文）」（bot/names.py），選單與指令回覆共用。"""
import asyncio

from bot import completers, db as bot_db
from bot.names import display_name, vehicle_zh
from src.mongo import get_db


def test_display_name_rules():
    assert display_name({'name': 'Gold', 'name_zh': '金'}) == '金（Gold）'
    assert display_name({'name': 'Gold', 'name_zh': 'Gold'}) == 'Gold'
    assert display_name({'name': 'Gold'}) == 'Gold'
    assert display_name(None) == ''
    long = display_name({'name': 'A' * 120, 'name_zh': '很長的名稱'}, 40)
    assert len(long) <= 40 and long.startswith('很長的名稱（'), '超過長度先截英文'


def test_autocomplete_shows_chinese(monkeypatch):
    async def fake_items(q, limit=25):
        return [{'_id': 'i1', 'name': 'Laser Repeater', 'name_zh': '雷射連發砲', 'type': 'WeaponGun', 'size': 3}]

    async def fake_vehicles(q, limit=25):
        return [{'_id': 'v1', 'name': 'Cutlass Black', 'name_zh': '短劍 黑', 'cargo_capacity_scu': 46}]
    monkeypatch.setattr(bot_db, 'search_items', fake_items)
    monkeypatch.setattr(bot_db, 'search_vehicles', fake_vehicles)
    items = asyncio.run(completers.item_autocomplete(None, 'laser'))
    assert items[0].name.startswith('雷射連發砲（Laser Repeater）') and items[0].value == 'i1'
    ships = asyncio.run(completers.vehicle_autocomplete(None, 'cut'))
    assert ships[0].name.startswith('短劍 黑（Cutlass Black）')


def test_vehicle_zh_fills_from_translation(app, monkeypatch):
    import bot.names as names
    monkeypatch.setattr(names, 'vehicle_name_zh', lambda cls, name, game_name='': '測試船' if name == 'Nox' else None)
    assert vehicle_zh({'name': 'Nox'})['name_zh'] == '測試船'
    assert vehicle_zh({'name': 'Other'})['name_zh'] is None
    assert vehicle_zh({'name': 'Nox', 'name_zh': '手填'})['name_zh'] == '手填', '已有就不覆蓋'
    assert vehicle_zh(None) is None
    get_db()  # app fixture 已建好 DB
