"""工具網站連結的後台管理（新增／修改／刪除）。

玩家頁讀取走 /player/tool-links（app/player/view.py，需要玩家 token），
這裡是後台專用，一律 admin_api()。
"""

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity

from src.models.log import Log
from src.models import software
from src.models.tool_link import ToolLink, ToolLinkError
from src.permissions import READ_ROLES, WRITE_ROLES, admin_api

app_links = Blueprint('app_links', __name__)


@app_links.errorhandler(ToolLinkError)
def handle_tool_link_error(err):
    return jsonify({'success': False, 'message': str(err)}), 400


@app_links.route('/', methods=['GET'])
@admin_api(*READ_ROLES)
def list_links():
    """工具網站連結列表（後台）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    # tags：標籤的順序（玩家頁依標籤分組、後台標籤欄位的建議都照這個）
    return jsonify({'success': True, 'data': ToolLink.list_all(), 'tags': ToolLink.tags()})


@app_links.route('/tags', methods=['GET'])
@admin_api(*READ_ROLES)
def list_link_tags():
    """標籤管理：標籤的順序、用到的網址數、玩家頁顯示與否。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: "[{name, count, hidden}]"
    """
    return jsonify({'success': True, 'data': ToolLink.tag_settings()})


@app_links.route('/tags', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def save_link_tags():
    """標籤管理：照陣列順序重排標籤（玩家頁分組順序），並設定玩家頁顯示與否。
    ---
    tags: [Links]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            tags: {type: array, items: {type: object, properties: {name: {type: string}, hidden: {type: boolean}}}}
    responses:
      200:
        description: 新的標籤設定
      400:
        description: 格式錯誤
    """
    data = request.get_json(silent=True) or {}
    rows = ToolLink.save_tag_settings(data.get('tags'))
    hidden = [r['name'] for r in rows if r['hidden']]
    Log.create(get_jwt_identity(), 'save_tool_link_tags',
               f"工具網站標籤順序：{'、'.join(r['name'] for r in rows)}" + (f"；不顯示：{'、'.join(hidden)}" if hidden else ''),
               success=True)
    return jsonify({'success': True, 'data': rows})


@app_links.route('/', methods=['POST'])
@admin_api(*WRITE_ROLES)
def create_link():
    """新增工具網站連結。
    ---
    tags: [Links]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [title, url]
          properties:
            title:       {type: string}
            url:         {type: string, description: "http:// 或 https://；沒寫的話補 https://"}
            description: {type: string}
            sort_order:  {type: integer, description: "越小越前面"}
            tags:        {type: array, items: {type: string}, description: "標籤，一個網址可以有好幾個（最多 10 個）"}
    responses:
      201:
        description: 成功
      400:
        description: 欄位不合法
    """
    data = request.get_json(silent=True) or {}
    username = get_jwt_identity()
    link_id = ToolLink.create(data, username=username)
    Log.create(username, 'create_tool_link', f'新增工具網站：{data.get("title", "")}', success=True)
    return jsonify({'success': True, 'id': link_id}), 201


@app_links.route('/export', methods=['GET'])
@admin_api(*READ_ROLES)
def export_links():
    """匯出全部工具網站連結（JSON，可直接拿來匯入）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: '{"version": 1, "links": [{"title", "url", "description", "sort_order"}]}'
    """
    return jsonify({'success': True, 'data': ToolLink.export()})


@app_links.route('/import', methods=['POST'])
@admin_api(*WRITE_ROLES)
def import_links():
    """JSON 批量匯入工具網站連結。
    ---
    tags: [Links]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          properties:
            data:    {type: object, description: '匯出檔的內容：{"links": [...]} 或直接一個陣列'}
            replace: {type: boolean, description: "true = 檔案裡沒有的現有連結會被刪除"}
    responses:
      200:
        description: 成功，回傳新增／更新／刪除筆數
      400:
        description: 格式或欄位不合法（整批不寫入）
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or 'data' not in body:
        return jsonify({'success': False, 'message': '請帶 {"data": <JSON 檔內容>}'}), 400
    username = get_jwt_identity()
    result = ToolLink.import_links(body['data'], username=username, replace=bool(body.get('replace')))
    Log.create(username, 'import_tool_links',
               f'匯入工具網站：新增 {result["created"]}、更新 {result["updated"]}、刪除 {result["deleted"]}',
               success=True)
    return jsonify({'success': True, 'data': result})


@app_links.route('/<link_id>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def update_link(link_id):
    """修改工具網站連結（只更新有帶的欄位）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
      400:
        description: 欄位不合法
      404:
        description: 找不到
    """
    data = request.get_json(silent=True) or {}
    if not ToolLink.update(link_id, data):
        return jsonify({'success': False, 'message': '找不到這筆工具網站'}), 404
    Log.create(get_jwt_identity(), 'update_tool_link', f'修改工具網站 {link_id}', success=True)
    return jsonify({'success': True})


@app_links.route('/<link_id>', methods=['DELETE'])
@admin_api(*WRITE_ROLES)
def delete_link(link_id):
    """刪除工具網站連結（軟刪除）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
      404:
        description: 找不到
    """
    if not ToolLink.soft_delete(link_id):
        return jsonify({'success': False, 'message': '找不到這筆工具網站'}), 404
    Log.create(get_jwt_identity(), 'delete_tool_link', f'刪除工具網站 {link_id}', success=True)
    return jsonify({'success': True})


# ── 軟體下載（玩家頁「工具網站」分頁的「軟體下載」；src/models/software.py）──────────

@app_links.errorhandler(software.SoftwareError)
def handle_software_error(err):
    return jsonify({'success': False, 'message': str(err)}), 400


def _not_found():
    return jsonify({'success': False, 'message': '找不到這個軟體或版本'}), 404


@app_links.route('/software', methods=['GET'])
@admin_api(*READ_ROLES)
def list_software_admin():
    """軟體下載：全部軟體與版本（含玩家頁不顯示的）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    from src import storage_check
    return jsonify({'success': True, 'data': software.list_all(), 'platforms': software.PLATFORMS,
                    'max_bytes': software.MAX_BYTES, 'extensions': sorted(software.ALLOWED_EXT),
                    # 上傳資料夾寫不進去（主機上的 data/software 是 root 的）→ 面板直接顯示原因與修法
                    'storage_error': storage_check.check(software.base_dir())})


@app_links.route('/software', methods=['POST'])
@admin_api(*WRITE_ROLES)
def create_software():
    """新增軟體。
    ---
    tags: [Links]
    security:
      - Bearer: []
    parameters:
      - in: body
        schema:
          required: [name]
          properties:
            name: {type: string}
            description: {type: string}
            sort_order: {type: integer}
            player_visible: {type: boolean}
    responses:
      201:
        description: 成功
    """
    username = get_jwt_identity()
    data = request.get_json(silent=True) or {}
    sid = software.create(data, username=username)
    Log.create(username, 'create_software', f'新增軟體：{data.get("name", "")}', success=True)
    return jsonify({'success': True, 'id': sid}), 201


@app_links.route('/software/<sw_id>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def update_software(sw_id):
    """修改軟體（名稱、說明、排序、玩家頁顯示）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    if not software.update(sw_id, request.get_json(silent=True) or {}):
        return _not_found()
    Log.create(get_jwt_identity(), 'update_software', f'修改軟體：{sw_id}', success=True)
    return jsonify({'success': True})


@app_links.route('/software/<sw_id>', methods=['DELETE'])
@admin_api(*WRITE_ROLES)
def delete_software(sw_id):
    """刪除軟體（軟刪除，檔案留著）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    username = get_jwt_identity()
    if not software.delete(sw_id, username=username):
        return _not_found()
    Log.create(username, 'delete_software', f'刪除軟體：{sw_id}', success=True)
    return jsonify({'success': True})


@app_links.route('/software/<sw_id>/releases', methods=['POST'])
@admin_api(*WRITE_ROLES)
def add_software_release(sw_id):
    """新增版本（multipart/form-data）：platform（windows／android／ios）、version、notes，
    file（上傳檔案，上限＝環境變數 SOFTWARE_MAX_MB，預設 100 MB）或 url（外部下載網址）擇一。
    ---
    tags: [Links]
    security:
      - Bearer: []
    consumes: [multipart/form-data]
    parameters:
      - {in: formData, name: platform, type: string, required: true}
      - {in: formData, name: version, type: string, required: true}
      - {in: formData, name: notes, type: string}
      - {in: formData, name: url, type: string}
      - {in: formData, name: file, type: file}
    responses:
      201:
        description: 成功
      400:
        description: 欄位不合法、檔案類型不支援
      413:
        description: 檔案太大
    """
    # 全站上限 16 MB（conf/config.py MAX_CONTENT_LENGTH）；這支放寬到檔案上限＋表單欄位（Flask 3.1 起可以單一請求設定）
    request.max_content_length = software.MAX_BYTES + 1024 * 1024
    upload = request.files.get('file')
    data = {k: request.form.get(k) for k in ('platform', 'version', 'notes', 'url')}
    username = get_jwt_identity()
    rid = software.add_release(sw_id, data, stream=upload.stream if upload and upload.filename else None,
                               filename=upload.filename if upload else '', username=username)
    if rid is None:
        return _not_found()
    Log.create(username, 'add_software_release',
               f'新增軟體版本：{sw_id} {data.get("platform")} {data.get("version")}', success=True)
    return jsonify({'success': True, 'id': rid}), 201


@app_links.route('/software/<sw_id>/releases/<rid>', methods=['PUT'])
@admin_api(*WRITE_ROLES)
def update_software_release(sw_id, rid):
    """修改版本（平台、版本、更新說明）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    if not software.update_release(sw_id, rid, request.get_json(silent=True) or {}):
        return _not_found()
    return jsonify({'success': True})


@app_links.route('/software/<sw_id>/releases/<rid>', methods=['DELETE'])
@admin_api(*WRITE_ROLES)
def delete_software_release(sw_id, rid):
    """刪除版本（軟刪除，檔案留著）。
    ---
    tags: [Links]
    security:
      - Bearer: []
    responses:
      200:
        description: 成功
    """
    username = get_jwt_identity()
    if not software.delete_release(sw_id, rid, username=username):
        return _not_found()
    Log.create(username, 'delete_software_release', f'刪除軟體版本：{sw_id} {rid}', success=True)
    return jsonify({'success': True})
