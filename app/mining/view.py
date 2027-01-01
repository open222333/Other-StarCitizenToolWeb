"""礦物回波參考查詢（唯讀）。

資料由 tasks/scdata_sync.py 從 scunpacked-data 同步而來，本藍圖只讀不寫。
這是靜態的礦床成分/機率參考表，不是玩家實際掃描到的即時回波數值——
詳見 src/models/mining.py 檔頭說明。

資料量小（約 270 個礦床、60 個地點群組），不分頁，一次回全部由前端篩選排序，
比照 /user/templates/ 的作法。
"""

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity

from src.limiter import limiter
from src.sync_version import VersionedTtlCache, run_ids

#: 礦床、地點、精煉資料只在同步後才變：依同步版本＋翻譯版本快取，最多 60 秒
#: （後台改「玩家頁面顯示」不經過同步，一分鐘內反映；同物品篩選選項的做法）
_mining_cache = VersionedTtlCache(60)


def _cached(key, jobs, loader):
    from src.models import translation as T
    return _mining_cache.get(key, (run_ids(*jobs), T.cache_version()), loader)
from src.timeutil import iso_utc
from src.permissions import READ_ROLES, WRITE_ROLES, admin_api, viewer_sees_hidden, public_api

from src.models.log import Log
from src.models.mining import MiningDeposit, MiningLocation
from src.models.uex_commodity import UexCommodity
from src.models.uex_commodity_price import UexCommodityPrice
from src.models import mineral_source, uex_refinery_method, uex_refinery_yield

app_mining = Blueprint('app_mining', __name__)


@app_mining.route('/deposits', methods=['GET'])
@public_api
def list_deposits():
    """礦床成分機率參考表（全部，不分頁）。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    visible_only = not viewer_sees_hidden()
    return jsonify({'success': True, 'data': _cached(('deposits', visible_only), ('mining',),
                                                     lambda: MiningDeposit.list_all(visible_only=visible_only))})


@app_mining.route('/locations', methods=['GET'])
@public_api
def list_locations():
    """星系/地點的礦床出現機率參考表（全部，不分頁）。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    visible_only = not viewer_sees_hidden()
    return jsonify({'success': True, 'data': _cached(('locations', visible_only), ('mining', 'locations'),
                                                     lambda: MiningLocation.list_all(visible_only=visible_only))})


@app_mining.route('/systems', methods=['GET'])
@public_api
def list_systems():
    """所有出現過的星系名稱（給地點篩選下拉選單用）。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    return jsonify({'success': True, 'data': MiningLocation.systems()})


@app_mining.route('/refinery-yields', methods=['GET'])
@public_api
def list_refinery_yields():
    """精煉站產量加成（UEX，每個精煉站對每種礦物的 %）。玩家頁礦物訊號參考用 base 對礦物名稱。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{base, commodity, terminal, place, system, value, week, month}]，依加成由高到低（week／month 為近 7／30 天，沒有就是 null）"
    """
    return jsonify({'success': True, 'data': _cached('yields', ('uex_refinery',), uex_refinery_yield.list_all)})


@app_mining.route('/refinery-capacities', methods=['GET'])
@public_api
def list_refinery_capacities():
    """精煉站估算容量（UEX refineries_capacities，百分比估算值，不是 SCU）。玩家頁用終端名稱對上精煉站。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{terminal, place, system, capacity_pct}]"
    """
    return jsonify({'success': True, 'data': _cached('capacities', ('uex_refinery',), uex_refinery_yield.list_capacities)})


@app_mining.route('/refineries', methods=['GET'])
@public_api
def list_refineries():
    """精煉站清單：每站的地點、陣營、估算容量、設施與每種礦物的產量加成（玩家頁「資料庫 › 精煉站」）。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, terminal, name, place, system, planet, location, faction, capacity_pct, updated_at, yields: [{base, commodity, value, week, month}], facilities: [{key, label, label_zh}]}]"
    """
    return jsonify({'success': True, 'data': _cached('stations', ('uex_refinery', 'uex', 'locations'),
                                                     uex_refinery_yield.list_stations)})


@app_mining.route('/refinery-methods', methods=['GET'])
@public_api
def list_refinery_methods():
    """精煉方式清單＋依礦物×方式彙整的玩家精煉紀錄（UEX refineries_audits，最新遊戲版本）。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: {methods: [{id, name, code, ratings}], version, rows: [{base, commodity, method, samples, yield_pct, cost_per_scu, minutes_per_scu}]}"
    """
    stats = uex_refinery_method.method_stats()
    return jsonify({'success': True, 'data': {'methods': uex_refinery_method.list_methods(), **stats}})


@app_mining.route('/sell-prices', methods=['GET'])
@public_api
def list_sell_prices():
    """礦物卡片「售價」：指定的 UEX 商品（原礦／精煉品）能賣的終端，賣價高的在前。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: id, type: string, description: "UEX 商品 id，可重複帶多個（最多 20）"}
    responses:
      200:
        description: "data: {commodity_id: [{terminal, price_sell, price_sell_avg, scu_sell, status_sell, date_modified}]}"
      400:
        description: 商品太多
    """
    try:
        data = UexCommodityPrice.sell_locations(request.args.getlist('id'))
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    return jsonify({'success': True, 'data': data})


@app_mining.route('/uex-commodities', methods=['GET'])
@admin_api(*READ_ROLES)
def list_uex_commodities():
    """UEX 商品清單（代碼、名稱），給後台礦物資料庫手動指定關聯用。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, code, name, kind, is_raw}]"
    """
    return jsonify({'success': True, 'data': UexCommodity.list_all()})


@app_mining.route('/uex-commodities/detail', methods=['GET'])
@admin_api(*READ_ROLES)
def list_uex_commodities_detail():
    """後台「商品資料庫」：全部 UEX 商品（縮寫、名稱、類別、參考價、屬性）＋關聯到的礦物。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, code, name, kind, weight_scu, price_buy, price_sell, is_*…, minerals: [...]}]"
    """
    return jsonify({'success': True, 'data': UexCommodity.list_detail()})


@app_mining.route('/uex-commodity-prices', methods=['GET'])
@admin_api(*READ_ROLES)
def list_uex_commodity_prices():
    """後台「商品資料庫 › 商品價格」：UEX 商品在各交易終端的買賣價（uex_commodities_prices），分頁。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    parameters:
      - {in: query, name: q, type: string, description: "商品縮寫／名稱、終端名稱"}
      - {in: query, name: commodity, type: string, description: "UEX 商品 id"}
      - {in: query, name: star_system, type: string}
      - {in: query, name: side, type: string, description: "buy＝只看買得到的、sell＝只看能賣的"}
      - {in: query, name: limit, type: integer, default: 50}
      - {in: query, name: offset, type: integer, default: 0}
    responses:
      200:
        description: "data: [{id, commodity, terminal, price_buy, scu_buy, price_sell, …, date_modified}]、total"
    """
    args = request.args
    try:
        limit = int(args.get('limit') or 50)
        offset = int(args.get('offset') or 0)
    except ValueError:
        return jsonify({'success': False, 'message': 'limit／offset 必須是整數'}), 400
    rows, total = UexCommodityPrice.admin_list(
        q=args.get('q') or '', commodity=args.get('commodity') or '',
        star_system=args.get('star_system') or '', side=args.get('side') or '',
        limit=limit, offset=offset, sort_by=args.get('sort_by') or '', sort_dir=args.get('sort_dir') or 'asc')
    return jsonify({'success': True, 'data': rows, 'total': total,
                    'star_systems': UexCommodityPrice.star_systems()})


@app_mining.route('/uex-terminals', methods=['GET'])
@admin_api(*READ_ROLES)
def list_uex_terminals():
    """後台「商品資料庫 › 交易終端」：UEX 交易終端（uex_terminals）全部，附可買／可賣的商品數。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    responses:
      200:
        description: "data: [{id, name, code, type, location, star_system_name, …, commodity_buy_count, commodity_sell_count}]"
    """
    return jsonify({'success': True, 'data': UexCommodityPrice.admin_terminals()})


@app_mining.route('/minerals/<path:resource_key>/uex', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_mineral_uex(resource_key):
    """手動指定礦物對應的 UEX 商品（自動比對對不到或對錯時用）。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: resource_key, type: string, required: true}
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            uex_id: {type: string, description: "UEX 商品 id；空字串 = 不關聯；null = 改回自動比對"}
    responses:
      200:
        description: 成功
      400:
        description: 找不到這個 UEX 商品
    """
    data = request.get_json(silent=True) or {}
    if 'uex_id' not in data:
        return jsonify({'success': False, 'message': '沒有要更新的 uex_id'}), 400
    try:
        UexCommodity.set_link(resource_key, data.get('uex_id'), updated_by=get_jwt_identity())
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    Log.create(get_jwt_identity(), 'set_mineral_uex', f'礦物 {resource_key} 的 UEX 商品：{data.get("uex_id")}')
    return jsonify({'success': True})


# ── 礦物取得方式（後台手動填寫，見 src/models/mineral_source.py）─────────────

def _source_out(doc: dict) -> dict:
    out = {k: v for k, v in doc.items() if k != '_id'}
    out['key'] = doc['_id']
    out['updated_at'] = iso_utc(doc.get('updated_at'))
    return out


@app_mining.route('/sources', methods=['GET'])
@public_api
@limiter.limit('120 per minute')
def list_mineral_sources():
    """礦物的取得方式（要先完成特殊行動、任務、活動才挖得到等，遊戲資料沒有的資訊，後台手動填寫）。
    ---
    tags: [Mining]
    responses:
      200:
        description: "data：後台手填 [{key（礦物 resource_key）, resource_name, methods, description（Markdown）, locations, source_url, updated_at}]；auto：自動判斷（Star Citizen Wiki API 標成可開採、卻沒有產地的礦物）[{key, methods: [unplaced], description_en, description_zh, web_url, source, synced_at, wiki_note: {lead, locations, page, url, fetched_at} | null（Wiki 網站頁面上手寫的說明，英文）}]；methods_label：{代碼: 顯示文字}"
    """
    auto = mineral_source.auto_sources()
    # Wiki 網站頁面上手寫的說明與產地（src/mineral_wiki.py，同步「商品」後抓）
    from src import mineral_wiki
    notes = mineral_wiki.notes_map(list(auto))
    for key, a in auto.items():
        a['synced_at'] = iso_utc(a.get('synced_at'))
        n = notes.get(key)
        a['wiki_note'] = {'lead': n.get('lead') or '', 'locations': n.get('locations') or [], 'page': n.get('page'),
                          'url': n.get('url'), 'fetched_at': iso_utc(n.get('fetched_at'))} if n else None
    return jsonify({'success': True, 'data': [_source_out(d) for d in mineral_source.list_all()],
                    'auto': list(auto.values()), 'methods_label': mineral_source.METHOD_LABELS})


@app_mining.route('/sources/<path:resource_key>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def set_mineral_source(resource_key):
    """新增或修改一種礦物的取得方式。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: resource_key, type: string, required: true, description: "礦床成分的 resource_key，例如 Carinite"}
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            resource_name: {type: string}
            methods: {type: array, items: {type: string}, description: "special／mission／cave／event／other"}
            description: {type: string, description: "Markdown，最多 5000 字"}
            locations: {type: array, items: {type: string}}
            source_url: {type: string, description: "http／https"}
    responses:
      200:
        description: 成功
      400:
        description: 欄位不合法
    """
    try:
        doc = mineral_source.upsert(resource_key, request.get_json(silent=True) or {}, get_jwt_identity())
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400
    Log.create(get_jwt_identity(), 'set_mineral_source', f'礦物 {resource_key} 的取得方式：{"、".join(doc.get("methods") or [])}')
    return jsonify({'success': True, 'data': _source_out(doc)})


@app_mining.route('/sources/<path:resource_key>', methods=['DELETE'])
@admin_api(*WRITE_ROLES)
def delete_mineral_source(resource_key):
    """刪除一種礦物的取得方式。
    ---
    tags: [Mining]
    security:
      - Bearer: []
    parameters:
      - {in: path, name: resource_key, type: string, required: true}
    responses:
      200:
        description: 成功
      404:
        description: 沒有這筆
    """
    if not mineral_source.delete(resource_key):
        return jsonify({'success': False, 'message': '沒有這筆資料'}), 404
    Log.create(get_jwt_identity(), 'delete_mineral_source', f'刪除礦物 {resource_key} 的取得方式')
    return jsonify({'success': True})
