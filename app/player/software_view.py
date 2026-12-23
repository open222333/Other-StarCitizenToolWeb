"""軟體下載（玩家頁「工具網站」分頁的「軟體下載」）：/player/software*，見 src/models/software.py。不用登入。

下載大檔時不要佔住 api 的 worker（gunicorn sync、120 秒逾時）：玩家站的 nginx（conf/nginx-web/default.conf）
轉發下載時帶 `X-Software-Accel: 1`，這裡就只回 X-Accel-Redirect 標頭，由 nginx 直接從掛進去的資料夾送檔；
沒有這個標頭（例如直接打 api、後台那一層 nginx）才用 Flask send_file。
"""
from urllib.parse import quote

from flask import jsonify, redirect, request, send_file

from src.limiter import limiter
from src.models import software
from src.permissions import public_api

from app.player.view import app_player  # noqa: E402

#: nginx internal location（conf/nginx-web/default.conf）
ACCEL_PREFIX = '/_software/'


@app_player.route('/software', methods=['GET'])
@public_api
def list_software():
    """軟體下載清單：每個軟體的各平台版本（新的在前）。
    ---
    tags: [Player]
    responses:
      200:
        description: "data: [{_id, name, description, releases: [{id, platform, platform_label, version, notes, url, file: {name, size, sha256}, downloads, created_at}]}]"
    """
    return jsonify({'success': True, 'data': software.list_public()})


@app_player.route('/software/download/<release_id>', methods=['GET'])
@public_api
@limiter.limit('30 per minute')
def download_software(release_id):
    """下載一個版本：上傳的檔案直接下載（附件），外部網址轉址過去；下載次數加 1。
    ---
    tags: [Player]
    parameters:
      - {in: path, name: release_id, type: string, required: true}
    responses:
      200:
        description: 檔案
      302:
        description: 外部下載網址
      404:
        description: 找不到
    """
    target = software.download_target(release_id)
    if not target:
        return jsonify({'success': False, 'message': '找不到這個檔案'}), 404
    if target.get('url'):
        return redirect(target['url'], code=302)
    if request.headers.get('X-Software-Accel') == '1':
        res = software_accel_response(target)
    else:
        res = send_file(target['path'], as_attachment=True, download_name=target['name'],
                        mimetype='application/octet-stream', conditional=True, max_age=0)
    res.headers['X-Content-Type-Options'] = 'nosniff'
    return res


def software_accel_response(target: dict):
    from flask import Response
    res = Response(status=200, mimetype='application/octet-stream')
    res.headers['X-Accel-Redirect'] = f"{ACCEL_PREFIX}{target['stored']}"
    res.headers['Content-Disposition'] = f"attachment; filename*=UTF-8''{quote(target['name'])}"
    return res
